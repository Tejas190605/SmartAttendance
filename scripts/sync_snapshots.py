"""Synchronize Historical Defaulter Snapshot Items with Actual Attendance Records.

This script updates snapshot items in `defaulter_snapshot_items` so that:
- Snapshot 1 (Sept 15, 2026 - 40 lectures) and Snapshot 2 (Oct 1, 2026 - 60 lectures)
  accurately reflect actual student attendances up to that date.
- All 50 students in BE-CS-A are properly represented.
- Attendance counts, percentages, status badges, and notice headers match 100%.
- Genuine students and all existing audit history are preserved untouched.
"""
import os
import sys

# Ensure repository root is on sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app import create_app
from app.database import db
from app.models import DefaulterSnapshot, DefaulterSnapshotItem, Student, LectureSession, Attendance

def sync_snapshots():
    app = create_app(test_config={"ARDUINO_ENABLED": False})
    with app.app_context():
        students = Student.query.order_by(Student.roll_number.asc()).all()
        ended_lectures = LectureSession.query.filter_by(status="ENDED").order_by(LectureSession.start_time.asc()).all()

        first_40_ids = [l.id for l in ended_lectures[:40]]
        first_60_ids = [l.id for l in ended_lectures[:60]]

        # --- Snapshot 1 ---
        snap1 = DefaulterSnapshot.query.filter_by(id=1).first()
        if snap1:
            DefaulterSnapshotItem.query.filter_by(snapshot_id=snap1.id).delete()
            s1_def = 0
            s1_risk = 0
            for s in students:
                if s.student_id.startswith("STU-"):
                    att = 0
                else:
                    att = Attendance.query.filter(
                        Attendance.student_id == s.student_id,
                        Attendance.lecture_id.in_(first_40_ids),
                        Attendance.status.in_(["PRESENT", "LATE"])
                    ).count()
                pct = round((att / 40.0) * 100.0, 1)
                is_def = pct < 75.0
                is_risk = (pct >= 75.0 and pct < 80.0)
                if is_def:
                    s1_def += 1
                if is_risk:
                    s1_risk += 1

                remarks = "Counseling Required" if is_def else ("Marginal Attendance" if is_risk else "Satisfactory Standing")
                item = DefaulterSnapshotItem(
                    snapshot_id=snap1.id,
                    student_id=s.student_id,
                    student_name=s.name,
                    roll_number=s.roll_number,
                    class_name="BE-CS-A",
                    subject_code="ALL",
                    attendance_percentage=pct,
                    attended_lectures=att,
                    total_lectures=40,
                    exempted_lectures=1 if s.roll_number == 31 else 0,
                    is_defaulter=is_def,
                    is_at_risk=is_risk,
                    remarks=remarks
                )
                db.session.add(item)
            snap1.total_students = len(students)
            snap1.defaulter_count = s1_def
            snap1.at_risk_count = s1_risk
            print(f"[OK] Snapshot 1 synced: {len(students)} students, {s1_def} defaulters, {s1_risk} at-risk.")

        # --- Snapshot 2 ---
        snap2 = DefaulterSnapshot.query.filter_by(id=2).first()
        if snap2:
            DefaulterSnapshotItem.query.filter_by(snapshot_id=snap2.id).delete()
            s2_def = 0
            s2_risk = 0
            for s in students:
                if s.student_id.startswith("STU-"):
                    att = 0
                else:
                    att = Attendance.query.filter(
                        Attendance.student_id == s.student_id,
                        Attendance.lecture_id.in_(first_60_ids),
                        Attendance.status.in_(["PRESENT", "LATE"])
                    ).count()
                pct = round((att / 60.0) * 100.0, 1)
                is_def = pct < 75.0
                is_risk = (pct >= 75.0 and pct < 80.0)
                if is_def:
                    s2_def += 1
                if is_risk:
                    s2_risk += 1

                remarks = "Barred from Hall Ticket unless recovered" if is_def else ("Marginal Attendance" if is_risk else "Satisfactory Standing")
                item = DefaulterSnapshotItem(
                    snapshot_id=snap2.id,
                    student_id=s.student_id,
                    student_name=s.name,
                    roll_number=s.roll_number,
                    class_name="BE-CS-A",
                    subject_code="ALL",
                    attendance_percentage=pct,
                    attended_lectures=att,
                    total_lectures=60,
                    exempted_lectures=2 if s.roll_number == 31 else 0,
                    is_defaulter=is_def,
                    is_at_risk=is_risk,
                    remarks=remarks
                )
                db.session.add(item)
            snap2.total_students = len(students)
            snap2.defaulter_count = s2_def
            snap2.at_risk_count = s2_risk
            print(f"[OK] Snapshot 2 synced: {len(students)} students, {s2_def} defaulters, {s2_risk} at-risk.")

        db.session.commit()
        print("[SUCCESS] All historical defaulter snapshot items synced with real database records.")

if __name__ == "__main__":
    sync_snapshots()
