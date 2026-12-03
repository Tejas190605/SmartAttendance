"""HOD Portal Routes for Smart Attendance System.

Provides:
- HOD executive dashboard and institutional policy configuration
- Live Defaulter List generator with class and subject filters
- Historical Defaulter Notice snapshot publication and archival
- Medical & leave certificate review workflow (approval/rejection with reasons)
- Manual audited defaulter exemptions
- Unified audit log for corrections and policy decisions
"""
import csv
import io
from datetime import datetime, timezone, date
from flask import (
    Blueprint, render_template, request, jsonify, redirect, url_for, flash,
    Response, current_app, abort
)
from app.database import db
from app.auth import login_required, role_required, get_current_user
from app.models import (
    User, AcademicClass, Subject, TeacherAssignment, Student,
    LectureSession, Attendance, AttendanceCorrectionAudit, HODPolicy,
    DefaulterSnapshot, DefaulterSnapshotItem, LeaveApplication,
    ExemptionAuditLog
)
from app.services.attendance_calculator import AttendanceCalculator

hod_bp = Blueprint("hod", __name__, url_prefix="/hod")

@hod_bp.before_request
@login_required
@role_required("HOD")
def require_hod_role():
    """Restricts HOD portal strictly to authenticated HOD users."""
    pass

def get_or_create_policy(dept: str) -> HODPolicy:
    """Helper ensuring policy exists for the HOD's department."""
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
        db.session.commit()
    return policy

@hod_bp.route("/dashboard")
def dashboard():
    """HOD executive overview showing departmental metrics, defaulter counts, and pending leaves."""
    user = get_current_user()
    policy = get_or_create_policy(user.department)

    total_students = Student.query.filter_by(department=user.department).count()
    total_classes = AcademicClass.query.filter_by(department=user.department).count()
    total_subjects = Subject.query.filter_by(department=user.department).count()
    total_teachers = User.query.filter_by(role="TEACHER", department=user.department).count()

    # Calculate students below attendance threshold across department
    students = Student.query.filter_by(department=user.department).all()
    assignments = TeacherAssignment.query.all()
    conducted_map = dict(db.session.query(
        LectureSession.teacher_assignment_id, db.func.count(LectureSession.id)
    ).filter(LectureSession.status == "ENDED").group_by(LectureSession.teacher_assignment_id).all())

    att_rows = db.session.query(
        Attendance.student_id, LectureSession.teacher_assignment_id, db.func.count(Attendance.id)
    ).join(LectureSession).filter(
        Attendance.status.in_(["PRESENT", "LATE"]),
        LectureSession.status == "ENDED"
    ).group_by(Attendance.student_id, LectureSession.teacher_assignment_id).all()
    
    att_map = {}
    for sid, aid, cnt in att_rows:
        att_map[(sid, aid)] = cnt

    defaulters_count = 0
    for s in students:
        for a in assignments:
            if a.class_id != s.class_id:
                continue
            cond = conducted_map.get(a.id, 0)
            if cond == 0:
                continue
            att = att_map.get((s.student_id, a.id), 0)
            if (att / cond) * 100.0 < policy.min_attendance_percent:
                defaulters_count += 1
                break

    pending_apps = LeaveApplication.query.join(Student).filter(
        Student.department == user.department,
        LeaveApplication.status == "PENDING"
    ).count()

    recent_snapshots = (
        DefaulterSnapshot.query.filter_by(department=user.department)
        .order_by(DefaulterSnapshot.published_at.desc())
        .limit(5)
        .all()
    )

    return render_template(
        "hod/dashboard.html",
        user=user,
        policy=policy,
        total_students=total_students,
        total_classes=total_classes,
        total_subjects=total_subjects,
        total_teachers=total_teachers,
        defaulters_count=defaulters_count,
        pending_apps=pending_apps,
        recent_snapshots=recent_snapshots
    )

