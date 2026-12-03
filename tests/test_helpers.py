"""Shared test helper functions, factories, and fixtures for comprehensive QA."""
from datetime import datetime, timezone, timedelta, date
from werkzeug.security import generate_password_hash
from app.database import db
from app.models import (
    User, AcademicClass, Subject, TeacherAssignment, Student,
    Attendance, LectureSession, AttendanceCorrectionAudit,
    LeaveApplication, HODPolicy, DefaulterSnapshot, DefaulterSnapshotItem,
    ExemptionAuditLog
)

def setup_complete_test_environment(app):
    """Sets up an isolated, rich synthetic hierarchy in the in-memory SQLite database."""
    with app.app_context():
        # Clear any existing tables in memory
        db.drop_all()
        db.create_all()

        dept = "Computer Science"

        # 1. HOD User & Policy
        hod_user = User(
            username="hod_cs",
            name="Dr. Arvind Sharma",
            email="hod.cs@college.edu",
            role="HOD",
            department=dept
        )
        hod_user.set_password("HodPass123!")
        db.session.add(hod_user)
        db.session.flush()

        policy = HODPolicy(
            department=dept,
            min_attendance_percent=75.0,
            at_risk_threshold_percent=80.0,
            exemption_mode="EXCLUDE_FROM_TOTAL",
            defaulter_deadline="2026-11-15",
            updated_by_id=hod_user.id
        )
        db.session.add(policy)

        # 2. Teachers
        teacher1 = User(
            username="demo_prof_deshmukh",
            name="Prof. Rajesh Deshmukh",
            email="r.deshmukh@college.edu",
            role="TEACHER",
            department=dept
        )
        teacher1.set_password("TeacherPass123!")

        teacher2 = User(
            username="demo_prof_sharma",
            name="Prof. Neha Sharma",
            email="n.sharma@college.edu",
            role="TEACHER",
            department=dept
        )
        teacher2.set_password("TeacherPass123!")
        db.session.add_all([teacher1, teacher2])
        db.session.flush()

        # 3. Academic Classes
        cls_cs = AcademicClass(
            name="BE-CS-A",
            department=dept,
            academic_year="2026-2027",
            semester="Semester 6",
            division="A"
        )
        cls_it = AcademicClass(
            name="BE-IT-A",
            department="Information Technology",
            academic_year="2026-2027",
            semester="Semester 6",
            division="A"
        )
        db.session.add_all([cls_cs, cls_it])
        db.session.flush()

        # 4. Subjects
        sub1 = Subject(code="CS301", name="Database Management Systems", department=dept, semester=6)
        sub2 = Subject(code="CS302", name="Computer Networks", department=dept, semester=6)
        db.session.add_all([sub1, sub2])
        db.session.flush()

        # 5. Teacher Assignments
        asgn1 = TeacherAssignment(teacher_id=teacher1.id, subject_id=sub1.id, class_id=cls_cs.id)
        asgn2 = TeacherAssignment(teacher_id=teacher2.id, subject_id=sub2.id, class_id=cls_cs.id)
        db.session.add_all([asgn1, asgn2])
        db.session.flush()

        # 6. Students (3 students for BE-CS-A, 1 for BE-IT-A)
        # Student 1: Good attendance
        u1 = User(username="stu_101", name="Tejas Patel", email="stu101@college.edu", role="STUDENT", department=dept)
        u1.set_password("StudentPass123!")
        db.session.add(u1)
        db.session.flush()
        s1 = Student(student_id="STU-101", name="Tejas Patel", department=dept, roll_number=1, class_id=cls_cs.id, user_id=u1.id)

        # Student 2: At-risk / Defaulter
        u2 = User(username="demo_stu_048", name="Alisha Merchant", email="stu048@college.edu", role="STUDENT", department=dept)
        u2.set_password("StudentPass123!")
        db.session.add(u2)
        db.session.flush()
        s2 = Student(student_id="DEMO-STU-048", name="Alisha Merchant", department=dept, roll_number=48, class_id=cls_cs.id, user_id=u2.id)

        # Student 3: Medical leave applicant
        u3 = User(username="demo_stu_031", name="Pranav Kulkarni", email="stu031@college.edu", role="STUDENT", department=dept)
        u3.set_password("StudentPass123!")
        db.session.add(u3)
        db.session.flush()
        s3 = Student(student_id="DEMO-STU-031", name="Pranav Kulkarni", department=dept, roll_number=31, class_id=cls_cs.id, user_id=u3.id)

        # Student 4: Wrong class student (IT)
        u4 = User(username="stu_it_99", name="IT Student", email="it99@college.edu", role="STUDENT", department="Information Technology")
        u4.set_password("StudentPass123!")
        db.session.add(u4)
        db.session.flush()
        s4 = Student(student_id="IT-999", name="IT Student", department="Information Technology", roll_number=99, class_id=cls_it.id, user_id=u4.id)

        db.session.add_all([s1, s2, s3, s4])
        db.session.commit()

        # 7. Past ended lectures & attendances
        now = datetime.now(timezone.utc)
        for i in range(10):
            lec_time = now - timedelta(days=10 - i)
            lec = LectureSession(
                session_token=f"PAST-LEC-{i:03d}",
                teacher_assignment_id=asgn1.id,
                start_time=lec_time,
                end_time=lec_time + timedelta(hours=1),
                status="ENDED",
                attendance_status="CLOSED",
                attendance_duration_minutes=10,
                late_threshold_minutes=10,
                topic=f"Lecture {i+1} on Relational Algebra"
            )
            db.session.add(lec)
            db.session.flush()

            # s1 attended all 10
            att1 = Attendance(
                student_id=s1.student_id,
                attendance_date=lec_time.strftime("%Y-%m-%d"),
                timestamp=lec_time + timedelta(minutes=2),
                status="PRESENT",
                source="QR_SCAN",
                lecture_id=lec.id,
                is_late=False
            )
            db.session.add(att1)

            # s2 attended only 4 out of 10
            if i < 4:
                att2 = Attendance(
                    student_id=s2.student_id,
                    attendance_date=lec_time.strftime("%Y-%m-%d"),
                    timestamp=lec_time + timedelta(minutes=3),
                    status="PRESENT",
                    source="QR_SCAN",
                    lecture_id=lec.id,
                    is_late=False
                )
                db.session.add(att2)

            # s3 attended 5 out of 10
            if i < 5:
                att3 = Attendance(
                    student_id=s3.student_id,
                    attendance_date=lec_time.strftime("%Y-%m-%d"),
                    timestamp=lec_time + timedelta(minutes=4),
                    status="PRESENT",
                    source="QR_SCAN",
                    lecture_id=lec.id,
                    is_late=False
                )
                db.session.add(att3)

        # 8. Sample Leave Application
        leave_app = LeaveApplication(
            reference_no="MED-2026-0001",
            student_id=s3.student_id,
            category="MEDICAL",
            start_date=(now - timedelta(days=5)).strftime("%Y-%m-%d"),
            end_date=(now - timedelta(days=2)).strftime("%Y-%m-%d"),
            reason="Hospitalization due to viral dengue fever.",
            status="PENDING",
            created_at=now - timedelta(days=5)
        )
        db.session.add(leave_app)

        # 9. Sample Defaulter Snapshot
        snap = DefaulterSnapshot(
            department=dept,
            title="Mid-Term Defaulter Notice (Synthetic)",
            policy_summary="Min: 75.0%, Deadline: 2026-11-15",
            total_students=3,
            defaulter_count=2,
            at_risk_count=0,
            published_by_id=hod_user.id,
            published_at=now - timedelta(days=2)
        )
        db.session.add(snap)
        db.session.flush()

        item1 = DefaulterSnapshotItem(
            snapshot_id=snap.id,
            student_id=s2.student_id,
            student_name=s2.name,
            roll_number=s2.roll_number,
            class_name=cls_cs.name,
            subject_code=sub1.code,
            attendance_percentage=40.0,
            attended_lectures=4,
            total_lectures=10,
            exempted_lectures=0,
            is_defaulter=True,
            is_at_risk=False,
            remarks="Critical Defaulter"
        )
        db.session.add(item1)
        db.session.commit()

        return {
            "hod_username": hod_user.username,
            "teacher1_username": teacher1.username,
            "teacher2_username": teacher2.username,
            "student1_username": u1.username,
            "student2_username": u2.username,
            "student3_username": u3.username,
            "student1_id": s1.student_id,
            "student2_id": s2.student_id,
            "student3_id": s3.student_id,
            "student_it_id": s4.student_id,
            "class_cs_id": cls_cs.id,
            "class_it_id": cls_it.id,
            "subject1_id": sub1.id,
            "subject2_id": sub2.id,
            "assignment1_id": asgn1.id,
            "assignment2_id": asgn2.id,
            "leave_app_id": leave_app.id,
            "snapshot_id": snap.id
        }

def login(client, username, password):
    """Performs HTTP login on test client."""
    client.get("/logout")
    return client.post("/login", data={
        "username": username,
        "password": password
    }, follow_redirects=True)
