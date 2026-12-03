"""Tests for QR service, cryptographic token generation and verification."""
import time
from app.services.qr_service import QRService

def test_qr_token_roundtrip():
    service = QRService(secret_key="my-secret-key-123")
    token = service.generate_token("STU-999")
    assert isinstance(token, str)
    assert len(token) > 20

    is_valid, student_id, err = service.verify_token(token)
    assert is_valid is True
    assert student_id == "STU-999"
    assert err is None

def test_qr_token_tampered():
    service = QRService(secret_key="my-secret-key-123")
    token = service.generate_token("STU-999")
    tampered_token = token[:-4] + "abcd"

    is_valid, student_id, err = service.verify_token(tampered_token)
    assert is_valid is False
    assert student_id is None
    assert "Invalid or tampered" in err

def test_qr_token_wrong_secret():
    service1 = QRService(secret_key="key-one")
    service2 = QRService(secret_key="key-two")

    token = service1.generate_token("STU-999")
    is_valid, student_id, err = service2.verify_token(token)
    assert is_valid is False
    assert student_id is None

def test_qr_token_expiration():
    service = QRService(secret_key="expiring-key")
    token = service.generate_token("STU-EXP")

    # verify with max_age=1 second
    time.sleep(2.1)
    is_valid, student_id, err = service.verify_token(token, max_age_seconds=1)
    assert is_valid is False
    assert "expired" in err.lower()

def test_qr_image_generation():
    service = QRService(secret_key="qr-img-key")
    bundle = service.generate_student_qr_bundle("STU-IMG")
    assert "token" in bundle
    assert bundle["qr_data_uri"].startswith("data:image/png;base64,")

    raw_bytes = service.generate_qr_image_bytes("test-content")
    # PNG signature header: 89 50 4E 47 0D 0A 1A 0A
    assert raw_bytes[:8] == b"\x89PNG\r\n\x1a\n"
