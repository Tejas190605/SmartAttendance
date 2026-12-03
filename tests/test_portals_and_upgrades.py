"""Comprehensive integration tests for Role-Based Portals, Live Lectures,
Attendance Calculations, Document Security, and LCD Message Workflows.
"""
import io
import json
from datetime import datetime, timedelta, date, timezone
from unittest.mock import MagicMock
from werkzeug.security import generate_password_hash

from app.database import db
from app.models import (
    User, AcademicClass, Subject, TeacherAssignment,
    Student, Attendance, LectureSession, AttendanceCorrectionAudit,
    LeaveApplication, HODPolicy, DefaulterSnapshot, DefaulterSnapshotItem,
    ExemptionAuditLog
)

def create_test_hierarchy(app):
    """Helper to create academic hierarchy and users in test DB."""
    with app.app_context():
        # Users
        hod = User(
            username="test_hod",
            email="hod@college.edu",
            password_hash=generate_password_hash("HodPass123!"),
            role="HOD",
            name="Dr. Head of Department",
            department="Computer Science"
        )
        teacher = User(
            username="test_teacher",
            email="teacher@college.edu",
            password_hash=generate_password_hash("TeacherPass123!"),
            role="TEACHER",
            name="Prof. Alan Turing",
            department="Computer Science"
        )
        student_user = User(
            username="stu_test1",
            email="stu1@college.edu",
            password_hash=generate_password_hash("StudentPass123!"),
            role="STUDENT",
            name="Ada Lovelace",
            department="Computer Science"
        )
        other_student_user = User(
            username="stu_test2",
            email="stu2@college.edu",
            password_hash=generate_password_hash("StudentPass123!"),
            role="STUDENT",
            name="Charles Babbage",
            department="Information Technology"
        )
        db.session.add_all([hod, teacher, student_user, other_student_user])
        db.session.commit()

        # Class & Subject
        ac_class = AcademicClass(
            name="BE-CS-A",
            department="Computer Science",
            academic_year="2026-2027",
            semester="Semester 7"
        )
        other_class = AcademicClass(
            name="BE-IT-A",
            department="Information Technology",
            academic_year="2026-2027",
            semester="Semester 7"
        )
        db.session.add_all([ac_class, other_class])
        db.session.commit()

        sub_dbms = Subject(
            code="CS701",
            name="Database Systems",
            department="Computer Science",
            semester=7
        )
        db.session.add(sub_dbms)
        db.session.commit()

        # Teacher Assignment
        assign = TeacherAssignment(
            teacher_id=teacher.id,
            subject_id=sub_dbms.id,
            class_id=ac_class.id
        )
        db.session.add(assign)
        db.session.commit()

        # Students
        stu1 = Student(
            student_id="STU-T01",
            name="Ada Lovelace",
            department="Computer Science",
            roll_number="01",
            class_id=ac_class.id,
            user_id=student_user.id
        )
        stu2 = Student(
            student_id="STU-T02",
            name="Charles Babbage",
            department="Information Technology",
            roll_number="02",
            class_id=other_class.id,  # in other class
            user_id=other_student_user.id
        )
        db.session.add_all([stu1, stu2])
        db.session.commit()

        return {
            "hod_id": hod.id,
            "teacher_id": teacher.id,
            "student_user_id": student_user.id,
            "other_student_user_id": other_student_user.id,
            "class_id": ac_class.id,
            "other_class_id": other_class.id,
            "subject_id": sub_dbms.id,
            "assignment_id": assign.id,
            "stu1_id": stu1.student_id,
            "stu2_id": stu2.student_id
        }


# --- PHASE 1: AUTHENTICATION & ROLE-BASED ACCESS CONTROL TESTS ---

def test_login_and_role_redirect(client, app):
    create_test_hierarchy(app)

    # 1. Test invalid password
    res = client.post("/login", data={
        "username": "test_hod",
        "password": "WrongPassword!"
    }, follow_redirects=True)
    assert res.status_code == 200
    assert b"Invalid credentials" in res.data

    # 2. Test HOD login -> redirects to /hod/dashboard
    res_hod = client.post("/login", data={
        "username": "test_hod",
        "password": "HodPass123!"
    }, follow_redirects=True)
    assert res_hod.status_code == 200
    assert b"HOD Portal" in res_hod.data or b"Department Attendance Overview" in res_hod.data

    # 3. Test Logout
    res_out = client.get("/logout", follow_redirects=True)
    assert res_out.status_code == 200
    assert b"signed out" in res_out.data

    # 4. Test Teacher login -> redirects to /teacher/dashboard
    res_t = client.post("/login", data={
        "username": "test_teacher",
        "password": "TeacherPass123!"
    }, follow_redirects=True)
    assert res_t.status_code == 200
    assert b"Teacher Portal" in res_t.data or b"Assigned Classes" in res_t.data


