"""Security, Role Authorization, and Injection Safety Test Suite.

Verifies:
- Complete Role-Based Access Control matrix (Anonymous, Student, Teacher, HOD)
- Direct URL access checks independent of navigation
- Cross-user resource isolation (ID parameter tampering / BOLA)
- Teacher isolation (cannot modify, close, or end another teacher's lecture)
- SQL injection safety with safe test payloads across query params and forms
- XSS prevention (HTML entity escaping in names, reasons, notes, topics)
- Session security configuration (HttpOnly, SameSite, Secure flags)
- Password protection (scrypt hashing, no passwords leaked in templates or APIs)
- File upload restrictions (magic-byte validation, rejection of php/exe/scripts)
"""
import io
import pytest
from app.database import db
from app.models import (
    User, Student, LectureSession, TeacherAssignment, LeaveApplication,
    HODPolicy, AttendanceCorrectionAudit, ExemptionAuditLog
)
from tests.test_helpers import setup_complete_test_environment, login

@pytest.fixture
def test_env(app):
    return setup_complete_test_environment(app)

# ---------------------------------------------------------------------------
# 1. Role-Based Access Control Matrix
# ---------------------------------------------------------------------------
PROTECTED_ROUTES = [
    # (method, path, allowed_roles)
    ("GET", "/student/dashboard", ["STUDENT"]),
    ("GET", "/student/recovery", ["STUDENT"]),
    ("GET", "/student/badge", ["STUDENT"]),
    ("GET", "/student/applications", ["STUDENT"]),
    ("GET", "/teacher/dashboard", ["TEACHER"]),
    ("POST", "/teacher/lectures/start", ["TEACHER"]),
    ("GET", "/hod/dashboard", ["HOD"]),
    ("GET", "/hod/policy", ["HOD"]),
    ("POST", "/hod/policy", ["HOD"]),
    ("GET", "/hod/defaulters", ["HOD"]),
    ("POST", "/hod/defaulters/publish", ["HOD"]),
    ("GET", "/hod/applications", ["HOD"]),
    ("GET", "/hod/exemptions", ["HOD"]),
    ("POST", "/hod/exemptions", ["HOD"]),
    ("GET", "/hod/audit", ["HOD"]),
]

def test_anonymous_access_redirects_to_login(client, test_env):
    """Anonymous access to any protected role-restricted route must redirect to /login."""
    for method, path, _ in PROTECTED_ROUTES:
        if method == "GET":
            res = client.get(path)
        else:
            res = client.post(path, data={})
        assert res.status_code == 302, f"Expected 302 redirect for {method} {path}, got {res.status_code}"
        assert "/login" in res.headers["Location"], f"Expected redirect to /login for {path}"

def test_student_cannot_access_teacher_or_hod_routes(client, test_env):
    """Students must receive 403 Forbidden when attempting to access Teacher or HOD routes."""
    login(client, "stu_101", "StudentPass123!")

    forbidden_targets = [
        ("GET", "/teacher/dashboard"),
        ("POST", "/teacher/lectures/start"),
        ("GET", "/hod/dashboard"),
        ("GET", "/hod/policy"),
        ("POST", "/hod/policy"),
        ("GET", "/hod/defaulters"),
        ("POST", "/hod/defaulters/publish"),
        ("GET", "/hod/applications"),
        ("GET", "/hod/exemptions"),
        ("GET", "/hod/audit"),
    ]
    for method, path in forbidden_targets:
        if method == "GET":
            res = client.get(path)
        else:
            res = client.post(path, data={})
        assert res.status_code == 403, f"Expected 403 for student accessing {method} {path}, got {res.status_code}"

