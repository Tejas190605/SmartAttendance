"""Tests for SQLite database models."""
import pytest
from datetime import datetime
from sqlalchemy.exc import IntegrityError
from app.database import db
from app.models import Student, Attendance

def test_create_student(app):
    with app.app_context():
        student = Student(
            student_id="STU-100",
            name="Charlie Brown",
            department="Electrical Engineering"
        )
        db.session.add(student)
        db.session.commit()

        queried = Student.query.filter_by(student_id="STU-100").first()
        assert queried is not None
        assert queried.name == "Charlie Brown"
        assert queried.department == "Electrical Engineering"
        assert queried.to_dict()["student_id"] == "STU-100"

def test_student_unique_id_constraint(app):
    with app.app_context():
        s1 = Student(student_id="DUPE-01", name="User One")
        s2 = Student(student_id="DUPE-01", name="User Two")
        db.session.add(s1)
        db.session.commit()

        db.session.add(s2)
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()

def test_attendance_unique_per_date_constraint(app, sample_student):
    with app.app_context():
        a1 = Attendance(
            student_id=sample_student["student_id"],
            attendance_date="2026-10-15",
            status="PRESENT",
            source="QR_SCAN"
        )
        db.session.add(a1)
        db.session.commit()

        # Attempt to insert same student on same date
        a2 = Attendance(
            student_id=sample_student["student_id"],
            attendance_date="2026-10-15",
            status="PRESENT",
            source="MANUAL"
        )
        db.session.add(a2)
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()

        # But different date should succeed
        a3 = Attendance(
            student_id=sample_student["student_id"],
            attendance_date="2026-10-16",
            status="PRESENT",
            source="QR_SCAN"
        )
        db.session.add(a3)
        db.session.commit()
        assert Attendance.query.filter_by(student_id=sample_student["student_id"]).count() == 2
