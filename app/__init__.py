"""Flask Application Factory for Smart Attendance System."""
import os
import logging
from flask import Flask
from dotenv import load_dotenv

from app.database import db
from app.services.qr_service import QRService
from app.services.lcd_service import LCDService
from app.services.attendance import AttendanceService

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger(__name__)

def create_app(test_config=None) -> Flask:
    # Load environment variables from .env file
    load_dotenv()

    app = Flask(__name__, instance_relative_config=True)

    # Ensure instance directory exists first
    try:
        os.makedirs(app.instance_path, exist_ok=True)
    except OSError:
        pass

    from pathlib import Path
    default_db_file = Path(app.instance_path, "smart_attendance.db").resolve()
    env_db_url = os.getenv("DATABASE_URL")
    if env_db_url and env_db_url.startswith("sqlite:///instance/"):
        # Resolve relative to instance directory
        rel_name = env_db_url.replace("sqlite:///instance/", "")
        db_uri = f"sqlite:///{Path(app.instance_path, rel_name).resolve().as_posix()}"
    elif env_db_url:
        db_uri = env_db_url
    else:
        db_uri = f"sqlite:///{default_db_file.as_posix()}"

    # Base configuration defaults
    app.config.from_mapping(
        SECRET_KEY=os.getenv("SECRET_KEY", "smart-attendance-dev-secret-key-32890"),
        SQLALCHEMY_DATABASE_URI=db_uri,
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        ARDUINO_PORT=os.getenv("ARDUINO_PORT", "COM9"),
        ARDUINO_BAUDRATE=int(os.getenv("ARDUINO_BAUDRATE", "9600")),
        ARDUINO_ENABLED=os.getenv("ARDUINO_ENABLED", "true").lower() in ("true", "1", "yes"),
        ENABLE_DEMO_ROLE_SWITCH=os.getenv("ENABLE_DEMO_ROLE_SWITCH", "false").lower() in ("true", "1", "yes"),
        # Session cookie security configuration
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.getenv("SESSION_COOKIE_SECURE", "false").lower() in ("true", "1", "yes")
    )

    if test_config:
        app.config.update(test_config)

    # Initialize SQLite Database
    db.init_app(app)

    # Initialize Services
    qr_service = QRService(secret_key=app.config["SECRET_KEY"])
    lcd_service = LCDService(
        port=app.config["ARDUINO_PORT"],
        baudrate=app.config["ARDUINO_BAUDRATE"],
        enabled=app.config["ARDUINO_ENABLED"]
    )
    attendance_service = AttendanceService(qr_service=qr_service, lcd_service=lcd_service)

    from app.services.document_service import DocumentService
    document_service = DocumentService()

    # Attach services to app for easy access in views and blueprints
    app.qr_service = qr_service
    app.lcd_service = lcd_service
    app.attendance_service = attendance_service
    app.document_service = document_service

    # Context processor to inject common variables into all templates
    from app.auth import get_current_user
    @app.context_processor
    def inject_template_globals():
        return {
            "lcd_service": app.lcd_service,
            "current_user": get_current_user()
        }

    # Register routes and portals
    from app.routes import main_bp
    from app.auth import auth_bp
    from app.teacher_routes import teacher_bp
    from app.hod_routes import hod_bp
    from app.student_routes import student_bp

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(teacher_bp)
    app.register_blueprint(hod_bp)
    app.register_blueprint(student_bp)

    # Custom Error Handlers
    from flask import render_template, request, jsonify

    @app.errorhandler(403)
    def forbidden_error(e):
        if request.is_json or request.path.startswith("/api/"):
            return jsonify({
                "error": "Forbidden",
                "message": str(getattr(e, "description", "Access forbidden")),
                "status_code": 403
            }), 403
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found_error(e):
        if request.is_json or request.path.startswith("/api/"):
            return jsonify({
                "error": "Not Found",
                "message": "Resource not found",
                "status_code": 404
            }), 404
        return render_template("errors/404.html"), 404

    # CLI command to create HOD account
    @app.cli.command("create-hod")
    def create_hod_cli():
        """Creates the initial HOD account securely via terminal command."""
        from scripts.init_hod import main as init_hod_main
        init_hod_main()

    # Auto-create tables if they don't exist
    with app.app_context():
        db.create_all()
        # Ensure migration columns for lecture_sessions exist without altering or resetting data
        try:
            with db.engine.connect() as conn:
                cols = [r[1] for r in conn.execute(db.text("PRAGMA table_info(lecture_sessions)")).fetchall()]
                if cols:
                    if "attendance_status" not in cols:
                        conn.execute(db.text("ALTER TABLE lecture_sessions ADD COLUMN attendance_status VARCHAR(32) DEFAULT 'OPEN'"))
                    if "attendance_duration_minutes" not in cols:
                        conn.execute(db.text("ALTER TABLE lecture_sessions ADD COLUMN attendance_duration_minutes INTEGER DEFAULT 10"))
                    if "attendance_closed_at" not in cols:
                        conn.execute(db.text("ALTER TABLE lecture_sessions ADD COLUMN attendance_closed_at DATETIME"))
                    if "attendance_closed_by_user_id" not in cols:
                        conn.execute(db.text("ALTER TABLE lecture_sessions ADD COLUMN attendance_closed_by_user_id INTEGER"))
                    conn.commit()
        except Exception as e:
            logger.warning(f"Database column migration check notice: {e}")

        # Reconstruct LCD state from active lecture on startup (Server restart recovery)
        try:
            from app.models import LectureSession
            active_lec = LectureSession.query.filter_by(status="ACTIVE").order_by(LectureSession.start_time.desc()).first()
            if active_lec:
                subj_name = active_lec.assignment.subject.name if active_lec.assignment and active_lec.assignment.subject else "Lecture"
                subj_code = active_lec.assignment.subject.code if active_lec.assignment and active_lec.assignment.subject else ""
                app.lcd_service.recover_lecture_session(
                    lecture_id=active_lec.id,
                    subject_name=subj_name,
                    subject_code=subj_code,
                    closes_at=active_lec.attendance_closes_at,
                    attendance_status=active_lec.attendance_status
                )
            else:
                app.lcd_service.display_standby()
        except Exception as e:
            logger.warning(f"LCD startup state recovery notice: {e}")

    logger.info("Smart Attendance System initialized successfully with Teacher, HOD, and Student portals.")
    return app
