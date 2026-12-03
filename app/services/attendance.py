"""Attendance service managing attendance validation, recording, duplicate prevention,
lecture session attendance, on-time/late evaluation, dashboard statistics, and CSV export.
"""
from datetime import datetime, timezone, date
import csv
import io
import logging
from typing import Optional, Dict, Any, List
from sqlalchemy.exc import IntegrityError, DatabaseError, SQLAlchemyError

from app.database import db
from app.models import (
    Student, Attendance, LectureSession, TeacherAssignment,
    AttendanceCorrectionAudit
)
from app.services.qr_service import QRService
from app.services.lcd_service import LCDService
from app.services.attendance_calculator import AttendanceCalculator

logger = logging.getLogger(__name__)

class AttendanceService:
    def __init__(self, qr_service: QRService, lcd_service: LCDService):
        self.qr_service = qr_service
        self.lcd_service = lcd_service

    # -----------------------------------------------------------------------
    # 1. Lecture-Session Attendance Marking (Teacher Active Session)
    # -----------------------------------------------------------------------
    def mark_attendance_for_lecture(
        self,
        lecture_id: int,
        token: Optional[str] = None,
        raw_student_id: Optional[str] = None,
        source: str = "QR_SCAN"
    ) -> Dict[str, Any]:
        """Marks attendance for a student in a specific active lecture session.
        
        Validates:
        - Lecture existence and ACTIVE status (rejects post-closure scans)
        - Student registration
        - Class enrollment match
        - Duplicate scans for the same lecture
        - Calculates on-time vs late arrival using server-side timestamps
        - Updates LCD with appropriate feedback
        """
        lecture = db.session.get(LectureSession, lecture_id)
        if not lecture:
            self.lcd_service.display_invalid("NO LECTURE")
            return {
                "success": False,
                "status": "INVALID_LECTURE",
                "message": f"Lecture session #{lecture_id} does not exist."
            }

        if lecture.status != "ACTIVE":
            logger.info(f"Scan rejected for lecture #{lecture.id}: lecture status is '{lecture.status}'.")
            self.lcd_service.display_lecture_ended()
            return {
                "success": False,
                "status": "LECTURE_ENDED",
                "message": "This lecture session has ended. Attendance marking is closed."
            }

        # Check if attendance window is closed by teacher
        if lecture.attendance_status == "CLOSED":
            logger.info(f"Scan rejected for lecture #{lecture.id}: attendance window is CLOSED.")
            self.lcd_service.display_attendance_closed()
            return {
                "success": False,
                "status": "ATTENDANCE_CLOSED",
                "message": "Attendance window for this lecture is closed. New scans are not permitted."
            }

        # Check if attendance window expired by time
        if lecture.is_attendance_expired():
            logger.info(f"Scan rejected for lecture #{lecture.id}: attendance window has EXPIRED.")
            lecture.attendance_status = "EXPIRED"
            try:
                db.session.commit()
            except Exception:
                db.session.rollback()
            self.lcd_service.display_attendance_closed()
            return {
                "success": False,
                "status": "ATTENDANCE_EXPIRED",
                "message": "Attendance window has expired. Scans are no longer accepted."
            }

        # Resolve student ID from token or raw ID
        student_id = None
        if token:
            is_valid, decoded_id, err = self.qr_service.verify_token(token)
            if not is_valid:
                logger.warning(f"Invalid QR scan attempted in lecture #{lecture.id}: {err}")
                self.lcd_service.display_unknown_qr()
                return {
                    "success": False,
                    "status": "INVALID",
                    "message": err or "Invalid or tampered QR code token."
                }
            student_id = decoded_id
        elif raw_student_id:
            student_id = raw_student_id.strip().upper()
        else:
            self.lcd_service.display_invalid("EMPTY ID")
            return {
                "success": False,
                "status": "INVALID",
                "message": "Either 'token' or 'student_id' must be provided."
            }

        # 1. Look up student
        student = Student.query.filter_by(student_id=student_id).first()
        if not student:
            logger.info(f"Scan rejected in lecture #{lecture.id}: Student '{student_id}' does not exist.")
            self.lcd_service.display_unknown_qr()
            return {
                "success": False,
                "status": "INVALID_STUDENT",
                "message": f"Student ID '{student_id}' is not registered in the system."
            }

        # 2. Check class enrollment
        assignment = lecture.assignment
        if student.class_id and assignment and student.class_id != assignment.class_id:
            class_name = assignment.academic_class.name if assignment.academic_class else "Unknown"
            logger.warning(f"Scan rejected: Student {student.student_id} is not enrolled in lecture class '{class_name}'.")
            self.lcd_service.display_wrong_class()
            return {
                "success": False,
                "status": "WRONG_CLASS",
                "message": f"Student {student.name} ({student.student_id}) is not enrolled in class '{class_name}'."
            }

        # 3. Check for duplicate attendance in this lecture session
        existing = Attendance.query.filter_by(
            student_id=student.student_id,
            lecture_id=lecture.id
        ).first()

        if existing:
            logger.info(f"Duplicate scan rejected: {student.student_id} already marked in lecture #{lecture.id}.")
            self.lcd_service.display_duplicate_lecture()
            return {
                "success": False,
                "status": "DUPLICATE",
                "message": f"Attendance already recorded for {student.name} in this lecture session.",
                "student": student.to_dict(),
                "existing_record": existing.to_dict()
            }

        # 4. Server-side timestamp and on-time / late calculation
        now_utc = datetime.now(timezone.utc)
        start_utc = lecture.start_time
        if start_utc.tzinfo is None:
            start_utc = start_utc.replace(tzinfo=timezone.utc)

        elapsed_seconds = (now_utc - start_utc).total_seconds()
        elapsed_minutes = max(0.0, elapsed_seconds / 60.0)

        is_late = elapsed_minutes > float(lecture.late_threshold_minutes)
        status = "LATE" if is_late else "PRESENT"
        today_str = now_utc.strftime("%Y-%m-%d")

        new_attendance = Attendance(
            student_id=student.student_id,
            attendance_date=today_str,
            timestamp=now_utc,
            marked_at=now_utc,
            status=status,
            source=source,
            lecture_id=lecture.id,
            is_late=is_late
        )

        lecture_id_val = lecture.id
        try:
            db.session.add(new_attendance)
            db.session.commit()
        except (IntegrityError, DatabaseError) as e:
            db.session.rollback()
            if "UNIQUE" in str(e).upper() or isinstance(e, IntegrityError):
                self.lcd_service.display_duplicate_lecture()
                return {
                    "success": False,
                    "status": "DUPLICATE",
                    "message": f"Attendance already recorded for {student.name} in this lecture.",
                    "student": student.to_dict()
                }
            logger.error(f"Database error in lecture #{lecture_id_val}: {e}", exc_info=True)
            self.lcd_service.display_error("DATABASE ERROR")
            return {
                "success": False,
                "status": "ERROR",
                "message": "A database error occurred while recording attendance."
            }
        except Exception as e:
            db.session.rollback()
            logger.error(f"Database error in lecture #{lecture_id_val}: {e}", exc_info=True)
            self.lcd_service.display_error("DATABASE ERROR")
            return {
                "success": False,
                "status": "ERROR",
                "message": "A database error occurred while recording attendance."
            }

        # 5. LCD feedback
        if is_late:
            time_display = now_utc.astimezone().strftime("%I:%M %p")
            self.lcd_service.display_late(student.name, time_display)
        else:
            self.lcd_service.display_on_time(student.name)

        # 6. Live stats for API response
        total_class_students = len(assignment.academic_class.students) if assignment and assignment.academic_class else 0
        present_count = Attendance.query.filter_by(lecture_id=lecture.id).count()
        absent_count = max(0, total_class_students - present_count)

        return {
            "success": True,
            "status": "SUCCESS",
            "attendance_status": status,
            "is_late": is_late,
            "message": f"Attendance marked ({'Late' if is_late else 'On-Time'}) for {student.name}!",
            "student": student.to_dict(),
            "attendance": new_attendance.to_dict(),
            "live_stats": {
                "present_count": present_count,
                "absent_count": absent_count,
                "total_class_students": total_class_students
            }
        }

    # -----------------------------------------------------------------------
    # 2. Legacy / Standalone Attendance Marking (Date-Based Fallback)
    # -----------------------------------------------------------------------
    def mark_attendance_by_token(self, token: str, attendance_date: Optional[str] = None) -> Dict[str, Any]:
        """Validates signed QR token and records attendance."""
        is_valid, student_id, error_msg = self.qr_service.verify_token(token)
        if not is_valid:
            logger.warning(f"Invalid QR scan attempted: {error_msg}")
            self.lcd_service.display_invalid("BAD QR TOKEN")
            return {
                "success": False,
                "status": "INVALID",
                "message": error_msg or "Invalid or corrupted QR code token."
            }
        return self._record_attendance_internal(student_id, source="QR_SCAN", attendance_date=attendance_date)

    def mark_attendance_by_student_id(self, raw_student_id: str, attendance_date: Optional[str] = None) -> Dict[str, Any]:
        """Records attendance via manual student ID fallback."""
        if not raw_student_id or not raw_student_id.strip():
            self.lcd_service.display_invalid("EMPTY ID")
            return {
                "success": False,
                "status": "INVALID",
                "message": "Student ID cannot be empty."
            }
        student_id = raw_student_id.strip().upper()
        return self._record_attendance_internal(student_id, source="MANUAL", attendance_date=attendance_date)

    def _record_attendance_internal(self, student_id: str, source: str, attendance_date: Optional[str] = None) -> Dict[str, Any]:
        """Internal worker checking student existence, duplicates, and saving record."""
        target_date = attendance_date or date.today().isoformat()
        
        # 1. Lookup student
        student = Student.query.filter_by(student_id=student_id).first()
        if not student:
            logger.info(f"Attendance rejected: Student '{student_id}' does not exist.")
            self.lcd_service.display_unknown_student(student_id)
            return {
                "success": False,
                "status": "INVALID_STUDENT",
                "message": f"Student ID '{student_id}' is not registered in the system."
            }

        # 2. Check for duplicate on the same date
        existing = Attendance.query.filter_by(
            student_id=student.student_id,
            attendance_date=target_date
        ).first()

        if existing:
            logger.info(f"Duplicate attendance attempted: {student.student_id} already marked for {target_date}.")
            self.lcd_service.display_duplicate(student.name)
            return {
                "success": False,
                "status": "DUPLICATE",
                "message": f"Attendance already recorded for {student.name} today ({target_date}).",
                "student": student.to_dict(),
                "existing_record": existing.to_dict()
            }

        # 3. Create attendance record
        new_attendance = Attendance(
            student_id=student.student_id,
            attendance_date=target_date,
            timestamp=datetime.now(timezone.utc),
            marked_at=datetime.now(timezone.utc),
            status="PRESENT",
            source=source
        )

        try:
            db.session.add(new_attendance)
            db.session.commit()
            logger.info(f"Attendance marked successfully: {student.name} ({student.student_id}) on {target_date}")
            self.lcd_service.display_success(student.name)
            return {
                "success": True,
                "status": "SUCCESS",
                "message": f"Attendance successfully marked for {student.name}!",
                "student": student.to_dict(),
                "attendance": new_attendance.to_dict()
            }
        except IntegrityError:
            db.session.rollback()
            self.lcd_service.display_duplicate(student.name)
            return {
                "success": False,
                "status": "DUPLICATE",
                "message": f"Attendance already recorded for {student.name} today.",
                "student": student.to_dict()
            }
        except Exception as e:
            db.session.rollback()
            logger.error(f"Failed to record attendance: {e}", exc_info=True)
            self.lcd_service.display_error("DATABASE ERROR")
            return {
                "success": False,
                "status": "ERROR",
                "message": "A database error occurred while recording attendance."
            }

    # -----------------------------------------------------------------------
    # 3. Attendance Corrections (Audited Process)
    # -----------------------------------------------------------------------
    def correct_attendance(
        self,
        lecture_id: int,
        student_id: str,
        new_status: str,
        reason: str,
        changed_by_user_id: int
    ) -> Dict[str, Any]:
        """Explicit, audited process for correcting an attendance mistake.
        
        Never silently rewrites historical records; creates an immutable audit entry.
        """
        lecture = db.session.get(LectureSession, lecture_id)
        if not lecture:
            return {"success": False, "message": "Lecture not found."}

        student = Student.query.filter_by(student_id=student_id).first()
        if not student:
            return {"success": False, "message": "Student not found."}

        existing_att = Attendance.query.filter_by(
            lecture_id=lecture.id,
            student_id=student.student_id
        ).first()

        old_status = existing_att.status if existing_att else "ABSENT"

        if new_status == old_status:
            return {"success": False, "message": f"Student is already marked as {new_status}."}

        if new_status in ("PRESENT", "LATE"):
            if not existing_att:
                existing_att = Attendance(
                    student_id=student.student_id,
                    attendance_date=lecture.start_time.strftime("%Y-%m-%d"),
                    timestamp=datetime.now(timezone.utc),
                    marked_at=datetime.now(timezone.utc),
                    status=new_status,
                    source="CORRECTION",
                    lecture_id=lecture.id,
                    is_late=(new_status == "LATE"),
                    verified_by_user_id=changed_by_user_id
                )
                db.session.add(existing_att)
            else:
                existing_att.status = new_status
                existing_att.is_late = (new_status == "LATE")
                existing_att.source = "CORRECTION"
                existing_att.verified_by_user_id = changed_by_user_id
        elif new_status == "ABSENT":
            if existing_att:
                existing_att.status = "ABSENT"
                existing_att.is_late = False
                existing_att.source = "CORRECTION"
                existing_att.verified_by_user_id = changed_by_user_id
            else:
                existing_att = Attendance(
                    student_id=student.student_id,
                    attendance_date=lecture.start_time.strftime("%Y-%m-%d"),
                    timestamp=datetime.now(timezone.utc),
                    marked_at=datetime.now(timezone.utc),
                    status="ABSENT",
                    source="CORRECTION",
                    lecture_id=lecture.id,
                    is_late=False,
                    verified_by_user_id=changed_by_user_id
                )
                db.session.add(existing_att)

        # Flush to ensure existing_att has an id assigned
        db.session.flush()

        # Log audit entry
        audit = AttendanceCorrectionAudit(
            attendance_id=existing_att.id,
            lecture_id=lecture.id,
            student_id=student.student_id,
            changed_by_user_id=changed_by_user_id,
            old_status=old_status,
            new_status=new_status,
            reason=reason.strip(),
            timestamp=datetime.now(timezone.utc)
        )
        db.session.add(audit)
        db.session.commit()

        logger.info(
            f"Attendance corrected for {student.student_id} in lecture #{lecture.id}: "
            f"{old_status} -> {new_status} by User #{changed_by_user_id}. Reason: {reason}"
        )

        return {
            "success": True,
            "message": f"Attendance successfully updated to {new_status}.",
            "old_status": old_status,
            "new_status": new_status,
            "audit_id": audit.id
        }

    # -----------------------------------------------------------------------
    # 4. Reporting & Statistics
    # -----------------------------------------------------------------------
    def get_dashboard_stats(self, target_date: Optional[str] = None) -> Dict[str, Any]:
        """Calculates dashboard metrics."""
        today_str = target_date or date.today().isoformat()
        total_students = Student.query.count()
        today_attendance_count = Attendance.query.filter_by(attendance_date=today_str).count()
        
        rate = 0.0
        if total_students > 0:
            rate = round((today_attendance_count / total_students) * 100, 1)

        recent_attendances = (
            Attendance.query.filter_by(attendance_date=today_str)
            .order_by(Attendance.timestamp.desc())
            .limit(10)
            .all()
        )

        return {
            "date": today_str,
            "total_students": total_students,
            "today_attendance": today_attendance_count,
            "attendance_rate": rate,
            "recent_attendances": [a.to_dict() for a in recent_attendances]
        }

    def get_attendance_history(
        self,
        date_filter: Optional[str] = None,
        query_text: Optional[str] = None
    ) -> List[Attendance]:
        """Fetches attendance records with optional filtering."""
        query = Attendance.query.join(Student)
        if date_filter:
            query = query.filter(Attendance.attendance_date == date_filter)
        if query_text:
            term = f"%{query_text.strip()}%"
            query = query.filter(
                (Student.name.ilike(term)) |
                (Student.student_id.ilike(term)) |
                (Student.department.ilike(term))
            )
        return query.order_by(Attendance.timestamp.desc()).all()

    def export_attendance_csv(self, date_filter: Optional[str] = None) -> str:
        """Exports attendance records as CSV string."""
        records = self.get_attendance_history(date_filter=date_filter)
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow([
            "Attendance ID",
            "Student ID",
            "Student Name",
            "Roll Number",
            "Department",
            "Date",
            "Timestamp",
            "Status",
            "Source",
            "Lecture ID"
        ])
        for a in records:
            writer.writerow([
                a.id,
                a.student_id,
                a.student.name if a.student else "",
                a.student.roll_number if a.student else "",
                a.student.department if a.student else "",
                a.attendance_date,
                a.timestamp.strftime("%Y-%m-%d %H:%M:%S"),
                a.status,
                a.source,
                a.lecture_id or "N/A"
            ])
        return output.getvalue()
