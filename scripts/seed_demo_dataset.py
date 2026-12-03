"""Comprehensive Synthetic Demo Dataset Generator for Smart Attendance System.

Generates a realistic, internally consistent demonstration dataset covering:
- 50 students total in BE-CS-A (preserving STU-101 to STU-104 + 46 synthetic students)
- 3 synthetic teachers + 4 CS subjects + class assignments
- 80 historical ended lectures across subjects + 1 active demo lecture for live scanning
- Realistic attendance distributions (high achievers, borderline, defaulters, late arrivals)
- Audited corrections with realistic reasons
- 6 medical and leave applications with valid attachments
- HOD policy, defaulter list, 2 historical snapshots, and exemption audit logs
- Attendance recovery calculator scenarios

Usage:
    python scripts/seed_demo_dataset.py                 # Run database backup, seed data, and commit
    python scripts/seed_demo_dataset.py --dry-run       # Preview records without modifying database
    python scripts/seed_demo_dataset.py --clean         # Safely purge only DEMO- records
    python scripts/seed_demo_dataset.py --seed 42       # Custom random seed (default: 42)
"""
import os
import sys
import argparse
import random
import shutil
from datetime import datetime, timezone, timedelta, date
from pathlib import Path

# Add project root to sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app import create_app
from app.database import db
from app.models import (
    User, AcademicClass, Subject, TeacherAssignment, Student,
    Attendance, LectureSession, AttendanceCorrectionAudit,
    LeaveApplication, HODPolicy, DefaulterSnapshot, DefaulterSnapshotItem,
    ExemptionAuditLog
)
from app.services.attendance_calculator import AttendanceCalculator
from app.services.document_service import DocumentService

# Names for 46 synthetic students (Roll 5 to 50)
SYNTHETIC_STUDENT_NAMES = [
    "Aarav Sharma", "Ananya Verma", "Rohan Deshmukh", "Priya Iyer",
    "Vikram Joshi", "Sneha Kulkarni", "Aditya Nair", "Pooja Mehta",
    "Rahul Gupta", "Riya Sengupta", "Siddharth Rao", "Kavya Menon",
    "Arjun Singhania", "Neha Patil", "Varun Kapoor", "Shreya Bhatt",
    "Nikhil Reddy", "Diya Choudhury", "Kunal Shinde", "Ishita Banerjee",
    "Gaurav Malhotra", "Meera Pillai", "Aman Khan", "Shruti Saxena",
    "Harshvardhan Jain", "Aditi Kadam", "Pranav Kulkarni", "Sakshi Agarwal",
    "Chirag Dave", "Natasha D'Souza", "Yashwant Chavan", "Radhika Trivedi",
    "Sameer Qureshi", "Pallavi Gowda", "Mayank Pandey", "Swati Mishra",
    "Tushar Bhosale", "Divya Narang", "Devendra Jadhav", "Komal Rathod",
    "Chetan Solanki", "Ankita Ghosh", "Saurabh Mohite", "Alisha Merchant",
    "Omkar Mane", "Bhavna Soni"
]

SYNTHETIC_TEACHERS = [
    {
        "username": "demo_prof_deshmukh",
        "name": "Prof. Rajesh Deshmukh",
        "email": "r.deshmukh@example.test",
        "subject_code": "CS301",
        "password": "TeacherPass123!"
    },
    {
        "username": "demo_prof_sharma",
        "name": "Prof. Neha Sharma",
        "email": "n.sharma@example.test",
        "subject_code": "CS302",
        "password": "TeacherPass123!"
    },
    {
        "username": "demo_prof_kulkarni",
        "name": "Prof. Amit Kulkarni",
        "email": "a.kulkarni@example.test",
        "subject_code": "CS303",  # also teaches CS304
        "password": "TeacherPass123!"
    }
]

def create_database_backup(db_path: Path) -> Path:
    """Creates a timestamped backup of the database before writing."""
    if not db_path.exists():
        return None
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = db_path.parent / f"smart_attendance_backup_before_seed_{timestamp}.db"
    shutil.copy2(db_path, backup_path)
    print(f"[BACKUP] Created database backup at: {backup_path}")
    return backup_path

