from datetime import datetime, timezone, date
from werkzeug.security import generate_password_hash, check_password_hash
from app.database import db

def utc_now():
    return datetime.now(timezone.utc)

# ---------------------------------------------------------------------------
# 1. User & Authentication Models
# ---------------------------------------------------------------------------

class User(db.Model):
    """User accounts for role-based authentication (HOD, TEACHER, STUDENT)."""
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), unique=True, nullable=False, index=True)
    email = db.Column(db.String(120), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    name = db.Column(db.String(120), nullable=False)
    role = db.Column(db.String(32), nullable=False, index=True)  # HOD, TEACHER, STUDENT
    department = db.Column(db.String(120), nullable=False, default="General")
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    # Relationships
    teacher_assignments = db.relationship("TeacherAssignment", back_populates="teacher", cascade="all, delete-orphan")
    student_profile = db.relationship("Student", back_populates="user", uselist=False)

    def set_password(self, password: str):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    def to_dict(self):
        return {
            "id": self.id,
            "username": self.username,
            "email": self.email,
            "name": self.name,
            "role": self.role,
            "department": self.department,
            "is_active": self.is_active,
            "created_at": self.created_at.strftime("%Y-%m-%d %H:%M:%S")
        }

    def __repr__(self):
        return f"<User {self.username} ({self.role})>"


# ---------------------------------------------------------------------------
# 2. Academic Structure Models
# ---------------------------------------------------------------------------

class AcademicClass(db.Model):
    """Class or division within an academic year/semester (e.g. BE-CS-A)."""
    __tablename__ = "academic_classes"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(64), unique=True, nullable=False, index=True)  # e.g. "BE-CS-A"
    department = db.Column(db.String(120), nullable=False)
    academic_year = db.Column(db.String(32), nullable=False, default="2026-2027")  # e.g. "2026-2027"
    semester = db.Column(db.Integer, nullable=False, default=6)
    division = db.Column(db.String(16), nullable=False, default="A")

    # Relationships
    students = db.relationship("Student", back_populates="academic_class")
    teacher_assignments = db.relationship("TeacherAssignment", back_populates="academic_class", cascade="all, delete-orphan")

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "department": self.department,
            "academic_year": self.academic_year,
            "semester": self.semester,
            "division": self.division,
            "student_count": len(self.students) if self.students else 0
        }

    def __repr__(self):
        return f"<AcademicClass {self.name}>"


class Subject(db.Model):
    """Subject/Course offered in a semester."""
    __tablename__ = "subjects"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(32), unique=True, nullable=False, index=True)  # e.g. "CS301"
    name = db.Column(db.String(120), nullable=False)  # e.g. "Database Management Systems"
    department = db.Column(db.String(120), nullable=False)
    semester = db.Column(db.Integer, nullable=False, default=6)

    # Relationships
    teacher_assignments = db.relationship("TeacherAssignment", back_populates="subject", cascade="all, delete-orphan")

    def to_dict(self):
        return {
            "id": self.id,
            "code": self.code,
            "name": self.name,
            "department": self.department,
            "semester": self.semester
        }

    def __repr__(self):
        return f"<Subject {self.code}: {self.name}>"


class TeacherAssignment(db.Model):
    """Maps a Teacher (User) to an Academic Class and Subject."""
    __tablename__ = "teacher_assignments"

    id = db.Column(db.Integer, primary_key=True)
    teacher_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    class_id = db.Column(db.Integer, db.ForeignKey("academic_classes.id", ondelete="CASCADE"), nullable=False, index=True)
    subject_id = db.Column(db.Integer, db.ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False, index=True)

    # Composite uniqueness: one teacher assigned to a subject in a specific class
    __table_args__ = (
        db.UniqueConstraint("teacher_id", "class_id", "subject_id", name="uq_teacher_class_subject"),
    )

    # Relationships
    teacher = db.relationship("User", back_populates="teacher_assignments")
    academic_class = db.relationship("AcademicClass", back_populates="teacher_assignments")
    subject = db.relationship("Subject", back_populates="teacher_assignments")
    lectures = db.relationship("LectureSession", back_populates="assignment", cascade="all, delete-orphan", order_by="desc(LectureSession.start_time)")

    def to_dict(self):
        return {
            "id": self.id,
            "teacher_id": self.teacher_id,
            "teacher_name": self.teacher.name if self.teacher else "",
            "class_id": self.class_id,
            "class_name": self.academic_class.name if self.academic_class else "",
            "subject_id": self.subject_id,
            "subject_code": self.subject.code if self.subject else "",
            "subject_name": self.subject.name if self.subject else ""
        }

    def __repr__(self):
        return f"<TeacherAssignment Teacher:{self.teacher_id} Class:{self.class_id} Subject:{self.subject_id}>"