def test_cross_role_access_forbidden(client, app):
    create_test_hierarchy(app)

    # Log in as Student
    client.post("/login", data={
        "username": "stu_test1",
        "password": "StudentPass123!"
    }, follow_redirects=True)

    # Student attempting to access Teacher Portal -> 403 Forbidden
    res_teacher = client.get("/teacher/dashboard")
    assert res_teacher.status_code == 403

    # Student attempting to access HOD Portal -> 403 Forbidden
    res_hod = client.get("/hod/dashboard")
    assert res_hod.status_code == 403

    # Log in as Teacher
    client.get("/logout")
    client.post("/login", data={
        "username": "test_teacher",
        "password": "TeacherPass123!"
    }, follow_redirects=True)

    # Teacher attempting to access HOD policy -> 403 Forbidden
    res_hod_policy = client.get("/hod/policy")
    assert res_hod_policy.status_code == 403


# --- PHASE 2 & 3: TEACHER LIVE LECTURE & ATTENDANCE SCAN OUTCOMES ---

def test_teacher_lecture_lifecycle_and_scans(client, app):
    h = create_test_hierarchy(app)

    # Mock LCD service methods
    app.lcd_service.display_on_time = MagicMock(return_value=True)
    app.lcd_service.display_late = MagicMock(return_value=True)
    app.lcd_service.display_duplicate_lecture = MagicMock(return_value=True)
    app.lcd_service.display_wrong_class = MagicMock(return_value=True)
    app.lcd_service.display_unknown_qr = MagicMock(return_value=True)
    app.lcd_service.display_lecture_ended = MagicMock(return_value=True)

    # Log in as teacher
    client.post("/login", data={"username": "test_teacher", "password": "TeacherPass123!"})

    # 1. Start a lecture
    res_start = client.post("/teacher/lectures/start", data={
        "assignment_id": h["assignment_id"],
        "late_threshold_minutes": 10
    }, follow_redirects=True)
    assert res_start.status_code == 200

    with app.app_context():
        lecture = LectureSession.query.filter_by(teacher_assignment_id=h["assignment_id"], status="ACTIVE").first()
        assert lecture is not None
        lecture_id = lecture.id

    # 2. Mark On-Time Attendance
    stu1_token = app.qr_service.generate_token(h["stu1_id"])
    res_mark1 = client.post("/api/attendance/mark", json={
        "token": stu1_token,
        "lecture_id": lecture_id
    })
    assert res_mark1.status_code == 200
    data1 = res_mark1.get_json()
    assert data1["status"] == "SUCCESS"
    assert data1["attendance_status"] == "PRESENT"
    assert data1["is_late"] is False
    app.lcd_service.display_on_time.assert_called_with("Ada Lovelace")

    # 3. Mark Duplicate in Same Lecture -> 409
    res_dup = client.post("/api/attendance/mark", json={
        "token": stu1_token,
        "lecture_id": lecture_id
    })
    assert res_dup.status_code == 409
    assert res_dup.get_json()["status"] == "DUPLICATE"
    app.lcd_service.display_duplicate_lecture.assert_called()

    # 4. Mark student from different class -> 403 wrong class
    stu2_token = app.qr_service.generate_token(h["stu2_id"])
    res_wrong = client.post("/api/attendance/mark", json={
        "token": stu2_token,
        "lecture_id": lecture_id
    })
    assert res_wrong.status_code == 403
    assert res_wrong.get_json()["status"] == "WRONG_CLASS"
    app.lcd_service.display_wrong_class.assert_called()

    # 5. Mark unknown student ID -> 400
    unknown_token = app.qr_service.generate_token("STU-UNKNOWN-999")
    res_unknown = client.post("/api/attendance/mark", json={
        "token": unknown_token,
        "lecture_id": lecture_id
    })
    assert res_unknown.status_code == 400
    assert res_unknown.get_json()["status"] in ("NOT_FOUND", "INVALID_STUDENT")
    app.lcd_service.display_unknown_qr.assert_called()

    # 6. End the lecture
    res_end = client.post(f"/teacher/lectures/{lecture_id}/end", follow_redirects=True)
    assert res_end.status_code == 200

    with app.app_context():
        ended_lecture = db.session.get(LectureSession, lecture_id)
        assert ended_lecture.status == "ENDED"

    # 7. Post-closure scan must be rejected -> 400 LECTURE_ENDED
    res_closed = client.post("/api/attendance/mark", json={
        "student_id": h["stu1_id"],
        "lecture_id": lecture_id
    })
    assert res_closed.status_code == 400
    assert res_closed.get_json()["status"] == "LECTURE_ENDED"
    app.lcd_service.display_lecture_ended.assert_called()


