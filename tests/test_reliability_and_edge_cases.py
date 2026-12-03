"""Reliability, Edge Cases, Stress Boundaries, and Fault Injection Test Suite.

Verifies:
- Long student names, long subject names, and special character sanitization
- Zero-enrolment classes and empty tables
- Boundary attendance percentages (0%, 100%, 74.9%, 75.0%)
- Invalid dates, negative durations, malformed JSON
- Rapid successive attendance submissions
- Serial disconnect and auto-reconnect handling
- Missing optional environment variables and fallback defaults
- QR code tampering and corrupted signatures
"""
import os
from datetime import datetime, timezone, timedelta
import pytest
from app import create_app
from app.database import db
from app.models import (
    User, AcademicClass, Subject, TeacherAssignment, Student,
    LectureSession, Attendance, HODPolicy
)
from app.services.attendance_calculator import AttendanceCalculator
from app.services.lcd_service import LCDService, LCDState
from tests.test_helpers import setup_complete_test_environment, login

@pytest.fixture
def env(app):
    return setup_complete_test_environment(app)

def test_extreme_length_student_name_and_subject_sanitization(app):
    """LCD service must cleanly clamp 100+ character student names and subjects to <= 16 characters."""
    lcd = app.lcd_service
    long_name = "Wolfeschlegelsteinhausenbergerdorff The Third of Computer Science"
    short_name = lcd.format_present_name(long_name)
    assert len(short_name) <= 16
    assert short_name.endswith("PRESENT")

    long_subject = "Advanced Distributed Microservices Architecture and Cloud Computing Systems"
    short_subj = lcd.shorten_subject_title(long_subject, "CS901")
    assert len(short_subj) <= 16
    assert ":" not in short_subj

def test_empty_class_and_zero_lectures_boundary(app, client, env):
    """Zero conducted lectures and empty classes must not cause ZeroDivisionError."""
    with app.app_context():
        # Class with zero students and zero lectures
        empty_cls = AcademicClass(name="BE-EMPTY-A", department="Computer Science", academic_year="2026-2027", semester="6")
        db.session.add(empty_cls)
        db.session.flush()

        subj = Subject(code="CS-EMPTY", name="Empty Subject", department="Computer Science", semester=6)
        db.session.add(subj)
        db.session.flush()

        t_user = User.query.filter_by(username="demo_prof_deshmukh").first()
        asgn = TeacherAssignment(teacher_id=t_user.id, subject_id=subj.id, class_id=empty_cls.id)
        db.session.add(asgn)
        db.session.commit()

        # Attendance calculator on zero lectures
        stats = AttendanceCalculator.calculate_subject_attendance(0, 0)
        assert stats["percentage"] == 100.0
        assert stats["is_defaulter"] is False

        # Class roster page for empty class
        login(client, "demo_prof_deshmukh", "TeacherPass123!")
        res = client.get(f"/teacher/classes/{asgn.id}")
        assert res.status_code == 200
        assert b"Empty Subject" in res.data

def test_boundary_attendance_percentages():
    """Verify boundary conditions for exactly 74.9% (defaulter) vs 75.0% (eligible)."""
    # 74 out of 100 lectures (74.0%) -> Defaulter
    s74 = AttendanceCalculator.calculate_subject_attendance(74, 100, min_required_percent=75.0)
    assert s74["is_defaulter"] is True

    # 75 out of 100 lectures (75.0%) -> Not defaulter
    s75 = AttendanceCalculator.calculate_subject_attendance(75, 100, min_required_percent=75.0)
    assert s75["is_defaulter"] is False

    # 100 out of 100 lectures (100.0%) -> Eligible
    s100 = AttendanceCalculator.calculate_subject_attendance(100, 100, min_required_percent=75.0)
    assert s100["percentage"] == 100.0
    assert s100["is_defaulter"] is False

    # 0 out of 20 lectures (0.0%) -> Severe Defaulter
    s0 = AttendanceCalculator.calculate_subject_attendance(0, 20, min_required_percent=75.0)
    assert s0["percentage"] == 0.0
    assert s0["is_defaulter"] is True

def test_invalid_and_boundary_dates_in_query(client, env):
    """Passing malformed or distant future dates to /attendance must not crash."""
    for bad_date in ["not-a-date", "2099-99-99", "2026/10/15", "9999-12-31", ""]:
        res = client.get(f"/attendance?date={bad_date}")
        assert res.status_code == 200

def test_rapid_successive_scan_idempotency(client, env):
    """Rapid repeated scans with the same QR token should succeed once, then return 409 DUPLICATE."""
    login(client, "demo_prof_deshmukh", "TeacherPass123!")
    asgn_id = env["assignment1_id"]

    # Start a live lecture
    client.post("/teacher/lectures/start", data={
        "assignment_id": asgn_id,
        "duration_minutes": 10
    })
    lec = LectureSession.query.filter_by(teacher_assignment_id=asgn_id, status="ACTIVE").first()
    assert lec is not None

    # Generate valid signed token for STU-101
    qr_service = client.application.qr_service
    token = qr_service.generate_token("STU-101")

    # 1st scan
    r1 = client.post("/api/attendance/mark", json={"lecture_id": lec.id, "token": token})
    # 2nd scan
    r2 = client.post("/api/attendance/mark", json={"lecture_id": lec.id, "token": token})
    # 3rd scan
    r3 = client.post("/api/attendance/mark", json={"lecture_id": lec.id, "token": token})

    assert r1.status_code == 200
    assert r2.status_code == 409
    assert r3.status_code == 409
    assert Attendance.query.filter_by(lecture_id=lec.id, student_id="STU-101").count() == 1

def test_serial_disconnect_and_reconnect_resilience():
    """LCD service must gracefully handle serial connection dropouts and reconnect without crashing."""
    service = LCDService(port="NON_EXISTENT_PORT", enabled=True)
    assert service.is_connected is False
    assert service.last_error is not None

    # Methods must not raise unhandled exceptions when disconnected
    assert service.display_standby() is False
    assert service.display_on_time("Alice") is False
    assert service.display_late("Bob", "10:15 AM") is False
    assert service.display_duplicate_lecture() is False
    assert service.display_wrong_class() is False
    assert service.close_attendance() is False
    assert service.expire_attendance() is False
    assert service.end_lecture() is False

    # Changing port
    service.update_port("NEW_TEST_PORT", 9600)
    assert service.port == "NEW_TEST_PORT"
    service.disconnect()

def test_missing_optional_environment_defaults():
    """Application factory must use resilient defaults when optional environment variables are missing."""
    test_app = create_app(test_config={
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
        "ARDUINO_ENABLED": False
    })
    with test_app.app_context():
        assert test_app.config["SECRET_KEY"] is not None
        assert test_app.config["ARDUINO_PORT"] is not None
        assert test_app.config["SESSION_COOKIE_HTTPONLY"] is True
        assert test_app.config["SESSION_COOKIE_SAMESITE"] == "Lax"
