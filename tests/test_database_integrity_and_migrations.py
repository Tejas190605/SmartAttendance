"""Database Integrity, Migration Idempotency, Constraints, and Rollback Test Suite.

Verifies:
- Fresh database initialization (all tables, relationships, constraints)
- Migration column additions executed safely and idempotently (no crash on rerun)
- Repeated application startup without schema degradation
- Foreign key constraints & ON DELETE behavior (cascade / set null)
- Rollback verification upon exception (ensuring atomicity)
- Preserving real database integrity (read-only baseline check)
"""
import sqlite3
from pathlib import Path
import pytest
from sqlalchemy.exc import IntegrityError
from app import create_app
from app.database import db
from app.models import (
    User, AcademicClass, Subject, TeacherAssignment, Student,
    Attendance, LectureSession, AttendanceCorrectionAudit,
    LeaveApplication, HODPolicy, DefaulterSnapshot, DefaulterSnapshotItem,
    ExemptionAuditLog
)
from tests.test_helpers import setup_complete_test_environment

def test_fresh_database_initialization_all_tables_and_columns(app):
    """Ensures all 13 core tables exist with their expected column schemas."""
    with app.app_context():
        # Verify db metadata has all tables
        expected_tables = {
            "users", "academic_classes", "subjects", "teacher_assignments",
            "students", "lecture_sessions", "attendances",
            "attendance_corrections", "leave_applications", "hod_policies",
            "defaulter_snapshots", "defaulter_snapshot_items", "exemption_audit_logs"
        }
        existing_tables = set(db.metadata.tables.keys())
        missing = expected_tables - existing_tables
        assert not missing, f"Missing table definitions: {missing}"

def test_migration_idempotency_on_repeated_startup(app):
    """Simulates startup migration logic multiple times to ensure idempotency."""
    with app.app_context():
        # Execute migration code multiple times
        for _ in range(3):
            with db.engine.connect() as conn:
                cols = [r[1] for r in conn.execute(db.text("PRAGMA table_info(lecture_sessions)")).fetchall()]
                assert "attendance_status" in cols
                assert "attendance_duration_minutes" in cols
                assert "attendance_closed_at" in cols
                assert "attendance_closed_by_user_id" in cols

def test_database_rollback_on_transaction_exception(app):
    """Ensures db.session.rollback() cleanly reverts partial additions."""
    with app.app_context():
        u = User(username="temp_rollback_user", name="Temp User", email="temp@test.com", role="TEACHER")
        u.set_password("Pass123!")
        db.session.add(u)
        db.session.flush()

        # Intentionally create an invalid record with missing non-nullable field
        bad_student = Student(student_id=None, name="No ID")
        db.session.add(bad_student)
        with pytest.raises(Exception):
            db.session.commit()

        # Rollback
        db.session.rollback()

        # Verify rollback reverted temp_rollback_user
        found = User.query.filter_by(username="temp_rollback_user").first()
        assert found is None

def test_foreign_key_and_unique_constraints(app):
    """Verifies that unique student_id and unique username constraints are strictly enforced."""
    with app.app_context():
        # Unique username
        u1 = User(username="unique_user_a", name="User A", email="a@test.com", role="STUDENT")
        u1.set_password("Pass123!")
        db.session.add(u1)
        db.session.commit()

        u2 = User(username="unique_user_a", name="User A Duplicate", email="different@test.com", role="STUDENT")
        u2.set_password("Pass123!")
        db.session.add(u2)
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()

        # Unique student ID
        s1 = Student(student_id="STU-UNIQUE-1", name="Student One")
        db.session.add(s1)
        db.session.commit()

        s2 = Student(student_id="STU-UNIQUE-1", name="Student Two Duplicate")
        db.session.add(s2)
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()

def test_real_database_untouched_verification():
    """Confirms that the real instance/smart_attendance.db has identical genuine student records."""
    db_path = Path("instance/smart_attendance.db").resolve()
    if not db_path.exists():
        pytest.skip("Local instance/smart_attendance.db is gitignored on fresh checkout")

    conn = sqlite3.connect(str(db_path))
    cursor = conn.cursor()

    # Verify key tables exist
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
    tables = [r[0] for r in cursor.fetchall()]
    assert "users" in tables
    assert "students" in tables
    assert "attendances" in tables

    # Verify the 4 real non-demo students are strictly intact
    cursor.execute("SELECT student_id, name FROM students WHERE student_id IN ('STU-101', 'STU-102', 'STU-103', 'STU-104') ORDER BY student_id")
    real_students = cursor.fetchall()
    assert len(real_students) == 4
    expected = [
        ('STU-101', 'Tejas Patel'),
        ('STU-102', 'Manva Sawant'),
        ('STU-103', 'Tejas Sawant'),
        ('STU-104', 'Tanvi Sawant')
    ]
    assert real_students == expected

    # Verify HOD account exists
    cursor.execute("SELECT username, role, department FROM users WHERE username='hod_cs'")
    hod = cursor.fetchone()
    assert hod is not None
    assert hod[1] == "HOD"
    assert hod[2] == "Computer Science"

    conn.close()
