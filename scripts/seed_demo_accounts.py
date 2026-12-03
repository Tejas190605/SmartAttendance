"""Seed script creating demonstration accounts for Teacher, HOD, and Students.

Allows immediate testing of all 3 portals without deleting existing data.
"""
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app import create_app
from app.database import db
from app.models import (
    User, AcademicClass, Subject, TeacherAssignment, Student,
    HODPolicy
)

def seed_accounts():
    app = create_app(test_config={"ARDUINO_ENABLED": False})
    with app.app_context():
        print("[SEED] Creating demonstration portal accounts...")
        dept = "Computer Science"

        # 1. HOD Account
        hod = User.query.filter_by(username="hod_cs").first()
        if not hod:
            hod = User(
                username="hod_cs",
                name="Dr. Arvind Sharma",
                email="hod.cs@college.edu",
                department=dept,
                role="HOD",
                is_active=True
            )
            hod.set_password("HodPass123!")
            db.session.add(hod)
            print("[SEED] Created HOD account: hod_cs / HodPass123!")
        else:
            print("[SEED] HOD account hod_cs already exists.")

        # Ensure HOD Policy
        policy = HODPolicy.query.filter_by(department=dept).first()
        if not policy:
            policy = HODPolicy(
                department=dept,
                min_attendance_percent=75.0,
                at_risk_threshold_percent=80.0,
                exemption_mode="EXCLUDE_FROM_TOTAL",
                defaulter_deadline="2026-11-15"
            )
            db.session.add(policy)

        # 2. Teacher Account
        teacher = User.query.filter_by(username="prof_patil").first()
        if not teacher:
            teacher = User(
                username="prof_patil",
                name="Prof. S. Patil",
                email="s.patil@college.edu",
                department=dept,
                role="TEACHER",
                is_active=True
            )
            teacher.set_password("TeacherPass123!")
            db.session.add(teacher)
            db.session.flush()
            print("[SEED] Created Teacher account: prof_patil / TeacherPass123!")
        else:
            print("[SEED] Teacher account prof_patil already exists.")

        # Assign Teacher to Class BE-CS-A for CS301 and CS302
        academic_class = AcademicClass.query.filter_by(name="BE-CS-A").first()
        subj1 = Subject.query.filter_by(code="CS301").first()
        subj2 = Subject.query.filter_by(code="CS302").first()

        if academic_class and subj1:
            asgn1 = TeacherAssignment.query.filter_by(
                teacher_id=teacher.id,
                class_id=academic_class.id,
                subject_id=subj1.id
            ).first()
            if not asgn1:
                asgn1 = TeacherAssignment(
                    teacher_id=teacher.id,
                    class_id=academic_class.id,
                    subject_id=subj1.id
                )
                db.session.add(asgn1)
                print(f"[SEED] Assigned prof_patil to {academic_class.name} for {subj1.code}")

        if academic_class and subj2:
            asgn2 = TeacherAssignment.query.filter_by(
                teacher_id=teacher.id,
                class_id=academic_class.id,
                subject_id=subj2.id
            ).first()
            if not asgn2:
                asgn2 = TeacherAssignment(
                    teacher_id=teacher.id,
                    class_id=academic_class.id,
                    subject_id=subj2.id
                )
                db.session.add(asgn2)
                print(f"[SEED] Assigned prof_patil to {academic_class.name} for {subj2.code}")

        # 3. Student Accounts linked to existing registered students
        existing_students = Student.query.all()
        for s in existing_students:
            user_username = s.student_id.lower().replace("-", "_")
            st_user = User.query.filter_by(username=user_username).first()
            if not st_user:
                st_user = User(
                    username=user_username,
                    name=s.name,
                    email=f"{user_username}@student.college.edu",
                    department=s.department or dept,
                    role="STUDENT",
                    is_active=True
                )
                st_user.set_password("StudentPass123!")
                db.session.add(st_user)
                db.session.flush()
                s.user_id = st_user.id
                print(f"[SEED] Created Student user '{user_username}' (StudentPass123!) linked to {s.name} ({s.student_id})")
            else:
                s.user_id = st_user.id

        db.session.commit()
        print("[SEED] Demonstration accounts ready!")

if __name__ == "__main__":
    seed_accounts()
