"""Student Portal Routes for Smart Attendance System.

Provides:
- Student dashboard with subject attendance cards and defaulter status
- Lecture history with on-time and late arrival status
- Interactive attendance recovery calculator pre-loaded with live attendance
- Secure medical & leave certificate application workflow with file uploads
- Personal QR badge display and download
"""
from datetime import datetime, timezone, date
from flask import (
    Blueprint, render_template, request, jsonify, redirect, url_for, flash,
    send_file, current_app, abort
)
from app.database import db
from app.auth import login_required, role_required, get_current_user
from app.models import (
    User, AcademicClass, Subject, TeacherAssignment, Student,
    LectureSession, Attendance, LeaveApplication, HODPolicy
)
from app.services.attendance_calculator import AttendanceCalculator
from app.services.document_service import DocumentService

student_bp = Blueprint("student", __name__, url_prefix="/student")

doc_service = DocumentService()

@student_bp.before_request
@login_required
@role_required("STUDENT")
def require_student_role():
    """Restricts Student portal strictly to authenticated STUDENT accounts."""
    pass

def get_student_profile(user: User) -> Student:
    """Helper retrieving Student profile for the logged in user."""
    student = Student.query.filter_by(user_id=user.id).first()
    if not student:
        # Fallback by matching student_id == username
        student = Student.query.filter_by(student_id=user.username.upper()).first()
    if not student:
        abort(404, description="Student academic profile not linked to user account.")
    return student

@student_bp.route("/dashboard")
def dashboard():
    """Student dashboard displaying subject attendance cards, defaulter risk, and deadlines."""
    user = get_current_user()
    student = get_student_profile(user)

    policy = HODPolicy.query.filter_by(department=student.department).first()
    min_pct = policy.min_attendance_percent if policy else 75.0
    risk_pct = policy.at_risk_threshold_percent if policy else 80.0
    exemption_mode = policy.exemption_mode if policy else "EXCLUDE_FROM_TOTAL"

    # Fetch subjects enrolled for student's class
    subjects_data = []
    total_attended_all = 0
    total_conducted_all = 0

    if student.class_id:
        assignments = TeacherAssignment.query.filter_by(class_id=student.class_id).all()
        for asgn in assignments:
            subj = asgn.subject
            conducted = LectureSession.query.filter_by(teacher_assignment_id=asgn.id, status="ENDED").count()

            attended = (
                Attendance.query
                .join(LectureSession)
                .filter(
                    Attendance.student_id == student.student_id,
                    LectureSession.teacher_assignment_id == asgn.id,
                    Attendance.status.in_(["PRESENT", "LATE"])
                )
                .count()
            )

            late = (
                Attendance.query
                .join(LectureSession)
                .filter(
                    Attendance.student_id == student.student_id,
                    LectureSession.teacher_assignment_id == asgn.id,
                    Attendance.status == "LATE"
                )
                .count()
            )

            exemptions = LeaveApplication.query.filter_by(
                student_id=student.student_id,
                status="APPROVED"
            ).count()

            stats = AttendanceCalculator.calculate_subject_attendance(
                attended_count=attended,
                total_conducted=conducted,
                late_count=late,
                approved_exemptions=exemptions,
                min_required_percent=min_pct,
                at_risk_threshold_percent=risk_pct,
                exemption_mode=exemption_mode
            )

            total_attended_all += attended
            total_conducted_all += conducted

            subjects_data.append({
                "assignment": asgn,
                "subject": subj,
                "teacher_name": asgn.teacher.name if asgn.teacher else "Instructor",
                "stats": stats
            })

    overall_pct = round((total_attended_all / total_conducted_all) * 100, 1) if total_conducted_all > 0 else 100.0

    # Recent attendance scans
    recent_scans = (
        Attendance.query
        .filter_by(student_id=student.student_id)
        .order_by(Attendance.timestamp.desc())
        .limit(6)
        .all()
    )

    return render_template(
        "student/dashboard.html",
        student=student,
        policy=policy,
        subjects_data=subjects_data,
        overall_pct=overall_pct,
        total_attended_all=total_attended_all,
        total_conducted_all=total_conducted_all,
        recent_scans=recent_scans
    )

@student_bp.route("/subjects/<int:assignment_id>")
def subject_detail(assignment_id):
    """Subject detail showing complete lecture-by-lecture history."""
    user = get_current_user()
    student = get_student_profile(user)

    assignment = TeacherAssignment.query.filter_by(id=assignment_id, class_id=student.class_id).first_or_404()
    lectures = (
        LectureSession.query
        .filter_by(teacher_assignment_id=assignment.id)
        .order_by(LectureSession.start_time.desc())
        .all()
    )

    attendances = Attendance.query.filter_by(student_id=student.student_id).all()
    att_map = {a.lecture_id: a for a in attendances if a.lecture_id}

    policy = HODPolicy.query.filter_by(department=student.department).first()
    min_pct = policy.min_attendance_percent if policy else 75.0

    conducted = sum(1 for l in lectures if l.status == "ENDED")
    attended = sum(1 for l in lectures if l.id in att_map and att_map[l.id].status in ("PRESENT", "LATE"))
    late = sum(1 for l in lectures if l.id in att_map and att_map[l.id].status == "LATE")

    stats = AttendanceCalculator.calculate_subject_attendance(
        attended_count=attended,
        total_conducted=conducted,
        late_count=late,
        min_required_percent=min_pct
    )

    # Recovery plan for this subject
    recovery_plan = AttendanceCalculator.calculate_recovery_plan(
        attended_count=attended,
        total_conducted=conducted,
        target_percent=min_pct
    )

    return render_template(
        "student/subject_detail.html",
        student=student,
        assignment=assignment,
        lectures=lectures,
        att_map=att_map,
        stats=stats,
        recovery_plan=recovery_plan
    )

