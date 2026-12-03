"""LCD Service for Smart Attendance System.

Manages the 16x2 I2C LCD hardware and synchronizes the real-time attendance
state machine across:
- State A: STANDBY (No active lecture: 'SMART ATTENDANCE' / 'SYSTEM STANDBY')
- State B: ATTENDANCE_OPEN (Active lecture: '{SHORT_SUBJECT}' / 'TIME LEFT MM:SS')
- State C: SCAN_CONFIRMATION (Valid scan: 'ATTEND MARKED' / '{NAME} PRESENT' for 5s)
- State D: SCAN_ERROR (Duplicate, Unknown, Wrong Class, Attendance Over)
- State E: ATTENDANCE_EXPIRED ('TIME IS UP' / 'AWAIT TEACHER')
- State F: ATTENDANCE_CLOSED ('LECTURE IN PROG' / 'ATTENDANCE DONE')
- State G: LECTURE_ENDED (Transitions back to STANDBY)

Thread-safe, resilient against disconnected hardware, with monotonic overlay
generation tracking, 1-Hz countdown updates, and zero drift.
"""
import logging
import threading
import time
from datetime import datetime, timezone
from typing import Optional, List, Dict, Tuple, Callable

try:
    import serial
    import serial.tools.list_ports as list_ports
except ImportError:
    serial = None
    list_ports = None

logger = logging.getLogger(__name__)


class LCDState:
    STANDBY = "STANDBY"
    ATTENDANCE_OPEN = "ATTENDANCE_OPEN"
    ATTENDANCE_EXPIRED = "ATTENDANCE_EXPIRED"
    ATTENDANCE_CLOSED = "ATTENDANCE_CLOSED"