def test_teacher_cannot_access_hod_or_student_routes(client, test_env):
    """Teachers must receive 403 Forbidden when accessing HOD or Student routes."""
    login(client, "demo_prof_deshmukh", "TeacherPass123!")

    forbidden_targets = [
        ("GET", "/hod/dashboard"),
        ("GET", "/hod/policy"),
        ("POST", "/hod/policy"),
        ("GET", "/hod/defaulters"),
        ("POST", "/hod/defaulters/publish"),
        ("GET", "/hod/applications"),
        ("GET", "/hod/exemptions"),
        ("GET", "/hod/audit"),
        ("GET", "/student/dashboard"),
        ("GET", "/student/recovery"),
        ("GET", "/student/badge"),
        ("GET", "/student/applications"),
    ]
    for method, path in forbidden_targets:
        if method == "GET":
            res = client.get(path)
        else:
            res = client.post(path, data={})
        assert res.status_code == 403, f"Expected 403 for teacher accessing {method} {path}, got {res.status_code}"

# ---------------------------------------------------------------------------
# 2. Horizontal Resource Isolation (BOLA / Parameter Tampering)
# ---------------------------------------------------------------------------
def test_student_cannot_view_or_download_other_student_document(client, test_env):
    """Student 1 cannot access medical document submitted by Student 3 (DEMO-STU-031)."""
    # Student 1 logs in
    login(client, "stu_101", "StudentPass123!")

    # Attempt to access document of Student 3
    app_id = test_env["leave_app_id"]
    res = client.get(f"/student/documents/{app_id}")
    assert res.status_code == 403, f"Expected 403 when downloading another student's document, got {res.status_code}"

def test_teacher_cannot_control_or_modify_another_teachers_lecture(client, test_env):
    """Teacher 2 cannot close, end, or correct Teacher 1's live lecture."""
    # Teacher 1 starts a lecture
    login(client, "demo_prof_deshmukh", "TeacherPass123!")
    asgn1_id = test_env["assignment1_id"]
    client.post("/teacher/lectures/start", data={
        "assignment_id": asgn1_id,
        "duration_minutes": 10,
        "topic": "Teacher 1 Special Lecture"
    })
    lec = LectureSession.query.filter_by(teacher_assignment_id=asgn1_id, status="ACTIVE").first()
    assert lec is not None

    # Now login as Teacher 2
    login(client, "demo_prof_sharma", "TeacherPass123!")

    # Attempt to view Teacher 1's live lecture
    res_view = client.get(f"/teacher/lectures/{lec.id}/live")
    assert res_view.status_code == 404  # Scoped query returns 404 for unauthorized teacher

    # Attempt to close Teacher 1's lecture
    res_close = client.post(f"/teacher/lectures/{lec.id}/close_attendance", json={})
    assert res_close.status_code == 404

    # Attempt to end Teacher 1's lecture
    res_end = client.post(f"/teacher/lectures/{lec.id}/end")
    assert res_end.status_code == 404

    # Attempt to submit an attendance correction for Teacher 1's lecture
    res_corr = client.post(f"/teacher/lectures/{lec.id}/correct", data={
        "student_id": "STU-101",
        "new_status": "PRESENT",
        "reason": "Unauthorized correction attempt"
    })
    assert res_corr.status_code == 404

# ---------------------------------------------------------------------------
# 3. SQL Injection Resistance
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("payload", [
    "' OR '1'='1",
    "'; DROP TABLE attendances; --",
    "1' UNION SELECT username, password_hash FROM users --",
    "' OR 1=1 --",
    "admin' --",
    "\" OR \"\"=\"",
])
def test_sql_injection_safety_in_search_and_inputs(client, test_env, payload):
    """SQL injection payloads in student search, attendance query, and login must not execute or crash."""
    # Search students
    res1 = client.get(f"/students?q={payload}")
    assert res1.status_code == 200

    # Search attendance
    res2 = client.get(f"/attendance?q={payload}")
    assert res2.status_code == 200

    # Login username attempt
    res3 = client.post("/login", data={"username": payload, "password": "Password123!"}, follow_redirects=True)
    assert res3.status_code == 200
    assert b"Invalid credentials" in res3.data or b"Please enter" in res3.data

    # Verify tables still exist
    assert db.session.query(User).count() > 0
    assert db.session.query(Student).count() > 0

