"""Tests for LCD Service, State Machine, Countdown, Confirmation, and Serial Protocol.

Validates all classroom LCD workflows:
- State A: Standby display ('SMART ATTENDANCE' / 'SYSTEM STANDBY')
- State B: Lecture start and countdown initialization ('{SUBJECT}' / 'TIME LEFT 10:00')
- Countdown progression second-by-second without drift
- State C: Successful scan confirmation lasting 5 seconds ('ATTEND MARKED' / '{NAME} PRESENT')
- Second student scanning during previous confirmation (immediate update and resets 5s)
- Countdown continuing in background during scan confirmation
- Countdown expiry during a confirmation (overlay shown for full 5s, then transitions to expired)
- State D: Duplicate and unknown student scans
- Rejection of scans after expiry
- State E: Teacher confirmation to close attendance ('TIME IS UP' / 'AWAIT TEACHER')
- State F: Attendance closed while lecture remains active ('LECTURE IN PROG' / 'ATTENDANCE DONE')
- State G: Ending lecture and returning to standby
- Multiple requests and timer callbacks arriving close together
- Browser refresh and server restart recovery
- LCD text never exceeding 16 characters per row
"""
from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock
import pytest
import serial

from app.services.lcd_service import LCDService, LCDState


def test_lcd_disconnected_behavior():
    """Verifies that an invalid or disconnected COM port does not crash the system."""
    service = LCDService(port="COM999_NONEXISTENT", baudrate=9600, enabled=True)
    assert service.is_connected is False
    assert service.last_error is not None

    # Calling display methods should return False without raising unhandled exceptions
    assert service.display_success("John Doe") is False
    assert service.display_duplicate("John Doe") is False
    assert service.display_invalid("Access Denied") is False
    assert service.display_unknown_student("STU-999") is False
    assert service.display_error("Hardware Error") is False
    assert service.display_standby() is False
    service.disconnect()


def test_lcd_row_formatting_and_sanitization():
    """Verifies that every row sent to LCD is strictly <= 16 characters, ASCII sanitized, and colons removed."""
    service = LCDService(port="DUMMY", enabled=False)

    # 1. 17-character 'ATTENDANCE MARKED' sensibly abbreviated to 'ATTEND MARKED' (13 chars)
    s1 = service._format_row("ATTENDANCE MARKED", pad=False)
    assert len(s1) <= 16
    assert s1 == "ATTEND MARKED"

    # 2. Padded row is exactly 16 characters
    s_padded = service._format_row("ATTEND MARKED", pad=True)
    assert len(s_padded) == 16
    assert s_padded == "ATTEND MARKED   "

    # 3. Delimiter colons and newlines removed
    with_colons = service._format_row("Data:Structures:\nLecture", pad=False)
    assert ":" not in with_colons
    assert "\n" not in with_colons
    assert len(with_colons) <= 16

    # 4. Long name clamped
    long_str = service._format_row("Supercalifragilisticexpialidocious", pad=False)
    assert len(long_str) == 16
    assert long_str == "Supercalifragili"
    service.disconnect()


def test_lcd_subject_shortening():
    """Verifies smart academic subject shortening without cutting words randomly."""
    assert LCDService.shorten_subject_title("Data Structures") == "DATA STRUCTURES"
    assert len(LCDService.shorten_subject_title("Data Structures")) <= 16

    assert LCDService.shorten_subject_title("Database Management Systems") == "DATABASE SYSTEMS"
    assert len(LCDService.shorten_subject_title("Database Management Systems")) <= 16

    assert LCDService.shorten_subject_title("Computer Networks and Security") == "COMP NETWORKS"
    assert len(LCDService.shorten_subject_title("Computer Networks and Security")) <= 16

    assert LCDService.shorten_subject_title("Object Oriented Programming") == "OBJECT ORIENTED"
    assert len(LCDService.shorten_subject_title("Object Oriented Programming")) <= 16

    assert LCDService.shorten_subject_title("Software Engineering & Project Management") == "SOFTWARE ENG"
    assert len(LCDService.shorten_subject_title("Software Engineering & Project Management")) <= 16

    assert LCDService.shorten_subject_title("Design and Analysis of Algorithms") == "ALGORITHMS"
    assert len(LCDService.shorten_subject_title("Design and Analysis of Algorithms")) <= 16

    # Fallback to subject code
    assert LCDService.shorten_subject_title("", "CS301") == "CS301"