def test_attendance_audited_correction(client, app):
    h = create_test_hierarchy(app)
    client.post("/login", data={"username": "test_teacher", "password": "TeacherPass123!"})

    with app.app_context():
        # Create a lecture and attendance record
        lec = LectureSession(
            teacher_assignment_id=h["assignment_id"],
            session_token="TEST-TOKEN-AUDIT",
            status="ENDED",
            start_time=datetime.now(timezone.utc) - timedelta(hours=1),
            end_time=datetime.now(timezone.utc)
        )
        db.session.add(lec)
        db.session.commit()

        att = Attendance(
            student_id=h["stu1_id"],
            attendance_date=date.today().isoformat(),
            timestamp=datetime.now(timezone.utc),
            source="QR",
            lecture_id=lec.id,
            status="PRESENT",
            is_late=False
        )
        db.session.add(att)
        db.session.commit()
        att_id = att.id
        lec_id = lec.id

    # 1. Attempt correction without reason -> rejected with warning
    res_fail = client.post(f"/teacher/lectures/{lec_id}/correct", data={
        "student_id": h["stu1_id"],
        "new_status": "LATE",
        "reason": ""  # empty reason
    }, follow_redirects=True)
    assert b"mandatory reason are required" in res_fail.data

    # 2. Valid correction with audit reason
    res_ok = client.post(f"/teacher/lectures/{lec_id}/correct", data={
        "student_id": h["stu1_id"],
        "new_status": "LATE",
        "reason": "Student verified arrived 15 mins late due to college bus delay"
    }, follow_redirects=True)
    assert res_ok.status_code == 200
    assert b"Correction saved" in res_ok.data

    # 3. Check database audit entry
    with app.app_context():
        updated_att = db.session.get(Attendance, att_id)
        assert updated_att.status == "LATE"
        assert updated_att.is_late is True

        audit = AttendanceCorrectionAudit.query.filter_by(attendance_id=att_id).first()
        assert audit is not None
        assert audit.old_status == "PRESENT"
        assert audit.new_status == "LATE"
        assert "college bus delay" in audit.reason

    # 4. Correct to ABSENT -> must NOT delete attendance or cascade-delete audit
    res_absent = client.post(f"/teacher/lectures/{lec_id}/correct", data={
        "student_id": h["stu1_id"],
        "new_status": "ABSENT",
        "reason": "Proxy scan discovered - student was not physically present"
    }, follow_redirects=True)
    assert res_absent.status_code == 200
    assert b"Correction saved" in res_absent.data

    with app.app_context():
        absent_att = db.session.get(Attendance, att_id)
        assert absent_att is not None, "Attendance record must not be deleted when corrected to ABSENT"
        assert absent_att.status == "ABSENT"

        audits = AttendanceCorrectionAudit.query.filter_by(student_id=h["stu1_id"], lecture_id=lec_id).order_by(AttendanceCorrectionAudit.id.asc()).all()
        assert len(audits) == 2, f"Expected 2 audit records, found {len(audits)}"
        assert audits[1].old_status == "LATE"
        assert audits[1].new_status == "ABSENT"
        assert "Proxy scan discovered" in audits[1].reason

    # 5. Correct back to PRESENT -> adds 3rd audit record without destroying previous 2
    res_re_present = client.post(f"/teacher/lectures/{lec_id}/correct", data={
        "student_id": h["stu1_id"],
        "new_status": "PRESENT",
        "reason": "Identity verified with college proctor"
    }, follow_redirects=True)
    assert res_re_present.status_code == 200

    with app.app_context():
        final_att = db.session.get(Attendance, att_id)
        assert final_att.status == "PRESENT"

        audits_final = AttendanceCorrectionAudit.query.filter_by(student_id=h["stu1_id"], lecture_id=lec_id).order_by(AttendanceCorrectionAudit.id.asc()).all()
        assert len(audits_final) == 3, f"Expected 3 audit records, found {len(audits_final)}"
        assert audits_final[0].new_status == "LATE"
        assert audits_final[1].new_status == "ABSENT"
        assert audits_final[2].new_status == "PRESENT"


# --- PHASE 5 & 8: HOD DEFAULTER SNAPSHOTS, DOCUMENT SECURITY & EXEMPTIONS ---