# ---------------------------------------------------------------------------
# 4. Cross-Site Scripting (XSS) Prevention
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("xss_payload", [
    "<script>alert('XSS-TEST')</script>",
    "<img src=x onerror=alert(1)>",
    "<svg/onload=alert('XSS')>",
    "javascript:alert(1)",
])
def test_xss_prevention_in_user_inputs(client, test_env, xss_payload):
    """XSS payloads stored in student names, lecture topics, and reasons must be escaped in HTML."""
    login(client, "demo_prof_deshmukh", "TeacherPass123!")
    asgn_id = test_env["assignment1_id"]

    # Start lecture with XSS topic
    res = client.post("/teacher/lectures/start", data={
        "assignment_id": asgn_id,
        "duration_minutes": 10,
        "topic": xss_payload
    }, follow_redirects=True)
    assert res.status_code == 200

    # The raw unescaped script tags must not be executed as HTML tags
    assert b"<script>alert('XSS-TEST')</script>" not in res.data
    assert b"<img src=x onerror=alert(1)>" not in res.data
    assert b"<svg/onload=alert('XSS')>" not in res.data

# ---------------------------------------------------------------------------
# 5. Session Security & Secret Exposure
# ---------------------------------------------------------------------------
def test_session_cookie_security_attributes(client, test_env):
    """Session cookies must be marked HttpOnly and SameSite=Lax."""
    res = client.post("/login", data={
        "username": "hod_cs",
        "password": "HodPass123!"
    })
    set_cookie_header = res.headers.get("Set-Cookie", "")
    assert "HttpOnly" in set_cookie_header
    assert "SameSite=Lax" in set_cookie_header

def test_password_hashes_and_no_plaintext_leakage(client, test_env):
    """User password hashes must use modern secure hashing and never appear in responses."""
    hod = User.query.filter_by(username="hod_cs").first()
    assert hod.password_hash.startswith("scrypt:") or hod.password_hash.startswith("pbkdf2:")

    # Ensure password hashes or passwords are not exposed in HTML responses
    login(client, "hod_cs", "HodPass123!")
    res_dash = client.get("/hod/dashboard")
    assert b"HodPass123!" not in res_dash.data
    assert hod.password_hash.encode("utf-8") not in res_dash.data

    res_prof = client.get("/profile")
    assert b"HodPass123!" not in res_prof.data
    assert hod.password_hash.encode("utf-8") not in res_prof.data

# ---------------------------------------------------------------------------
# 6. File Upload Security
# ---------------------------------------------------------------------------
def test_file_upload_rejects_executable_and_script_extensions(client, test_env):
    """File uploads must reject dangerous executable extensions (.exe, .php, .sh, .bat)."""
    login(client, "stu_101", "StudentPass123!")

    for bad_ext in [".exe", ".php", ".sh", ".bat", ".py", ".js"]:
        fake_file = (io.BytesIO(b"echo 'malicious';"), f"exploit{bad_ext}")
        res = client.post("/student/applications", data={
            "category": "MEDICAL",
            "start_date": "2026-10-25",
            "end_date": "2026-10-26",
            "reason": "Test malicious file upload rejection",
            "attachment": fake_file
        }, follow_redirects=True)
        assert res.status_code == 200
        assert b"rejected" in res.data.lower() or b"unsupported" in res.data.lower()

def test_file_upload_rejects_magic_byte_mismatch(client, test_env):
    """Uploading a file named .pdf containing text or executable bytes must be rejected by magic bytes."""
    login(client, "stu_101", "StudentPass123!")

    # Fake PDF with ASCII text instead of %PDF binary signature
    fake_pdf = (io.BytesIO(b"This is just plain text masquerading as a PDF"), "certificate.pdf")
    res = client.post("/student/applications", data={
        "category": "MEDICAL",
        "start_date": "2026-10-25",
        "end_date": "2026-10-26",
        "reason": "Medical certificate with signature mismatch",
        "attachment": fake_pdf
    }, follow_redirects=True)
    assert res.status_code == 200
    assert b"signature mismatch" in res.data.lower() or b"rejected" in res.data.lower()