# ---------------------------------------------------------------------------
# 3. Student & Enrollment
# ---------------------------------------------------------------------------

class Student(db.Model):
    """Represents a registered student."""
    __tablename__ = "students"

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.String(64), unique=True, nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    department = db.Column(db.String(120), nullable=True)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    # Newly added academic attributes (nullable for seamless migration)
    roll_number = db.Column(db.Integer, nullable=True, index=True)
    class_id = db.Column(db.Integer, db.ForeignKey("academic_classes.id", ondelete="SET NULL"), nullable=True, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True, unique=True)

    # Relationships
    user = db.relationship("User", back_populates="student_profile")
    academic_class = db.relationship("AcademicClass", back_populates="students")
    attendances = db.relationship(
        "Attendance",
        back_populates="student",
        cascade="all, delete-orphan",
        order_by="desc(Attendance.timestamp)"
    )
    leave_applications = db.relationship(
        "LeaveApplication",
        back_populates="student",
        cascade="all, delete-orphan",
        order_by="desc(LeaveApplication.created_at)"
    )

    def to_dict(self):
        return {
            "id": self.id,
            "student_id": self.student_id,
            "name": self.name,
            "department": self.department or "",
            "roll_number": self.roll_number,
            "class_id": self.class_id,
            "class_name": self.academic_class.name if self.academic_class else "",
            "user_id": self.user_id,
            "created_at": self.created_at.strftime("%Y-%m-%d %H:%M:%S")
        }

    def __repr__(self):
        return f"<Student {self.student_id}: {self.name} (Roll: {self.roll_number})>"


# ---------------------------------------------------------------------------
# 4. Lecture Sessions & Attendance Records
# ---------------------------------------------------------------------------

class LectureSession(db.Model):
    """A live or completed lecture session conducted by a teacher for a class and subject."""
    __tablename__ = "lecture_sessions"

    id = db.Column(db.Integer, primary_key=True)
    session_token = db.Column(db.String(64), unique=True, nullable=False, index=True)
    teacher_assignment_id = db.Column(db.Integer, db.ForeignKey("teacher_assignments.id", ondelete="CASCADE"), nullable=False, index=True)
    start_time = db.Column(db.DateTime, default=utc_now, nullable=False)
    end_time = db.Column(db.DateTime, nullable=True)
    status = db.Column(db.String(32), default="ACTIVE", nullable=False, index=True)  # ACTIVE, ENDED, CANCELLED
    late_threshold_minutes = db.Column(db.Integer, default=10, nullable=False)
    topic = db.Column(db.String(255), nullable=True)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    # Live attendance window and confirmation lifecycle
    attendance_status = db.Column(db.String(32), default="OPEN", nullable=False)  # OPEN, EXPIRED, CLOSED
    attendance_duration_minutes = db.Column(db.Integer, default=10, nullable=False)
    attendance_closed_at = db.Column(db.DateTime, nullable=True)
    attendance_closed_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    # Relationships
    assignment = db.relationship("TeacherAssignment", back_populates="lectures")
    attendances = db.relationship("Attendance", back_populates="lecture", cascade="all, delete-orphan")
    corrections = db.relationship("AttendanceCorrectionAudit", back_populates="lecture", cascade="all, delete-orphan")

    def is_active(self) -> bool:
        return self.status == "ACTIVE"

    @property
    def attendance_closes_at(self) -> datetime:
        """Returns the UTC timestamp when the attendance window expires."""
        from datetime import timedelta
        start = self.start_time
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        duration = self.attendance_duration_minutes or self.late_threshold_minutes or 10
        return start + timedelta(minutes=duration)

    def remaining_attendance_seconds(self) -> int:
        """Returns remaining seconds in attendance window, 0 if expired."""
        if self.status != "ACTIVE" or self.attendance_status in ("CLOSED", "EXPIRED"):
            return 0
        now = datetime.now(timezone.utc)
        rem = int((self.attendance_closes_at - now).total_seconds())
        return max(0, rem)

    def is_attendance_open(self) -> bool:
        """Checks if attendance window is currently open and unexpired."""
        if self.status != "ACTIVE" or self.attendance_status != "OPEN":
            return False
        return self.remaining_attendance_seconds() > 0

    def is_attendance_expired(self) -> bool:
        """Checks if attendance window has expired."""
        if self.status != "ACTIVE" or self.attendance_status in ("EXPIRED", "CLOSED"):
            return True
        return self.remaining_attendance_seconds() <= 0

    def to_dict(self):
        return {
            "id": self.id,
            "session_token": self.session_token,
            "teacher_assignment_id": self.teacher_assignment_id,
            "teacher_name": self.assignment.teacher.name if self.assignment and self.assignment.teacher else "",
            "class_name": self.assignment.academic_class.name if self.assignment and self.assignment.academic_class else "",
            "subject_code": self.assignment.subject.code if self.assignment and self.assignment.subject else "",
            "subject_name": self.assignment.subject.name if self.assignment and self.assignment.subject else "",
            "start_time": self.start_time.strftime("%Y-%m-%d %H:%M:%S"),
            "end_time": self.end_time.strftime("%Y-%m-%d %H:%M:%S") if self.end_time else None,
            "status": self.status,
            "late_threshold_minutes": self.late_threshold_minutes,
            "topic": self.topic or "",
            "attendance_count": len(self.attendances) if self.attendances else 0,
            "attendance_status": self.attendance_status,
            "attendance_duration_minutes": self.attendance_duration_minutes,
            "attendance_closed_at": self.attendance_closed_at.strftime("%Y-%m-%d %H:%M:%S") if self.attendance_closed_at else None,
            "remaining_seconds": self.remaining_attendance_seconds(),
            "is_attendance_open": self.is_attendance_open()
        }

    def __repr__(self):
        return f"<LectureSession {self.session_token} ({self.status}:{self.attendance_status})>"