@hod_bp.route("/policy", methods=["GET", "POST"])
def policy_settings():
    """Configures department attendance thresholds and defaulter deadlines."""
    user = get_current_user()
    policy = get_or_create_policy(user.department)

    if request.method == "POST":
        min_pct = request.form.get("min_attendance_percent", 75.0, type=float)
        risk_pct = request.form.get("at_risk_threshold_percent", 80.0, type=float)
        mode = request.form.get("exemption_mode", "EXCLUDE_FROM_TOTAL").strip()
        deadline = request.form.get("defaulter_deadline", "").strip()

        policy.min_attendance_percent = max(10.0, min(100.0, min_pct))
        policy.at_risk_threshold_percent = max(policy.min_attendance_percent, min(100.0, risk_pct))
        policy.exemption_mode = mode if mode in ("EXCLUDE_FROM_TOTAL", "ADD_TO_ATTENDED") else "EXCLUDE_FROM_TOTAL"
        policy.defaulter_deadline = deadline or None
        policy.updated_at = datetime.now(timezone.utc)
        policy.updated_by_id = user.id

        db.session.commit()
        flash(f"Department attendance policy updated successfully (Min: {policy.min_attendance_percent}%, Deadline: {policy.defaulter_deadline or 'None'}).", "success")
        return redirect(url_for("hod.policy_settings"))

    return render_template("hod/policy.html", policy=policy)

@hod_bp.route("/defaulters")
def defaulter_list():
    """Generates live defaulter list computed dynamically from attendance database."""
    user = get_current_user()
    policy = get_or_create_policy(user.department)

    class_id = request.args.get("class_id", type=int)
    subject_id = request.args.get("subject_id", type=int)
    filter_type = request.args.get("filter", "DEFAULTER")  # DEFAULTER, AT_RISK, ALL
    search_q = request.args.get("q", "").strip().lower()

    classes = AcademicClass.query.filter_by(department=user.department).all()
    subjects = Subject.query.filter_by(department=user.department).all()

    # Query students in department
    student_query = Student.query.filter_by(department=user.department)
    if class_id:
        student_query = student_query.filter_by(class_id=class_id)
    students = student_query.order_by(Student.roll_number.asc()).all()

    # Determine subjects to calculate over
    target_subjects = [db.session.get(Subject, subject_id)] if subject_id else subjects

    items = []
    total_defaulters = 0
    total_at_risk = 0

    for s in students:
        if search_q and (search_q not in s.name.lower() and search_q not in s.student_id.lower()):
            continue

        for subj in target_subjects:
            if not subj:
                continue

            # Count total conducted lectures for this class and subject
            assignment = TeacherAssignment.query.filter_by(
                class_id=s.class_id,
                subject_id=subj.id
            ).first()

            if not assignment:
                continue

            conducted_count = LectureSession.query.filter_by(
                teacher_assignment_id=assignment.id,
                status="ENDED"
            ).count()

            attended_count = (
                Attendance.query
                .join(LectureSession)
                .filter(
                    Attendance.student_id == s.student_id,
                    LectureSession.teacher_assignment_id == assignment.id,
                    Attendance.status.in_(["PRESENT", "LATE"])
                )
                .count()
            )

            late_count = (
                Attendance.query
                .join(LectureSession)
                .filter(
                    Attendance.student_id == s.student_id,
                    LectureSession.teacher_assignment_id == assignment.id,
                    Attendance.status == "LATE"
                )
                .count()
            )

            # Check approved exemptions
            exemptions_count = LeaveApplication.query.filter_by(
                student_id=s.student_id,
                status="APPROVED"
            ).count()

            # Check manual exemption audits
            manual_exemptions = ExemptionAuditLog.query.filter(
                ExemptionAuditLog.student_id == s.student_id,
                (ExemptionAuditLog.subject_id == subj.id) | (ExemptionAuditLog.subject_id == None),
                ExemptionAuditLog.action == "GRANT"
            ).all()
            for m in manual_exemptions:
                exemptions_count += m.lectures_count

            stats = AttendanceCalculator.calculate_subject_attendance(
                attended_count=attended_count,
                total_conducted=conducted_count,
                late_count=late_count,
                approved_exemptions=exemptions_count,
                min_required_percent=policy.min_attendance_percent,
                at_risk_threshold_percent=policy.at_risk_threshold_percent,
                exemption_mode=policy.exemption_mode
            )

            if stats["is_defaulter"]:
                total_defaulters += 1
            elif stats["is_at_risk"]:
                total_at_risk += 1

            if filter_type == "DEFAULTER" and not stats["is_defaulter"]:
                continue
            elif filter_type == "AT_RISK" and not stats["is_at_risk"]:
                continue

            items.append({
                "student": s,
                "subject": subj,
                "class_name": s.academic_class.name if s.academic_class else "Unassigned",
                "stats": stats
            })

    return render_template(
        "hod/defaulters.html",
        policy=policy,
        classes=classes,
        subjects=subjects,
        selected_class_id=class_id,
        selected_subject_id=subject_id,
        selected_filter=filter_type,
        search_q=search_q,
        items=items,
        total_defaulters=total_defaulters,
        total_at_risk=total_at_risk,
        total_evaluated=len(students)
    )

