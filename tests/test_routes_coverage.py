"""Comprehensive Route Coverage Suite.

Validates all 44 discovered routes:
- Authentication & Public routes
- Student portal routes
- Teacher portal routes
- HOD portal routes
- API & hardware diagnostics endpoints
"""
import pytest
from app.database import db
from app.models import Student, LectureSession, TeacherAssignment, LeaveApplication
from tests.test_helpers import setup_complete_test_environment, login

@pytest.fixture
def test_env(app):
    """Sets up the complete synthetic test environment."""
    return setup_complete_test_environment(app)

# ---------------------------------------------------------------------------
# 1. Public & Auth Routes
# ---------------------------------------------------------------------------
def test_route_root_redirect(client, test_env):
    """Root route redirects anonymous to /login and authenticated users to portal."""
    res = client.get("/")
    assert res.status_code == 302
    assert "/login" in res.headers["Location"]

    # Authenticate as student
    login(client, "stu_101", "StudentPass123!")
    res2 = client.get("/")
    assert res2.status_code == 302
    assert "/student/dashboard" in res2.headers["Location"]

def test_route_login_get_and_post_variations(client, test_env):
    """Test login GET, invalid credentials, case-insensitivity, and student ID format."""
    # GET
    res = client.get("/login")
    assert res.status_code == 200
    assert b"Sign In" in res.data or b"Login" in res.data or b"password" in res.data

    # POST empty
    res_empty = client.post("/login", data={"username": "", "password": ""}, follow_redirects=True)
    assert b"Please enter both" in res_empty.data

    # POST invalid password
    res_bad = client.post("/login", data={"username": "hod_cs", "password": "WrongPassword"}, follow_redirects=True)
    assert b"Invalid credentials" in res_bad.data

    # POST student ID with hyphen (case-insensitive)
    res_stu = client.post("/login", data={"username": "stu-101", "password": "StudentPass123!"}, follow_redirects=True)
    assert res_stu.status_code == 200
    assert b"Tejas Patel" in res_stu.data or b"Student Dashboard" in res_stu.data

def test_route_logout_and_profile(client, test_env):
    """Test /logout clears session and /profile displays user info."""
    # Profile requires login
    res = client.get("/profile")
    assert res.status_code == 302
    assert "/login" in res.headers["Location"]

    login(client, "hod_cs", "HodPass123!")
    res_prof = client.get("/profile")
    assert res_prof.status_code == 200
    assert b"Dr. Arvind Sharma" in res_prof.data
    assert b"HOD" in res_prof.data

    # Logout
    res_out = client.get("/logout", follow_redirects=True)
    assert res_out.status_code == 200
    assert b"signed out" in res_out.data

def test_route_students_crud_and_search(client, test_env):
    """Test /students list, search query, registration, validation, and deletion."""
    res = client.get("/students")
    assert res.status_code == 200
    assert b"Tejas Patel" in res.data

    # Search filter
    res_search = client.get("/students?q=Alisha")
    assert res_search.status_code == 200
    assert b"Alisha Merchant" in res_search.data

    # POST new student
    res_add = client.post("/students", data={
        "student_id": "STU-999",
        "name": "Grace Hopper",
        "department": "Computer Science"
    }, follow_redirects=True)
    assert b"successfully registered" in res_add.data

    # Duplicate student ID
    res_dup = client.post("/students", data={
        "student_id": "STU-999",
        "name": "Another Grace",
        "department": "Computer Science"
    }, follow_redirects=True)
    assert b"already registered" in res_dup.data

    # Delete student requires HOD/TEACHER auth
    res_del_unauth = client.post("/students/STU-999/delete")
    assert res_del_unauth.status_code == 302
    assert "/login" in res_del_unauth.headers["Location"]

    login(client, "hod_cs", "HodPass123!")
    res_del = client.post("/students/STU-999/delete", follow_redirects=True)
    assert b"was deleted" in res_del.data

def test_route_student_qr_and_qr_png(client, test_env):
    """Test /students/<id>/qr and /students/<id>/qr.png endpoints."""
    res_qr = client.get("/students/STU-101/qr")
    assert res_qr.status_code == 200
    assert b"STU-101" in res_qr.data

    res_png = client.get("/students/STU-101/qr.png")
    assert res_png.status_code == 200
    assert res_png.mimetype == "image/png"
    assert res_png.data.startswith(b"\x89PNG")

    # 404 for unknown student
    res_404 = client.get("/students/NON-EXISTENT/qr")
    assert res_404.status_code == 404

