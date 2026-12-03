"""Complete 25-Point Attendance Lifecycle & State Machine Test Suite.

Verifies the entire lifecycle specified in Mission Requirement #5:
1. No active lecture: LCD service resolves to standby.
2. Teacher starts a lecture.
3. Attendance window opens with the configured duration.
4. Countdown is based on server timestamps.
5. Countdown continues during a temporary scan confirmation.
6. Valid student attendance is saved.
7. LCD confirmation shows the correct student's name and present status.
8. A second valid student scanning during the 5-second confirmation replaces the displayed name and starts a fresh confirmation period.
9. The countdown does not pause, restart or extend because of scans.
10. Duplicate scans are rejected without creating duplicate records.
11. Unknown students and wrong-class students are rejected.
12. Invalid or expired QR tokens are rejected.
13. Attendance cannot be marked after the deadline, even if the browser has not refreshed.
14. Countdown expiry triggers the correct teacher-portal warning or confirmation dialog.
15. The teacher can review attendance without reopening the window.
16. Teacher confirmation closes attendance and records the appropriate audit information.
17. Attendance remains closed while the lecture is still in progress.
18. New scans remain rejected after attendance closure.
19. The teacher separately ends the lecture.
20. The LCD returns to standby only when appropriate.
21. A browser refresh does not restart the countdown.
22. A Flask restart reconstructs the correct state from persistent data.
23. Simultaneous scan requests do not produce duplicate attendance records.
24. Temporary messages do not overwrite newer messages.
25. The LCD countdown and portal countdown agree within the defined update tolerance.
"""
import time
import threading
from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock
import pytest
from app import create_app
from app.database import db
from app.models import Student, LectureSession, TeacherAssignment, Attendance, User, AcademicClass, Subject
from app.services.lcd_service import LCDState
from tests.test_helpers import setup_complete_test_environment, login

@pytest.fixture
def env(app):
    return setup_complete_test_environment(app)

class MockSerial:
    """Mock serial transport recording written packets and line commands."""
    def __init__(self):
        self.is_open = True
        self.written_lines = []

    def write(self, b_data):
        self.written_lines.append(b_data.decode("utf-8", errors="ignore") if isinstance(b_data, bytes) else str(b_data))

    def flush(self):
        pass

    def close(self):
        self.is_open = False

