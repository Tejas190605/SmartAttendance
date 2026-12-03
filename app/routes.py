"""Web and API routes for Smart Attendance System."""
from datetime import datetime, date
from flask import (
    Blueprint, render_template, request, jsonify, redirect, url_for, flash,
    Response, current_app, send_file
)
import io
from app.database import db
from app.models import Student, Attendance
from app.auth import role_required

main_bp = Blueprint("main", __name__)

@main_bp.route("/")
def dashboard():
    """Root route redirecting users to their role-specific portal or login page."""
    from app.auth import get_current_user, get_portal_redirect
    user = get_current_user()
    if user and user.is_active:
        return redirect(get_portal_redirect(user.role))
    return redirect(url_for("auth.login"))

@main_bp.route("/students", methods=["GET", "POST"])
def students():
    """Student registration and list page."""
    if request.method == "POST":
        student_id = request.form.get("student_id", "").strip().upper()
        name = request.form.get("name", "").strip()
        department = request.form.get("department", "").strip()

        if not student_id or not name:
            flash("Student ID and Full Name are required.", "danger")
            return redirect(url_for("main.students"))

        # Check for duplicate student ID
        existing = Student.query.filter_by(student_id=student_id).first()
        if existing:
            flash(f"Student ID '{student_id}' is already registered.", "warning")
            return redirect(url_for("main.students"))

        try:
            new_student = Student(
                student_id=student_id,
                name=name,
                department=department or None
            )
            db.session.add(new_student)
            db.session.commit()
            flash(f"Student {name} ({student_id}) successfully registered!", "success")
        except Exception as e:
            db.session.rollback()
            flash(f"Failed to register student: {str(e)}", "danger")

        return redirect(url_for("main.students"))

    # GET request
    search_q = request.args.get("q", "").strip()
    query = Student.query
    if search_q:
        term = f"%{search_q}%"
        query = query.filter(
            (Student.student_id.ilike(term)) |
            (Student.name.ilike(term)) |
            (Student.department.ilike(term))
        )
    student_list = query.order_by(Student.student_id.asc()).all()

    return render_template(
        "students.html",
        students=student_list,
        search_q=search_q
    )

@main_bp.route("/students/<student_id>/qr")
def student_qr(student_id):
    """Dedicated printable QR badge card for a student."""
    student = Student.query.filter_by(student_id=student_id).first_or_404()
    qr_bundle = current_app.qr_service.generate_student_qr_bundle(student.student_id)
    return render_template("student_qr.html", student=student, qr_bundle=qr_bundle)

@main_bp.route("/students/<student_id>/qr.png")
def student_qr_png(student_id):
    """Raw QR PNG image endpoint for downloading."""
    student = Student.query.filter_by(student_id=student_id).first_or_404()
    token = current_app.qr_service.generate_token(student.student_id)
    img_bytes = current_app.qr_service.generate_qr_image_bytes(token)
    return Response(
        img_bytes,
        mimetype="image/png",
        headers={
            "Content-Disposition": f'attachment; filename="QR_{student.student_id}.png"'
        }
    )

@main_bp.route("/students/<student_id>/delete", methods=["POST"])
@role_required("HOD", "TEACHER")
def delete_student(student_id):
    """Deletes a student and their attendance records."""
    student = Student.query.filter_by(student_id=student_id).first_or_404()
    try:
        db.session.delete(student)
        db.session.commit()
        flash(f"Student {student.name} ({student_id}) was deleted.", "info")
    except Exception as e:
        db.session.rollback()
        flash(f"Failed to delete student: {str(e)}", "danger")
    return redirect(url_for("main.students"))

@main_bp.route("/scan")
def scanner():
    """Smartphone-friendly QR scanner page with camera and manual fallback."""
    from app.models import LectureSession, TeacherAssignment
    from app.auth import get_current_user

    lcd_status = current_app.lcd_service.get_status()
    user = get_current_user()

    # 1. Check if specific lecture_id was provided in URL query
    lecture_id = request.args.get("lecture_id", type=int)
    active_lecture = None
    if lecture_id:
        active_lecture = LectureSession.query.get(lecture_id)

    # 2. If logged in as TEACHER, find their active lecture session
    if not active_lecture and user and user.role == "TEACHER":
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

    # 3. Fallback: find any system-wide active lecture
    if not active_lecture:
        active_lecture = (
            LectureSession.query
            .filter_by(status="ACTIVE")
            .order_by(LectureSession.start_time.desc())
            .first()
        )

    return render_template(
        "scanner.html",
        lcd_status=lcd_status,
        active_lecture=active_lecture,
        user=user
    )

