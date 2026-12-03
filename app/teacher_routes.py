"""Teacher Portal Routes for Smart Attendance System.

Provides:
- Teacher dashboard with assigned classes and subjects
- Class roster with student attendance percentages and defaulter risk status
- Start, conduct, and end live lecture sessions
- Live attendance tracking with on-time and late arrival metrics
- Audited attendance correction workflow
"""
import uuid
from datetime import datetime, timezone
from flask import (
    Blueprint, render_template, request, jsonify, redirect, url_for, flash,
    current_app, abort
)
from app.database import db
from app.auth import login_required, role_required, get_current_user
from app.models import (
    User, AcademicClass, Subject, TeacherAssignment, Student,
    LectureSession, Attendance, AttendanceCorrectionAudit, HODPolicy
)
from app.services.attendance_calculator import AttendanceCalculator

teacher_bp = Blueprint("teacher", __name__, url_prefix="/teacher")

@teacher_bp.before_request
@login_required
@role_required("TEACHER")
def require_teacher_role():
    """Guards all teacher routes to verified TEACHER accounts."""
    pass

@teacher_bp.route("/dashboard")
def dashboard():
    """Teacher dashboard listing assigned classes, subjects, and active lectures."""
    user = get_current_user()
    assignments = TeacherAssignment.query.filter_by(teacher_id=user.id).all()

    # Check if teacher currently has an active lecture session
    active_lecture = (
        LectureSession.query
        .join(TeacherAssignment)
        .filter(
            TeacherAssignment.teacher_id == user.id,
            LectureSession.status == "ACTIVE"
        )
        .order_by(LectureSession.start_time.desc())
        .first()
    )

    # Fetch recent lectures conducted by this teacher
    recent_lectures = (
        LectureSession.query
        .join(TeacherAssignment)
        .filter(TeacherAssignment.teacher_id == user.id)
        .order_by(LectureSession.start_time.desc())
        .limit(10)
        .all()
    )

    return render_template(
        "teacher/dashboard.html",
        user=user,
        assignments=assignments,
        active_lecture=active_lecture,
        recent_lectures=recent_lectures
    )

@teacher_bp.route("/classes/<int:assignment_id>")
def class_roster(assignment_id):
    """Shows class details, roster of students, and attendance stats for assigned subject."""
    user = get_current_user()
    assignment = TeacherAssignment.query.filter_by(id=assignment_id, teacher_id=user.id).first_or_404()

    academic_class = assignment.academic_class
    subject = assignment.subject
    students = Student.query.filter_by(class_id=academic_class.id).order_by(Student.roll_number.asc()).all()

    # Count total conducted lectures for this assignment
    total_lectures = LectureSession.query.filter_by(
        teacher_assignment_id=assignment.id,
        status="ENDED"
    ).count()

    # Active lecture if any
    active_lecture = LectureSession.query.filter_by(
        teacher_assignment_id=assignment.id,
        status="ACTIVE"
    ).first()

    # HOD policy for threshold
    dept_policy = HODPolicy.query.filter_by(department=academic_class.department).first()
    min_pct = dept_policy.min_attendance_percent if dept_policy else 75.0
    risk_pct = dept_policy.at_risk_threshold_percent if dept_policy else 80.0

    roster_data = []
    for s in students:
        # Count attendances in this subject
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

        stats = AttendanceCalculator.calculate_subject_attendance(
            attended_count=attended_count,
            total_conducted=total_lectures,
            late_count=late_count,
            min_required_percent=min_pct,
            at_risk_threshold_percent=risk_pct
        )

        roster_data.append({
            "student": s,
            "stats": stats
        })

    return render_template(
        "teacher/roster.html",
        assignment=assignment,
        academic_class=academic_class,
        subject=subject,
        roster=roster_data,
        total_lectures=total_lectures,
        active_lecture=active_lecture,
        min_pct=min_pct
    )