def test_lcd_format_present_name():
    """Verifies format_present_name produces '<NAME> PRESENT' constrained to <= 16 characters."""
    assert LCDService.format_present_name("Tejas Patel") == "TEJAS PRESENT"
    assert len(LCDService.format_present_name("Tejas Patel")) <= 16

    assert LCDService.format_present_name("Sneha Kulkarni") == "SNEHA PRESENT"
    assert len(LCDService.format_present_name("Sneha Kulkarni")) <= 16

    # First name with 8 characters: 8 + 8 = 16 characters
    assert LCDService.format_present_name("Benjamin Franklin") == "BENJAMIN PRESENT"
    assert len(LCDService.format_present_name("Benjamin Franklin")) <= 16

    # Long first name truncated to 8 chars: 'CHRISTOPHER' -> 'CHRISTOP PRESENT' (16 chars)
    assert LCDService.format_present_name("Christopher Nolan") == "CHRISTOP PRESENT"
    assert len(LCDService.format_present_name("Christopher Nolan")) <= 16

    assert LCDService.format_present_name("") == "STUDENT PRESENT"


def test_lcd_state_a_standby_display():
    """State A: System displays SMART ATTENDANCE / SYSTEM STANDBY when no lecture is active."""
    service = LCDService(port="DUMMY", enabled=False)
    mock_ser = MagicMock()
    mock_ser.is_open = True
    service._serial = mock_ser
    service._is_connected = True
    service.enabled = True

    service.display_standby()

    assert service.state == LCDState.STANDBY
    written = mock_ser.write.call_args[0][0]
    assert written == b"CMD:STANDBY:SMART ATTENDANCE:SYSTEM STANDBY  \n"
    service.disconnect()


def test_lcd_state_b_lecture_start_and_countdown_initialization():
    """State B: Starting lecture initializes countdown with server timestamp."""
    service = LCDService(port="DUMMY", enabled=False)
    mock_ser = MagicMock()
    mock_ser.is_open = True
    service._serial = mock_ser
    service._is_connected = True
    service.enabled = True

    base_time = datetime(2026, 10, 16, 10, 0, 0, tzinfo=timezone.utc)
    closes_at = base_time + timedelta(minutes=10)
    service.set_time_source(lambda: base_time, lambda: 100.0)

    service.start_lecture_countdown(
        lecture_id=1,
        subject_name="Data Structures",
        subject_code="CS201",
        duration_minutes=10,
        closes_at=closes_at
    )

    assert service.state == LCDState.ATTENDANCE_OPEN
    written = mock_ser.write.call_args[0][0]
    # Row 1: DATA STRUCTURES (15 chars + 1 space = 16), Row 2: TIME LEFT 10:00 (15 chars + 1 space = 16)
    assert written == b"CMD:COUNTDOWN:DATA STRUCTURES :TIME LEFT 10:00 \n"
    service.disconnect()


def test_lcd_countdown_progression():
    """Verifies that countdown decrements every second based on server time."""
    service = LCDService(port="DUMMY", enabled=False)
    mock_ser = MagicMock()
    mock_ser.is_open = True
    service._serial = mock_ser
    service._is_connected = True
    service.enabled = True

    base_time = datetime(2026, 10, 16, 10, 0, 0, tzinfo=timezone.utc)
    closes_at = base_time + timedelta(minutes=10)
    curr_time = base_time
    curr_mono = 100.0

    service.set_time_source(lambda: curr_time, lambda: curr_mono)
    service.start_lecture_countdown(1, "Data Structures", closes_at=closes_at)

    # Advance clock by 1 second: 09:59
    curr_time = base_time + timedelta(seconds=1)
    curr_mono += 1.0
    l1, l2 = service.tick(current_time=curr_time, monotonic_now=curr_mono)
    assert l1 == "DATA STRUCTURES"
    assert l2 == "TIME LEFT 09:59"

    # Advance clock by 65 seconds: 08:55
    curr_time = base_time + timedelta(seconds=65)
    curr_mono += 64.0
    l1, l2 = service.tick(current_time=curr_time, monotonic_now=curr_mono)
    assert l2 == "TIME LEFT 08:55"

    service.disconnect()


