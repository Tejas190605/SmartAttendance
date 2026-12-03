"""Tests for attendance service business logic, duplicate prevention, and LCD updates."""
from datetime import date
from unittest.mock import MagicMock
from app.database import db
from app.models import Student, Attendance

def test_attendance_by_valid_token(app, sample_student):
    app.lcd_service.display_success = MagicMock(return_value=True)
    token = app.qr_service.generate_token(sample_student["student_id"])
    res = app.attendance_service.mark_attendance_by_token(token, attendance_date="2026-10-15")
    
    assert res["success"] is True
    assert res["status"] == "SUCCESS"
    assert res["student"]["student_id"] == sample_student["student_id"]
    assert "Alice Smith" in res["message"]
    app.lcd_service.display_success.assert_called_once_with("Alice Smith")

def test_attendance_duplicate_prevention(app, sample_student):
    app.lcd_service.display_success = MagicMock(return_value=True)
    app.lcd_service.display_duplicate = MagicMock(return_value=True)
    token = app.qr_service.generate_token(sample_student["student_id"])
    
    # First scan succeeds
    res1 = app.attendance_service.mark_attendance_by_token(token, attendance_date="2026-10-15")
    assert res1["success"] is True
    app.lcd_service.display_success.assert_called_once_with("Alice Smith")

    # Second scan on same date rejected as DUPLICATE and updates LCD
    res2 = app.attendance_service.mark_attendance_by_token(token, attendance_date="2026-10-15")
    assert res2["success"] is False
    assert res2["status"] == "DUPLICATE"
    assert "already recorded" in res2["message"].lower()
    app.lcd_service.display_duplicate.assert_called_once_with("Alice Smith")

def test_attendance_different_days_allowed(app, sample_student):
    token = app.qr_service.generate_token(sample_student["student_id"])
    
    # Day 1
    res1 = app.attendance_service.mark_attendance_by_token(token, attendance_date="2026-10-15")
    assert res1["success"] is True

    # Day 2
    res2 = app.attendance_service.mark_attendance_by_token(token, attendance_date="2026-10-16")
    assert res2["success"] is True

def test_attendance_invalid_token(app):
    app.lcd_service.display_invalid = MagicMock(return_value=True)
    res = app.attendance_service.mark_attendance_by_token("garbage-invalid-token", attendance_date="2026-10-15")
    assert res["success"] is False
    assert res["status"] == "INVALID"
    app.lcd_service.display_invalid.assert_called_once_with("BAD QR TOKEN")

def test_attendance_unregistered_student_token(app):
    app.lcd_service.display_unknown_student = MagicMock(return_value=True)
    token = app.qr_service.generate_token("GHOST-ID-404")
    res = app.attendance_service.mark_attendance_by_token(token, attendance_date="2026-10-15")
    assert res["success"] is False
    assert res["status"] == "INVALID_STUDENT"
    app.lcd_service.display_unknown_student.assert_called_once_with("GHOST-ID-404")

def test_attendance_manual_id_fallback(app, sample_student):
    app.lcd_service.display_success = MagicMock(return_value=True)
    res = app.attendance_service.mark_attendance_by_student_id("STU-001", attendance_date="2026-10-15")
    assert res["success"] is True
    assert res["status"] == "SUCCESS"
    assert res["attendance"]["source"] == "MANUAL"
    app.lcd_service.display_success.assert_called_once_with("Alice Smith")

def test_dashboard_stats_and_csv_export(app, sample_student):
    # Add an attendance record
    app.attendance_service.mark_attendance_by_student_id("STU-001", attendance_date="2026-10-15")

    stats = app.attendance_service.get_dashboard_stats(target_date="2026-10-15")
    assert stats["total_students"] == 1
    assert stats["today_attendance"] == 1
    assert stats["attendance_rate"] == 100.0

    csv_data = app.attendance_service.export_attendance_csv(date_filter="2026-10-15")
    assert "Attendance ID,Student ID,Student Name" in csv_data
    assert "Alice Smith" in csv_data
    assert "STU-001" in csv_data