class Attendance(db.Model):
    """Attendance record for a student. Supports both legacy date-based and modern lecture-session attendance."""
    __tablename__ = "attendances"

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(
        db.String(64),
        db.ForeignKey("students.student_id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    attendance_date = db.Column(db.String(10), nullable=False, index=True)  # YYYY-MM-DD
    timestamp = db.Column(db.DateTime, default=utc_now, nullable=False)
    status = db.Column(db.String(32), default="PRESENT", nullable=False)  # PRESENT, LATE, ABSENT, EXCUSED
    source = db.Column(db.String(32), default="QR_SCAN", nullable=False)  # QR_SCAN, MANUAL, CORRECTION

    # Modern lecture-session linkage (nullable for backwards compatibility)
    lecture_id = db.Column(db.Integer, db.ForeignKey("lecture_sessions.id", ondelete="CASCADE"), nullable=True, index=True)
    is_late = db.Column(db.Boolean, default=False, nullable=False)
    marked_at = db.Column(db.DateTime, default=utc_now, nullable=False)
    verified_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    # Relationships
    student = db.relationship("Student", back_populates="attendances")
    lecture = db.relationship("LectureSession", back_populates="attendances")
    verifier = db.relationship("User", foreign_keys=[verified_by_user_id])
    corrections = db.relationship("AttendanceCorrectionAudit", back_populates="attendance")
    # Composite unique constraint: only one attendance per student per date
    __table_args__ = (
        db.UniqueConstraint("student_id", "attendance_date", name="uq_student_date_attendance"),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "student_id": self.student_id,
            "student_name": self.student.name if self.student else "",
            "roll_number": self.student.roll_number if self.student else None,
            "department": self.student.department if self.student else "",
            "attendance_date": self.attendance_date,
            "timestamp": self.timestamp.strftime("%Y-%m-%d %H:%M:%S"),
            "marked_at": self.marked_at.strftime("%Y-%m-%d %H:%M:%S") if self.marked_at else self.timestamp.strftime("%Y-%m-%d %H:%M:%S"),
            "status": self.status,
            "source": self.source,
            "lecture_id": self.lecture_id,
            "is_late": self.is_late
        }

    def __repr__(self):
        return f"<Attendance {self.student_id} Lec:{self.lecture_id} Status:{self.status}>"


class AttendanceCorrectionAudit(db.Model):
    """Audit trail for explicit manual attendance corrections."""
    __tablename__ = "attendance_corrections"

    id = db.Column(db.Integer, primary_key=True)
    attendance_id = db.Column(db.Integer, db.ForeignKey("attendances.id", ondelete="SET NULL"), nullable=True, index=True)
    lecture_id = db.Column(db.Integer, db.ForeignKey("lecture_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    student_id = db.Column(db.String(64), db.ForeignKey("students.student_id", ondelete="CASCADE"), nullable=False, index=True)
    changed_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    old_status = db.Column(db.String(32), nullable=False)
    new_status = db.Column(db.String(32), nullable=False)
    reason = db.Column(db.String(255), nullable=False)
    timestamp = db.Column(db.DateTime, default=utc_now, nullable=False)

    # Relationships
    attendance = db.relationship("Attendance", back_populates="corrections")
    lecture = db.relationship("LectureSession", back_populates="corrections")
    changed_by = db.relationship("User")
    student = db.relationship("Student")

    def to_dict(self):
        return {
            "id": self.id,
            "attendance_id": self.attendance_id,
            "lecture_id": self.lecture_id,
            "student_id": self.student_id,
            "student_name": self.student.name if self.student else "",
            "changed_by": self.changed_by.name if self.changed_by else "System",
            "old_status": self.old_status,
            "new_status": self.new_status,
            "reason": self.reason,
            "timestamp": self.timestamp.strftime("%Y-%m-%d %H:%M:%S")
        }


# ---------------------------------------------------------------------------
# 5. Medical & Leave Applications
# ---------------------------------------------------------------------------

class LeaveApplication(db.Model):
    """Medical certificates and official leave applications submitted by students."""
    __tablename__ = "leave_applications"

    id = db.Column(db.Integer, primary_key=True)
    reference_no = db.Column(db.String(64), unique=True, nullable=False, index=True)  # e.g. "MED-2026-0001"
    student_id = db.Column(db.String(64), db.ForeignKey("students.student_id", ondelete="CASCADE"), nullable=False, index=True)
    category = db.Column(db.String(32), nullable=False)  # MEDICAL, ACADEMIC_DUTY, SPORTS_CULTURAL, PERSONAL
    start_date = db.Column(db.String(10), nullable=False)  # YYYY-MM-DD
    end_date = db.Column(db.String(10), nullable=False)    # YYYY-MM-DD
    reason = db.Column(db.Text, nullable=False)
    attachment_filename = db.Column(db.String(255), nullable=True)
    attachment_original_name = db.Column(db.String(255), nullable=True)
    status = db.Column(db.String(32), default="PENDING", nullable=False, index=True)  # PENDING, APPROVED, REJECTED
    reviewed_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reviewed_at = db.Column(db.DateTime, nullable=True)
    review_remarks = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    # Relationships
    student = db.relationship("Student", back_populates="leave_applications")
    reviewer = db.relationship("User", foreign_keys=[reviewed_by_id])

    def to_dict(self):
        return {
            "id": self.id,
            "reference_no": self.reference_no,
            "student_id": self.student_id,
            "student_name": self.student.name if self.student else "",
            "category": self.category,
            "start_date": self.start_date,
            "end_date": self.end_date,
            "reason": self.reason,
            "has_attachment": bool(self.attachment_filename),
            "status": self.status,
            "reviewed_by": self.reviewer.name if self.reviewer else None,
            "reviewed_at": self.reviewed_at.strftime("%Y-%m-%d %H:%M:%S") if self.reviewed_at else None,
            "review_remarks": self.review_remarks,
            "created_at": self.created_at.strftime("%Y-%m-%d %H:%M:%S")
        }

    def __repr__(self):
        return f"<LeaveApplication {self.reference_no} ({self.status})>"


# ---------------------------------------------------------------------------
# 6. HOD Policy, Defaulter Snapshots, and Exemption Audit
# ---------------------------------------------------------------------------

class HODPolicy(db.Model):
    """Institutional attendance thresholds and defaulter deadlines configured by HOD."""
    __tablename__ = "hod_policies"

    id = db.Column(db.Integer, primary_key=True)
    department = db.Column(db.String(120), unique=True, nullable=False, index=True)
    min_attendance_percent = db.Column(db.Float, default=75.0, nullable=False)
    at_risk_threshold_percent = db.Column(db.Float, default=80.0, nullable=False)
    exemption_mode = db.Column(db.String(32), default="EXCLUDE_FROM_TOTAL", nullable=False)
    defaulter_deadline = db.Column(db.String(10), nullable=True)  # YYYY-MM-DD
    updated_at = db.Column(db.DateTime, default=utc_now, onupdate=utc_now, nullable=False)
    updated_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    updated_by = db.relationship("User")

    def to_dict(self):
        return {
            "id": self.id,
            "department": self.department,
            "min_attendance_percent": self.min_attendance_percent,
            "at_risk_threshold_percent": self.at_risk_threshold_percent,
            "exemption_mode": self.exemption_mode,
            "defaulter_deadline": self.defaulter_deadline,
            "updated_at": self.updated_at.strftime("%Y-%m-%d %H:%M:%S")
        }


class DefaulterSnapshot(db.Model):
    """Archival record of published defaulter notices at a specific point in time."""
    __tablename__ = "defaulter_snapshots"

    id = db.Column(db.Integer, primary_key=True)
    department = db.Column(db.String(120), nullable=False)
    class_id = db.Column(db.Integer, db.ForeignKey("academic_classes.id", ondelete="SET NULL"), nullable=True)
    subject_id = db.Column(db.Integer, db.ForeignKey("subjects.id", ondelete="SET NULL"), nullable=True)
    title = db.Column(db.String(160), nullable=False)
    policy_summary = db.Column(db.String(255), nullable=False)
    total_students = db.Column(db.Integer, default=0, nullable=False)
    defaulter_count = db.Column(db.Integer, default=0, nullable=False)
    at_risk_count = db.Column(db.Integer, default=0, nullable=False)
    published_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    published_at = db.Column(db.DateTime, default=utc_now, nullable=False)
    notes = db.Column(db.Text, nullable=True)

    # Relationships
    publisher = db.relationship("User")
    academic_class = db.relationship("AcademicClass")
    subject = db.relationship("Subject")
    items = db.relationship("DefaulterSnapshotItem", back_populates="snapshot", cascade="all, delete-orphan")

    def to_dict(self):
        return {
            "id": self.id,
            "title": self.title,
            "department": self.department,
            "class_name": self.academic_class.name if self.academic_class else "All Classes",
            "subject_name": self.subject.name if self.subject else "All Subjects",
            "policy_summary": self.policy_summary,
            "total_students": self.total_students,
            "defaulter_count": self.defaulter_count,
            "at_risk_count": self.at_risk_count,
            "published_by": self.publisher.name if self.publisher else "HOD Office",
            "published_at": self.published_at.strftime("%Y-%m-%d %H:%M:%S"),
            "notes": self.notes or ""
        }


class DefaulterSnapshotItem(db.Model):
    """Line items preserved within a published Defaulter Notice snapshot."""
    __tablename__ = "defaulter_snapshot_items"

    id = db.Column(db.Integer, primary_key=True)
    snapshot_id = db.Column(db.Integer, db.ForeignKey("defaulter_snapshots.id", ondelete="CASCADE"), nullable=False, index=True)
    student_id = db.Column(db.String(64), nullable=False, index=True)
    student_name = db.Column(db.String(120), nullable=False)
    roll_number = db.Column(db.Integer, nullable=True)
    class_name = db.Column(db.String(64), nullable=False)
    subject_code = db.Column(db.String(32), nullable=True)
    attendance_percentage = db.Column(db.Float, nullable=False)
    attended_lectures = db.Column(db.Integer, nullable=False)
    total_lectures = db.Column(db.Integer, nullable=False)
    exempted_lectures = db.Column(db.Integer, default=0, nullable=False)
    is_defaulter = db.Column(db.Boolean, default=False, nullable=False)
    is_at_risk = db.Column(db.Boolean, default=False, nullable=False)
    remarks = db.Column(db.String(255), nullable=True)

    snapshot = db.relationship("DefaulterSnapshot", back_populates="items")


class ExemptionAuditLog(db.Model):
    """Audit log for manual defaulter exemptions granted or revoked by HOD."""
    __tablename__ = "exemption_audit_logs"

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.String(64), db.ForeignKey("students.student_id", ondelete="CASCADE"), nullable=False, index=True)
    subject_id = db.Column(db.Integer, db.ForeignKey("subjects.id", ondelete="CASCADE"), nullable=True)
    granted_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    action = db.Column(db.String(32), nullable=False)  # GRANT, REVOKE
    lectures_count = db.Column(db.Integer, default=0, nullable=False)
    reason = db.Column(db.Text, nullable=False)
    timestamp = db.Column(db.DateTime, default=utc_now, nullable=False)

    student = db.relationship("Student")
    subject = db.relationship("Subject")
    granted_by = db.relationship("User")

    def to_dict(self):
        return {
            "id": self.id,
            "student_id": self.student_id,
            "student_name": self.student.name if self.student else "",
            "subject_name": self.subject.name if self.subject else "All Subjects",
            "granted_by": self.granted_by.name if self.granted_by else "HOD",
            "action": self.action,
            "lectures_count": self.lectures_count,
            "reason": self.reason,
            "timestamp": self.timestamp.strftime("%Y-%m-%d %H:%M:%S")
        }
