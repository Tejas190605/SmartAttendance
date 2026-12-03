"""Automated Regression and Consistency Tests for the Synthetic Demo Dataset Generator."""
import pytest
from datetime import datetime, timezone
from app.database import db
from app.models import (
    User, AcademicClass, Subject, TeacherAssignment, Student,
    Attendance, LectureSession, AttendanceCorrectionAudit,
    LeaveApplication, HODPolicy, DefaulterSnapshot, DefaulterSnapshotItem,
    ExemptionAuditLog
)
from app.services.attendance_calculator import AttendanceCalculator
from scripts.seed_demo_dataset import seed_demo_dataset, clean_demo_data

@pytest.fixture
def seeded_app(app):
    """Sets up an in-memory database with the 4 real students, then seeds demo data."""
    with app.app_context():
        dept = "Computer Science"
        cls = AcademicClass(name="BE-CS-A", department=dept, academic_year="2026-2027", semester=6, division="A")
        db.session.add(cls)
        db.session.flush()

        real_students = [
            ("STU-101", "Tejas Patel", 1),
            ("STU-102", "Manva Sawant", 2),
            ("STU-103", "Tejas Sawant", 3),
            ("STU-104", "Tanvi Sawant", 4)
        ]
        for st_id, name, roll in real_students:
            u = User(
                username=st_id.lower().replace("-", "_"),
                name=name,
                email=f"{st_id.lower()}@college.edu",
                role="STUDENT",
                department=dept
            )
            u.set_password("StudentPass123!")
            db.session.add(u)
            db.session.flush()
            s = Student(
                student_id=st_id,
                name=name,
                department=dept,
                roll_number=roll,
                class_id=cls.id,
                user_id=u.id
            )
            db.session.add(s)

        # HOD user
        hod = User(
            username="hod_cs",
            name="Dr. Arvind Sharma",
            email="hod.cs@college.edu",
            role="HOD",
            department=dept
        )
        hod.set_password("HodPass123!")
        db.session.add(hod)
        db.session.commit()

        # Seed the dataset
        seed_demo_dataset(app_instance=app, dry_run=False, seed=42)

    return app

def test_seed_demo_dataset_creates_expected_roster(seeded_app):
    """Verifies that the class roster contains exactly 50 students in BE-CS-A."""
    with seeded_app.app_context():
        target_class = AcademicClass.query.filter_by(name="BE-CS-A").first()
        assert target_class is not None

        students = Student.query.filter_by(class_id=target_class.id).order_by(Student.roll_number.asc()).all()
        assert len(students) == 50

        # Roll numbers must be strictly sequential 1 to 50 with no gaps or duplicates
        roll_numbers = [s.roll_number for s in students]
        assert roll_numbers == list(range(1, 51))

def test_real_students_preserved_untouched(seeded_app):
    """Verifies that the 4 verified real students remain 100% intact."""
    with seeded_app.app_context():
        real_expected = {
            "STU-101": ("Tejas Patel", 1),
            "STU-102": ("Manva Sawant", 2),
            "STU-103": ("Tejas Sawant", 3),
            "STU-104": ("Tanvi Sawant", 4)
        }
        for st_id, (name, roll) in real_expected.items():
            st = Student.query.filter_by(student_id=st_id).first()
            assert st is not None, f"Real student {st_id} missing!"
            assert st.name == name, f"Real student {st_id} renamed!"
            assert st.roll_number == roll, f"Real student {st_id} roll number altered!"

def test_teachers_and_assignments(seeded_app):
    """Verifies that 3 synthetic teachers are properly mapped to CS subjects."""
    with seeded_app.app_context():
        target_class = AcademicClass.query.filter_by(name="BE-CS-A").first()
        assert target_class is not None

        assignments = TeacherAssignment.query.filter_by(class_id=target_class.id).all()
        assert len(assignments) == 4

        asgn_map = {a.subject.code: (a.teacher.username, a.teacher.role) for a in assignments}
        assert "CS301" in asgn_map
        assert asgn_map["CS301"] == ("demo_prof_deshmukh", "TEACHER")
        assert asgn_map["CS302"] == ("demo_prof_sharma", "TEACHER")
        assert asgn_map["CS303"] == ("demo_prof_kulkarni", "TEACHER")
        assert asgn_map["CS304"] == ("demo_prof_kulkarni", "TEACHER")

def test_lectures_and_attendance_consistency(seeded_app):
    """Verifies lecture sessions, active lecture, and attendance data constraints."""
    with seeded_app.app_context():
        ended_lectures = LectureSession.query.filter(
            LectureSession.session_token.startswith("DEMO-LEC-"),
            LectureSession.status == "ENDED"
        ).all()
        assert len(ended_lectures) == 80

        active_lecture = LectureSession.query.filter_by(session_token="DEMO-LEC-ACTIVE-CS301").first()
        assert active_lecture is not None
        assert active_lecture.status == "ACTIVE"
        assert active_lecture.assignment.subject.code == "CS301"

        # Verify no duplicate attendances for any student on the same date
        attendances = Attendance.query.filter(Attendance.student_id.startswith("DEMO-")).all()
        assert len(attendances) > 2000

        seen_student_dates = set()
        for att in attendances:
            key = (att.student_id, att.attendance_date)
            assert key not in seen_student_dates, f"Duplicate attendance detected for {key}!"
            seen_student_dates.add(key)
            assert att.status in ("PRESENT", "LATE", "ABSENT", "EXCUSED")

