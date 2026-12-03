"""Secure Document Service for Medical Certificates and Leave Applications.

Security guarantees:
- File storage strictly outside public web directories
- Explicit extension and magic-byte signature validation (does not trust client MIME)
- Enforces 5MB file-size limits
- Unpredictable random storage filenames to prevent path traversal & enumeration
- Reference number generation (e.g. MED-2026-0001)
"""
import os
import uuid
from pathlib import Path
from typing import Tuple, Optional
from werkzeug.utils import secure_filename
from app.models import LeaveApplication

ALLOWED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg"}
MAX_FILE_SIZE = 5 * 1024 * 1024  # 5 MB

# Magic byte signatures for authorized formats
MAGIC_SIGNATURES = {
    ".pdf": b"%PDF",
    ".png": b"\x89PNG\r\n\x1a\n",
    ".jpg": b"\xff\xd8\xff",
    ".jpeg": b"\xff\xd8\xff"
}

class DocumentService:
    def __init__(self, upload_folder: Optional[str] = None):
        if upload_folder:
            self.upload_dir = Path(upload_folder).resolve()
        else:
            # Default to uploads/documents/ in project root (outside static)
            self.upload_dir = Path(__file__).resolve().parent.parent.parent / "uploads" / "documents"
        
        # Ensure upload directory exists securely
        os.makedirs(self.upload_dir, exist_ok=True)

    def validate_file_content(self, file_bytes: bytes, ext: str) -> bool:
        """Verifies binary header magic bytes match the claimed extension."""
        if not file_bytes:
            return False
        expected_sig = MAGIC_SIGNATURES.get(ext.lower())
        if not expected_sig:
            return False
        return file_bytes.startswith(expected_sig)

    def save_attachment(self, file_storage) -> Tuple[bool, Optional[str], Optional[str], Optional[str]]:
        """Validates and saves uploaded file.
        
        Returns:
            (success, stored_filename, original_filename, error_message)
        """
        if not file_storage or not file_storage.filename:
            return False, None, None, "No file uploaded."

        orig_filename = secure_filename(file_storage.filename)
        ext = os.path.splitext(orig_filename)[1].lower()

        if ext not in ALLOWED_EXTENSIONS:
            return False, None, None, f"Unsupported file extension '{ext}'. Only PDF, PNG, and JPG are accepted."

        # Read content to check length and magic bytes
        file_bytes = file_storage.read()
        file_storage.seek(0)  # Reset pointer

        if len(file_bytes) > MAX_FILE_SIZE:
            return False, None, None, f"File exceeds maximum allowed size of 5 MB ({round(len(file_bytes)/1024/1024, 2)} MB)."

        if len(file_bytes) == 0:
            return False, None, None, "Uploaded file is empty."

        if not self.validate_file_content(file_bytes, ext):
            return False, None, None, f"File signature mismatch. The file content does not match genuine {ext.upper()} format."

        # Generate unique storage filename
        stored_filename = f"doc_{uuid.uuid4().hex[:16]}{ext}"
        target_path = self.upload_dir / stored_filename

        with open(target_path, "wb") as f:
            f.write(file_bytes)

        return True, stored_filename, orig_filename, None

    def get_document_path(self, stored_filename: str) -> Optional[Path]:
        """Resolves full path to document while guarding against path traversal."""
        if not stored_filename:
            return None
        safe_name = os.path.basename(stored_filename)
        path = (self.upload_dir / safe_name).resolve()
        # Verify path resides strictly within upload_dir
        if not str(path).startswith(str(self.upload_dir)):
            return None
        if not path.exists():
            return None
        return path

    @staticmethod
    def generate_reference_number(year: Optional[int] = None) -> str:
        """Generates sequential persistent application reference number (e.g. MED-2026-0001)."""
        from datetime import datetime
        y = year or datetime.now().year
        count = LeaveApplication.query.count() + 1
        return f"MED-{y}-{count:04d}"
