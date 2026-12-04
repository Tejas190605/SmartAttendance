"""Authentication and Role-Based Authorization Module.

Provides:
- Secure login and logout
- Server-side session management
- Decorators: @login_required, @role_required('HOD', 'TEACHER', 'STUDENT')
- Context helpers for templates
"""
from functools import wraps
from flask import (
    Blueprint, render_template, request, redirect, url_for, flash,
    session, g, abort, current_app
)
from app.database import db
from app.models import User, Student

auth_bp = Blueprint("auth", __name__)

def get_current_user():
    """Retrieves currently authenticated User from server-side session."""
    user_id = session.get("user_id")
    if not user_id:
        return None
    if not hasattr(g, "_current_user") or g._current_user is None or g._current_user.id != user_id:
        g._current_user = db.session.get(User, user_id)
    return g._current_user

def login_required(f):
    """Decorator ensuring that user is authenticated."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        user = get_current_user()
        if not user or not user.is_active:
            session.clear()
            flash("Please sign in to access this page.", "warning")
            return redirect(url_for("auth.login", next=request.path))
        return f(*args, **kwargs)
    return decorated_function

def role_required(*allowed_roles):
    """Decorator enforcing strict role-based access control.
    
    A user with a different role is strictly forbidden from accessing the route.
    """
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            user = get_current_user()
            if not user or not user.is_active:
                session.clear()
                flash("Please sign in to access this resource.", "warning")
                return redirect(url_for("auth.login", next=request.path))

            if user.role not in allowed_roles:
                current_app.logger.warning(
                    f"Access Denied: User '{user.username}' ({user.role}) attempted accessing '{request.path}' restricted to {allowed_roles}."
                )
                abort(403)

            return f(*args, **kwargs)
        return decorated_function
    return decorator

def get_portal_redirect(role: str) -> str:
    """Returns portal home route for a given user role."""
    if role == "HOD":
        return url_for("hod.dashboard")
    elif role == "TEACHER":
        return url_for("teacher.dashboard")
    elif role == "STUDENT":
        return url_for("student.dashboard")
    return url_for("auth.login")

@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """Unified login for Teachers, HODs, and Students."""
    user = get_current_user()
    switch = request.args.get("switch")
    if request.method == "GET" and user and user.is_active and not switch:
        return redirect(get_portal_redirect(user.role))

    # Check if any HOD exists in the database
    hod_exists = User.query.filter_by(role="HOD").first() is not None

    if request.method == "POST":
        identifier = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        remember = bool(request.form.get("remember"))

        if not identifier or not password:
            flash("Please enter both username/email and password.", "danger")
            return render_template("auth/login.html", hod_exists=hod_exists)

        # Allow sign in by username, email, or student ID (case-insensitive, hyphen/underscore tolerant)
        ident_lower = identifier.lower()
        ident_alt = ident_lower.replace("-", "_")
        authenticated_user = User.query.filter(
            (db.func.lower(User.username) == ident_lower) |
            (db.func.lower(User.username) == ident_alt) |
            (db.func.lower(User.email) == ident_lower)
        ).first()

        # If not matched directly on User, attempt lookup via Student ID
        if not authenticated_user:
            student_match = Student.query.filter(
                (db.func.lower(Student.student_id) == ident_lower) |
                (db.func.lower(Student.student_id) == ident_lower.replace("_", "-")) |
                (db.func.lower(Student.student_id) == ident_alt)
            ).first()
            if student_match and student_match.user_id:
                authenticated_user = db.session.get(User, student_match.user_id)

        if not authenticated_user or not authenticated_user.check_password(password):
            current_app.logger.warning(f"Failed login attempt for identifier '{identifier}'.")
            flash("Invalid credentials. Please verify your username and password.", "danger")
            return render_template("auth/login.html", hod_exists=hod_exists)

        if not authenticated_user.is_active:
            flash("Your account is currently disabled. Please contact the administrator.", "danger")
            return render_template("auth/login.html", hod_exists=hod_exists)

        # Regenerate session to protect against session fixation
        session.clear()
        session["user_id"] = authenticated_user.id
        session["username"] = authenticated_user.username
        session["name"] = authenticated_user.name
        session["role"] = authenticated_user.role
        session["department"] = authenticated_user.department
        session.permanent = remember

        flash(f"Welcome back, {authenticated_user.name}!", "success")
        next_url = request.args.get("next")
        if next_url and next_url.startswith("/"):
            return redirect(next_url)
        return redirect(get_portal_redirect(authenticated_user.role))

    return render_template("auth/login.html", hod_exists=hod_exists)

@auth_bp.route("/logout")
def logout():
    """Clears user session and logs out."""
    user = get_current_user()
    username = user.username if user else "user"
    session.clear()
    flash(f"You have been successfully signed out.", "info")
    return redirect(url_for("auth.login"))

@auth_bp.route("/profile")
@login_required
def profile():
    """Shows current user's profile and assigned role details."""
    user = get_current_user()
    return render_template("auth/profile.html", user=user)

