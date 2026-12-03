"""Secure First HOD Bootstrap Script.

Provides a safe, documented, terminal-based way to create the initial
Head of Department (HOD) administrator account without insecure defaults.

Usage:
    python scripts/init_hod.py
    python scripts/init_hod.py --username hod_cs --name "Dr. Sharma" --email "hod.cs@college.edu" --department "Computer Science" --password "SecurePass123!"
"""
import sys
import getpass
import argparse
from pathlib import Path

# Add project root to path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app import create_app
from app.database import db
from app.models import User, HODPolicy

def main():
    parser = argparse.ArgumentParser(description="Create the initial HOD account securely.")
    parser.add_argument("--username", help="HOD username (e.g. hod_cs)")
    parser.add_argument("--name", help="HOD full name (e.g. Dr. A. Sharma)")
    parser.add_argument("--email", help="HOD email (e.g. hod.cs@college.edu)")
    parser.add_argument("--department", help="Department name (default: Computer Science)", default="Computer Science")
    parser.add_argument("--password", help="HOD account password (min 8 characters)")

    args = parser.parse_args()

    print("=" * 65)
    print(" SMART ATTENDANCE - INITIAL HOD ACCOUNT CREATION")
    print("=" * 65)

    username = args.username
    if not username:
        username = input("Enter HOD Username (e.g. hod_cs): ").strip()
    if not username:
        print("[ERROR] Username cannot be empty.")
        sys.exit(1)

    name = args.name
    if not name:
        name = input("Enter HOD Full Name: ").strip()
    if not name:
        print("[ERROR] Full name cannot be empty.")
        sys.exit(1)

    email = args.email
    if not email:
        email = input("Enter HOD Official Email: ").strip()
    if not email or "@" not in email:
        print("[ERROR] A valid email address is required.")
        sys.exit(1)

    department = args.department or "Computer Science"

    password = args.password
    if not password:
        password = getpass.getpass("Enter Secure Password (min 8 characters): ")
        confirm_password = getpass.getpass("Confirm Secure Password: ")
        if password != confirm_password:
            print("[ERROR] Passwords do not match.")
            sys.exit(1)

    if len(password) < 8:
        print("[ERROR] Password must be at least 8 characters long.")
        sys.exit(1)

    app = create_app(test_config={"ARDUINO_ENABLED": False})
    with app.app_context():
        # Check if username or email already exists
        existing_username = User.query.filter_by(username=username).first()
        if existing_username:
            print(f"[ERROR] User with username '{username}' already exists.")
            sys.exit(1)

        existing_email = User.query.filter_by(email=email).first()
        if existing_email:
            print(f"[ERROR] User with email '{email}' already exists.")
            sys.exit(1)

        hod_user = User(
            username=username,
            name=name,
            email=email,
            department=department,
            role="HOD",
            is_active=True
        )
        hod_user.set_password(password)
        db.session.add(hod_user)

        # Ensure HOD policy exists for this department
        policy = HODPolicy.query.filter_by(department=department).first()
        if not policy:
            policy = HODPolicy(
                department=department,
                min_attendance_percent=75.0,
                at_risk_threshold_percent=80.0,
                exemption_mode="EXCLUDE_FROM_TOTAL",
                defaulter_deadline="2026-11-15"
            )
            db.session.add(policy)

        db.session.commit()

        print("-" * 65)
        print(f" [SUCCESS] HOD account created successfully!")
        print(f"   Username:   {hod_user.username}")
        print(f"   Name:       {hod_user.name}")
        print(f"   Email:      {hod_user.email}")
        print(f"   Department: {hod_user.department}")
        print(f"   Role:       {hod_user.role}")
        print("-" * 65)
        print(" You can now sign in at: https://localhost:5000/login")
        print("=" * 65)

if __name__ == "__main__":
    main()