class LCDService:
    def __init__(
        self,
        port: str = "COM9",
        baudrate: int = 9600,
        enabled: bool = True,
        display_duration: float = 5.0
    ):
        self.port = port
        self.baudrate = baudrate
        self.enabled = enabled
        self.display_duration = display_duration
        self._serial: Optional[serial.Serial] = None
        self._lock = threading.Lock()

        # State Machine Attributes
        self.state: str = LCDState.STANDBY
        self.active_lecture_id: Optional[int] = None
        self.active_subject_name: str = ""
        self.active_subject_short: str = "SMART ATTENDANCE"
        self.active_closes_at: Optional[datetime] = None

        # Persistent Screen Defaults
        self._standby_line1: str = "SMART ATTENDANCE"
        self._standby_line2: str = "SYSTEM STANDBY"

        # Temporary Overlay Management (Scan Confirmations & Errors)
        self._overlay_until: float = 0.0
        self._overlay_type: Optional[str] = None
        self._overlay_line1: str = ""
        self._overlay_line2: str = ""
        self._message_gen: int = 0

        # Render Cache to Avoid Flooding Serial Bus
        self._last_rendered_line1: str = ""
        self._last_rendered_line2: str = ""
        self._last_rendered_cmd: str = ""

        # Hardware Connection State
        self._last_error: Optional[str] = None
        self._is_connected: bool = False
        self._next_reconnect_time: float = 0.0

        # Custom Time Hooks for Accelerated Testing
        self._time_func: Callable[[], datetime] = lambda: datetime.now(timezone.utc)
        self._monotonic_func: Callable[[], float] = time.monotonic

        # Background Ticker Thread (1-Hz countdown updates)
        self._ticker_running: bool = False
        self._ticker_thread: Optional[threading.Thread] = None

        if self.enabled:
            self.connect()

        self.start_ticker()

    # -----------------------------------------------------------------------
    # Hardware Connection & Diagnostics
    # -----------------------------------------------------------------------
    @property
    def is_connected(self) -> bool:
        with self._lock:
            return self._is_connected and self._serial is not None and self._serial.is_open

    @property
    def last_error(self) -> Optional[str]:
        return self._last_error

    def get_status(self) -> Dict:
        """Returns the current connection state, active state machine state, and COM ports."""
        available_ports = self.detect_available_ports()
        with self._lock:
            current_state = self.state
            lec_id = self.active_lecture_id
            subj = self.active_subject_short
            closes_at_str = self.active_closes_at.isoformat() if self.active_closes_at else None

        return {
            "enabled": self.enabled,
            "configured_port": self.port,
            "baudrate": self.baudrate,
            "connected": self.is_connected,
            "last_error": self._last_error,
            "available_ports": available_ports,
            "display_duration": self.display_duration,
            "state_machine": {
                "state": current_state,
                "lecture_id": lec_id,
                "subject": subj,
                "closes_at": closes_at_str
            }
        }

    @staticmethod
    def detect_available_ports() -> List[Dict[str, str]]:
        """Scans and lists active serial ports on the host system."""
        if list_ports is None:
            return []
        try:
            ports = list_ports.comports()
            return [{"port": p.device, "description": p.description or ""} for p in ports]
        except Exception as e:
            logger.warning(f"Error enumerating serial ports: {e}")
            return []

    def connect(self) -> bool:
        """Attempts to open the serial port to Arduino."""
        with self._lock:
            self._next_reconnect_time = 0.0
            return self._connect_locked()

    def _connect_locked(self) -> bool:
        """Internal helper to connect while self._lock is already held."""
        if not self.enabled:
            self._last_error = "LCD service disabled in configuration"
            return False

        if serial is None:
            self._last_error = "pyserial library is not installed"
            logger.warning(self._last_error)
            return False

        if self._serial is not None:
            try:
                self._serial.close()
            except Exception:
                pass
            self._serial = None
            self._is_connected = False

        try:
            logger.info(f"Connecting to Arduino on {self.port} at {self.baudrate} baud...")
            self._serial = serial.Serial(
                port=self.port,
                baudrate=self.baudrate,
                timeout=1.0,
                write_timeout=1.0
            )
            time.sleep(1.8)  # Allow bootloader startup
            if hasattr(self._serial, "reset_input_buffer"):
                try:
                    self._serial.reset_input_buffer()
                    self._serial.reset_output_buffer()
                except Exception:
                    pass
            self._is_connected = True
            self._last_error = None
            logger.info(f"Successfully connected to LCD on {self.port}")
            return True
        except (serial.SerialException, OSError) as se:
            self._is_connected = False
            self._serial = None
            self._last_error = f"SerialException on {self.port}: {str(se)}"
            logger.warning(self._last_error)
            return False
        except Exception as e:
            self._is_connected = False
            self._serial = None
            self._last_error = f"Unexpected error connecting to {self.port}: {str(e)}"
            logger.error(self._last_error)
            return False

    def disconnect(self):
        """Safely stops ticker and closes serial port."""
        self.stop_ticker()
        with self._lock:
            if self._serial is not None:
                try:
                    self._serial.close()
                except Exception as e:
                    logger.warning(f"Error closing serial port: {e}")
            self._serial = None
            self._is_connected = False

    def update_port(self, new_port: str, new_baud: Optional[int] = None) -> bool:
        """Changes port configuration and re-connects."""
        self.port = new_port.strip().upper()
        if new_baud:
            self.baudrate = int(new_baud)
        return self.connect()

    # -----------------------------------------------------------------------
    # Text Sanitization & Smart Shortening (16 chars maximum per row)
    # -----------------------------------------------------------------------
    def _format_row(self, text: str, pad: bool = True, allow_colon: bool = False) -> str:
        """Sanitizes text to printable ASCII and formats to at most 16 characters for 16x2 LCD."""
        if not text:
            return " " * 16 if pad else ""

        # Sensible abbreviation for 17-char 'ATTENDANCE MARKED'
        if text.strip().upper() == "ATTENDANCE MARKED":
            text = "ATTEND MARKED"

        # Remove newlines, non-printable characters, and colons if allow_colon is False
        if allow_colon:
            sanitized = "".join(c for c in text if 32 <= ord(c) <= 126 and c not in ('\r', '\n'))
        else:
            sanitized = "".join(c for c in text if 32 <= ord(c) <= 126 and c != ':' and c not in ('\r', '\n'))

        clamped = sanitized[:16]
        if pad:
            return f"{clamped:<16}"
        return clamped

    def _sanitize_line(self, text: str) -> str:
        """Preserves backward compatibility with earlier unit tests."""
        return self._format_row(text, pad=False, allow_colon=False)

    @staticmethod
    def shorten_subject_title(subject_name: str, subject_code: str = "") -> str:
        """Intelligently shortens a subject title to at most 16 characters for LCD row 1.
        
        Avoids random word cutting, clips on word boundaries, and uses clean academic
        abbreviations where needed.
        
        Examples:
        'Data Structures' -> 'DATA STRUCTURES' (15 chars)
        'Database Management Systems' -> 'DATABASE SYSTEMS' (16 chars)
        'Computer Networks' -> 'COMP NETWORKS' (13 chars)
        'Object Oriented Programming' -> 'OBJECT ORIENTED' (15 chars)
        'Software Engineering & Project Management' -> 'SOFTWARE ENG' (12 chars)
        'Design and Analysis of Algorithms' -> 'ALGORITHMS' (10 chars)
        """
        if not subject_name or not subject_name.strip():
            return (subject_code.upper()[:16] if subject_code else "LECTURE")

        upper_raw = subject_name.strip().upper()
        KNOWN_MAPPINGS = {
            "DATABASE MANAGEMENT SYSTEMS": "DATABASE SYSTEMS",
            "COMPUTER NETWORKS AND SECURITY": "COMP NETWORKS",
            "DATA STRUCTURES AND ALGORITHMS": "DATA STRUCTURES",
            "OBJECT ORIENTED PROGRAMMING": "OBJECT ORIENTED",
            "SOFTWARE ENGINEERING & PROJECT MANAGEMENT": "SOFTWARE ENG",
            "SOFTWARE ENGINEERING AND PROJECT MANAGEMENT": "SOFTWARE ENG",
            "DESIGN AND ANALYSIS OF ALGORITHMS": "ALGORITHMS",
            "ARTIFICIAL INTELLIGENCE AND MACHINE LEARNING": "AI AND ML",
            "OPERATING SYSTEMS AND SYSTEM PROGRAMMING": "OPERATING SYSTEM",
            "MICROPROCESSORS AND MICROCONTROLLERS": "MICROPROCESSORS",
            "THEORY OF COMPUTATION AND AUTOMATA": "COMPUTATION",
            "WEB DEVELOPMENT TECHNOLOGIES": "WEB DEVELOPMENT",
            "CLOUD COMPUTING AND DEVOPS": "CLOUD COMPUTING",
            "INFORMATION AND CYBER SECURITY": "CYBER SECURITY"
        }
        for k, v in KNOWN_MAPPINGS.items():
            if k in upper_raw:
                return v[:16]

        normalized = upper_raw.replace("&", " AND ")
        raw = "".join(c for c in normalized if c.isalnum() or c.isspace()).strip()
        if len(raw) <= 16:
            return raw

        for k, v in KNOWN_MAPPINGS.items():
            if k in raw:
                return v[:16]

        words = [w for w in raw.split() if w not in ("AND", "OF", "THE", "IN", "TO", "FOR")]
        if not words:
            words = raw.split()

        accum = []
        current_len = 0
        for w in words:
            needed = len(w) if not accum else len(w) + 1
            if current_len + needed <= 16:
                accum.append(w)
                current_len += needed
            else:
                break

        if accum:
            candidate = " ".join(accum)
            if len(candidate) <= 16:
                return candidate

        if words and len(words[0]) > 16:
            return words[0][:16]
        if subject_code:
            return subject_code.upper()[:16]
        return raw[:16]

    @staticmethod
    def format_present_name(student_name: str) -> str:
        """Formats student name into '{FIRST_NAME} PRESENT' constrained to 16 characters.
        
        Examples:
        'Tejas Patel' -> 'TEJAS PRESENT'
        'Sneha Kulkarni' -> 'SNEHA PRESENT'
        'Christopher' -> 'CHRISTOP PRESENT'
        '' -> 'STUDENT PRESENT'
        """
        if not student_name or not student_name.strip():
            return "STUDENT PRESENT"
        clean = "".join(c for c in student_name if c.isalnum() or c.isspace()).strip()
        parts = clean.split()
        if not parts:
            return "STUDENT PRESENT"
        first = parts[0].upper()
        # Max length of first name: 16 - len(' PRESENT') = 8 characters
        if len(first) > 8:
            first = first[:8]
        return f"{first} PRESENT"

    @staticmethod
    def format_welcome_name(student_name: str) -> str:
        """Backward-compatible helper: formats student name into 'WELCOME <NAME>' (max 16 chars)."""
        if not student_name or not student_name.strip():
            return "WELCOME STUDENT"
        clean = "".join(c for c in student_name if c.isalnum() or c.isspace()).strip()
        parts = clean.split()
        if not parts:
            return "WELCOME STUDENT"
        first = parts[0].upper()
        prefix = "WELCOME "
        max_name_len = 16 - len(prefix)
        if len(first) > max_name_len:
            first = first[:max_name_len]
        return f"{prefix}{first}"

    # -----------------------------------------------------------------------
    # Low-Level Serial Transmission
    # -----------------------------------------------------------------------
    def _send_raw_command(self, cmd_type: str, line1: str, line2: str) -> bool:
        """Formats and transmits packet over serial: CMD:<TYPE>:<LINE1>:<LINE2>\n."""
        if not self.enabled:
            return False

        with self._lock:
            return self._send_raw_command_locked(cmd_type, line1, line2)

    def _send_raw_command_locked(self, cmd_type: str, line1: str, line2: str) -> bool:
        """Internal transmission with self._lock already held."""
        if not self._is_connected or self._serial is None:
            now_mono = self._monotonic_func()
            if now_mono < getattr(self, "_next_reconnect_time", 0.0):
                return False
            self._next_reconnect_time = now_mono + 10.0
            if not self._connect_locked():
                return False

        try:
            in_waiting = getattr(self._serial, "in_waiting", 0)
            if isinstance(in_waiting, int) and in_waiting > 0:
                try:
                    self._serial.read(in_waiting)
                except Exception:
                    pass

            s1 = self._format_row(line1, pad=True, allow_colon=False)
            s2 = self._format_row(line2, pad=True, allow_colon=True)
            packet = f"CMD:{cmd_type}:{s1}:{s2}\n"
            self._serial.write(packet.encode("ascii", errors="replace"))
            self._serial.flush()

            self._last_rendered_cmd = cmd_type
            self._last_rendered_line1 = s1
            self._last_rendered_line2 = s2
            logger.debug(f"Sent LCD packet: {packet.strip()}")
            return True
        except (serial.SerialException, serial.SerialTimeoutException, OSError) as e:
            self._is_connected = False
            self._last_error = f"Communication error: {str(e)}"
            logger.warning(f"LCD communication dropped: {self._last_error}")
            try:
                if self._serial:
                    self._serial.close()
            except Exception:
                pass
            self._serial = None
            return False
        except Exception as e:
            self._last_error = f"Unexpected write error: {str(e)}"
            logger.error(self._last_error)
            return False

    # -----------------------------------------------------------------------
    # State Machine Transitions
    # -----------------------------------------------------------------------
    def set_time_source(self, time_func: Callable[[], datetime], monotonic_func: Callable[[], float]):
        """Allows test harnesses to control clock and monotonic time for deterministic testing."""
        self._time_func = time_func
        self._monotonic_func = monotonic_func

    def display_standby(self) -> bool:
        """State A: Sets LCD to Standby mode (SMART ATTENDANCE / SYSTEM STANDBY)."""
        with self._lock:
            self.state = LCDState.STANDBY
            self.active_lecture_id = None
            self.active_closes_at = None
            self._overlay_until = 0.0
            self._overlay_type = None
            return self._send_raw_command_locked("STANDBY", self._standby_line1, self._standby_line2)

    def display_ready(self) -> bool:
        """Backward-compatible alias for display_standby()."""
        return self.display_standby()

    def start_lecture_countdown(
        self,
        lecture_id: int,
        subject_name: str,
        subject_code: str = "",
        duration_minutes: int = 10,
        closes_at: Optional[datetime] = None
    ) -> bool:
        """State B: Starts lecture attendance countdown based on server-confirmed closing time."""
        from datetime import timedelta
        with self._lock:
            now_dt = self._time_func()
            if closes_at is None:
                closes_at = now_dt + timedelta(minutes=duration_minutes)
            elif closes_at.tzinfo is None:
                closes_at = closes_at.replace(tzinfo=timezone.utc)

            self.state = LCDState.ATTENDANCE_OPEN
            self.active_lecture_id = lecture_id
            self.active_subject_name = subject_name
            self.active_subject_short = self.shorten_subject_title(subject_name, subject_code)
            self.active_closes_at = closes_at
            self._overlay_until = 0.0
            self._overlay_type = None

            rem = max(0, int((closes_at - now_dt).total_seconds()))
            time_str = f"TIME LEFT {rem // 60:02d}:{rem % 60:02d}"
            return self._send_raw_command_locked("COUNTDOWN", self.active_subject_short, time_str)

    def scan_success(self, student_name: str) -> bool:
        """State C: Shows attendance confirmation ('ATTEND MARKED' / '{NAME} PRESENT') for 5 seconds.
        
        The countdown continues in the background. If another student scans, the 5-second
        confirmation resets from the latest scan.
        """
        with self._lock:
            self._message_gen += 1
            now_mono = self._monotonic_func()
            self._overlay_until = now_mono + 5.0
            self._overlay_type = "CONFIRMATION"
            self._overlay_line1 = "ATTEND MARKED"
            self._overlay_line2 = self.format_present_name(student_name)

            return self._send_raw_command_locked(
                "SUCCESS",
                self._overlay_line1,
                self._overlay_line2
            )

    def scan_error(self, error_type: str, line1: str, line2: str, duration: float = 3.0) -> bool:
        """State D: Shows temporary error (Duplicate, Unknown, Wrong Class, Attendance Over)."""
        with self._lock:
            self._message_gen += 1
            now_mono = self._monotonic_func()
            self._overlay_until = now_mono + duration
            self._overlay_type = "ERROR"
            self._overlay_line1 = self._format_row(line1, pad=False)
            self._overlay_line2 = self._format_row(line2, pad=False)

            return self._send_raw_command_locked(error_type, self._overlay_line1, self._overlay_line2)

    def expire_attendance(self) -> bool:
        """State E: Attendance window expired. Displays 'TIME IS UP' / 'AWAIT TEACHER'."""
        with self._lock:
            self.state = LCDState.ATTENDANCE_EXPIRED
            now_mono = self._monotonic_func()

            # If a scan confirmation is still active, allow it to complete its 5 seconds;
            # the ticker will automatically transition to TIME IS UP once the overlay ends.
            if now_mono < self._overlay_until:
                return True

            return self._send_raw_command_locked("STATE", "TIME IS UP", "AWAIT TEACHER")

    def close_attendance(self) -> bool:
        """State F: Teacher confirmed closure. Displays 'LECTURE IN PROG' / 'ATTENDANCE DONE'."""
        with self._lock:
            self.state = LCDState.ATTENDANCE_CLOSED
            self._overlay_until = 0.0
            self._overlay_type = None
            return self._send_raw_command_locked("STATE", "LECTURE IN PROG", "ATTENDANCE DONE")

    def end_lecture(self) -> bool:
        """State G: Teacher concluded lecture. Returns LCD to Standby."""
        return self.display_standby()

    def recover_lecture_session(
        self,
        lecture_id: int,
        subject_name: str,
        subject_code: str,
        closes_at: datetime,
        attendance_status: str = "OPEN"
    ) -> bool:
        """Reconstructs state machine after a Flask server restart."""
        with self._lock:
            now_dt = self._time_func()
            if closes_at.tzinfo is None:
                closes_at = closes_at.replace(tzinfo=timezone.utc)

            self.active_lecture_id = lecture_id
            self.active_subject_name = subject_name
            self.active_subject_short = self.shorten_subject_title(subject_name, subject_code)
            self.active_closes_at = closes_at

            if attendance_status == "CLOSED":
                self.state = LCDState.ATTENDANCE_CLOSED
                return self._send_raw_command_locked("STATE", "LECTURE IN PROG", "ATTENDANCE DONE")

            if now_dt >= closes_at or attendance_status == "EXPIRED":
                self.state = LCDState.ATTENDANCE_EXPIRED
                return self._send_raw_command_locked("STATE", "TIME IS UP", "AWAIT TEACHER")

            self.state = LCDState.ATTENDANCE_OPEN
            rem = max(0, int((closes_at - now_dt).total_seconds()))
            time_str = f"TIME LEFT {rem // 60:02d}:{rem % 60:02d}"
            return self._send_raw_command_locked("COUNTDOWN", self.active_subject_short, time_str)

    # -----------------------------------------------------------------------
    # Periodic Ticker Engine (Idempotent 1-Hz Countdown Tick)
    # -----------------------------------------------------------------------
    def start_ticker(self):
        """Starts the background countdown tick worker."""
        if self._ticker_thread and self._ticker_thread.is_alive():
            return
        self._ticker_running = True
        self._ticker_thread = threading.Thread(target=self._ticker_worker, daemon=True, name="LCD-Ticker")
        self._ticker_thread.start()

    def stop_ticker(self):
        """Stops the background ticker worker cleanly."""
        self._ticker_running = False
        if self._ticker_thread and self._ticker_thread.is_alive():
            try:
                self._ticker_thread.join(timeout=1.0)
            except Exception:
                pass
        self._ticker_thread = None

    def _ticker_worker(self):
        """Continuous background worker executing 1-Hz ticks."""
        while self._ticker_running:
            try:
                self.tick()
            except Exception as e:
                logger.debug(f"Error in LCD ticker tick: {e}")
            time.sleep(0.5)

    def tick(
        self,
        current_time: Optional[datetime] = None,
        monotonic_now: Optional[float] = None
    ) -> Tuple[str, str]:
        """Evaluates state machine and transmits updates only when display lines change.
        
        Returns the (line1, line2) strings currently being displayed.
        """
        with self._lock:
            now_dt = current_time or self._time_func()
            now_mono = monotonic_now or self._monotonic_func()

            # 1. Handle Active Temporary Overlay (Scan Confirmation or Error)
            if now_mono < self._overlay_until:
                # If countdown expires while confirmation is showing, record expiration
                if self.state == LCDState.ATTENDANCE_OPEN and self.active_closes_at and now_dt >= self.active_closes_at:
                    self.state = LCDState.ATTENDANCE_EXPIRED

                return (self._overlay_line1, self._overlay_line2)

            # 2. Overlay expired - clear overlay
            self._overlay_until = 0.0
            self._overlay_type = None

            target_cmd = "STATE"
            target_l1 = self._standby_line1
            target_l2 = self._standby_line2

            if self.state == LCDState.STANDBY:
                target_cmd = "STANDBY"
                target_l1 = self._standby_line1
                target_l2 = self._standby_line2

            elif self.state == LCDState.ATTENDANCE_OPEN:
                if self.active_closes_at:
                    rem = int((self.active_closes_at - now_dt).total_seconds())
                    if rem > 0:
                        target_cmd = "COUNTDOWN"
                        target_l1 = self.active_subject_short
                        target_l2 = f"TIME LEFT {rem // 60:02d}:{rem % 60:02d}"
                    else:
                        # Transition to Expired
                        self.state = LCDState.ATTENDANCE_EXPIRED
                        target_cmd = "STATE"
                        target_l1 = "TIME IS UP"
                        target_l2 = "AWAIT TEACHER"
                else:
                    target_cmd = "COUNTDOWN"
                    target_l1 = self.active_subject_short
                    target_l2 = "TIME LEFT 00:00"

            elif self.state == LCDState.ATTENDANCE_EXPIRED:
                target_cmd = "STATE"
                target_l1 = "TIME IS UP"
                target_l2 = "AWAIT TEACHER"

            elif self.state == LCDState.ATTENDANCE_CLOSED:
                target_cmd = "STATE"
                target_l1 = "LECTURE IN PROG"
                target_l2 = "ATTENDANCE DONE"

            pad_l1 = self._format_row(target_l1, pad=True)
            pad_l2 = self._format_row(target_l2, pad=True)

            # Idempotent write: transmit only if changed
            if pad_l1 != self._last_rendered_line1 or pad_l2 != self._last_rendered_line2 or target_cmd != self._last_rendered_cmd:
                self._send_raw_command_locked(target_cmd, target_l1, target_l2)

            return (target_l1, target_l2)

    # -----------------------------------------------------------------------
    # Convenience Domain Helpers
    # -----------------------------------------------------------------------
    def display_success(self, student_name: str) -> bool:
        """State C: Shows attendance marked confirmation for 5s."""
        return self.scan_success(student_name)

    def display_on_time(self, student_name: str) -> bool:
        """State C: Shows attendance marked confirmation for 5s."""
        return self.scan_success(student_name)

    def display_late(self, student_name: str, time_str: str = "") -> bool:
        """State D: Shows late attendance arrival on LCD."""
        return self.scan_error("LATE", "LATE ATTENDANCE", "MARKED AS LATE", duration=3.0)

    def display_duplicate(self, student_name: str = "") -> bool:
        """State D: Shows duplicate scan rejection on LCD."""
        return self.scan_error("DUPLICATE", "DUPLICATE SCAN", "ALREADY MARKED", duration=3.0)

    def display_duplicate_lecture(self) -> bool:
        """State D: Shows duplicate scan rejection on LCD."""
        return self.scan_error("DUPLICATE", "DUPLICATE SCAN", "ALREADY MARKED", duration=3.0)

    def display_unknown_qr(self) -> bool:
        """State D: Shows unknown QR rejection on LCD."""
        return self.scan_error("INVALID", "UNKNOWN STUDENT", "SCAN NOT MARKED", duration=3.0)

    def display_unknown_student(self, student_id: str = "") -> bool:
        """State D: Shows unknown student rejection on LCD."""
        return self.scan_error("INVALID", "UNKNOWN STUDENT", "CONTACT TEACHER", duration=3.0)

    def display_wrong_class(self) -> bool:
        """State D: Shows wrong class enrollment rejection on LCD."""
        return self.scan_error("INVALID", "WRONG CLASS", "NOT ENROLLED", duration=3.0)

    def display_attendance_closed(self) -> bool:
        """State D: Shows attendance window closed rejection on LCD."""
        return self.scan_error("INVALID", "ATTENDANCE OVER", "SCAN NOT ALLOWED", duration=3.0)

    def display_lecture_ended(self) -> bool:
        """State D: Shows lecture ended rejection on LCD."""
        return self.scan_error("INVALID", "ATTENDANCE OVER", "SCAN NOT ALLOWED", duration=3.0)

    def display_attendance_expired(self) -> bool:
        """State E: Displays attendance timer expired message."""
        return self.expire_attendance()

    def display_lecture_in_progress(self) -> bool:
        """State F: Displays lecture in progress with attendance closed."""
        return self.close_attendance()

    def display_lecture_summary(self, class_name: str, subject_code: str, present: int, absent: int) -> bool:
        """Updates lecture standby display."""
        l1 = f"{class_name} {subject_code}"[:16]
        l2 = f"PRES:{present:<3} ABS:{absent:<3}"[:16]
        return self._send_raw_command("STATE", l1, l2)

    def set_standby_screen(self, line1: str, line2: str):
        with self._lock:
            self._standby_line1 = self._format_row(line1, pad=True)
            self._standby_line2 = self._format_row(line2, pad=True)

    def clear_standby_screen(self):
        with self._lock:
            self._standby_line1 = "SMART ATTENDANCE"
            self._standby_line2 = "SYSTEM STANDBY"

    def display_invalid(self, reason: str = "") -> bool:
        """State D: Shows invalid attendance rejection on LCD ('INVALID ATTEND' / 'SCAN NOT MARKED')."""
        clean_reason = "".join(c for c in reason if c.isalnum() or c.isspace()).strip()
        if not clean_reason or clean_reason in ("ACCESS DENIED", "INVALID", "ERROR", "BAD QR TOKEN", "EMPTY ID", "MISSING DATA", "NO LECTURE"):
            line2 = "SCAN NOT MARKED"
        else:
            line2 = clean_reason[:16]
        return self.scan_error("INVALID", "INVALID ATTEND", line2, duration=3.0)

    def display_error(self, message: str = "PLEASE RETRY") -> bool:
        clean_msg = "".join(c for c in message if c.isalnum() or c.isspace()).strip() or "PLEASE RETRY"
        return self.scan_error("ERROR", "SYSTEM ERROR", clean_msg[:16], duration=3.0)

    def display_custom(self, line1: str, line2: str, auto_reset: bool = True) -> bool:
        return self._send_raw_command("CUSTOM", line1, line2)
