"""Local Development Certificate Authority and Server Certificate Generator.

Generates a local Root CA and an HTTPS server certificate with Subject Alternative Names (SAN)
matching your laptop's local LAN IP (e.g., 192.168.29.84) and localhost.

This allows mobile browsers (Chrome / Safari) to recognize the HTTPS origin as secure
and grant camera access for the QR scanner without disabling browser security.
"""

import os
import sys
import socket
import argparse
import datetime
import ipaddress
from pathlib import Path

from cryptography import x509
from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa

def get_default_lan_ip() -> str:
    """Detects the primary local LAN IPv4 address."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"

def generate_certificates(output_dir: Path, lan_ip: str) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    
    ca_key_path = output_dir / "ca.key"
    ca_cert_path = output_dir / "ca.crt"
    ca_pem_path = output_dir / "ca.pem"
    server_key_path = output_dir / "server.key"
    server_cert_path = output_dir / "server.crt"

    print("=" * 65)
    print(" [LOCAL CA] SMART ATTENDANCE LOCAL CA & CERTIFICATE GENERATOR")
    print(f" Target LAN IP: {lan_ip}")
    print(f" Output Directory: {output_dir.resolve()}")
    print("=" * 65)

    now = datetime.datetime.now(datetime.timezone.utc)

    # 1. Generate or load Root CA private key
    if ca_key_path.exists():
        print(" -> Found existing Root CA private key. Reusing CA...")
        with open(ca_key_path, "rb") as f:
            ca_key = serialization.load_pem_private_key(f.read(), password=None)
    else:
        print(" -> Generating new 2048-bit RSA Root CA key...")
        ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        with open(ca_key_path, "wb") as f:
            f.write(
                ca_key.private_bytes(
                    encoding=serialization.Encoding.PEM,
                    format=serialization.PrivateFormat.TraditionalOpenSSL,
                    encryption_algorithm=serialization.NoEncryption()
                )
            )

    # 2. Generate or load Root CA certificate
    ca_name = x509.Name([
        x509.NameAttribute(NameOID.COUNTRY_NAME, "US"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "SmartAttendance Local Dev"),
        x509.NameAttribute(NameOID.COMMON_NAME, "SmartAttendance Local Root CA")
    ])

    if ca_cert_path.exists():
        print(" -> Found existing Root CA certificate.")
        with open(ca_cert_path, "rb") as f:
            ca_cert = x509.load_pem_x509_certificate(f.read())
    else:
        print(" -> Creating Root CA Certificate (valid for 10 years)...")
        ca_cert = (
            x509.CertificateBuilder()
            .subject_name(ca_name)
            .issuer_name(ca_name)
            .public_key(ca_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=3650))
            .add_extension(
                x509.BasicConstraints(ca=True, path_length=None),
                critical=True
            )
            .add_extension(
                x509.KeyUsage(
                    digital_signature=True,
                    content_commitment=False,
                    key_encipherment=False,
                    data_encipherment=False,
                    key_agreement=False,
                    key_cert_sign=True,
                    crl_sign=True,
                    encipher_only=False,
                    decipher_only=False
                ),
                critical=True
            )
            .add_extension(
                x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()),
                critical=False
            )
            .sign(ca_key, hashes.SHA256())
        )
        ca_bytes = ca_cert.public_bytes(serialization.Encoding.PEM)
        with open(ca_cert_path, "wb") as f:
            f.write(ca_bytes)
        with open(ca_pem_path, "wb") as f:
            f.write(ca_bytes)
        print(f" -> Root CA saved to: {ca_cert_path}")

    # 3. Generate Server private key
    print(" -> Generating server private key...")
    server_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with open(server_key_path, "wb") as f:
        f.write(
            server_key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.TraditionalOpenSSL,
                encryption_algorithm=serialization.NoEncryption()
            )
        )

    # 4. Generate Server certificate signed by our Root CA
    server_subject = x509.Name([
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "SmartAttendance Server"),
        x509.NameAttribute(NameOID.COMMON_NAME, lan_ip)
    ])

    # Subject Alternative Names (SAN) are required by modern Chrome/Safari
    san_list = [
        x509.DNSName("localhost"),
        x509.IPAddress(ipaddress.IPv4Address("127.0.0.1")),
    ]

    try:
        san_list.append(x509.IPAddress(ipaddress.IPv4Address(lan_ip)))
    except ValueError:
        san_list.append(x509.DNSName(lan_ip))

    try:
        hostname = socket.gethostname()
        if hostname:
            san_list.append(x509.DNSName(hostname))
    except Exception:
        pass

    print(f" -> Adding Subject Alternative Names: {[str(s.value) for s in san_list]}")

    server_cert = (
        x509.CertificateBuilder()
        .subject_name(server_subject)
        .issuer_name(ca_cert.subject)
        .public_key(server_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=825))  # Within browser 825-day validity cap
        .add_extension(
            x509.BasicConstraints(ca=False, path_length=None),
            critical=True
        )
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=True,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False
            ),
            critical=True
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False
        )
        .add_extension(
            x509.SubjectAlternativeName(san_list),
            critical=False
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(server_key.public_key()),
            critical=False
        )
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
            critical=False
        )
        .sign(ca_key, hashes.SHA256())
    )

    with open(server_cert_path, "wb") as f:
        f.write(server_cert.public_bytes(serialization.Encoding.PEM))

    print(f" -> Server certificate saved to: {server_cert_path}")
    print("\n [SUCCESS] Certificates generated successfully!")
    print(f" - Root CA Certificate:     {ca_cert_path}")
    print(f" - Server Certificate:      {server_cert_path}")
    print(f" - Server Private Key:      {server_key_path}")

def main():
    parser = argparse.ArgumentParser(description="Generate Local Root CA & HTTPS Certificates")
    parser.add_argument("--ip", help="LAN IP address for Subject Alternative Name", default=None)
    parser.add_argument("--dir", help="Output directory for certs", default="certs")
    args = parser.parse_args()

    project_root = Path(__file__).resolve().parent.parent
    certs_dir = project_root / args.dir
    lan_ip = args.ip or get_default_lan_ip()

    generate_certificates(certs_dir, lan_ip)

if __name__ == "__main__":
    main()