@hod_bp.route("/defaulters/publish", methods=["POST"])
def publish_defaulter_snapshot():
    """Freezes the current live defaulter calculation into an immutable snapshot notice."""
    user = get_current_user()
    policy = get_or_create_policy(user.department)

    class_id = request.form.get("class_id", type=int)
    subject_id = request.form.get("subject_id", type=int)
    title = request.form.get("title", "").strip() or f"Defaulter Notice - {date.today().strftime('%B %Y')}"
    notes = request.form.get("notes", "").strip()

    # Fetch live data to freeze
    students = Student.query.filter_by(department=user.department)
    if class_id:
        students = students.filter_by(class_id=class_id)
    students = students.all()

    target_subjects = [db.session.get(Subject, subject_id)] if subject_id else Subject.query.filter_by(department=user.department).all()

    snapshot = DefaulterSnapshot(
        department=user.department,
        class_id=class_id,
        subject_id=subject_id,
        title=title,
        policy_summary=f"Min: {policy.min_attendance_percent}%, Deadline: {policy.defaulter_deadline or 'N/A'}",
        published_by_id=user.id,
        published_at=datetime.now(timezone.utc),
        notes=notes or None
    )
    db.session.add(snapshot)
    db.session.flush()

    total_count = 0
    defaulter_count = 0
    at_risk_count = 0

    for s in students:
        for subj in target_subjects:
            if not subj:
                continue
            assignment = TeacherAssignment.query.filter_by(class_id=s.class_id, subject_id=subj.id).first()
            if not assignment:
                continue

            conducted = LectureSession.query.filter_by(teacher_assignment_id=assignment.id, status="ENDED").count()
            attended = Attendance.query.join(LectureSession).filter(
                Attendance.student_id == s.student_id,
                LectureSession.teacher_assignment_id == assignment.id,
                Attendance.status.in_(["PRESENT", "LATE"])
            ).count()
            late = Attendance.query.join(LectureSession).filter(
                Attendance.student_id == s.student_id,
                LectureSession.teacher_assignment_id == assignment.id,
                Attendance.status == "LATE"
            ).count()

            exemptions = LeaveApplication.query.filter_by(student_id=s.student_id, status="APPROVED").count()

            stats = AttendanceCalculator.calculate_subject_attendance(
                attended_count=attended,
                total_conducted=conducted,
                late_count=late,
                approved_exemptions=exemptions,
                min_required_percent=policy.min_attendance_percent,
                at_risk_threshold_percent=policy.at_risk_threshold_percent,
                exemption_mode=policy.exemption_mode
            )

            total_count += 1
            if stats["is_defaulter"]:
                defaulter_count += 1
            if stats["is_at_risk"]:
                at_risk_count += 1

            # Save snapshot line item
            item = DefaulterSnapshotItem(
                snapshot_id=snapshot.id,
                student_id=s.student_id,
                student_name=s.name,
                roll_number=s.roll_number,
                class_name=s.academic_class.name if s.academic_class else "N/A",
                subject_code=subj.code,
                attendance_percentage=stats["effective_percentage"],
                attended_lectures=stats["attended"],
                total_lectures=stats["total"],
                exempted_lectures=stats["exemptions"],
                is_defaulter=stats["is_defaulter"],
                is_at_risk=stats["is_at_risk"],
                remarks=stats["status"]
            )
            db.session.add(item)

    snapshot.total_students = total_count
    snapshot.defaulter_count = defaulter_count
    snapshot.at_risk_count = at_risk_count

    db.session.commit()
    flash(f"Defaulter notice '{title}' published and archived successfully! ({defaulter_count} defaulters recorded).", "success")
    return redirect(url_for("hod.view_snapshot", snapshot_id=snapshot.id))