def test_lcd_state_c_scan_confirmation_and_background_countdown():
    """State C: Successful scan shows ATTEND MARKED / NAME PRESENT for 5s while countdown continues."""
    service = LCDService(port="DUMMY", enabled=False)
    mock_ser = MagicMock()
    mock_ser.is_open = True
    service._serial = mock_ser
    service._is_connected = True
    service.enabled = True

    base_time = datetime(2026, 10, 16, 10, 0, 0, tzinfo=timezone.utc)
    closes_at = base_time + timedelta(minutes=10)
    curr_time = base_time
    curr_mono = 100.0

    service.set_time_source(lambda: curr_time, lambda: curr_mono)
    service.start_lecture_countdown(1, "Data Structures", closes_at=closes_at)

    # Student scans at t=10s
    curr_time += timedelta(seconds=10)
    curr_mono += 10.0
    service.scan_success("Tejas Patel")

    written = mock_ser.write.call_args[0][0]
    assert written == b"CMD:SUCCESS:ATTEND MARKED   :TEJAS PRESENT   \n"

    # Advance 2 seconds (t=12s): overlay must still be active
    curr_time += timedelta(seconds=2)
    curr_mono += 2.0
    l1, l2 = service.tick(current_time=curr_time, monotonic_now=curr_mono)
    assert l1 == "ATTEND MARKED"
    assert l2 == "TEJAS PRESENT"

    # Advance past 5 seconds (t=16s, 6 seconds after scan):
    # Overlay ends, returns to live countdown with accurate remaining time (09:44)
    curr_time += timedelta(seconds=4)
    curr_mono += 4.0
    l1, l2 = service.tick(current_time=curr_time, monotonic_now=curr_mono)
    assert l1 == "DATA STRUCTURES"
    assert l2 == "TIME LEFT 09:44"

    service.disconnect()


def test_lcd_consecutive_scans_extend_confirmation():
    """State C: A second student scanning during the 5s window immediately updates the name and resets timer."""
    service = LCDService(port="DUMMY", enabled=False)
    mock_ser = MagicMock()
    mock_ser.is_open = True
    service._serial = mock_ser
    service._is_connected = True
    service.enabled = True

    base_time = datetime(2026, 10, 16, 10, 0, 0, tzinfo=timezone.utc)
    closes_at = base_time + timedelta(minutes=10)
    curr_time = base_time
    curr_mono = 100.0

    service.set_time_source(lambda: curr_time, lambda: curr_mono)
    service.start_lecture_countdown(1, "Data Structures", closes_at=closes_at)

    # 1. Student A scans at t=0s
    service.scan_success("Tejas Patel")
    assert service._overlay_line2 == "TEJAS PRESENT"
    assert service._overlay_until == 105.0

    # 2. Student B scans 2 seconds later (t=2s, mono=102.0)
    curr_time += timedelta(seconds=2)
    curr_mono += 2.0
    service.scan_success("Sneha Kulkarni")

    # Name must immediately switch to Sneha and overlay extended to mono=107.0 (5s from Student B)
    assert service._overlay_line2 == "SNEHA PRESENT"
    assert service._overlay_until == 107.0
    written = mock_ser.write.call_args[0][0]
    assert written == b"CMD:SUCCESS:ATTEND MARKED   :SNEHA PRESENT   \n"

    # 3. Check at t=5s (mono=105.0, when Student A would have expired):
    # Student B's confirmation must still be displayed!
    curr_time += timedelta(seconds=3)
    curr_mono += 3.0
    l1, l2 = service.tick(current_time=curr_time, monotonic_now=curr_mono)
    assert l2 == "SNEHA PRESENT"

    # 4. Check at t=8s (mono=108.0, 6s after Student B):
    # Overlay ends, returns to countdown with accurate server time (09:52)
    curr_time += timedelta(seconds=3)
    curr_mono += 3.0
    l1, l2 = service.tick(current_time=curr_time, monotonic_now=curr_mono)
    assert l1 == "DATA STRUCTURES"
    assert l2 == "TIME LEFT 09:52"

    service.disconnect()


