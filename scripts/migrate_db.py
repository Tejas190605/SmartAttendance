"""Database Migration and Seeding Script for Smart Attendance System Upgrade.

Safely adds new columns to existing students and attendances tables,
creates new tables for roles, classes, subjects, lectures, and policies,
and ensures existing student records and attendance history remain 100% intact.
"""
import os
import sys
import sqlite3
from pathlib import Path

# Add project root to path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app import create_app
from app.database import db
from app.models import (
    User, AcademicClass, Subject, TeacherAssignment, Student,
    Attendance, LectureSession, HODPolicy
)

def run_migration():
    print("[MIGRATION] Starting safe database schema migration...")
    app = create_app(test_config={"ARDUINO_ENABLED": False})
    db_path = Path(app.instance_path, "smart_attendance.db").resolve()
    print(f"[MIGRATION] Target database: {db_path}")

    if not db_path.exists():
        print(f"[MIGRATION] Database not found at {db_path}, creating fresh...")
        with app.app_context():
            db.create_all()
        print("[MIGRATION] Fresh database created.")
        return

    # Direct SQLite ALTER TABLE migrations for existing tables
    conn = sqlite3.connect(str(db_path))
    cursor = conn.cursor()

    # 1. Check existing columns in 'students'
    cursor.execute("PRAGMA table_info(students);")
    student_cols = [c[1] for c in cursor.fetchall()]

    new_student_cols = [
        ("roll_number", "INTEGER"),
        ("class_id", "INTEGER"),
        ("user_id", "INTEGER")
    ]
    for col_name, col_type in new_student_cols:
        if col_name not in student_cols:
            print(f"[MIGRATION] Adding column '{col_name}' ({col_type}) to 'students' table...")
            cursor.execute(f"ALTER TABLE students ADD COLUMN {col_name} {col_type};")

    # 2. Check existing columns in 'attendances'
    cursor.execute("PRAGMA table_info(attendances);")
    attendance_cols = [c[1] for c in cursor.fetchall()]

    new_attendance_cols = [
        ("lecture_id", "INTEGER"),
        ("is_late", "BOOLEAN DEFAULT 0"),
        ("marked_at", "DATETIME"),
        ("verified_by_user_id", "INTEGER")
    ]
    for col_name, col_type in new_attendance_cols:
        if col_name not in attendance_cols:
            print(f"[MIGRATION] Adding column '{col_name}' ({col_type}) to 'attendances' table...")
            cursor.execute(f"ALTER TABLE attendances ADD COLUMN {col_name} {col_type};")

    conn.commit()
    conn.close()
    print("[MIGRATION] Table alters committed successfully.")

    # 3. Create any new tables using SQLAlchemy create_all()
    with app.app_context():
        db.create_all()
        print("[MIGRATION] All new tables created.")

        # 4. Seed baseline academic structure if empty
        dept = "Computer Science"
        default_class = AcademicClass.query.filter_by(name="BE-CS-A").first()
        if not default_class:
            print("[MIGRATION] Creating default academic class 'BE-CS-A'...")
            default_class = AcademicClass(
                name="BE-CS-A",
                department=dept,
                academic_year="2026-2027",
                semester=6,
                division="A"
            )
            db.session.add(default_class)
            db.session.commit()

        # Seed subjects
        default_subjects = [
            ("CS301", "Database Management Systems", 6),
            ("CS302", "Computer Networks", 6),
            ("CS303", "Operating Systems", 6),
            ("CS304", "Software Engineering", 6)
        ]
        for code, name, sem in default_subjects:
            subj = Subject.query.filter_by(code=code).first()
            if not subj:
                print(f"[MIGRATION] Creating default subject '{code} - {name}'...")
                subj = Subject(code=code, name=name, department=dept, semester=sem)
                db.session.add(subj)
        db.session.commit()

        # Seed default HOD policy
        hod_policy = HODPolicy.query.filter_by(department=dept).first()
        if not hod_policy:
            print(f"[MIGRATION] Initializing HOD policy for '{dept}' (75% min threshold)...")
            hod_policy = HODPolicy(
                department=dept,
                min_attendance_percent=75.0,
                at_risk_threshold_percent=80.0,
                exemption_mode="EXCLUDE_FROM_TOTAL",
                defaulter_deadline="2026-11-15"
            )
            db.session.add(hod_policy)
            db.session.commit()

        # Link existing unassigned students to BE-CS-A with sequential roll numbers
        unassigned_students = Student.query.filter(
            (Student.class_id == None) | (Student.roll_number == None)
        ).order_by(Student.id.asc()).all()

        roll = 1
        for s in unassigned_students:
            s.class_id = default_class.id
            if s.roll_number is None:
                s.roll_number = roll
                roll += 1
            print(f"[MIGRATION] Enrolled student {s.name} ({s.student_id}) into {default_class.name} as Roll #{s.roll_number}")
        db.session.commit()

    print("[MIGRATION] Migration and baseline seeding completed successfully!")

if __name__ == "__main__":
    run_migration()