@hod_bp.route("/defaulters/snapshots")
def list_snapshots():
    """Lists all archived historical defaulter notices."""
    user = get_current_user()
    snapshots = (
        DefaulterSnapshot.query.filter_by(department=user.department)
        .order_by(DefaulterSnapshot.published_at.desc())
        .all()
    )
    return render_template("hod/snapshots.html", snapshots=snapshots)

@hod_bp.route("/defaulters/snapshots/<int:snapshot_id>")
def view_snapshot(snapshot_id):
    """Views an immutable historical defaulter notice snapshot with print support."""
    user = get_current_user()
    snapshot = DefaulterSnapshot.query.filter_by(id=snapshot_id, department=user.department).first_or_404()
    items = DefaulterSnapshotItem.query.filter_by(snapshot_id=snapshot.id).order_by(DefaulterSnapshotItem.roll_number.asc()).all()

    return render_template("hod/snapshot_view.html", snapshot=snapshot, items=items)

@hod_bp.route("/defaulters/snapshots/<int:snapshot_id>/export.csv")
def export_snapshot_csv(snapshot_id):
    """Exports a historical defaulter notice snapshot to CSV."""
    user = get_current_user()
    snapshot = DefaulterSnapshot.query.filter_by(id=snapshot_id, department=user.department).first_or_404()
    items = DefaulterSnapshotItem.query.filter_by(snapshot_id=snapshot.id).order_by(DefaulterSnapshotItem.roll_number.asc()).all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Roll No", "Student Name", "Student ID", "Class", "Subject",
        "Attended", "Total Conducted", "Exempted", "Attendance %", "Defaulter Status"
    ])
    for it in items:
        writer.writerow([
            it.roll_number or "",
            it.student_name,
            it.student_id,
            it.class_name,
            it.subject_code or "",
            it.attended_lectures,
            it.total_lectures,
            it.exempted_lectures,
            f"{it.attendance_percentage}%",
            "DEFAULTER" if it.is_defaulter else ("AT RISK" if it.is_at_risk else "REGULAR")
        ])

    filename = f"defaulter_notice_{snapshot.id}.csv"
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )

@hod_bp.route("/applications")
def list_applications():
    """Lists medical certificates and leave applications submitted by students."""
    user = get_current_user()
    status_filter = request.args.get("status", "PENDING").strip().upper()

    query = LeaveApplication.query.join(Student).filter(Student.department == user.department)
    if status_filter != "ALL":
        query = query.filter(LeaveApplication.status == status_filter)

    applications = query.order_by(LeaveApplication.created_at.desc()).all()

    return render_template(
        "hod/applications.html",
        applications=applications,
        status_filter=status_filter
    )