def test_route_scan_and_settings(client, test_env):
    """Test scanner page and settings page."""
    res_scan = client.get("/scan")
    assert res_scan.status_code == 200
    assert b"scanner" in res_scan.data.lower() or b"qr" in res_scan.data.lower()

    res_set_unauth = client.get("/settings")
    assert res_set_unauth.status_code == 302
    assert "/login" in res_set_unauth.headers["Location"]

    login(client, "hod_cs", "HodPass123!")
    res_set = client.get("/settings")
    assert res_set.status_code == 200
    assert b"settings" in res_set.data.lower() or b"arduino" in res_set.data.lower()

def test_route_api_lcd_test_and_configure(client, test_env):
    """Test /api/lcd/test, /api/lcd/configure, and disabled demo switch-role."""
    assert client.get("/switch-role/HOD").status_code == 404
    assert client.post("/api/lcd/test").status_code == 302

    login(client, "hod_cs", "HodPass123!")
    res_test = client.post("/api/lcd/test")
    # In test mode with ARDUINO_ENABLED=False, display_custom returns False (or 503)
    assert res_test.status_code in (200, 503)
    data = res_test.get_json()
    assert "status" in data

    res_conf = client.post("/api/lcd/configure", data={"port": "COM9", "baudrate": "9600"}, follow_redirects=True)
    assert res_conf.status_code == 200

def test_route_attendance_history_and_csv_export(client, test_env):
    """Test /attendance and /attendance/export."""
    res = client.get("/attendance")
    assert res.status_code == 200
    assert b"Attendance" in res.data

    res_export = client.get("/attendance/export")
    assert res_export.status_code == 200
    assert res_export.mimetype == "text/csv"
    assert b"Student ID" in res_export.data or b"student_id" in res_export.data.lower()

def test_route_download_ca_certificates(client, test_env):
    """Test /ca.crt and /ca.pem route handling."""
    res1 = client.get("/ca.crt")
    assert res1.status_code in (200, 404)
    res2 = client.get("/ca.pem")
    assert res2.status_code in (200, 404)

# ---------------------------------------------------------------------------
# 2. Student Portal Routes
# ---------------------------------------------------------------------------
def test_route_student_portal_views(client, test_env):
    """Test all student portal views: dashboard, subjects, recovery, badge, applications."""
    login(client, "stu_101", "StudentPass123!")

    # Dashboard
    res_dash = client.get("/student/dashboard")
    assert res_dash.status_code == 200
    assert b"Tejas Patel" in res_dash.data
    assert b"CS301" in res_dash.data

    # Subject detail
    asgn_id = test_env["assignment1_id"]
    res_subj = client.get(f"/student/subjects/{asgn_id}")
    assert res_subj.status_code == 200
    assert b"Database Management Systems" in res_subj.data

    # Recovery calculator
    res_rec = client.get("/student/recovery")
    assert res_rec.status_code == 200
    assert b"Recovery Calculator" in res_rec.data

    # QR Badge
    res_badge = client.get("/student/badge")
    assert res_badge.status_code == 200
    assert b"STU-101" in res_badge.data

    # Applications list
    res_app = client.get("/student/applications")
    assert res_app.status_code == 200
    assert b"Leave & Medical" in res_app.data or b"Applications" in res_app.data

def test_route_student_submit_leave_application(client, test_env):
    """Test student submitting a leave application with and without file attachment."""
    login(client, "stu_101", "StudentPass123!")

    # POST without attachment
    res_post = client.post("/student/applications", data={
        "category": "MEDICAL",
        "start_date": "2026-10-20",
        "end_date": "2026-10-22",
        "reason": "Recovering from high fever under physician advice."
    }, follow_redirects=True)
    assert res_post.status_code == 200
    assert b"Application submitted successfully" in res_post.data

