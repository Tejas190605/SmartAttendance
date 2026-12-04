"""Idempotent synthetic academic dataset & 25-scenario library for SmartAttendance."""

from datetime import datetime, timedelta, timezone
import random
import uuid

from app.database import db
from app.models import (
    AcademicClass,
    Attendance,
    LectureSession,
    Student,
    Subject,
    TeacherAssignment,
    User,
)

ATTENDANCE_SCENARIOS = [
    {"id": "SA-01", "category": "QR Workflow", "title": "Normal On-Time Attendance", "detail": "Student scans active lecture QR within 10-minute grace window -> PRESENT."},
    {"id": "SA-02", "category": "QR Workflow", "title": "Late Arrival Classification", "detail": "Scan logged after threshold minutes -> LATE flag recorded with timestamp."},
    {"id": "SA-03", "category": "QR Workflow", "title": "Unexcused Absence Tracking", "detail": "Enrolled student absent from completed lecture -> affects percentage."},
    {"id": "SA-04", "category": "QR Validation", "title": "Duplicate QR Scan Guard", "detail": "Second scan by same student on same date blocked cleanly by unique constraint."},
    {"id": "SA-05", "category": "QR Validation", "title": "Invalid QR Token Rejection", "detail": "Malformed or unknown session token rejected with HTTP 400/404."},
    {"id": "SA-06", "category": "QR Validation", "title": "Expired QR Window Rejection", "detail": "Lecture session closed or past duration -> attendance window EXPIRED."},
    {"id": "SA-07", "category": "Directory", "title": "New Student Registration", "detail": "Create fictional student profile assigned to BE-CS-A with unique roll number."},
    {"id": "SA-08", "category": "Directory", "title": "Student Profile Update", "detail": "Update student section/department metadata without losing history."},
    {"id": "SA-09", "category": "Academics", "title": "Multi-Subject Course Load", "detail": "Track CS301 Software Engineering, CS302 DBMS, CS303 Networks, CS304 AI."},
    {"id": "SA-10", "category": "Academics", "title": "Multiple Class Sections", "detail": "Separate rosters across BE-CS-A, BE-CS-B, and TE-CS-A."},
    {"id": "SA-11", "category": "Academics", "title": "Cross-Academic-Year Cohort", "detail": "2026-2027 Semester 6 alongside Semester 4 TE cohort."},
    {"id": "SA-12", "category": "Schedule", "title": "Morning Lecture Session (09:00)", "detail": "First-slot morning lecture tracking on-time arrival."},
    {"id": "SA-13", "category": "Schedule", "title": "Afternoon Lab Session (14:00)", "detail": "Afternoon practical slot with separate late window."},
    {"id": "SA-14", "category": "Schedule", "title": "Multi-Lecture Daily Sequence", "detail": "Multiple lectures scheduled across 30-day academic history."},
    {"id": "SA-15", "category": "Analytics", "title": "Attendance Percentage Calculation", "detail": "Computes exact (Present + Late) / Total lectures ratio per student."},
    {"id": "SA-16", "category": "Analytics", "title": "Low Attendance (<75%) Defaulter Flag", "detail": "Identifies at-risk students below 75% department threshold."},
    {"id": "SA-17", "category": "Analytics", "title": "100% Full Attendance Streak", "detail": "Highlights exemplary students with zero missed lectures."},
    {"id": "SA-18", "category": "Analytics", "title": "Partial Attendance Standing", "detail": "75%–85% standing monitoring with recovery guidance."},
    {"id": "SA-19", "category": "Reporting", "title": "Date-Range Filtering", "detail": "Filter lecture history across 7-day, 14-day, and 30-day windows."},
    {"id": "SA-20", "category": "Reporting", "title": "Subject-Wise Attendance Summary", "detail": "Compare attendance rates between CS301, CS302, CS303, CS304."},
    {"id": "SA-21", "category": "Reporting", "title": "Class-Wise Section Comparison", "detail": "Compare BE-CS-A vs BE-CS-B overall attendance compliance."},
    {"id": "SA-22", "category": "Reporting", "title": "Student Individual Timeline", "detail": "Inspect chronological scan history for STU-101..STU-155."},
    {"id": "SA-23", "category": "Portals", "title": "Teacher Portal Lecture Launch", "detail": "Prof. Patil starts live lecture, generates QR, and reviews roster."},
    {"id": "SA-24", "category": "Portals", "title": "Student Portal Recovery Plan", "detail": "Student checks standing, recovery calculator, and leave status."},
    {"id": "SA-25", "category": "Cloud Mode", "title": "Hardware-Disabled Cloud Simulation", "detail": "ARDUINO_ENABLED=false runs full QR/SQLite workflow without Uno LCD."},
]