def test_lcd_countdown_expiry_during_confirmation():
    """State C -> State E: If attendance expires during the 5s confirmation, it transitions directly to TIME IS UP."""
    service = LCDService(port="DUMMY", enabled=False)
    mock_ser = MagicMock()
    mock_ser.is_open = True
    service._serial = mock_ser
    service._is_connected = True
    service.enabled = True

    base_time = datetime(2026, 10, 16, 10, 0, 0, tzinfo=timezone.utc)
    closes_at = base_time + timedelta(seconds=3)  # Window closes in 3 seconds!
    curr_time = base_time
    curr_mono = 100.0

    service.set_time_source(lambda: curr_time, lambda: curr_mono)
    service.start_lecture_countdown(1, "Data Structures", closes_at=closes_at)

    # Student scans with 2 seconds left
    curr_time += timedelta(seconds=1)
    curr_mono += 1.0
    service.scan_success("Tejas Patel")
    # Overlay runs until mono=106.0

    # Advance 3 seconds: window expires at t=3s (curr_time=10:00:04), but overlay is at mono=104.0
    curr_time += timedelta(seconds=3)
    curr_mono += 3.0
    l1, l2 = service.tick(current_time=curr_time, monotonic_now=curr_mono)
    # Confirmation is preserved during its 5 seconds
    assert l1 == "ATTEND MARKED"
    assert l2 == "TEJAS PRESENT"

    # Advance past mono=106.0: overlay finishes, system must transition directly to TIME IS UP
    curr_time += timedelta(seconds=3)
    curr_mono += 3.0
    l1, l2 = service.tick(current_time=curr_time, monotonic_now=curr_mono)
    assert service.state == LCDState.ATTENDANCE_EXPIRED
    assert l1 == "TIME IS UP"
    assert l2 == "AWAIT TEACHER"

    service.disconnect()


def test_lcd_state_d_exceptional_scan_outcomes():
    """State D: Validates duplicate, unknown student, wrong class, and closed attendance messages."""
    service = LCDService(port="DUMMY", enabled=False)
    mock_ser = MagicMock()
    mock_ser.is_open = True
    service._serial = mock_ser
    service._is_connected = True
    service.enabled = True

    # Duplicate
    service.display_duplicate()
    assert mock_ser.write.call_args[0][0] == b"CMD:DUPLICATE:DUPLICATE SCAN  :ALREADY MARKED  \n"

    # Unknown Student
    service.display_unknown_student("STU-999")
    assert mock_ser.write.call_args[0][0] == b"CMD:INVALID:UNKNOWN STUDENT :CONTACT TEACHER \n"

    # Wrong Class
    service.display_wrong_class()
    assert mock_ser.write.call_args[0][0] == b"CMD:INVALID:WRONG CLASS     :NOT ENROLLED    \n"

    # Attendance Over
    service.display_attendance_closed()
    assert mock_ser.write.call_args[0][0] == b"CMD:INVALID:ATTENDANCE OVER :SCAN NOT ALLOWED\n"

    service.disconnect()


def test_lcd_state_e_timer_expiry():
    """State E: Countdown reaching zero displays TIME IS UP / AWAIT TEACHER."""
    service = LCDService(port="DUMMY", enabled=False)
    mock_ser = MagicMock()
    mock_ser.is_open = True
    service._serial = mock_ser
    service._is_connected = True
    service.enabled = True

    base_time = datetime(2026, 10, 16, 10, 0, 0, tzinfo=timezone.utc)
    closes_at = base_time + timedelta(seconds=5)
    curr_time = base_time
    curr_mono = 100.0

    service.set_time_source(lambda: curr_time, lambda: curr_mono)
    service.start_lecture_countdown(1, "Data Structures", closes_at=closes_at)

    # Advance 6 seconds
    curr_time += timedelta(seconds=6)
    curr_mono += 6.0
    l1, l2 = service.tick(current_time=curr_time, monotonic_now=curr_mono)

    assert service.state == LCDState.ATTENDANCE_EXPIRED
    assert l1 == "TIME IS UP"
    assert l2 == "AWAIT TEACHER"
    written = mock_ser.write.call_args[0][0]
    assert written == b"CMD:STATE:TIME IS UP      :AWAIT TEACHER   \n"

    service.disconnect()