@student_bp.route("/recovery")
def recovery_calculator():
    """Interactive Attendance Recovery Calculator pre-loaded with student's live attendance."""
    user = get_current_user()
    student = get_student_profile(user)

    policy = HODPolicy.query.filter_by(department=student.department).first()
    min_pct = policy.min_attendance_percent if policy else 75.0

    target_pct = request.args.get("target", min_pct, type=float)
    future_lectures = request.args.get("future", type=int)

    # Collect data for all subjects
    plans = []
    if student.class_id:
        assignments = TeacherAssignment.query.filter_by(class_id=student.class_id).all()
        for asgn in assignments:
            conducted = LectureSession.query.filter_by(teacher_assignment_id=asgn.id, status="ENDED").count()
            attended = (
                Attendance.query
                .join(LectureSession)
                .filter(
                    Attendance.student_id == student.student_id,
                    LectureSession.teacher_assignment_id == asgn.id,
                    Attendance.status.in_(["PRESENT", "LATE"])
                )
                .count()
            )

            plan = AttendanceCalculator.calculate_recovery_plan(
                attended_count=attended,
                total_conducted=conducted,
                target_percent=target_pct,
                future_scheduled_lectures=future_lectures
            )

            plans.append({
                "subject": asgn.subject,
                "teacher_name": asgn.teacher.name if asgn.teacher else "Instructor",
                "attended": attended,
                "total": conducted,
                "plan": plan
            })

    return render_template(
        "student/recovery.html",
        student=student,
        policy=policy,
        target_pct=target_pct,
        future_lectures=future_lectures,
        plans=plans
    )

@student_bp.route("/applications", methods=["GET", "POST"])
def applications():
    """Document submission and status tracking for medical certificates and leave."""
    user = get_current_user()
    student = get_student_profile(user)

    if request.method == "POST":
        category = request.form.get("category", "MEDICAL").strip().upper()
        start_date = request.form.get("start_date", "").strip()
        end_date = request.form.get("end_date", "").strip()
        reason = request.form.get("reason", "").strip()
        file = request.files.get("attachment")

        if not start_date or not end_date or not reason:
            flash("Start date, end date, and an explanation are required.", "danger")
            return redirect(url_for("student.applications"))

        stored_filename = None
        orig_filename = None
        if file and file.filename:
            ok, stored_name, original_name, err = doc_service.save_attachment(file)
            if not ok:
                flash(f"Attachment upload rejected: {err}", "danger")
                return redirect(url_for("student.applications"))
            stored_filename = stored_name
            orig_filename = original_name

        ref_no = DocumentService.generate_reference_number()

        new_app = LeaveApplication(
            reference_no=ref_no,
            student_id=student.student_id,
            category=category,
            start_date=start_date,
            end_date=end_date,
            reason=reason,
            attachment_filename=stored_filename,
            attachment_original_name=orig_filename,
            status="PENDING",
            created_at=datetime.now(timezone.utc)
        )
        db.session.add(new_app)
        db.session.commit()

        flash(f"Application submitted successfully with reference #{ref_no}. Awaiting HOD review.", "success")
        return redirect(url_for("student.applications"))

    user_applications = (
        LeaveApplication.query
        .filter_by(student_id=student.student_id)
        .order_by(LeaveApplication.created_at.desc())
        .all()
    )

    return render_template(
        "student/applications.html",
        student=student,
        applications=user_applications
    )

@student_bp.route("/badge")
def qr_badge():
    """Displays student's attendance QR badge."""
    user = get_current_user()
    student = get_student_profile(user)
    qr_bundle = current_app.qr_service.generate_student_qr_bundle(student.student_id)
    return render_template(
        "student/badge.html",
        student=student,
        qr_bundle=qr_bundle
    )

@student_bp.route("/documents/<int:app_id>")
def download_document(app_id):
    """Secure document download endpoint checking role and ownership."""
    user = get_current_user()
    student = get_student_profile(user)
    app_record = db.session.get(LeaveApplication, app_id)
    if not app_record:
        abort(404, description="Application not found.")
    if app_record.student_id != student.student_id:
        abort(403, description="Forbidden: You cannot access documents belonging to other students.")

    if not app_record.attachment_filename:
        abort(404, description="No attachment for this application.")

    file_path = doc_service.get_document_path(app_record.attachment_filename)
    if not file_path:
        abort(404, description="Attachment file not found on server.")

    return send_file(
        str(file_path),
        as_attachment=True,
        download_name=app_record.attachment_original_name or "document.pdf"
    )