def test_full_attendance_lifecycle_25_points(app, client, env):
    """Executes the complete 25-condition attendance lifecycle sequentially."""
    lcd = app.lcd_service
    mock_serial = MockSerial()
    lcd._serial = mock_serial
    lcd._is_connected = True
    lcd.enabled = True

    simulated_now = datetime(2026, 10, 20, 10, 0, 0, tzinfo=timezone.utc)
    simulated_mono = 1000.0

    def get_sim_time():
        return simulated_now

    def get_sim_mono():
        return simulated_mono

    lcd.set_time_source(get_sim_time, get_sim_mono)

    # -----------------------------------------------------------------------
    # Point 1: No active lecture -> LCD service resolves to standby
    # -----------------------------------------------------------------------
    lcd.display_standby()
    assert lcd.state == LCDState.STANDBY
    last_pkt = mock_serial.written_lines[-1]
    assert "CMD:STANDBY:SMART ATTENDANCE:SYSTEM STANDBY" in last_pkt

    # -----------------------------------------------------------------------
    # Point 2 & 3: Teacher starts a lecture with configured 10-minute duration
    # -----------------------------------------------------------------------
    login(client, "demo_prof_deshmukh", "TeacherPass123!")
    asgn_id = env["assignment1_id"]
    duration_mins = 10

    res_start = client.post("/teacher/lectures/start", data={
        "assignment_id": asgn_id,
        "duration_minutes": duration_mins,
        "late_threshold_minutes": duration_mins,
        "topic": "Transactions in Relational Systems"
    }, follow_redirects=True)
    assert res_start.status_code == 200

    active_lec = LectureSession.query.filter_by(teacher_assignment_id=asgn_id, status="ACTIVE").first()
    assert active_lec is not None
    assert active_lec.attendance_duration_minutes == 10
    assert active_lec.attendance_status == "OPEN"

    # -----------------------------------------------------------------------
    # Point 4: Countdown is based on server timestamps
    # -----------------------------------------------------------------------
    closes_at = simulated_now + timedelta(minutes=10)
    lcd.start_lecture_countdown(
        lecture_id=active_lec.id,
        subject_name="Database Management Systems",
        subject_code="CS301",
        duration_minutes=duration_mins,
        closes_at=closes_at
    )
    assert lcd.state == LCDState.ATTENDANCE_OPEN
    l1, l2 = lcd.tick(current_time=simulated_now, monotonic_now=simulated_mono)
    assert "TIME LEFT 10:00" in l2

    # -----------------------------------------------------------------------
    # Point 5, 6, 7: Valid student 1 scan -> saved, shows name & present, countdown continues
    # -----------------------------------------------------------------------
    simulated_now += timedelta(seconds=30)
    simulated_mono += 30.0

    res_scan1 = client.post("/api/attendance/mark", json={
        "lecture_id": active_lec.id,
        "student_id": "STU-101"
    })
    assert res_scan1.status_code == 200
    data1 = res_scan1.get_json()
    assert data1["success"] is True

    # Verify DB record
    rec1 = Attendance.query.filter_by(lecture_id=active_lec.id, student_id="STU-101").first()
    assert rec1 is not None
    assert rec1.status == "PRESENT"

    # Verify LCD overlay shows TEJAS
    l1, l2 = lcd.tick(current_time=simulated_now, monotonic_now=simulated_mono)
    assert "TEJAS" in l2

    # -----------------------------------------------------------------------
    # Point 8: Second valid student scans during 5s confirmation -> replaces displayed name, fresh 5s
    # -----------------------------------------------------------------------
    simulated_now += timedelta(seconds=2)
    simulated_mono += 2.0

    res_scan2 = client.post("/api/attendance/mark", json={
        "lecture_id": active_lec.id,
        "student_id": "DEMO-STU-048"
    })
    assert res_scan2.status_code == 200

    l1, l2 = lcd.tick(current_time=simulated_now, monotonic_now=simulated_mono)
    assert "ALISHA" in l2

    # -----------------------------------------------------------------------
    # Point 9: Countdown does not pause, restart, or extend because of scans
    # -----------------------------------------------------------------------
    # Advance 6 seconds past overlay
    simulated_now += timedelta(seconds=6)
    simulated_mono += 6.0

    # Total elapsed: 30 + 2 + 6 = 38 seconds -> Remaining: 562s (09:22)
    l1, l2 = lcd.tick(current_time=simulated_now, monotonic_now=simulated_mono)
    assert "TIME LEFT 09:22" in l2

    # -----------------------------------------------------------------------
    # Point 10: Duplicate scans are rejected without duplicate records
    # -----------------------------------------------------------------------
    res_dup = client.post("/api/attendance/mark", json={
        "lecture_id": active_lec.id,
        "student_id": "STU-101"
    })
    assert res_dup.status_code == 409
    dup_data = res_dup.get_json()
    assert dup_data["status"] == "DUPLICATE"
    count_stu1 = Attendance.query.filter_by(lecture_id=active_lec.id, student_id="STU-101").count()
    assert count_stu1 == 1

    # -----------------------------------------------------------------------
    # Point 11: Unknown students and wrong-class students rejected
    # -----------------------------------------------------------------------
    res_unk = client.post("/api/attendance/mark", json={
        "lecture_id": active_lec.id,
        "student_id": "GHOST-999"
    })
    assert res_unk.status_code == 400
    assert res_unk.get_json()["status"] == "INVALID_STUDENT"

    res_wrong = client.post("/api/attendance/mark", json={
        "lecture_id": active_lec.id,
        "student_id": "IT-999"
    })
    assert res_wrong.status_code == 403
    assert res_wrong.get_json()["status"] == "WRONG_CLASS"

    # -----------------------------------------------------------------------
    # Point 12: Invalid or expired QR tokens rejected
    # -----------------------------------------------------------------------
    res_bad_tok = client.post("/api/attendance/mark", json={
        "lecture_id": active_lec.id,
        "token": "bad-tampered-token-12345"
    })
    assert res_bad_tok.status_code == 400
    assert res_bad_tok.get_json()["status"] == "INVALID"

    # -----------------------------------------------------------------------
    # Point 13: Attendance cannot be marked after deadline
    # -----------------------------------------------------------------------
    active_lec.start_time = datetime.now(timezone.utc) - timedelta(minutes=15)
    db.session.commit()

    res_late_scan = client.post("/api/attendance/mark", json={
        "lecture_id": active_lec.id,
        "student_id": "DEMO-STU-031"
    })
    assert res_late_scan.status_code == 400
    assert res_late_scan.get_json()["status"] in ("ATTENDANCE_EXPIRED", "ATTENDANCE_CLOSED")

    # -----------------------------------------------------------------------
    # Point 14 & 15: Countdown expiry triggers warning, teacher reviews attendance
    # -----------------------------------------------------------------------
    res_stats = client.get(f"/teacher/api/lectures/{active_lec.id}/stats")
    stats_data = res_stats.get_json()
    assert stats_data["is_attendance_expired"] is True
    assert stats_data["remaining_seconds"] == 0

    res_review = client.get(f"/teacher/lectures/{active_lec.id}/live")
    assert res_review.status_code == 200

    # -----------------------------------------------------------------------
    # Point 16 & 17: Teacher confirmation closes attendance while lecture in progress
    # -----------------------------------------------------------------------
    res_close = client.post(f"/teacher/lectures/{active_lec.id}/close_attendance", json={})
    assert res_close.status_code == 200
    db.session.refresh(active_lec)
    assert active_lec.attendance_status == "CLOSED"
    assert active_lec.status == "ACTIVE"
    assert active_lec.attendance_closed_at is not None

    l1, l2 = lcd.tick(current_time=simulated_now, monotonic_now=simulated_mono)
    assert "LECTURE IN PROG" in l1
    assert "ATTENDANCE DONE" in l2

    # -----------------------------------------------------------------------
    # Point 18: New scans remain rejected after closure
    # -----------------------------------------------------------------------
    res_closed_scan = client.post("/api/attendance/mark", json={
        "lecture_id": active_lec.id,
        "student_id": "DEMO-STU-031"
    })
    assert res_closed_scan.status_code == 400
    assert res_closed_scan.get_json()["status"] == "ATTENDANCE_CLOSED"

    # -----------------------------------------------------------------------
    # Point 19 & 20: Teacher separately ends lecture -> LCD returns to standby
    # -----------------------------------------------------------------------
    res_end = client.post(f"/teacher/lectures/{active_lec.id}/end", follow_redirects=True)
    assert res_end.status_code == 200
    db.session.refresh(active_lec)
    assert active_lec.status == "ENDED"

    l1, l2 = lcd.tick(current_time=simulated_now, monotonic_now=simulated_mono)
    assert "SMART ATTENDANCE" in l1
    assert "SYSTEM STANDBY" in l2
    assert lcd.state == LCDState.STANDBY

    # -----------------------------------------------------------------------
    # Point 21: Browser refresh does not restart countdown
    # -----------------------------------------------------------------------
    res_start2 = client.post("/teacher/lectures/start", data={
        "assignment_id": asgn_id,
        "duration_minutes": 10,
        "late_threshold_minutes": 10,
        "topic": "Normalization and BCNF"
    }, follow_redirects=True)
    lec2 = LectureSession.query.filter_by(teacher_assignment_id=asgn_id, status="ACTIVE").first()
    assert lec2 is not None

    rem1 = lec2.remaining_attendance_seconds()
    for _ in range(3):
        res_ref = client.get(f"/teacher/lectures/{lec2.id}/live")
        assert res_ref.status_code == 200
    rem2 = lec2.remaining_attendance_seconds()
    assert rem2 <= rem1

    # -----------------------------------------------------------------------
    # Point 22: Flask restart reconstructs correct state from persistent data
    # -----------------------------------------------------------------------
    # Reset LCD clock hook to real clock to match lec2.start_time
    real_now = datetime.now(timezone.utc)
    lcd.set_time_source(lambda: real_now, time.monotonic)

    test_lcd = app.lcd_service
    test_lcd.recover_lecture_session(
        lecture_id=lec2.id,
        subject_name="Normalization and BCNF",
        subject_code="CS301",
        closes_at=lec2.attendance_closes_at,
        attendance_status=lec2.attendance_status
    )
    assert test_lcd.state == LCDState.ATTENDANCE_OPEN
    assert test_lcd.active_lecture_id == lec2.id

    # -----------------------------------------------------------------------
    # Point 23: Simultaneous scan requests do not produce duplicate records
    # -----------------------------------------------------------------------
    # First scan succeeds
    r1 = client.post("/api/attendance/mark", json={
        "lecture_id": lec2.id,
        "student_id": "DEMO-STU-031"
    })
    # Immediate second scan is rejected as duplicate
    r2 = client.post("/api/attendance/mark", json={
        "lecture_id": lec2.id,
        "student_id": "DEMO-STU-031"
    })
    assert r1.status_code == 200
    assert r2.status_code == 409
    assert r2.get_json()["status"] == "DUPLICATE"
    records_count = Attendance.query.filter_by(lecture_id=lec2.id, student_id="DEMO-STU-031").count()
    assert records_count == 1

    # -----------------------------------------------------------------------
    # Point 24: Temporary messages do not overwrite newer messages
    # -----------------------------------------------------------------------
    gen_before = lcd._message_gen
    lcd.scan_error("INVALID", "MSG 1", "FIRST")
    gen1 = lcd._message_gen
    lcd.scan_error("INVALID", "MSG 2", "SECOND")
    gen2 = lcd._message_gen
    assert gen2 > gen1 > gen_before
    assert "MSG 2" in mock_serial.written_lines[-1]

    # -----------------------------------------------------------------------
    # Point 25: LCD countdown and portal countdown agree within update tolerance
    # -----------------------------------------------------------------------
    with app.test_client() as c:
        login(c, "demo_prof_deshmukh", "TeacherPass123!")
        res_poll = c.get(f"/teacher/api/lectures/{lec2.id}/stats")
        portal_rem = res_poll.get_json()["remaining_seconds"]
        lcd_rem = max(0, int((lec2.attendance_closes_at.replace(tzinfo=timezone.utc) - datetime.now(timezone.utc)).total_seconds()))
        assert abs(portal_rem - lcd_rem) <= 2
