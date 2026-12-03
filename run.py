"""Application entry point for Smart Attendance System with HTTPS support."""
import os
import sys
import socket
import argparse
from pathlib import Path
from app import create_app

app = create_app()

def get_local_ip():
    """Gets the primary local IPv4 address for mobile access instructions."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"

def parse_args():
    parser = argparse.ArgumentParser(description="Run Smart Attendance Server")
    parser.add_argument("--https", action="store_true", help="Force HTTPS using local development certificates")
    parser.add_argument("--http", action="store_true", help="Force plain HTTP mode")
    parser.add_argument("--port", type=int, default=None, help="Port to listen on (default: 5000)")
    parser.add_argument("--host", type=str, default=None, help="Host to bind to (default: 0.0.0.0)")
    return parser.parse_args()

if __name__ == "__main__":
    args = parse_args()

    host = args.host or os.getenv("HOST", "0.0.0.0")
    port = args.port or int(os.getenv("PORT", 5000))
    debug = os.getenv("FLASK_DEBUG", "0") in ("1", "true", "True")
    local_ip = get_local_ip()

    # Determine SSL configuration
    project_root = Path(__file__).resolve().parent
    certs_dir = project_root / "certs"
    server_crt = certs_dir / "server.crt"
    server_key = certs_dir / "server.key"
    ca_crt = certs_dir / "ca.crt"

    # Default to HTTPS if certs exist or if --https is explicitly passed, unless --http passed
    env_https = os.getenv("HTTPS_ENABLED", "").lower() in ("true", "1", "yes")
    use_https = (args.https or env_https or (server_crt.exists() and server_key.exists())) and not args.http

    ssl_context = None
    if use_https:
        if not (server_crt.exists() and server_key.exists()):
            print(" [INFO] HTTPS requested but certificates not found. Generating now...")
            from scripts.generate_certs import generate_certificates
            generate_certificates(certs_dir, local_ip)

        ssl_context = (str(server_crt), str(server_key))
        protocol = "https"
        app.config["SESSION_COOKIE_SECURE"] = True
    else:
        protocol = "http"
        app.config["SESSION_COOKIE_SECURE"] = False

    print("=" * 68)
    print(" [OK] SMART ATTENDANCE SYSTEM STARTED")
    print(f" Protocol:              {protocol.upper()} ({'Secure Context active for mobile camera' if use_https else 'Plain HTTP - mobile camera disabled'})")
    print(f" Local Web Access:      {protocol}://localhost:{port}")
    print(f" Smartphone QR Scanner: {protocol}://{local_ip}:{port}/scan")
    print(f" Admin Dashboard:       {protocol}://{local_ip}:{port}")
    if ca_crt.exists():
        print(f" Download Root CA:      {protocol}://{local_ip}:{port}/ca.crt")
    print(f" Configured LCD Port:   {app.config.get('ARDUINO_PORT', 'COM9')}")
    if not use_https:
        print(" [TIP] To enable HTTPS for mobile phone camera access, run:")
        print("       python run.py --https")
    print("=" * 68)

    try:
        # Note: use_reloader=False prevents double-instantiation of serial port in development
        app.run(host=host, port=port, debug=debug, use_reloader=False, ssl_context=ssl_context)
    finally:
        # Gracefully disconnect LCD serial
        if hasattr(app, "lcd_service"):
            app.lcd_service.disconnect()