def test_attendance_corrections_and_reasons(seeded_app):
    """Verifies that audited corrections exist and have meaningful reasons."""
    with seeded_app.app_context():
        corrections = AttendanceCorrectionAudit.query.filter(
            AttendanceCorrectionAudit.student_id.startswith("DEMO-")
        ).all()
        assert len(corrections) >= 2

        stu_ids = {c.student_id for c in corrections}
        assert "DEMO-STU-028" in stu_ids
        assert "DEMO-STU-033" in stu_ids

        for c in corrections:
            assert len(c.reason) > 10
            assert c.changed_by is not None

def test_leave_applications_and_documents(seeded_app):
    """Verifies leave applications, attachments, and reviewer remarks."""
    with seeded_app.app_context():
        apps = LeaveApplication.query.filter(
            LeaveApplication.reference_no.startswith("DEMO-")
        ).all()
        assert len(apps) == 6

        statuses = {a.status for a in apps}
        assert "APPROVED" in statuses
        assert "PENDING" in statuses
        assert "REJECTED" in statuses

        for a in apps:
            if a.status in ("APPROVED", "REJECTED"):
                assert a.reviewer is not None
                assert a.reviewed_at is not None
                assert len(a.review_remarks) > 0
            if a.attachment_filename:
                doc_path = seeded_app.document_service.get_document_path(a.attachment_filename)
                assert doc_path is not None
                assert doc_path.exists()
                # Verify magic bytes %PDF
                with open(doc_path, "rb") as f:
                    content = f.read(4)
                    assert content == b"%PDF"

def test_hod_defaulter_snapshots_and_exemptions(seeded_app):
    """Verifies published snapshots, snapshot items, and exemption audit logs."""
    with seeded_app.app_context():
        snapshots = DefaulterSnapshot.query.filter(
            DefaulterSnapshot.title.startswith("[DEMO]")
        ).all()
        assert len(snapshots) == 2

        for snap in snapshots:
            assert snap.total_students == 50
            assert snap.defaulter_count > 0
            assert len(snap.items) > 0

        exemptions = ExemptionAuditLog.query.filter(
            ExemptionAuditLog.student_id.startswith("DEMO-")
        ).all()
        assert len(exemptions) == 2
        actions = {e.action for e in exemptions}
        assert "GRANT" in actions
        assert "REVOKE" in actions

def test_attendance_recovery_calculator_integration(seeded_app):
    """Verifies that the recovery calculator produces accurate mathematical results."""
    with seeded_app.app_context():
        # Find an assignment that has ended lectures
        asgn = TeacherAssignment.query.filter(
            TeacherAssignment.lectures.any(LectureSession.status == "ENDED")
        ).first()
        assert asgn is not None
        conducted = LectureSession.query.filter_by(teacher_assignment_id=asgn.id, status="ENDED").count()
        assert conducted > 0

        # High achiever (Roll 10)
        st_high = Student.query.filter_by(roll_number=10).first()
        attended_high = (
            Attendance.query
            .join(LectureSession)
            .filter(
                Attendance.student_id == st_high.student_id,
                LectureSession.teacher_assignment_id == asgn.id,
                Attendance.status.in_(["PRESENT", "LATE"])
            )
            .count()
        )
        plan_high = AttendanceCalculator.calculate_recovery_plan(attended_high, conducted, target_percent=75.0)
        assert plan_high["already_qualified"] is True
        assert plan_high["consecutive_lectures_needed"] == 0

        # Severe Defaulter (Roll 49 - 25% target attendance)
        st_def = Student.query.filter_by(roll_number=49).first()
        attended_def = (
            Attendance.query
            .join(LectureSession)
            .filter(
                Attendance.student_id == st_def.student_id,
                LectureSession.teacher_assignment_id == asgn.id,
                Attendance.status.in_(["PRESENT", "LATE"])
            )
            .count()
        )
        plan_def = AttendanceCalculator.calculate_recovery_plan(
            attended_def,
            conducted,
            target_percent=75.0,
            future_scheduled_lectures=10
        )
        assert plan_def["already_qualified"] is False
        assert plan_def["consecutive_lectures_needed"] > 0


def test_seeder_clean_and_idempotency(seeded_app):
    """Verifies that re-seeding produces 0 new records and clean_demo_data removes all synthetic records."""
    with seeded_app.app_context():
        # 1. Re-seeding must add 0 records
        res2 = seed_demo_dataset(app_instance=seeded_app, dry_run=False, seed=42)
        assert res2["synthetic_students_created"] == 0
        assert res2["attendances_created"] == 0
        assert res2["lectures_created"] == 0
        assert res2["snapshots_created"] == 0

        # 2. Clean demo data must purge only DEMO- records
        clean_demo_data(app=seeded_app)

        remaining_students = Student.query.all()
        assert len(remaining_students) == 4
        assert {s.student_id for s in remaining_students} == {"STU-101", "STU-102", "STU-103", "STU-104"}

        remaining_lectures = LectureSession.query.filter(LectureSession.session_token.startswith("DEMO-")).count()
        assert remaining_lectures == 0

        remaining_attendances = Attendance.query.filter(Attendance.student_id.startswith("DEMO-")).count()
        assert remaining_attendances == 0