def clean_demo_data(app=None):
    """Safely purges only synthetic demo records, preserving all non-demo data."""
    if app is None:
        app = create_app(test_config={"ARDUINO_ENABLED": False})
    with app.app_context():
        print("[CLEAN] Safely removing only synthetic demo records...")

        # 1. Defaulter snapshot items and snapshots
        demo_snapshots = DefaulterSnapshot.query.filter(DefaulterSnapshot.title.startswith("[DEMO]")).all()
        for snap in demo_snapshots:
            db.session.delete(snap)
        print(f"[CLEAN] Deleted {len(demo_snapshots)} demo snapshots.")

        # 2. Exemption audit logs
        demo_exemptions = ExemptionAuditLog.query.filter(
            (ExemptionAuditLog.student_id.startswith("DEMO-")) | (ExemptionAuditLog.reason.startswith("[DEMO]"))
        ).all()
        for ex in demo_exemptions:
            db.session.delete(ex)
        print(f"[CLEAN] Deleted {len(demo_exemptions)} demo exemption logs.")

        # 3. Leave applications
        demo_apps = LeaveApplication.query.filter(
            (LeaveApplication.reference_no.startswith("DEMO-")) | (LeaveApplication.student_id.startswith("DEMO-"))
        ).all()
        for app_rec in demo_apps:
            # Delete attachment if exists
            if app_rec.attachment_filename:
                doc_path = app.document_service.get_document_path(app_rec.attachment_filename)
                if doc_path and doc_path.exists():
                    try:
                        doc_path.unlink()
                    except Exception:
                        pass
            db.session.delete(app_rec)
        print(f"[CLEAN] Deleted {len(demo_apps)} demo leave applications.")

        # 4. Attendance corrections
        demo_corrections = AttendanceCorrectionAudit.query.filter(
            (AttendanceCorrectionAudit.student_id.startswith("DEMO-")) | (AttendanceCorrectionAudit.reason.startswith("[DEMO]"))
        ).all()
        for corr in demo_corrections:
            db.session.delete(corr)
        print(f"[CLEAN] Deleted {len(demo_corrections)} demo attendance corrections.")

        # 5. Attendances
        demo_attendances = Attendance.query.filter(Attendance.student_id.startswith("DEMO-")).all()
        for att in demo_attendances:
            db.session.delete(att)
        print(f"[CLEAN] Deleted {len(demo_attendances)} demo attendances.")

        # 6. Lecture sessions
        demo_lectures = LectureSession.query.filter(LectureSession.session_token.startswith("DEMO-")).all()
        for lec in demo_lectures:
            db.session.delete(lec)
        print(f"[CLEAN] Deleted {len(demo_lectures)} demo lecture sessions.")

        # 7. Teacher assignments for demo teachers
        demo_teachers = User.query.filter(User.username.startswith("demo_prof_")).all()
        for t in demo_teachers:
            TeacherAssignment.query.filter_by(teacher_id=t.id).delete()
            db.session.delete(t)
        print(f"[CLEAN] Deleted {len(demo_teachers)} demo teachers.")

        # 8. Students and student user accounts
        demo_students = Student.query.filter(Student.student_id.startswith("DEMO-")).all()
        demo_user_ids = [s.user_id for s in demo_students if s.user_id]
        for s in demo_students:
            db.session.delete(s)
        print(f"[CLEAN] Deleted {len(demo_students)} demo students.")

        for uid in demo_user_ids:
            u = db.session.get(User, uid)
            if u and u.username.startswith("demo_stu_"):
                db.session.delete(u)

        db.session.commit()
        print("[CLEAN] All synthetic demo records cleanly removed. Non-demo records remain untouched.")

