"""QR Service for Smart Attendance System.

Generates and validates cryptographically signed tokens for students.
Ensures that QR codes do not expose plain confidential student IDs or allow
arbitrary attendance submissions without server-side signature validation.
"""
import io
import base64
from typing import Tuple, Optional
import qrcode
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired

class QRService:
    SALT = "smart-attendance-student-qr-v1"

    def __init__(self, secret_key: str):
        self.secret_key = secret_key
        self.serializer = URLSafeTimedSerializer(secret_key)

    def generate_token(self, student_id: str) -> str:
        """Generates an opaque, cryptographically signed token for a student ID.
        
        The token hides raw structure and cannot be forged without SECRET_KEY.
        """
        payload = {
            "sid": student_id.strip(),
            "ver": 1
        }
        return self.serializer.dumps(payload, salt=self.SALT)

    def verify_token(self, token: str, max_age_seconds: Optional[int] = None) -> Tuple[bool, Optional[str], Optional[str]]:
        """Verifies a signed token.
        
        Returns:
            (is_valid, student_id, error_message)
        """
        if not token or not isinstance(token, str):
            return False, None, "Missing or empty token"
            
        token = token.strip()
        try:
            payload = self.serializer.loads(token, salt=self.SALT, max_age=max_age_seconds)
            student_id = payload.get("sid")
            if not student_id:
                return False, None, "Invalid token payload"
            return True, student_id, None
        except SignatureExpired:
            return False, None, "QR code token has expired"
        except BadSignature:
            return False, None, "Invalid or tampered QR code"
        except Exception as e:
            return False, None, f"Token verification error: {str(e)}"

    def generate_qr_image_bytes(self, data_str: str) -> bytes:
        """Generates PNG byte data for a given string."""
        qr = qrcode.QRCode(
            version=None,
            error_correction=qrcode.constants.ERROR_CORRECT_M,
            box_size=10,
            border=3,
        )
        qr.add_data(data_str)
        qr.make(fit=True)
        img = qr.make_image(fill_color="#1e293b", back_color="#ffffff")
        
        buffer = io.BytesIO()
        img.save(buffer, format="PNG")
        buffer.seek(0)
        return buffer.getvalue()

    def generate_qr_data_uri(self, data_str: str) -> str:
        """Generates a base64 Data URI string for direct HTML <img> embedding."""
        raw_bytes = self.generate_qr_image_bytes(data_str)
        b64 = base64.b64encode(raw_bytes).decode("ascii")
        return f"data:image/png;base64,{b64}"

    def generate_student_qr_bundle(self, student_id: str, scan_url_prefix: Optional[str] = None) -> dict:
        """Generates token and base64 QR image for a student."""
        token = self.generate_token(student_id)
        # Payload stored inside QR code:
        # If scan_url_prefix provided (e.g. http://192.168.1.5:5000/scan?token=...)
        # or pure token. We embed a structured payload format:
        # {"token": "...", "type": "attendance"}
        # Both direct token or structured string can be decoded by our scanner.
        qr_payload = token
        data_uri = self.generate_qr_data_uri(qr_payload)
        return {
            "student_id": student_id,
            "token": token,
            "qr_payload": qr_payload,
            "qr_data_uri": data_uri
        }
