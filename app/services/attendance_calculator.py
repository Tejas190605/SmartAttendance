"""Unified Attendance Calculation and Recovery Calculator Service.

Used across:
- Teacher Portal (Roster stats, live lecture percentages)
- HOD Portal (Defaulter lists, risk detection, historical snapshots)
- Student Portal (Subject breakdowns, lecture history, recovery calculator)
- CSV & Print Reports
"""
import math
from typing import Dict, Any, List, Optional
from datetime import date

class AttendanceCalculator:
    """Provides pure, tested attendance percentage and recovery calculations."""

    @staticmethod
    def calculate_subject_attendance(
        attended_count: int,
        total_conducted: int,
        late_count: int = 0,
        approved_exemptions: int = 0,
        min_required_percent: float = 75.0,
        at_risk_threshold_percent: float = 80.0,
        exemption_mode: str = "EXCLUDE_FROM_TOTAL"
    ) -> Dict[str, Any]:
        """Calculates attendance metrics for a single subject and student.
        
        Handles zero lectures safely, preserves physical attendance counts,
        and applies configurable HOD exemption policies.
        """
        attended_count = max(0, attended_count)
        total_conducted = max(0, total_conducted)
        late_count = max(0, late_count)
        approved_exemptions = max(0, approved_exemptions)
        on_time_count = max(0, attended_count - late_count)

        if total_conducted == 0:
            return {
                "attended": 0,
                "total": 0,
                "late": 0,
                "on_time": 0,
                "exemptions": approved_exemptions,
                "physical_percentage": 100.0,
                "effective_percentage": 100.0,
                "percentage": 100.0,
                "min_required": min_required_percent,
                "is_defaulter": False,
                "is_at_risk": False,
                "has_lectures": False,
                "status": "NO_LECTURES"
            }

        # Physical percentage (pure unadjusted attendance)
        physical_percentage = round((attended_count / total_conducted) * 100, 2)

        # Apply HOD policy for official defaulter calculation
        if exemption_mode == "ADD_TO_ATTENDED":
            effective_total = total_conducted
            effective_attended = min(total_conducted, attended_count + approved_exemptions)
        else:
            # Default: EXCLUDE_FROM_TOTAL
            effective_total = max(1, total_conducted - approved_exemptions)
            effective_attended = min(effective_total, attended_count)

        effective_percentage = round((effective_attended / effective_total) * 100, 2)

        is_defaulter = effective_percentage < min_required_percent
        is_at_risk = (effective_percentage >= min_required_percent) and (effective_percentage < at_risk_threshold_percent)

        if is_defaulter:
            status = "DEFAULTER"
        elif is_at_risk:
            status = "AT_RISK"
        else:
            status = "GOOD"

        return {
            "attended": attended_count,
            "total": total_conducted,
            "late": late_count,
            "on_time": on_time_count,
            "exemptions": approved_exemptions,
            "physical_percentage": physical_percentage,
            "effective_percentage": effective_percentage,
            "percentage": effective_percentage,
            "min_required": min_required_percent,
            "is_defaulter": is_defaulter,
            "is_at_risk": is_at_risk,
            "has_lectures": True,
            "status": status
        }

    @staticmethod
    def calculate_recovery_plan(
        attended_count: int,
        total_conducted: int,
        target_percent: float = 75.0,
        future_scheduled_lectures: Optional[int] = None
    ) -> Dict[str, Any]:
        """Calculates minimum additional consecutive lectures x to reach target_percent:
        
        Formula:
            (A + x) / (T + x) >= p / 100
            => 100A + 100x >= pT + px
            => x * (100 - p) >= pT - 100A
            => x = ceil((pT - 100A) / (100 - p))
        
        Handles:
        - T = 0
        - Already qualified (A/T >= p)
        - p = 100%
        - Timetable deadline feasibility (x > future_scheduled_lectures)
        """
        attended_count = max(0, attended_count)
        total_conducted = max(0, total_conducted)

        if total_conducted == 0:
            return {
                "current_attendance_pct": 100.0,
                "target_percent": target_percent,
                "consecutive_lectures_needed": 0,
                "is_recoverable": True,
                "already_qualified": True,
                "max_attainable_pct": 100.0,
                "future_scheduled": future_scheduled_lectures,
                "recommendation": "No lectures conducted yet. Maintain consistent attendance from the first lecture."
            }

        current_pct = round((attended_count / total_conducted) * 100, 2)

        # 1. Already qualified
        if current_pct >= target_percent:
            return {
                "current_attendance_pct": current_pct,
                "target_percent": target_percent,
                "consecutive_lectures_needed": 0,
                "is_recoverable": True,
                "already_qualified": True,
                "max_attainable_pct": current_pct,
                "future_scheduled": future_scheduled_lectures,
                "recommendation": f"Current attendance ({current_pct}%) already meets or exceeds the required threshold ({target_percent}%)."
            }

        # 2. Target 100%
        if target_percent >= 100.0:
            # If even one lecture was missed, 100% is mathematically impossible
            if attended_count < total_conducted:
                return {
                    "current_attendance_pct": current_pct,
                    "target_percent": target_percent,
                    "consecutive_lectures_needed": -1,
                    "is_recoverable": False,
                    "already_qualified": False,
                    "max_attainable_pct": 99.99,
                    "future_scheduled": future_scheduled_lectures,
                    "recommendation": "100% attendance is mathematically impossible because one or more past lectures were missed."
                }

        # 3. Derive minimum x for target_percent < 100
        numerator = (target_percent * total_conducted) - (100.0 * attended_count)
        denominator = 100.0 - target_percent

        if denominator <= 0:
            x_needed = -1
        else:
            raw_x = numerator / denominator
            x_needed = max(0, math.ceil(raw_x))

        # Check future scheduled lectures constraint
        is_recoverable = True
        max_attainable_pct = 100.0

        if future_scheduled_lectures is not None:
            S = max(0, future_scheduled_lectures)
            max_attended = attended_count + S
            max_total = total_conducted + S
            max_attainable_pct = round((max_attended / max_total) * 100, 2) if max_total > 0 else 0.0

            if x_needed > S or max_attainable_pct < target_percent:
                is_recoverable = False
                recommendation = (
                    f"Recovery is mathematically impossible before the deadline. "
                    f"You need {x_needed} consecutive lectures, but only {S} are scheduled. "
                    f"Maximum attainable attendance is {max_attainable_pct}%. "
                    f"Please contact your HOD immediately for academic counseling or medical exemption review."
                )
            else:
                recommendation = (
                    f"Attend the next {x_needed} consecutive lectures without absence "
                    f"to reach {target_percent}%. (There are {S} lectures remaining before the deadline)."
                )
        else:
            recommendation = (
                f"Attend the next {x_needed} consecutive lectures without absence "
                f"to reach the required {target_percent}% threshold."
            )

        return {
            "current_attendance_pct": current_pct,
            "target_percent": target_percent,
            "consecutive_lectures_needed": x_needed,
            "is_recoverable": is_recoverable,
            "already_qualified": False,
            "max_attainable_pct": max_attainable_pct,
            "future_scheduled": future_scheduled_lectures,
            "recommendation": recommendation
        }