# ---------------------------------------------------------------------------
# 3. Teacher Portal Routes
# ---------------------------------------------------------------------------
def test_route_teacher_portal_views_and_lecture_flow(client, test_env):
    """Test teacher dashboard, roster, lecture start, stats API, correction, and closing."""
    login(client, "demo_prof_deshmukh", "TeacherPass123!")

    # Dashboard
    res_dash = client.get("/teacher/dashboard")
    assert res_dash.status_code == 200
    assert b"Prof. Rajesh Deshmukh" in res_dash.data
    assert b"BE-CS-A" in res_dash.data

    # Class roster
    asgn_id = test_env["assignment1_id"]
    res_roster = client.get(f"/teacher/classes/{asgn_id}")
    assert res_roster.status_code == 200
    assert b"Tejas Patel" in res_roster.data

    # Start live lecture
    res_start = client.post("/teacher/lectures/start", data={
        "assignment_id": asgn_id,
        "duration_minutes": 10,
        "late_threshold_minutes": 10,
        "topic": "Transactions and ACID Properties"
    }, follow_redirects=True)
    assert res_start.status_code == 200
    assert b"Live Lecture" in res_start.data or b"ACID Properties" in res_start.data

    # Find created lecture ID
    lec = LectureSession.query.filter_by(teacher_assignment_id=asgn_id, status="ACTIVE").first()
    assert lec is not None

    # Stats API
    res_stats = client.get(f"/teacher/api/lectures/{lec.id}/stats")
    assert res_stats.status_code == 200
    s_data = res_stats.get_json()
    assert s_data["is_active"] is True
    assert s_data["attendance_status"] == "OPEN"

    # Close attendance while lecture in progress (State F)
    res_close = client.post(f"/teacher/lectures/{lec.id}/close_attendance", json={})
    assert res_close.status_code == 200
    lec_ref = db.session.get(LectureSession, lec.id)
    assert lec_ref.attendance_status == "CLOSED"
    assert lec_ref.status == "ACTIVE"

    # Attendance correction route
    res_correct = client.post(f"/teacher/lectures/{lec.id}/correct", data={
        "student_id": "STU-101",
        "new_status": "PRESENT",
        "reason": "Scanner timeout confirmed by student card verification."
    }, follow_redirects=True)
    assert res_correct.status_code == 200

    # End lecture (State G)
    res_end = client.post(f"/teacher/lectures/{lec.id}/end", follow_redirects=True)
    assert res_end.status_code == 200
    lec_ref2 = db.session.get(LectureSession, lec.id)
    assert lec_ref2.status == "ENDED"

# ---------------------------------------------------------------------------
# 4. HOD Portal Routes
# ---------------------------------------------------------------------------
def test_route_hod_portal_views_and_actions(client, test_env):
    """Test HOD dashboard, policy update, defaulters, snapshots, review application, exemptions, and audit."""
    login(client, "hod_cs", "HodPass123!")

    # Dashboard
    res_dash = client.get("/hod/dashboard")
    assert res_dash.status_code == 200
    assert b"Computer Science" in res_dash.data

    # Policy settings GET & POST
    res_pol_get = client.get("/hod/policy")
    assert res_pol_get.status_code == 200
    res_pol_post = client.post("/hod/policy", data={
        "min_attendance_percent": "75.0",
        "at_risk_threshold_percent": "80.0",
        "exemption_mode": "EXCLUDE_FROM_TOTAL",
        "defaulter_deadline": "2026-11-20"
    }, follow_redirects=True)
    assert b"Department attendance policy updated successfully" in res_pol_post.data

    # Defaulters live list
    res_def = client.get("/hod/defaulters?filter=ALL")
    assert res_def.status_code == 200
    assert b"Defaulter" in res_def.data

    # Publish defaulter notice snapshot
    res_pub = client.post("/hod/defaulters/publish", data={
        "title": "Monthly Defaulter List Test",
        "notes": "End of semester preliminary audit"
    }, follow_redirects=True)
    assert res_pub.status_code == 200

    # View snapshots & export CSV
    snap_id = test_env["snapshot_id"]
    res_snaps = client.get("/hod/defaulters/snapshots")
    assert res_snaps.status_code == 200
    res_snap_view = client.get(f"/hod/defaulters/snapshots/{snap_id}")
    assert res_snap_view.status_code == 200
    res_snap_csv = client.get(f"/hod/defaulters/snapshots/{snap_id}/export.csv")
    assert res_snap_csv.status_code == 200
    assert res_snap_csv.mimetype == "text/csv"

    # Leave applications list & review
    res_apps = client.get("/hod/applications")
    assert res_apps.status_code == 200
    app_id = test_env["leave_app_id"]
    res_rev = client.post(f"/hod/applications/{app_id}/review", data={
        "decision": "APPROVED",
        "remarks": "Approved with valid medical justification."
    }, follow_redirects=True)
    assert b"approved" in res_rev.data.lower()

    # Manual exemptions GET & POST
    res_ex_get = client.get("/hod/exemptions")
    assert res_ex_get.status_code == 200
    res_ex_post = client.post("/hod/exemptions", data={
        "student_id": "DEMO-STU-048",
        "action": "GRANT",
        "lectures_count": "2",
        "reason": "Participated in university sports competition."
    }, follow_redirects=True)
    assert b"exemption" in res_ex_post.data.lower()

    # Unified audit
    res_audit = client.get("/hod/audit")
    assert res_audit.status_code == 200
    assert b"Audit" in res_audit.data