def seed_demo_dataset(app_instance=None, dry_run: bool = False, seed: int = 42):
    """Generates and inserts the comprehensive synthetic demo dataset."""
    rng = random.Random(seed)
    app = app_instance or create_app(test_config={"ARDUINO_ENABLED": False})
    db_path = Path(app.instance_path, "smart_attendance.db").resolve()

    print("=" * 70)
    print(" SMART ATTENDANCE -- SYNTHETIC DEMO DATASET GENERATOR")
    print(f" Target Database: {db_path}")
    print(f" Mode: {'DRY RUN (Preview Only - No changes committed)' if dry_run else 'LIVE COMMIT'}")
    print(f" Random Seed: {seed}")
    print("=" * 70)

    if not dry_run and app_instance is None and db_path.exists():
        create_database_backup(db_path)

    summary = {
        "existing_students_preserved": 0,
        "synthetic_students_existing": 0,
        "synthetic_students_created": 0,
        "total_students_in_class": 0,
        "teachers_existing": 0,
        "teachers_created": 0,
        "assignments_existing": 0,
        "assignments_created": 0,
        "lectures_existing": 0,
        "lectures_created": 0,
        "active_lecture_existing": False,
        "active_lecture_token": None,
        "attendances_existing": 0,
        "attendances_created": 0,
        "corrections_existing": 0,
        "corrections_created": 0,
        "leave_applications_existing": 0,
        "leave_applications_created": 0,
        "snapshots_existing": 0,
        "snapshots_created": 0,
        "snapshot_items_existing": 0,
        "snapshot_items_created": 0,
        "exemption_logs_existing": 0,
        "exemption_logs_created": 0
    }

    with app.app_context():
        # Begin transaction
        dept = "Computer Science"

        # -------------------------------------------------------------------
        # 1. Verify Existing Class and Real Students
        # -------------------------------------------------------------------
        target_class = AcademicClass.query.filter_by(name="BE-CS-A").first()
        if not target_class:
            target_class = AcademicClass(
                name="BE-CS-A",
                department=dept,
                academic_year="2026-2027",
                semester=6,
                division="A"
            )
            db.session.add(target_class)
            db.session.flush()

        real_students = Student.query.filter(~Student.student_id.startswith("DEMO-")).all()
        summary["existing_students_preserved"] = len(real_students)
        print(f"[STEP 1] Preserved {len(real_students)} existing genuine student records:")
        for s in real_students:
            print(f"         - {s.student_id}: {s.name} (Roll: {s.roll_number})")

        # -------------------------------------------------------------------
        # 2. Subjects Verification
        # -------------------------------------------------------------------
        subjects_spec = [
            ("CS301", "Database Management Systems", 6),
            ("CS302", "Computer Networks", 6),
            ("CS303", "Operating Systems", 6),
            ("CS304", "Software Engineering", 6)
        ]
        subjects_map = {}
        for code, name, sem in subjects_spec:
            subj = Subject.query.filter_by(code=code).first()
            if not subj:
                subj = Subject(code=code, name=name, department=dept, semester=sem)
                db.session.add(subj)
                db.session.flush()
            subjects_map[code] = subj

        # -------------------------------------------------------------------
        # 3. Create 3 Synthetic Teachers and Assignments
        # -------------------------------------------------------------------
        teacher_objs = {}
        for t_spec in SYNTHETIC_TEACHERS:
            user = User.query.filter_by(username=t_spec["username"]).first()
            if not user:
                user = User(
                    username=t_spec["username"],
                    name=t_spec["name"],
                    email=t_spec["email"],
                    role="TEACHER",
                    department=dept,
                    is_active=True
                )
                user.set_password(t_spec["password"])
                db.session.add(user)
                db.session.flush()
                summary["teachers_created"] += 1
            else:
                summary["teachers_existing"] += 1
            teacher_objs[t_spec["username"]] = user

        # Teacher Assignments
        # CS301 -> Prof. Deshmukh
        # CS302 -> Prof. Sharma
        # CS303 & CS304 -> Prof. Kulkarni
        assignments_map = {}
        assignment_pairs = [
            ("demo_prof_deshmukh", "CS301"),
            ("demo_prof_sharma", "CS302"),
            ("demo_prof_kulkarni", "CS303"),
            ("demo_prof_kulkarni", "CS304"),
        ]
        for t_user, s_code in assignment_pairs:
            t = teacher_objs[t_user]
            s = subjects_map[s_code]
            asgn = TeacherAssignment.query.filter_by(
                teacher_id=t.id,
                class_id=target_class.id,
                subject_id=s.id
            ).first()
            if not asgn:
                asgn = TeacherAssignment(
                    teacher_id=t.id,
                    class_id=target_class.id,
                    subject_id=s.id
                )
                db.session.add(asgn)
                db.session.flush()
                summary["assignments_created"] += 1
            else:
                summary["assignments_existing"] += 1
            assignments_map[s_code] = asgn

        print(f"[STEP 2] Verified {len(teacher_objs)} teachers ({summary['teachers_existing']} existing, {summary['teachers_created']} new) and {len(assignments_map)} subject assignments for {target_class.name}.")

        # -------------------------------------------------------------------
        # 4. Create 46 Synthetic Students (Roll 5 to 50)
        # -------------------------------------------------------------------
        synthetic_students = []
        for idx, full_name in enumerate(SYNTHETIC_STUDENT_NAMES, start=5):
            student_id = f"DEMO-STU-{idx:03d}"
            username = f"demo_stu_{idx:03d}"
            email = f"demo_stu_{idx:03d}@example.test"

            st_user = User.query.filter_by(username=username).first()
            if not st_user:
                st_user = User(
                    username=username,
                    name=full_name,
                    email=email,
                    role="STUDENT",
                    department=dept,
                    is_active=True
                )
                st_user.set_password("StudentPass123!")
                db.session.add(st_user)
                db.session.flush()

            student = Student.query.filter_by(student_id=student_id).first()
            if not student:
                student = Student(
                    student_id=student_id,
                    name=full_name,
                    department=dept,
                    roll_number=idx,
                    class_id=target_class.id,
                    user_id=st_user.id
                )
                db.session.add(student)
                db.session.flush()
                summary["synthetic_students_created"] += 1
            else:
                student.roll_number = idx
                student.class_id = target_class.id
                student.user_id = st_user.id
                summary["synthetic_students_existing"] += 1

            synthetic_students.append(student)

        summary["total_students_in_class"] = summary["existing_students_preserved"] + summary["synthetic_students_existing"] + summary["synthetic_students_created"]
        print(f"[STEP 3] Class roster complete: {summary['existing_students_preserved']} real preserved + {summary['synthetic_students_existing']} existing synthetic + {summary['synthetic_students_created']} new synthetic = {summary['total_students_in_class']} students total.")

        # -------------------------------------------------------------------
        # 5. Generate 80 Historical Ended Lectures + 1 Active Demo Lecture
        # -------------------------------------------------------------------
        # 20 lectures per subject across 20 distinct weeks (Mon: CS301, Tue: CS302, Wed: CS303, Thu: CS304)
        # Guarantees all 80 lectures have distinct calendar dates, complying with UNIQUE(student_id, attendance_date).
        start_cal_date = date(2026, 6, 1)  # Monday, June 1, 2026
        lecture_sessions_by_subject = {code: [] for code in subjects_map}
        all_ended_lectures = []

        day_offsets = {"CS301": 0, "CS302": 1, "CS303": 2, "CS304": 3}

        for week in range(20):
            week_monday = start_cal_date + timedelta(weeks=week)
            for code in ["CS301", "CS302", "CS303", "CS304"]:
                lec_date = week_monday + timedelta(days=day_offsets[code])
                token = f"DEMO-LEC-{code}-W{week+1:02d}"
                asgn = assignments_map[code]

                lec = LectureSession.query.filter_by(session_token=token).first()
                if not lec:
                    lec_start = datetime(lec_date.year, lec_date.month, lec_date.day, 10, 0, 0, tzinfo=timezone.utc)
                    lec_end = datetime(lec_date.year, lec_date.month, lec_date.day, 11, 0, 0, tzinfo=timezone.utc)
                    topic_text = f"[DEMO] {subjects_map[code].name} - Lecture #{week+1}"

                    lec = LectureSession(
                        session_token=token,
                        teacher_assignment_id=asgn.id,
                        start_time=lec_start,
                        end_time=lec_end,
                        status="ENDED",
                        late_threshold_minutes=10,
                        topic=topic_text,
                        created_at=lec_start
                    )
                    db.session.add(lec)
                    db.session.flush()
                    summary["lectures_created"] += 1
                else:
                    summary["lectures_existing"] += 1

                lecture_sessions_by_subject[code].append(lec)
                all_ended_lectures.append(lec)

        # 1 Active Demo Lecture for live demonstration (CS301)
        active_token = "DEMO-LEC-ACTIVE-CS301"
        active_lec = LectureSession.query.filter_by(session_token=active_token).first()
        if not active_lec:
            now_utc = datetime.now(timezone.utc)
            active_start = now_utc - timedelta(minutes=5)
            active_lec = LectureSession(
                session_token=active_token,
                teacher_assignment_id=assignments_map["CS301"].id,
                start_time=active_start,
                status="ACTIVE",
                late_threshold_minutes=10,
                topic="[DEMO] Indexing & B-Trees Live Demonstration",
                created_at=active_start
            )
            db.session.add(active_lec)
            db.session.flush()
            summary["lectures_created"] += 1
            summary["active_lecture_existing"] = False
        else:
            summary["active_lecture_existing"] = True
        summary["active_lecture_token"] = active_token

        print(f"[STEP 4] Scheduled 80 historical ended lectures ({summary['lectures_existing']} existing, {summary['lectures_created'] - (0 if summary['active_lecture_existing'] else 1)} new) + 1 active demo lecture ({active_token}).")

        # -------------------------------------------------------------------
        # 6. Generate Attendance History with Diverse Archetypes
        # -------------------------------------------------------------------
        # We assign each synthetic student an attendance probability profile:
        # - Roll 5-14 (10 students): Tier 1 (90-95% attendance, High Achievers)
        # - Roll 15-24 (10 students): Tier 2 (80-89% attendance, Healthy)
        # - Roll 25-30 (6 students): Tier 3 (75-79% attendance, Borderline Safe)
        # - Roll 31-38 (8 students): Tier 4 (65-74% attendance, At-Risk Defaulters, Recoverable)
        # - Roll 39-46 (8 students): Tier 5 (35-55% attendance, Severe Defaulters)
        # - Roll 47: 100% Attendance (20/20 in all subjects)
        # - Roll 48: 60% Attendance (Needs 10 lectures, exactly feasible before deadline)
        # - Roll 49: 25% Attendance (Impossible recovery)
        # - Roll 50: Zero attendance in CS304 (testing edge case of zero-lecture subject)

        def get_student_target_prob(roll_no: int, code: str) -> float:
            if roll_no == 47:
                return 1.0
            if roll_no == 48:
                return 0.60
            if roll_no == 49:
                return 0.25
            if roll_no == 50:
                return 0.0 if code == "CS304" else 0.85

            if 5 <= roll_no <= 14:
                return 0.95
            elif 15 <= roll_no <= 24:
                return 0.85
            elif 25 <= roll_no <= 30:
                return 0.75
            elif 31 <= roll_no <= 38:
                return 0.68
            else:  # 39 to 46
                return 0.45

        for student in synthetic_students:
            for code, lectures in lecture_sessions_by_subject.items():
                prob = get_student_target_prob(student.roll_number, code)

                for lec_idx, lec in enumerate(lectures):
                    # Check if attendance already exists
                    existing = Attendance.query.filter_by(
                        student_id=student.student_id,
                        lecture_id=lec.id
                    ).first()
                    if existing:
                        summary["attendances_existing"] += 1
                        continue

                    # Deterministic per-student-lecture RNG for 100% idempotency
                    lec_rng = random.Random(f"{seed}_{student.student_id}_{lec.session_token}")

                    # Decide attendance based on deterministic pseudo-random roll
                    should_attend = lec_rng.random() < prob
                    if not should_attend:
                        continue

                    # Determine on-time vs late (approx 5% late rate)
                    is_late = lec_rng.random() < 0.06
                    offset_minutes = lec_rng.randint(11, 20) if is_late else lec_rng.randint(1, 8)
                    mark_time = lec.start_time + timedelta(minutes=offset_minutes)
                    att_date = lec.start_time.strftime("%Y-%m-%d")

                    att = Attendance(
                        student_id=student.student_id,
                        attendance_date=att_date,
                        timestamp=mark_time,
                        marked_at=mark_time,
                        status="LATE" if is_late else "PRESENT",
                        source="QR_SCAN",
                        lecture_id=lec.id,
                        is_late=is_late
                    )
                    db.session.add(att)
                    summary["attendances_created"] += 1


        db.session.flush()
        print(f"[STEP 5] Attendance scan logs: {summary['attendances_existing']} existing verified, {summary['attendances_created']} planned/new.")

        # -------------------------------------------------------------------
        # 7. Audited Attendance Corrections
        # -------------------------------------------------------------------
        # Correction 1: Student Roll 28 (Sakshi Agarwal) on CS301 Lecture 1
        stu_28 = Student.query.filter_by(roll_number=28).first()
        lec_cs301_1 = lecture_sessions_by_subject["CS301"][0]
        if stu_28 and lec_cs301_1:
            att_28 = Attendance.query.filter_by(student_id=stu_28.student_id, lecture_id=lec_cs301_1.id).first()
            if not att_28:
                att_date = lec_cs301_1.start_time.strftime("%Y-%m-%d")
                att_28 = Attendance(
                    student_id=stu_28.student_id,
                    attendance_date=att_date,
                    timestamp=lec_cs301_1.start_time + timedelta(minutes=5),
                    marked_at=lec_cs301_1.start_time + timedelta(minutes=5),
                    status="PRESENT",
                    source="CORRECTION",
                    lecture_id=lec_cs301_1.id,
                    is_late=False
                )
                db.session.add(att_28)
                db.session.flush()

            corr_1 = AttendanceCorrectionAudit.query.filter_by(
                student_id=stu_28.student_id,
                lecture_id=lec_cs301_1.id
            ).first()
            if not corr_1:
                corr_1 = AttendanceCorrectionAudit(
                    attendance_id=att_28.id,
                    lecture_id=lec_cs301_1.id,
                    student_id=stu_28.student_id,
                    changed_by_user_id=teacher_objs["demo_prof_deshmukh"].id,
                    old_status="ABSENT",
                    new_status="PRESENT",
                    reason="[DEMO] Camera focus issue during QR scan; verified from physical sign-in sheet.",
                    timestamp=lec_cs301_1.end_time + timedelta(minutes=10)
                )
                db.session.add(corr_1)
                summary["corrections_created"] += 1
            else:
                summary["corrections_existing"] += 1

        # Correction 2: Student Roll 33 (Sameer Qureshi) on CS302 Lecture 5
        stu_33 = Student.query.filter_by(roll_number=33).first()
        lec_cs302_5 = lecture_sessions_by_subject["CS302"][4]
        if stu_33 and lec_cs302_5:
            att_33 = Attendance.query.filter_by(student_id=stu_33.student_id, lecture_id=lec_cs302_5.id).first()
            if not att_33:
                att_date = lec_cs302_5.start_time.strftime("%Y-%m-%d")
                att_33 = Attendance(
                    student_id=stu_33.student_id,
                    attendance_date=att_date,
                    timestamp=lec_cs302_5.start_time + timedelta(minutes=5),
                    marked_at=lec_cs302_5.start_time + timedelta(minutes=5),
                    status="PRESENT",
                    source="QR_SCAN",
                    lecture_id=lec_cs302_5.id,
                    is_late=False
                )
                db.session.add(att_33)
                db.session.flush()

            att_33.status = "LATE"
            att_33.is_late = True
            att_33.source = "CORRECTION"

            corr_2 = AttendanceCorrectionAudit.query.filter_by(
                student_id=stu_33.student_id,
                lecture_id=lec_cs302_5.id
            ).first()
            if not corr_2:
                corr_2 = AttendanceCorrectionAudit(
                    attendance_id=att_33.id,
                    lecture_id=lec_cs302_5.id,
                    student_id=stu_33.student_id,
                    changed_by_user_id=teacher_objs["demo_prof_sharma"].id,
                    old_status="PRESENT",
                    new_status="LATE",
                    reason="[DEMO] Student entered class 18 minutes late after laboratory setup; corrected status to LATE.",
                    timestamp=lec_cs302_5.end_time + timedelta(minutes=15)
                )
                db.session.add(corr_2)
                summary["corrections_created"] += 1
            else:
                summary["corrections_existing"] += 1


        print(f"[STEP 6] Audited attendance corrections: {summary['corrections_existing']} existing verified, {summary['corrections_created']} planned/new.")

        # -------------------------------------------------------------------
        # 8. Medical & Leave Applications with Valid Attachments
        # -------------------------------------------------------------------
        # Create genuine minimal PDF bytes (%PDF-1.4 header)
        sample_pdf_bytes = (
            b"%PDF-1.4\n"
            b"1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
            b"2 0 obj<</Type/Pages/Count 1/Kids[3 0 R]>>endobj\n"
            b"3 0 obj<</Type/Page/MediaBox[0 0 612 792]/Parent 2 0 R/Resources<<>>>>endobj\n"
            b"xref\n0 4\n0000000000 65535 f\n0000000009 00000 n\n0000000052 00000 n\n0000000101 00000 n\n"
            b"trailer<</Size 4/Root 1 0 R>>\nstartxref\n178\n%%EOF\n"
        )

        doc_dir = app.document_service.upload_dir
        os.makedirs(doc_dir, exist_ok=True)

        hod_user = User.query.filter_by(role="HOD", department=dept).first()
        hod_id = hod_user.id if hod_user else None

        apps_spec = [
            {
                "ref": "DEMO-MED-2026-0001",
                "student_roll": 31,
                "category": "MEDICAL",
                "start": "2026-07-10",
                "end": "2026-07-14",
                "reason": "[DEMO] Acute viral fever and hospitalization under Dr. R. K. Mehta.",
                "status": "APPROVED",
                "remarks": "[DEMO] Verified medical certificate and discharge summary; approved 4 days leave.",
                "filename": "demo_doc_med_0001.pdf"
            },
            {
                "ref": "DEMO-MED-2026-0002",
                "student_roll": 32,
                "category": "MEDICAL",
                "start": "2026-08-01",
                "end": "2026-08-05",
                "reason": "[DEMO] Typhoid recovery and prescribed bed rest.",
                "status": "PENDING",
                "remarks": None,
                "filename": "demo_doc_med_0002.pdf"
            },
            {
                "ref": "DEMO-MED-2026-0003",
                "student_roll": 33,
                "category": "MEDICAL",
                "start": "2026-08-15",
                "end": "2026-08-18",
                "reason": "[DEMO] Severe migraine headaches.",
                "status": "REJECTED",
                "remarks": "[DEMO] Incomplete clinic seal and missing OPD prescription slip. Resubmit with valid credentials.",
                "filename": "demo_doc_med_0003.pdf"
            },
            {
                "ref": "DEMO-APP-2026-0004",
                "student_roll": 34,
                "category": "SPORTS_CULTURAL",
                "start": "2026-09-02",
                "end": "2026-09-04",
                "reason": "[DEMO] Selected for West Zone Inter-University Basketball Tournament.",
                "status": "APPROVED",
                "remarks": "[DEMO] Approved based on Director of Physical Education recommendation letter.",
                "filename": "demo_doc_sports_0004.pdf"
            },
            {
                "ref": "DEMO-APP-2026-0005",
                "student_roll": 35,
                "category": "ACADEMIC_DUTY",
                "start": "2026-09-20",
                "end": "2026-09-22",
                "reason": "[DEMO] Smart India Hackathon Grand Finale representation in Bengaluru.",
                "status": "PENDING",
                "remarks": None,
                "filename": "demo_doc_acad_0005.pdf"
            },
            {
                "ref": "DEMO-APP-2026-0006",
                "student_roll": 31,  # Second application for student 31
                "category": "PERSONAL",
                "start": "2026-09-28",
                "end": "2026-09-29",
                "reason": "[DEMO] Family bereavement and religious obligations.",
                "status": "APPROVED",
                "remarks": "[DEMO] Approved compassionate leave for 2 days.",
                "filename": "demo_doc_pers_0006.pdf"
            }
        ]

        for a_spec in apps_spec:
            st = Student.query.filter_by(roll_number=a_spec["student_roll"]).first()
            if not st:
                continue

            # Ensure attachment file exists on disk
            file_path = doc_dir / a_spec["filename"]
            if not file_path.exists():
                with open(file_path, "wb") as f:
                    f.write(sample_pdf_bytes)

            app_rec = LeaveApplication.query.filter_by(reference_no=a_spec["ref"]).first()
            if not app_rec:
                rev_at = datetime.now(timezone.utc) - timedelta(days=5) if a_spec["status"] != "PENDING" else None
                app_rec = LeaveApplication(
                    reference_no=a_spec["ref"],
                    student_id=st.student_id,
                    category=a_spec["category"],
                    start_date=a_spec["start"],
                    end_date=a_spec["end"],
                    reason=a_spec["reason"],
                    attachment_filename=a_spec["filename"],
                    attachment_original_name=f"Certificate_{a_spec['ref']}.pdf",
                    status=a_spec["status"],
                    reviewed_by_id=hod_id if a_spec["status"] != "PENDING" else None,
                    reviewed_at=rev_at,
                    review_remarks=a_spec["remarks"],
                    created_at=datetime.strptime(a_spec["start"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
                )
                db.session.add(app_rec)
                summary["leave_applications_created"] += 1
            else:
                summary["leave_applications_existing"] += 1


        print(f"[STEP 7] Leave & medical applications: {summary['leave_applications_existing']} existing verified, {summary['leave_applications_created']} planned/new.")

        # -------------------------------------------------------------------
        # 9. HOD Policy and Exemption Audit Logs
        # -------------------------------------------------------------------
        policy = HODPolicy.query.filter_by(department=dept).first()
        if not policy:
            policy = HODPolicy(
                department=dept,
                min_attendance_percent=75.0,
                at_risk_threshold_percent=80.0,
                exemption_mode="EXCLUDE_FROM_TOTAL",
                defaulter_deadline="2026-11-15",
                updated_by_id=hod_id
            )
            db.session.add(policy)
        else:
            policy.min_attendance_percent = 75.0
            policy.at_risk_threshold_percent = 80.0
            policy.exemption_mode = "EXCLUDE_FROM_TOTAL"
            policy.defaulter_deadline = "2026-11-15"

        db.session.flush()

        # Exemption audit log 1: GRANT 3 lectures to Roll 35 for Hackathon
        st_35 = Student.query.filter_by(roll_number=35).first()
        if st_35:
            ex_1 = ExemptionAuditLog.query.filter_by(
                student_id=st_35.student_id,
                action="GRANT"
            ).first()
            if not ex_1:
                ex_1 = ExemptionAuditLog(
                    student_id=st_35.student_id,
                    subject_id=subjects_map["CS301"].id,
                    granted_by_id=hod_id,
                    action="GRANT",
                    lectures_count=3,
                    reason="[DEMO] Approved 3 attendance exemptions for national hackathon participation.",
                    timestamp=datetime(2026, 9, 25, 12, 0, 0, tzinfo=timezone.utc)
                )
                db.session.add(ex_1)
                summary["exemption_logs_created"] += 1
            else:
                summary["exemption_logs_existing"] += 1

        # Exemption audit log 2: REVOKE 1 lecture for Roll 40 (Event cancelled)
        st_40 = Student.query.filter_by(roll_number=40).first()
        if st_40:
            ex_2 = ExemptionAuditLog.query.filter_by(
                student_id=st_40.student_id,
                action="REVOKE"
            ).first()
            if not ex_2:
                ex_2 = ExemptionAuditLog(
                    student_id=st_40.student_id,
                    subject_id=subjects_map["CS302"].id,
                    granted_by_id=hod_id,
                    action="REVOKE",
                    lectures_count=1,
                    reason="[DEMO] Revoked exemption: Student withdrew from college sports team prior to tournament.",
                    timestamp=datetime(2026, 10, 2, 14, 0, 0, tzinfo=timezone.utc)
                )
                db.session.add(ex_2)
                summary["exemption_logs_created"] += 1
            else:
                summary["exemption_logs_existing"] += 1

        print(f"[STEP 8] HOD policy configured (75% min, 80% at-risk, deadline: 2026-11-15). Exemption logs: {summary['exemption_logs_existing']} existing verified, {summary['exemption_logs_created']} planned/new.")

        # -------------------------------------------------------------------
        # 10. Historical Defaulter Snapshots (2 Snapshots)
        # -------------------------------------------------------------------
        # Snapshot 1: Mid-Term Defaulter Notice (Published Sept 15, 2026)
        snap1_title = "[DEMO] Mid-Term Official Defaulter Notice (BE-CS-A)"
        snap1 = DefaulterSnapshot.query.filter_by(title=snap1_title).first()
        if not snap1:
            snap1 = DefaulterSnapshot(
                department=dept,
                class_id=target_class.id,
                subject_id=None,
                title=snap1_title,
                policy_summary="Minimum 75.0% required; At-Risk 80.0%; Excluded Exemptions.",
                total_students=len(real_students) + len(synthetic_students),
                defaulter_count=12,
                at_risk_count=6,
                published_by_id=hod_id,
                published_at=datetime(2026, 9, 15, 11, 0, 0, tzinfo=timezone.utc),
                notes="[DEMO] Mid-term official warning notice. Students below 75% must attend academic counseling."
            )
            db.session.add(snap1)
            db.session.flush()
            summary["snapshots_created"] += 1

            # Populate snapshot items for all students up to 40 lectures
            s1_def = 0
            s1_risk = 0
            all_class_students = sorted(real_students + synthetic_students, key=lambda st: st.roll_number or 999)
            first_40_ids = [l.id for l in lectures[:40]] if len(lectures) >= 40 else [l.id for l in lectures]
            for s in all_class_students:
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
                    class_name=target_class.name,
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
                summary["snapshot_items_created"] += 1
            snap1.total_students = len(all_class_students)
            snap1.defaulter_count = s1_def
            snap1.at_risk_count = s1_risk
        else:
            summary["snapshots_existing"] += 1
            summary["snapshot_items_existing"] += DefaulterSnapshotItem.query.filter_by(snapshot_id=snap1.id).count()

        # Snapshot 2: Pre-Final Defaulter Notice (Published Oct 1, 2026)
        snap2_title = "[DEMO] Pre-Final Term Defaulter Notice (BE-CS-A)"
        snap2 = DefaulterSnapshot.query.filter_by(title=snap2_title).first()
        if not snap2:
            snap2 = DefaulterSnapshot(
                department=dept,
                class_id=target_class.id,
                subject_id=None,
                title=snap2_title,
                policy_summary="Minimum 75.0% required; Defaulter Deadline: 2026-11-15.",
                total_students=len(real_students) + len(synthetic_students),
                defaulter_count=0,
                at_risk_count=0,
                published_by_id=hod_id,
                published_at=datetime(2026, 10, 1, 10, 30, 0, tzinfo=timezone.utc),
                notes="[DEMO] Final warning before submission of examination hall tickets."
            )
            db.session.add(snap2)
            db.session.flush()
            summary["snapshots_created"] += 1

            s2_def = 0
            s2_risk = 0
            all_class_students = sorted(real_students + synthetic_students, key=lambda st: st.roll_number or 999)
            first_60_ids = [l.id for l in lectures[:60]] if len(lectures) >= 60 else [l.id for l in lectures]
            for s in all_class_students:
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
                    class_name=target_class.name,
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
                summary["snapshot_items_created"] += 1
            snap2.total_students = len(all_class_students)
            snap2.defaulter_count = s2_def
            snap2.at_risk_count = s2_risk
        else:
            summary["snapshots_existing"] += 1
            summary["snapshot_items_existing"] += DefaulterSnapshotItem.query.filter_by(snapshot_id=snap2.id).count()

        print(f"[STEP 9] Defaulter snapshots: {summary['snapshots_existing']} existing verified ({summary['snapshot_items_existing']} items), {summary['snapshots_created']} planned/new ({summary['snapshot_items_created']} items).")

        # -------------------------------------------------------------------
        # 11. Final Validation and Commit / Dry-Run
        # -------------------------------------------------------------------
        if dry_run:
            db.session.rollback()
            print("\n[PREVIEW] Dry-run complete. All operations executed successfully without committing.")
        else:
            db.session.commit()
            print("\n[SUCCESS] Demo dataset successfully committed to SQLite database!")

    # Print Detailed Statistics
    action_label = "Planned to Add" if dry_run else "Newly Created"
    total_class_students = summary["existing_students_preserved"] + summary["synthetic_students_existing"] + summary["synthetic_students_created"]
    summary["total_students_in_class"] = total_class_students

    print("\n" + "=" * 76)
    print(" SYNTHETIC DATASET SUMMARY")
    print("=" * 76)
    print(f" Real Students Preserved:            {summary['existing_students_preserved']}")
    print(f" Synthetic Students Existing in DB:  {summary['synthetic_students_existing']}")
    print(f" Synthetic Students {action_label}:     {summary['synthetic_students_created']}")
    print(f" Total Students in BE-CS-A Roster:   {total_class_students}")
    print("-" * 76)
    print(f" Synthetic Teachers:                 {summary['teachers_existing']} existing verified, {summary['teachers_created']} {action_label}")
    print(f" Teacher Assignments:                {summary['assignments_existing']} existing verified, {summary['assignments_created']} {action_label}")
    print(f" Historical Lectures (80 planned):   {summary['lectures_existing']} existing verified, {summary['lectures_created']} {action_label}")
    active_status = "Existing" if summary["active_lecture_existing"] else action_label
    print(f" Active Demo Lecture Token:          {summary['active_lecture_token']} ({active_status})")
    print(f" Attendance Records:                 {summary['attendances_existing']} existing verified, {summary['attendances_created']} {action_label}")
    print(f" Audited Corrections:                {summary['corrections_existing']} existing verified, {summary['corrections_created']} {action_label}")
    print(f" Leave Applications:                 {summary['leave_applications_existing']} existing verified, {summary['leave_applications_created']} {action_label}")
    print(f" Defaulter Snapshots Published:      {summary['snapshots_existing']} existing verified, {summary['snapshots_created']} {action_label}")
    print(f" Snapshot Items Stored:              {summary['snapshot_items_existing']} existing verified, {summary['snapshot_items_created']} {action_label}")
    print(f" Exemption Audit Logs Stored:        {summary['exemption_logs_existing']} existing verified, {summary['exemption_logs_created']} {action_label}")
    print("=" * 76)

    return summary

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Seed synthetic demo dataset for Smart Attendance System.")
    parser.add_argument("--dry-run", action="store_true", help="Preview dataset generation without committing changes.")
    parser.add_argument("--clean", action="store_true", help="Remove all synthetic demo records.")
    parser.add_argument("--seed", type=int, default=42, help="Random seed for reproducible dataset (default: 42).")
    args = parser.parse_args()

    # Disable hardware LCD initialization during command-line maintenance
    app = create_app(test_config={"ARDUINO_ENABLED": False})
    if args.clean:
        clean_demo_data(app)
    else:
        seed_demo_dataset(app_instance=app, dry_run=args.dry_run, seed=args.seed)