def test_hod_policy_defaulters_and_snapshot(client, app):
    h = create_test_hierarchy(app)
    client.post("/login", data={"username": "test_hod", "password": "HodPass123!"})

    # 1. Update HOD Policy
    res_pol = client.post("/hod/policy", data={
        "min_attendance_percent": "80.0",
        "at_risk_threshold_percent": "85.0",
        "defaulter_deadline": "2026-11-30",
        "exemption_mode": "EXCLUDE_FROM_TOTAL"
    }, follow_redirects=True)
    assert res_pol.status_code == 200
    assert b"Department attendance policy updated successfully" in res_pol.data

    # 2. View Defaulters page
    res_def = client.get("/hod/defaulters")
    assert res_def.status_code == 200
    assert b"Live Defaulter" in res_def.data

    # 3. Publish Snapshot Notice
    res_snap = client.post("/hod/defaulters/publish", data={
        "title": "Monthly Defaulter List - October 2026",
        "class_id": h["class_id"],
        "subject_id": h["subject_id"]
    }, follow_redirects=True)
    assert res_snap.status_code == 200
    assert b"published and archived successfully" in res_snap.data

    with app.app_context():
        snapshot = DefaulterSnapshot.query.filter_by(title="Monthly Defaulter List - October 2026").first()
        assert snapshot is not None
        assert snapshot.class_id == h["class_id"]


def test_leave_application_upload_and_hod_review(client, app):
    h = create_test_hierarchy(app)

    # 1. Student submits valid PDF document
    client.post("/login", data={"username": "stu_test1", "password": "StudentPass123!"})

    fake_pdf_content = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"
    pdf_file = (io.BytesIO(fake_pdf_content), "doctor_note.pdf")

    res_app = client.post("/student/applications", data={
        "category": "MEDICAL",
        "start_date": "2026-10-10",
        "end_date": "2026-10-12",
        "reason": "Severe viral fever with hospital prescription",
        "attachment": pdf_file
    }, content_type="multipart/form-data", follow_redirects=True)
    assert res_app.status_code == 200
    assert b"submitted successfully" in res_app.data

    with app.app_context():
        leave_app = LeaveApplication.query.filter_by(student_id=h["stu1_id"]).first()
        assert leave_app is not None
        app_id = leave_app.id

    # 2. Another student cannot download the document (403 forbidden)
    client.get("/logout")
    client.post("/login", data={"username": "stu_test2", "password": "StudentPass123!"})
    res_steal = client.get(f"/student/documents/{app_id}")
    assert res_steal.status_code == 403

    # 3. HOD can review and approve application
    client.get("/logout")
    client.post("/login", data={"username": "test_hod", "password": "HodPass123!"})

    res_review = client.post(f"/hod/applications/{app_id}/review", data={
        "decision": "APPROVED",
        "remarks": "Verified with college medical officer"
    }, follow_redirects=True)
    assert res_review.status_code == 200
    assert b"marked as APPROVED" in res_review.data

    with app.app_context():
        approved_app = db.session.get(LeaveApplication, app_id)
        assert approved_app.status == "APPROVED"
        assert approved_app.review_remarks == "Verified with college medical officer"

    # 4. HOD grants manual exemption with mandatory audit log
    res_exemp = client.post("/hod/exemptions", data={
        "student_id": h["stu1_id"],
        "subject_id": h["subject_id"],
        "exemption_type": "SPORTS",
        "lectures_count": 3,
        "reason": "Represented University at Inter-Collegiate Cricket Tournament"
    }, follow_redirects=True)
    assert res_exemp.status_code == 200
    assert b"Audit log created" in res_exemp.data or b"Exemption" in res_exemp.data

    with app.app_context():
        audit_exemp = ExemptionAuditLog.query.filter_by(student_id=h["stu1_id"]).first()
        assert audit_exemp is not None
        assert audit_exemp.action == "GRANT"
        assert audit_exemp.lectures_count == 3
        assert "Cricket Tournament" in audit_exemp.reason


def test_document_magic_byte_security(client, app):
    h = create_test_hierarchy(app)
    client.post("/login", data={"username": "stu_test1", "password": "StudentPass123!"})

    # Malicious file: Named .pdf but containing executable header
    fake_payload = b"MZ\x90\x00\x03\x00\x00\x00ThisIsNotAPDF"
    bad_file = (io.BytesIO(fake_payload), "exploit.pdf")

    res = client.post("/student/applications", data={
        "category": "MEDICAL",
        "start_date": "2026-10-10",
        "end_date": "2026-10-12",
        "reason": "Tampered file attempt",
        "attachment": bad_file
    }, content_type="multipart/form-data", follow_redirects=True)

    assert b"Attachment upload rejected" in res.data
