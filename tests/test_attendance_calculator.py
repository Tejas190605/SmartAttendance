"""Unit tests for AttendanceCalculator and Attendance Recovery formula."""
import pytest
from app.services.attendance_calculator import AttendanceCalculator

def test_attendance_calculator_basic_percentage():
    calc = AttendanceCalculator.calculate_subject_attendance(
        attended_count=15,
        total_conducted=20,
        late_count=2,
        approved_exemptions=0,
        min_required_percent=75.0,
        at_risk_threshold_percent=80.0
    )
    assert calc["physical_percentage"] == 75.0
    assert calc["effective_percentage"] == 75.0
    assert calc["on_time"] == 13
    assert calc["late"] == 2
    assert calc["is_defaulter"] is False
    assert calc["is_at_risk"] is True
    assert calc["status"] == "AT_RISK"

def test_attendance_calculator_defaulter():
    calc = AttendanceCalculator.calculate_subject_attendance(
        attended_count=14,
        total_conducted=20,
        min_required_percent=75.0
    )
    assert calc["effective_percentage"] == 70.0
    assert calc["is_defaulter"] is True
    assert calc["is_at_risk"] is False
    assert calc["status"] == "DEFAULTER"

def test_attendance_calculator_zero_lectures():
    calc = AttendanceCalculator.calculate_subject_attendance(
        attended_count=0,
        total_conducted=0
    )
    assert calc["effective_percentage"] == 100.0
    assert calc["is_defaulter"] is False
    assert calc["status"] == "NO_LECTURES"

def test_attendance_calculator_exemption_policies():
    # 10 attended out of 20 = 50%
    # With 5 approved exemptions under EXCLUDE_FROM_TOTAL:
    # 10 / (20 - 5) = 10 / 15 = 66.67%
    calc_exclude = AttendanceCalculator.calculate_subject_attendance(
        attended_count=10,
        total_conducted=20,
        approved_exemptions=5,
        exemption_mode="EXCLUDE_FROM_TOTAL"
    )
    assert calc_exclude["physical_percentage"] == 50.0
    assert calc_exclude["effective_percentage"] == 66.67

    # Under ADD_TO_ATTENDED: (10 + 5) / 20 = 15 / 20 = 75.0%
    calc_add = AttendanceCalculator.calculate_subject_attendance(
        attended_count=10,
        total_conducted=20,
        approved_exemptions=5,
        exemption_mode="ADD_TO_ATTENDED"
    )
    assert calc_add["physical_percentage"] == 50.0
    assert calc_add["effective_percentage"] == 75.0

def test_recovery_calculator_mathematical_derivation():
    # Case: A = 10, T = 20 (50%). Target p = 75%
    # (10 + x) / (20 + x) >= 0.75
    # 10 + x >= 15 + 0.75x
    # 0.25x >= 5 => x >= 20
    plan = AttendanceCalculator.calculate_recovery_plan(
        attended_count=10,
        total_conducted=20,
        target_percent=75.0
    )
    assert plan["consecutive_lectures_needed"] == 20
    assert plan["is_recoverable"] is True
    assert plan["already_qualified"] is False

    # Check proof: (10 + 20) / (20 + 20) = 30 / 40 = 75.0%
    new_pct = ((10 + 20) / (20 + 20)) * 100
    assert new_pct >= 75.0

def test_recovery_calculator_already_qualified():
    plan = AttendanceCalculator.calculate_recovery_plan(
        attended_count=18,
        total_conducted=20,
        target_percent=75.0
    )
    assert plan["consecutive_lectures_needed"] == 0
    assert plan["already_qualified"] is True
    assert plan["is_recoverable"] is True

def test_recovery_calculator_target_100_percent():
    # Missed at least one lecture
    plan = AttendanceCalculator.calculate_recovery_plan(
        attended_count=19,
        total_conducted=20,
        target_percent=100.0
    )
    assert plan["consecutive_lectures_needed"] == -1
    assert plan["is_recoverable"] is False

def test_recovery_calculator_timetable_deadline_impossible():
    # Needs 20 lectures, but only 10 scheduled before deadline
    plan = AttendanceCalculator.calculate_recovery_plan(
        attended_count=10,
        total_conducted=20,
        target_percent=75.0,
        future_scheduled_lectures=10
    )
    assert plan["consecutive_lectures_needed"] == 20
    assert plan["is_recoverable"] is False
    assert plan["future_scheduled"] == 10
    assert "impossible" in plan["recommendation"].lower()

def test_recovery_calculator_timetable_deadline_feasible():
    # Needs 20 lectures, and 25 scheduled
    plan = AttendanceCalculator.calculate_recovery_plan(
        attended_count=10,
        total_conducted=20,
        target_percent=75.0,
        future_scheduled_lectures=25
    )
    assert plan["consecutive_lectures_needed"] == 20
    assert plan["is_recoverable"] is True
    assert plan["future_scheduled"] == 25