def seed_rich_demo_dataset() -> int:
    """Idempotently populate 55 fictional students, 6 teachers, 4 subjects, 18 lectures & ~330 attendance events."""
    if Student.query.count() >= 50:
        return 0

    dept = "Computer Science"
    rng = random.Random(42)

    classes = {}
    for cname, sem, div in [("BE-CS-A", 6, "A"), ("BE-CS-B", 6, "B"), ("TE-CS-A", 4, "A")]:
        c = AcademicClass.query.filter_by(name=cname).first()
        if not c:
            c = AcademicClass(name=cname, department=dept, academic_year="2026-2027", semester=sem, division=div)
            db.session.add(c)
            db.session.flush()
        classes[cname] = c

    subjects = {}
    for code, sname, sem in [
        ("CS301", "Software Engineering", 6),
        ("CS302", "Database Systems", 6),
        ("CS303", "Computer Networks", 6),
        ("CS304", "Applied Machine Learning", 4),
    ]:
        s = Subject.query.filter_by(code=code).first()
        if not s:
            s = Subject(code=code, name=sname, department=dept, semester=sem)
            db.session.add(s)
            db.session.flush()
        subjects[code] = s

    # 6 Fictional Teachers
    teachers = []
    teacher_specs = [
        ("prof_patil", "Prof. S. Patil"),
        ("prof_deshmukh", "Prof. R. Deshmukh"),
        ("prof_nair", "Prof. A. Nair"),
        ("prof_joshi", "Prof. M. Joshi"),
        ("prof_kulkarni", "Prof. V. Kulkarni"),
        ("prof_rao", "Prof. K. Rao"),
    ]
    for uname, tname in teacher_specs:
        u = User.query.filter_by(username=uname).first()
        if not u:
            u = User(username=uname, name=tname, email=f"{uname}@demo.edu", department=dept, role="TEACHER", is_active=True)
            u.set_password("DemoTeacher!2026")
            db.session.add(u)
            db.session.flush()
        teachers.append(u)

    assignments = []
    for idx, (t, cname, scode) in enumerate([
        (teachers[0], "BE-CS-A", "CS301"),
        (teachers[0], "BE-CS-A", "CS302"),
        (teachers[1], "BE-CS-B", "CS301"),
        (teachers[2], "BE-CS-A", "CS303"),
        (teachers[3], "TE-CS-A", "CS304"),
        (teachers[4], "BE-CS-B", "CS303"),
    ]):
        asgn = TeacherAssignment.query.filter_by(
            teacher_id=t.id, class_id=classes[cname].id, subject_id=subjects[scode].id
        ).first()
        if not asgn:
            asgn = TeacherAssignment(teacher_id=t.id, class_id=classes[cname].id, subject_id=subjects[scode].id)
            db.session.add(asgn)
            db.session.flush()
        assignments.append(asgn)

    # 55 Fictional Students
    class_list = list(classes.values())
    students = []
    for i in range(101, 156):
        sid = f"STU-{i}"
        st_obj = Student.query.filter_by(student_id=sid).first()
        if not st_obj:
            cls_obj = classes["BE-CS-A"] if i <= 125 else class_list[i % len(class_list)]
            st_obj = Student(
                student_id=sid,
                name=f"Student {i} (Synthetic)",
                department=dept,
                roll_number=i,
                class_id=cls_obj.id,
            )
            db.session.add(st_obj)
            db.session.flush()
        students.append(st_obj)

    # 18 Lecture Sessions over the past 30 days + unique attendance dates
    now = datetime.now(timezone.utc)
    inserted_att = 0
    for day_idx in range(1, 19):
        lec_dt = now - timedelta(days=day_idx)
        date_str = lec_dt.strftime("%Y-%m-%d")
        asgn = assignments[day_idx % len(assignments)]
        lec = LectureSession(
            session_token=f"SIM-{uuid.uuid4().hex[:10].upper()}",
            teacher_assignment_id=asgn.id,
            start_time=lec_dt,
            end_time=lec_dt + timedelta(minutes=55),
            status="ENDED",
            late_threshold_minutes=10,
            topic=f"Module {day_idx}: Synthetic Lecture Topic",
            attendance_status="CLOSED",
            attendance_duration_minutes=10,
            attendance_closed_at=lec_dt + timedelta(minutes=12),
        )
        db.session.add(lec)
        db.session.flush()

        # ~18-22 students per lecture -> ~340 attendance events, zero date collisions
        cohort = [s for s in students if s.class_id == asgn.class_id]
        for st_obj in cohort:
            if Attendance.query.filter_by(student_id=st_obj.student_id, attendance_date=date_str).first():
                continue
            r = rng.random()
            if r < 0.76:
                st_val, late = "PRESENT", False
            elif r < 0.88:
                st_val, late = "LATE", True
            else:
                st_val, late = "ABSENT", False
            db.session.add(
                Attendance(
                    student_id=st_obj.student_id,
                    attendance_date=date_str,
                    timestamp=lec_dt + timedelta(minutes=rng.randint(1, 18)),
                    status=st_val,
                    source="QR_SCAN" if st_val != "ABSENT" else "MANUAL",
                    lecture_id=lec.id,
                    is_late=late,
                    marked_at=lec_dt + timedelta(minutes=rng.randint(1, 18)),
                )
            )
            inserted_att += 1

    db.session.commit()
    return inserted_att