@auth_bp.route("/switch-role/<role>")
@auth_bp.route("/auth/switch-role/<role>")
def switch_role(role):
    """Demo helper: instantly switches active session between HOD, TEACHER, and STUDENT."""
    if not current_app.config.get("ENABLE_DEMO_ROLE_SWITCH", False):
        return ("Not Found", 404)
    role_upper = role.upper()
    target_user = None

    if role_upper == "HOD":
        target_user = User.query.filter_by(role="HOD").first()
    elif role_upper == "TEACHER":
        target_user = User.query.filter_by(role="TEACHER", username="demo_prof_deshmukh").first()
        if not target_user:
            target_user = User.query.filter_by(role="TEACHER").first()
    elif role_upper == "STUDENT":
        target_user = User.query.filter_by(role="STUDENT", username="demo_stu_010").first()
        if not target_user:
            target_user = User.query.filter_by(role="STUDENT").first()

    if target_user:
        session.clear()
        session["user_id"] = target_user.id
        session["username"] = target_user.username
        session["name"] = target_user.name
        session["role"] = target_user.role
        session["department"] = target_user.department
        flash(f"Switched session to {target_user.role} portal: {target_user.name} ({target_user.username}).", "success")
        return redirect(get_portal_redirect(target_user.role))

    flash(f"Account for role '{role}' could not be located.", "warning")
    return redirect(url_for("auth.login"))


@auth_bp.route("/demo/<role>")
def demo_portal(role):
    """Safe cloud demonstration entrypoint for synthetic Student or Teacher portal (never HOD)."""
    role_upper = role.upper()
    if role_upper not in ("STUDENT", "TEACHER"):
        return ("Forbidden", 403)

    from app.database import db
    from app.models import AcademicClass, Subject, TeacherAssignment, Student

    dept = "Computer Science"
    academic_class = AcademicClass.query.filter_by(name="BE-CS-A").first()
    if not academic_class:
        academic_class = AcademicClass(
            name="BE-CS-A", department=dept, academic_year="2026-2027", semester=6, division="A"
        )
        db.session.add(academic_class)
        db.session.flush()

    subj = Subject.query.filter_by(code="CS301").first()
    if not subj:
        subj = Subject(code="CS301", name="Software Engineering", department=dept, semester=6)
        db.session.add(subj)
        db.session.flush()

    if not Student.query.filter_by(student_id="STU-101").first():
        db.session.add(
            Student(
                student_id="STU-101",
                name="Aarav Kulkarni (Synthetic)",
                department=dept,
                roll_number=101,
                class_id=academic_class.id,
            )
        )
        db.session.commit()

    from scripts.seed_demo_accounts import seed_accounts
    seed_accounts()
    from app.demo_seed import seed_rich_demo_dataset
    seed_rich_demo_dataset()

    target_user = (
        User.query.filter_by(role="TEACHER", username="prof_patil").first()
        or User.query.filter_by(role="TEACHER").first()
        if role_upper == "TEACHER"
        else User.query.filter_by(role="STUDENT", username="stu_101").first()
        or User.query.filter_by(role="STUDENT").first()
    )
    if not target_user:
        flash("Demo account could not be initialized.", "warning")
        return redirect(url_for("auth.login"))

    session.clear()
    session["user_id"] = target_user.id
    session["username"] = target_user.username
    session["name"] = target_user.name
    session["role"] = target_user.role
    session["department"] = target_user.department
    flash(f"Cloud Demo Session active: {target_user.name} ({target_user.role}).", "success")
    return redirect(get_portal_redirect(target_user.role))


@auth_bp.route("/demo/scenarios")
def demo_scenarios():
    """Return 25 synthetic attendance scenarios and summary counts for portfolio verification."""
    from flask import jsonify
    from app.demo_seed import ATTENDANCE_SCENARIOS, seed_rich_demo_dataset
    from app.models import Student, LectureSession, Attendance
    seed_rich_demo_dataset()
    return jsonify({
        "scenarios_count": len(ATTENDANCE_SCENARIOS),
        "students_count": Student.query.count(),
        "lectures_count": LectureSession.query.count(),
        "attendance_events_count": Attendance.query.count(),
        "arduino_enabled": bool(current_app.config.get("ARDUINO_ENABLED", False)),
        "scenarios": ATTENDANCE_SCENARIOS,
    })

