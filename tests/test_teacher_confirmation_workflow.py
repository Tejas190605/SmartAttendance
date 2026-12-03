"""Automated integration tests for Teacher Attendance Countdown and Confirmation Workflow.

Verifies:
- Starting lecture opens attendance window with configurable duration and starts countdown
- Scans succeed while attendance window is open
- Scans are rejected once attendance window expires by time
- Teacher confirmation closes attendance while keeping lecture in progress
- Scans are rejected when attendance is closed
- Concluding lecture finalizes lecture status and returns LCD to standby
- Audit tracking for teacher closure
"""
from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock
import pytest
from app.database import db
from app.models import User, AcademicClass, Subject, TeacherAssignment, Student, LectureSession, Attendance
from tests.test_portals_and_upgrades import create_test_hierarchy


def test_attendance_countdown_and_teacher_confirmation_flow(client, app):
    h = create_test_hierarchy(app)

    # Mock LCD service methods
    app.lcd_service.start_lecture_countdown = MagicMock(return_value=True)
    app.lcd_service.display_on_time = MagicMock(return_value=True)
    app.lcd_service.display_attendance_closed = MagicMock(return_value=True)
    app.lcd_service.close_attendance = MagicMock(return_value=True)
    app.lcd_service.end_lecture = MagicMock(return_value=True)

    # 1. Log in as Teacher
    client.post("/login", data={"username": "test_teacher", "password": "TeacherPass123!"})

    # 2. Start lecture with 10-minute attendance window
    res_start = client.post("/teacher/lectures/start", data={
        "assignment_id": h["assignment_id"],
        "late_threshold_minutes": 10,
        "duration_minutes": 10,
        "topic": "Live LCD State Machine Demo"
    }, follow_redirects=True)
    assert res_start.status_code == 200

    with app.app_context():
        lecture = LectureSession.query.filter_by(
            teacher_assignment_id=h["assignment_id"],
            status="ACTIVE"
        ).first()
        assert lecture is not None
        lecture_id = lecture.id
        assert lecture.attendance_status == "OPEN"
        assert lecture.attendance_duration_minutes == 10
        assert lecture.is_attendance_open() is True
        assert lecture.is_attendance_expired() is False
        assert lecture.remaining_attendance_seconds() > 0

        # Verify LCD start_lecture_countdown was called
        app.lcd_service.start_lecture_countdown.assert_called_once()

    # 3. Successful scan while window is OPEN
    stu1_token = app.qr_service.generate_token(h["stu1_id"])
    res_scan = client.post("/api/attendance/mark", json={
        "token": stu1_token,
        "lecture_id": lecture_id
    })
    assert res_scan.status_code == 200
    assert res_scan.get_json()["status"] == "SUCCESS"
    app.lcd_service.display_on_time.assert_called_with("Ada Lovelace")

    # 4. Check stats endpoint while open
    res_stats = client.get(f"/teacher/api/lectures/{lecture_id}/stats")
    assert res_stats.status_code == 200
    stats = res_stats.get_json()
    assert stats["attendance_status"] == "OPEN"
    assert stats["is_attendance_open"] is True
    assert stats["present_count"] == 1

    # 5. Simulate expiration: shift start_time to 15 minutes in the past
    with app.app_context():
        lec_to_expire = db.session.get(LectureSession, lecture_id)
        lec_to_expire.start_time = datetime.now(timezone.utc) - timedelta(minutes=15)
        db.session.commit()

        assert lec_to_expire.is_attendance_expired() is True
        assert lec_to_expire.remaining_attendance_seconds() == 0

    # 6. Attempt scan after expiration -> rejected with ATTENDANCE_EXPIRED
    res_expired_scan = client.post("/api/attendance/mark", json={
        "student_id": h["stu2_id"],
        "lecture_id": lecture_id
    })
    assert res_expired_scan.status_code == 400
    assert res_expired_scan.get_json()["status"] == "ATTENDANCE_EXPIRED"
    app.lcd_service.display_attendance_closed.assert_called()

    # 7. Teacher confirms closure of attendance window (State F)
    res_close = client.post(f"/teacher/lectures/{lecture_id}/close_attendance", follow_redirects=True)
    assert res_close.status_code == 200

    with app.app_context():
        closed_lec = db.session.get(LectureSession, lecture_id)
        assert closed_lec.status == "ACTIVE"  # Lecture remains active!
        assert closed_lec.attendance_status == "CLOSED"
        assert closed_lec.attendance_closed_at is not None
        assert closed_lec.attendance_closed_by_user_id == h["teacher_id"]

        # Verify LCD close_attendance was called
        app.lcd_service.close_attendance.assert_called_once()

    # 8. Attempt scan when attendance is CLOSED -> rejected with ATTENDANCE_CLOSED
    res_closed_scan = client.post("/api/attendance/mark", json={
        "student_id": h["stu2_id"],
        "lecture_id": lecture_id
    })
    assert res_closed_scan.status_code == 400
    assert res_closed_scan.get_json()["status"] == "ATTENDANCE_CLOSED"

    # 9. Conclude & Lock the lecture (State G)
    res_end = client.post(f"/teacher/lectures/{lecture_id}/end", follow_redirects=True)
    assert res_end.status_code == 200

    with app.app_context():
        ended_lec = db.session.get(LectureSession, lecture_id)
        assert ended_lec.status == "ENDED"
        assert ended_lec.end_time is not None

        # Verify LCD end_lecture was called to return to Standby
        app.lcd_service.end_lecture.assert_called_once()