@main_bp.route("/api/attendance/mark", methods=["POST"])
def api_mark_attendance():
    """API endpoint to record attendance via QR token or manual ID, with optional lecture session binding."""
    data = request.get_json(silent=True) or request.form.to_dict()
    
    token = data.get("token")
    raw_id = data.get("student_id")
    target_date = data.get("date")
    lecture_id = data.get("lecture_id")

    if lecture_id:
        try:
            lecture_id = int(lecture_id)
        except (ValueError, TypeError):
            lecture_id = None

    if lecture_id:
        result = current_app.attendance_service.mark_attendance_for_lecture(
            lecture_id=lecture_id,
            token=token,
            raw_student_id=raw_id,
            source="QR_SCAN" if token else "MANUAL"
        )
    elif token:
        result = current_app.attendance_service.mark_attendance_by_token(
            token=token,
            attendance_date=target_date
        )
    elif raw_id:
        result = current_app.attendance_service.mark_attendance_by_student_id(
            raw_student_id=raw_id,
            attendance_date=target_date
        )
    else:
        current_app.lcd_service.display_invalid("MISSING DATA")
        return jsonify({
            "success": False,
            "status": "INVALID",
            "message": "Either 'token' or 'student_id' must be provided."
        }), 400

    # Determine status code
    status_code = 200
    if result.get("status") == "DUPLICATE":
        status_code = 409
    elif result.get("status") in ("INVALID", "INVALID_STUDENT", "INVALID_LECTURE", "LECTURE_ENDED", "ATTENDANCE_CLOSED", "ATTENDANCE_EXPIRED"):
        status_code = 400
    elif result.get("status") == "WRONG_CLASS":
        status_code = 403
    elif result.get("status") == "ERROR":
        status_code = 500

    return jsonify(result), status_code

@main_bp.route("/attendance")
def attendance_history():
    """Searchable attendance log with date filtering and CSV export link."""
    date_filter = request.args.get("date", date.today().isoformat()).strip()
    search_q = request.args.get("q", "").strip()

    records = current_app.attendance_service.get_attendance_history(
        date_filter=date_filter if date_filter else None,
        query_text=search_q if search_q else None
    )

    return render_template(
        "attendance.html",
        records=[r.to_dict() for r in records],
        date_filter=date_filter,
        search_q=search_q
    )

@main_bp.route("/attendance/export")
def attendance_export():
    """CSV export of attendance records."""
    date_filter = request.args.get("date", "").strip()
    csv_content = current_app.attendance_service.export_attendance_csv(
        date_filter=date_filter if date_filter else None
    )
    filename = f"attendance_{date_filter or 'all'}.csv"
    return Response(
        csv_content,
        mimetype="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"'
        }
    )

@main_bp.route("/settings")
@role_required("HOD", "TEACHER")
def settings():
    """Hardware diagnostics and COM port configuration."""
    lcd_status = current_app.lcd_service.get_status()
    return render_template("settings.html", lcd_status=lcd_status)

@main_bp.route("/api/lcd/test", methods=["POST"])
@role_required("HOD", "TEACHER")
def api_lcd_test():
    """Sends a test ping to the Arduino LCD."""
    now_str = datetime.now().strftime("%H:%M:%S")
    ok = current_app.lcd_service.display_custom("SMART ATTENDANCE", f"TEST OK {now_str}")
    status = current_app.lcd_service.get_status()
    if ok:
        return jsonify({
            "success": True,
            "message": "Test message sent to LCD successfully!",
            "status": status
        })
    return jsonify({
        "success": False,
        "message": f"Failed to send to LCD: {status.get('last_error') or 'Not connected'}",
        "status": status
    }), 503

@main_bp.route("/api/lcd/configure", methods=["POST"])
@role_required("HOD", "TEACHER")
def api_lcd_configure():
    """Updates Arduino COM port and attempts reconnection."""
    port = request.form.get("port", "").strip().upper()
    baud = request.form.get("baudrate", "9600").strip()

    if not port:
        flash("COM Port cannot be empty.", "danger")
        return redirect(url_for("main.settings"))

    baud_int = int(baud) if baud.isdigit() else 9600
    success = current_app.lcd_service.update_port(new_port=port, new_baud=baud_int)
    
    if success:
        flash(f"Successfully connected to Arduino on {port}!", "success")
    else:
        last_err = current_app.lcd_service.last_error
        flash(f"Could not connect to {port}. Error: {last_err}", "warning")

    return redirect(url_for("main.settings"))

@main_bp.route("/ca.crt")
@main_bp.route("/ca.pem")
def download_ca():
    """Serves the Local Root CA certificate for mobile device installation."""
    import os
    from pathlib import Path
    project_root = Path(current_app.root_path).parent
    ca_path = project_root / "certs" / "ca.crt"
    if not ca_path.exists():
        return jsonify({
            "error": "Root CA certificate not found.",
            "hint": "Run 'python scripts/generate_certs.py' to generate certificates."
        }), 404
    
    with open(ca_path, "rb") as f:
        cert_data = f.read()

    return Response(
        cert_data,
        mimetype="application/x-x509-ca-cert",
        headers={
            "Content-Disposition": 'attachment; filename="smartattendance_ca.crt"'
        }
    )