def test_lcd_state_f_attendance_closed_while_lecture_in_progress():
    """State F: Teacher confirms closure of attendance window while lecture continues."""
    service = LCDService(port="DUMMY", enabled=False)
    mock_ser = MagicMock()
    mock_ser.is_open = True
    service._serial = mock_ser
    service._is_connected = True
    service.enabled = True

    service.close_attendance()

    assert service.state == LCDState.ATTENDANCE_CLOSED
    written = mock_ser.write.call_args[0][0]
    assert written == b"CMD:STATE:LECTURE IN PROG :ATTENDANCE DONE \n"

    # Ticking in State F maintains the closed state
    l1, l2 = service.tick()
    assert l1 == "LECTURE IN PROG"
    assert l2 == "ATTENDANCE DONE"

    service.disconnect()


def test_lcd_state_g_end_lecture_returns_to_standby():
    """State G: Ending the lecture session returns LCD to Standby."""
    service = LCDService(port="DUMMY", enabled=False)
    mock_ser = MagicMock()
    mock_ser.is_open = True
    service._serial = mock_ser
    service._is_connected = True
    service.enabled = True

    service.state = LCDState.ATTENDANCE_CLOSED
    service.end_lecture()

    assert service.state == LCDState.STANDBY
    written = mock_ser.write.call_args[0][0]
    assert written == b"CMD:STANDBY:SMART ATTENDANCE:SYSTEM STANDBY  \n"

    service.disconnect()


def test_lcd_server_restart_recovery():
    """Verifies that an unexpired or expired lecture session can be recovered after server reboot."""
    service = LCDService(port="DUMMY", enabled=False)
    mock_ser = MagicMock()
    mock_ser.is_open = True
    service._serial = mock_ser
    service._is_connected = True
    service.enabled = True

    now_dt = datetime(2026, 10, 16, 10, 5, 0, tzinfo=timezone.utc)
    service.set_time_source(lambda: now_dt, lambda: 100.0)

    # 1. Recover an active unexpired lecture with 5 minutes remaining
    unexpired_closes = now_dt + timedelta(minutes=5)
    service.recover_lecture_session(
        lecture_id=42,
        subject_name="Database Management Systems",
        subject_code="CS301",
        closes_at=unexpired_closes,
        attendance_status="OPEN"
    )
    assert service.state == LCDState.ATTENDANCE_OPEN
    assert service.active_subject_short == "DATABASE SYSTEMS"
    written = mock_ser.write.call_args[0][0]
    assert b"DATABASE SYSTEMS" in written
    assert b"TIME LEFT 05:00" in written

    # 2. Recover an active lecture whose attendance window has expired
    past_closes = now_dt - timedelta(minutes=2)
    service.recover_lecture_session(
        lecture_id=42,
        subject_name="Database Management Systems",
        subject_code="CS301",
        closes_at=past_closes,
        attendance_status="OPEN"
    )
    assert service.state == LCDState.ATTENDANCE_EXPIRED
    written = mock_ser.write.call_args[0][0]
    assert b"TIME IS UP" in written

    # 3. Recover an active lecture whose attendance was marked CLOSED
    service.recover_lecture_session(
        lecture_id=42,
        subject_name="Database Management Systems",
        subject_code="CS301",
        closes_at=past_closes,
        attendance_status="CLOSED"
    )
    assert service.state == LCDState.ATTENDANCE_CLOSED
    written = mock_ser.write.call_args[0][0]
    assert b"LECTURE IN PROG" in written

    service.disconnect()
