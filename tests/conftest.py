"""Pytest configuration and shared fixtures for Smart Attendance System."""
import pytest
from app import create_app
from app.database import db
from app.models import Student, Attendance

@pytest.fixture
def app():
    """Create and configure a test Flask application with an in-memory SQLite database."""
    test_config = {
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
        "SECRET_KEY": "test-secret-key-smart-attendance",
        "ARDUINO_ENABLED": False,  # Disables physical serial in test environment
        "ARDUINO_PORT": "TEST_PORT"
    }
    app = create_app(test_config=test_config)

    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()

@pytest.fixture
def client(app):
    """Test HTTP client."""
    return app.test_client()

@pytest.fixture
def sample_student(app):
    """Inserts and returns a sample student."""
    with app.app_context():
        student = Student(
            student_id="STU-001",
            name="Alice Smith",
            department="Computer Science"
        )
        db.session.add(student)
        db.session.commit()
        return student.to_dict()