@hod_bp.route("/applications/<int:app_id>/review", methods=["POST"])
def review_application(app_id):
    """HOD approval or rejection of student medical/leave application with mandatory reason."""
    user = get_current_user()
    app_record = LeaveApplication.query.join(Student).filter(
        LeaveApplication.id == app_id,
        Student.department == user.department
    ).first_or_404()

    decision = request.form.get("decision", "").strip().upper()
    remarks = request.form.get("remarks", "").strip()

    if decision not in ("APPROVED", "REJECTED"):
        flash("Invalid decision. Must be APPROVED or REJECTED.", "danger")
        return redirect(url_for("hod.list_applications"))

    if not remarks:
        flash("A mandatory review remark or explanation is required.", "danger")
        return redirect(url_for("hod.list_applications"))

    app_record.status = decision
    app_record.reviewed_by_id = user.id
    app_record.reviewed_at = datetime.now(timezone.utc)
    app_record.review_remarks = remarks

    db.session.commit()
    flash(f"Application {app_record.reference_no} marked as {decision}.", "success")
    return redirect(url_for("hod.list_applications"))

@hod_bp.route("/exemptions", methods=["GET", "POST"])
def manual_exemptions():
    """Manual audited exemption workflow for granting/revoking attendance exemptions."""
    user = get_current_user()
    students = Student.query.filter_by(department=user.department).order_by(Student.roll_number.asc()).all()
    subjects = Subject.query.filter_by(department=user.department).all()

    if request.method == "POST":
        student_id = request.form.get("student_id", "").strip().upper()
        subject_id = request.form.get("subject_id", type=int)
        action = request.form.get("action", "GRANT").strip().upper()
        lectures_count = request.form.get("lectures_count", 1, type=int)
        reason = request.form.get("reason", "").strip()

        if not student_id or not reason:
            flash("Student ID and a mandatory reason are required.", "danger")
            return redirect(url_for("hod.manual_exemptions"))

        audit = ExemptionAuditLog(
            student_id=student_id,
            subject_id=subject_id if subject_id else None,
            granted_by_id=user.id,
            action=action,
            lectures_count=max(1, lectures_count),
            reason=reason,
            timestamp=datetime.now(timezone.utc)
        )
        db.session.add(audit)
        db.session.commit()

        flash(f"Exemption {action}ed for {student_id} ({lectures_count} lectures). Audit log created.", "success")
        return redirect(url_for("hod.manual_exemptions"))

    audit_logs = (
        ExemptionAuditLog.query.join(Student)
        .filter(Student.department == user.department)
        .order_by(ExemptionAuditLog.timestamp.desc())
        .limit(20)
        .all()
    )

    return render_template(
        "hod/exemptions.html",
        students=students,
        subjects=subjects,
        audit_logs=audit_logs
    )

@hod_bp.route("/audit")
def unified_audit():
    """Unified audit trail showing teacher corrections and HOD exemptions."""
    user = get_current_user()
    corrections = (
        AttendanceCorrectionAudit.query.join(Student)
        .filter(Student.department == user.department)
        .order_by(AttendanceCorrectionAudit.timestamp.desc())
        .limit(30)
        .all()
    )
    exemptions = (
        ExemptionAuditLog.query.join(Student)
        .filter(Student.department == user.department)
        .order_by(ExemptionAuditLog.timestamp.desc())
        .limit(30)
        .all()
    )
    return render_template(
        "hod/audit.html",
        corrections=corrections,
        exemptions=exemptions
    )

@hod_bp.route("/documents/<int:app_id>")
def download_document(app_id):
    """Secure document download endpoint for HOD reviewing attachments."""
    from flask import send_file
    from app.services.document_service import DocumentService
    user = get_current_user()
    app_record = LeaveApplication.query.join(Student).filter(
        LeaveApplication.id == app_id,
        Student.department == user.department
    ).first_or_404()

    if not app_record.attachment_filename:
        abort(404, description="No attachment for this application.")

    doc_service = DocumentService()
    file_path = doc_service.get_document_path(app_record.attachment_filename)
    if not file_path:
        abort(404, description="Attachment file not found on server.")

    return send_file(
        str(file_path),
        as_attachment=True,
        download_name=app_record.attachment_original_name or "document.pdf"
    )