@teacher_bp.route("/lectures/start", methods=["POST"])
def start_lecture():
    """Starts a live lecture session with session token and late threshold."""
    user = get_current_user()
    assignment_id = request.form.get("assignment_id", type=int)
    assignment = TeacherAssignment.query.filter_by(id=assignment_id, teacher_id=user.id).first_or_404()

    # Verify no other active lecture for this assignment
    existing_active = LectureSession.query.filter_by(
        teacher_assignment_id=assignment.id,
        status="ACTIVE"
    ).first()

    if existing_active:
        flash(f"An active lecture session is already running for {assignment.subject.name}.", "info")
        return redirect(url_for("teacher.live_lecture", lecture_id=existing_active.id))

    late_thresh = request.form.get("late_threshold_minutes", 10, type=int)
    duration_mins = request.form.get("duration_minutes", late_thresh, type=int) or 10
    topic = request.form.get("topic", "").strip()

    # Generate unique 8-character uppercase session code
    session_token = f"LEC-{uuid.uuid4().hex[:6].upper()}"

    new_lecture = LectureSession(
        session_token=session_token,
        teacher_assignment_id=assignment.id,
        start_time=datetime.now(timezone.utc),
        status="ACTIVE",
        attendance_status="OPEN",
        attendance_duration_minutes=duration_mins,
        late_threshold_minutes=late_thresh,
        topic=topic or None
    )
    db.session.add(new_lecture)
    db.session.commit()

    # State B: Start live countdown on LCD
    current_app.lcd_service.start_lecture_countdown(
        lecture_id=new_lecture.id,
        subject_name=assignment.subject.name,
        subject_code=assignment.subject.code,
        duration_minutes=duration_mins,
        closes_at=new_lecture.attendance_closes_at
    )

    flash(f"Lecture started for {assignment.subject.name} ({assignment.academic_class.name}). Attendance window open for {duration_mins} minutes!", "success")
    return redirect(url_for("teacher.live_lecture", lecture_id=new_lecture.id))

@teacher_bp.route("/lectures/<int:lecture_id>/live")
def live_lecture(lecture_id):
    """Live lecture control panel showing live attendance metrics, scanner, and roster."""
    user = get_current_user()
    lecture = LectureSession.query.join(TeacherAssignment).filter(
        LectureSession.id == lecture_id,
        TeacherAssignment.teacher_id == user.id
    ).first_or_404()

    assignment = lecture.assignment
    students = Student.query.filter_by(class_id=assignment.class_id).order_by(Student.roll_number.asc()).all()
    attendances = Attendance.query.filter_by(lecture_id=lecture.id).all()
    att_map = {a.student_id: a for a in attendances}

    present_count = sum(1 for a in attendances if a.status in ("PRESENT", "LATE"))
    late_count = sum(1 for a in attendances if a.status == "LATE")
    total_students = len(students)
    absent_count = max(0, total_students - present_count)
    pct = round((present_count / total_students) * 100, 1) if total_students > 0 else 0.0

    return render_template(
        "teacher/live_lecture.html",
        lecture=lecture,
        assignment=assignment,
        students=students,
        att_map=att_map,
        present_count=present_count,
        late_count=late_count,
        absent_count=absent_count,
        pct=pct,
        total_students=total_students
    )

@teacher_bp.route("/lectures/<int:lecture_id>/close_attendance", methods=["GET", "POST"])
def close_attendance(lecture_id):
    """State F: Teacher confirms closure of attendance window while lecture continues in progress."""
    user = get_current_user()
    lecture = LectureSession.query.join(TeacherAssignment).filter(
        LectureSession.id == lecture_id,
        TeacherAssignment.teacher_id == user.id
    ).first_or_404()

    if lecture.status == "ACTIVE":
        lecture.attendance_status = "CLOSED"
        lecture.attendance_closed_at = datetime.now(timezone.utc)
        lecture.attendance_closed_by_user_id = user.id
        db.session.commit()

        # Update LCD to State F: LECTURE IN PROG / ATTENDANCE DONE
        current_app.lcd_service.close_attendance()

        flash(f"Attendance window for lecture #{lecture.id} closed. Lecture remains in progress.", "info")

    if request.is_json:
        return jsonify({
            "success": True,
            "attendance_status": "CLOSED",
            "message": "Attendance collection closed."
        })
    return redirect(url_for("teacher.live_lecture", lecture_id=lecture.id))

@teacher_bp.route("/lectures/<int:lecture_id>/end", methods=["GET", "POST"])
def end_lecture(lecture_id):
    """State G: Ends live lecture session, finalizing attendance and returning LCD to standby."""
    user = get_current_user()
    lecture = LectureSession.query.join(TeacherAssignment).filter(
        LectureSession.id == lecture_id,
        TeacherAssignment.teacher_id == user.id
    ).first_or_404()

    if lecture.status == "ACTIVE":
        lecture.status = "ENDED"
        lecture.end_time = datetime.now(timezone.utc)
        if lecture.attendance_status == "OPEN":
            lecture.attendance_status = "CLOSED"
            lecture.attendance_closed_at = datetime.now(timezone.utc)
            lecture.attendance_closed_by_user_id = user.id
        db.session.commit()

        # State G -> State A: Release active LCD state and return to Standby
        current_app.lcd_service.end_lecture()

        flash(f"Lecture session #{lecture.id} concluded. LCD returned to standby.", "info")

    return redirect(url_for("teacher.live_lecture", lecture_id=lecture.id))

@teacher_bp.route("/api/lectures/<int:lecture_id>/stats")
def lecture_live_stats(lecture_id):
    """JSON API for real-time live attendance polling on teacher screen."""
    user = get_current_user()
    lecture = LectureSession.query.join(TeacherAssignment).filter(
        LectureSession.id == lecture_id,
        TeacherAssignment.teacher_id == user.id
    ).first_or_404()

    # Sync LCD expiration if attendance window expired
    if lecture.status == "ACTIVE" and lecture.attendance_status == "OPEN":
        if lecture.is_attendance_expired():
            current_app.lcd_service.expire_attendance()

    assignment = lecture.assignment
    total_students = len(assignment.academic_class.students)
    attendances = Attendance.query.filter_by(lecture_id=lecture.id).all()

    present_count = sum(1 for a in attendances if a.status in ("PRESENT", "LATE"))
    late_count = sum(1 for a in attendances if a.status == "LATE")
    absent_count = max(0, total_students - present_count)
    pct = round((present_count / total_students) * 100, 1) if total_students > 0 else 0.0

    records = [
        {
            "student_id": a.student_id,
            "student_name": a.student.name if a.student else "",
            "roll_number": a.student.roll_number if a.student else None,
            "status": a.status,
            "is_late": a.is_late,
            "time": a.timestamp.strftime("%I:%M:%S %p")
        }
        for a in attendances
    ]

    return jsonify({
        "status": lecture.status,
        "is_active": lecture.status == "ACTIVE",
        "attendance_status": lecture.attendance_status,
        "is_attendance_open": lecture.is_attendance_open(),
        "is_attendance_expired": lecture.is_attendance_expired(),
        "remaining_seconds": lecture.remaining_attendance_seconds(),
        "present_count": present_count,
        "late_count": late_count,
        "absent_count": absent_count,
        "total_students": total_students,
        "attendance_pct": pct,
        "records": records
    })

@teacher_bp.route("/lectures/<int:lecture_id>/correct", methods=["POST"])
def correct_attendance_route(lecture_id):
    """Audited attendance status correction by teacher."""
    user = get_current_user()
    lecture = LectureSession.query.join(TeacherAssignment).filter(
        LectureSession.id == lecture_id,
        TeacherAssignment.teacher_id == user.id
    ).first_or_404()

    student_id = request.form.get("student_id", "").strip().upper()
    new_status = request.form.get("new_status", "").strip().upper()
    reason = request.form.get("reason", "").strip()

    if not student_id or not new_status or not reason:
        flash("Student ID, new status, and a mandatory reason are required.", "danger")
        return redirect(url_for("teacher.live_lecture", lecture_id=lecture.id))

    res = current_app.attendance_service.correct_attendance(
        lecture_id=lecture.id,
        student_id=student_id,
        new_status=new_status,
        reason=reason,
        changed_by_user_id=user.id
    )

    if res["success"]:
        flash(f"Correction saved: {student_id} updated to {new_status}. Audit record created.", "success")
    else:
        flash(f"Correction failed: {res['message']}", "warning")

    return redirect(url_for("teacher.live_lecture", lecture_id=lecture.id))
