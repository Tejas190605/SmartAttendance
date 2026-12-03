/**
 * Smart Attendance - Modern Mobile-First QR Scanner & Attendance Controller
 * Features:
 * - Explicit user-controlled camera activation and clean stream release
 * - Preferred rear-facing camera for smartphones
 * - Cooldown & debounce to prevent rapid duplicate scans
 * - Rich, accessible feedback cards for all attendance outcomes
 * - Secure context detection and helpful HTTPS diagnostics
 * - Collapsible manual student-ID fallback with inline validation
 */

document.addEventListener("DOMContentLoaded", function () {
  // DOM Elements
  const btnStartScan = document.getElementById("btnStartScan");
  const btnStopScan = document.getElementById("btnStopScan");
  const btnSwitchCamera = document.getElementById("btnSwitchCamera");
  const idleState = document.getElementById("scannerIdleState");
  const activeState = document.getElementById("scannerActiveState");
  const readerElement = document.getElementById("reader");
  const cooldownIndicator = document.getElementById("cooldownIndicator");
  const cameraNotice = document.getElementById("cameraNotice");

  const resultBox = document.getElementById("scanResultBox");
  const resultIcon = document.getElementById("scanResultIcon");
  const resultTitle = document.getElementById("scanResultTitle");
  const resultMsg = document.getElementById("scanResultMessage");
  const resultDetails = document.getElementById("scanResultDetails");

  const manualForm = document.getElementById("manualAttendanceForm");
  const manualInput = document.getElementById("manualStudentId");
  const manualInputError = document.getElementById("manualInputError");
  const btnManualSubmit = document.getElementById("btnManualSubmit");
  const liveCounter = document.getElementById("liveAttendanceCounter");

  // State variables
  let html5QrCode = null;
  let isScanning = false;
  let isProcessing = false;
  let availableCameras = [];
  let currentCameraIndex = 0;

  // Retrieve bound lecture ID if present
  const lectureBanner = document.getElementById("activeLectureBanner");
  const boundLectureId = lectureBanner ? lectureBanner.getAttribute("data-lecture-id") : null;

  // ---------------------------------------------------------------------------
  // 1. Audio Feedback (Web Audio API)
  // ---------------------------------------------------------------------------
  function playFeedbackTone(isSuccess) {
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return;
      const ctx = new AudioCtx();
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();

      osc.type = isSuccess ? "sine" : "triangle";
      osc.frequency.setValueAtTime(isSuccess ? 880 : 310, ctx.currentTime);
      if (isSuccess) {
        osc.frequency.exponentialRampToValueAtTime(1320, ctx.currentTime + 0.12);
      } else {
        osc.frequency.exponentialRampToValueAtTime(220, ctx.currentTime + 0.18);
      }

      gain.gain.setValueAtTime(0.12, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.01, ctx.currentTime + 0.22);

      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start();
      osc.stop(ctx.currentTime + 0.24);
    } catch (e) {
      // Audio context might be restricted before explicit user touch; ignore silently
    }
  }

  // ---------------------------------------------------------------------------
  // 2. Attendance Feedback Banner Renderer
  // ---------------------------------------------------------------------------
  function showAttendanceFeedback(type, icon, title, message, detailsHtml) {
    if (!resultBox) return;

    resultBox.className = "scanner-status-box show";
    resultBox.classList.remove("status-box-success", "status-box-late", "status-box-duplicate", "status-box-danger");

    if (type === "SUCCESS") {
      resultBox.classList.add("status-box-success");
      playFeedbackTone(true);
    } else if (type === "LATE") {
      resultBox.classList.add("status-box-late");
      playFeedbackTone(true);
    } else if (type === "DUPLICATE") {
      resultBox.classList.add("status-box-duplicate");
      playFeedbackTone(false);
    } else {
      resultBox.classList.add("status-box-danger");
      playFeedbackTone(false);
    }

    if (resultIcon) resultIcon.textContent = icon;
    if (resultTitle) resultTitle.textContent = title;
    if (resultMsg) resultMsg.textContent = message;

    if (resultDetails) {
      if (detailsHtml) {
        resultDetails.innerHTML = detailsHtml;
        resultDetails.style.display = "flex";
      } else {
        resultDetails.style.display = "none";
      }
    }

    // Scroll into view gently on smaller mobile devices
    if (window.innerWidth < 640) {
      resultBox.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }

  // ---------------------------------------------------------------------------
  // 3. Attendance Submission API Handler
  // ---------------------------------------------------------------------------
  async function submitAttendance(payload) {
    if (isProcessing) return;
    isProcessing = true;

    if (cooldownIndicator) cooldownIndicator.style.display = "block";

    // Bind lecture_id from context or URL query
    const urlParams = new URLSearchParams(window.location.search);
    const lectureId = boundLectureId || urlParams.get("lecture_id");
    if (lectureId && !payload.lecture_id) {
      payload.lecture_id = lectureId;
    }

    try {
      const response = await fetch("/api/attendance/mark", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });

      const data = await response.json();

      if (response.status === 200 && data.success) {
        const student = data.student || {};
        const studentName = student.name || "Student";
        const rollNo = student.roll_number ? `#${student.roll_number}` : "";
        const studentId = student.student_id || "";
        const timeNow = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });

        const details = `
          <span>Student: <strong>${studentName}</strong></span>
          ${rollNo ? `<span>Roll: <strong>${rollNo}</strong></span>` : ''}
          ${studentId ? `<span>ID: <code>${studentId}</code></span>` : ''}
          <span>Time: <strong>${timeNow}</strong></span>
        `;

        if (data.is_late || data.attendance_status === "LATE") {
          showAttendanceFeedback(
            "LATE",
            "⏰",
            "Marked as Late Arrival",
            `${studentName} has been recorded as LATE for this lecture session.`,
            details
          );
        } else {
          showAttendanceFeedback(
            "SUCCESS",
            "✓",
            "Attendance Marked Successfully",
            `Welcome ${studentName}! Attendance successfully marked on-time.`,
            details
          );
        }

        // Update live counter in banner if present
        if (data.live_stats && liveCounter) {
          liveCounter.innerHTML = `Present: <strong>${data.live_stats.present_count}</strong> / ${data.live_stats.total_class_students}`;
        }
      } else if (response.status === 409 || data.status === "DUPLICATE") {
        const student = data.student || {};
        const studentName = student.name || "Student";
        showAttendanceFeedback(
          "DUPLICATE",
          "⚠",
          "Already Marked (Duplicate Rejected)",
          data.message || `${studentName} has already been recorded for this session.`,
          student.student_id ? `<span>Student ID: <code>${student.student_id}</code></span>` : null
        );
      } else if (data.status === "WRONG_CLASS") {
        showAttendanceFeedback(
          "ERROR",
          "⛔",
          "Class Mismatch (Not Enrolled)",
          data.message || "This student is not enrolled in the current lecture class."
        );
      } else if (data.status === "INVALID_STUDENT") {
        showAttendanceFeedback(
          "ERROR",
          "✕",
          "Student Not Found",
          data.message || "Student ID is not registered in the college system."
        );
      } else if (data.status === "ATTENDANCE_CLOSED") {
        showAttendanceFeedback(
          "ERROR",
          "🔒",
          "Attendance Collection Closed",
          data.message || "Attendance for this lecture is closed. New scans are not accepted."
        );
      } else if (data.status === "ATTENDANCE_EXPIRED") {
        showAttendanceFeedback(
          "ERROR",
          "⏰",
          "Attendance Window Expired",
          data.message || "Attendance time has ended. Scans are no longer accepted."
        );
      } else if (data.status === "LECTURE_ENDED") {
        showAttendanceFeedback(
          "ERROR",
          "🔒",
          "Lecture Session Ended",
          data.message || "This lecture has ended. Attendance marking is locked."
        );
      } else {
        showAttendanceFeedback(
          "ERROR",
          "✕",
          "Scan Rejected",
          data.message || "Invalid QR code token or unauthorized scan."
        );
      }
    } catch (err) {
      console.error("Attendance submission error:", err);
      showAttendanceFeedback(
        "ERROR",
        "⚠",
        "Connection Error",
        "Unable to reach the attendance server. Please verify Wi-Fi connection and retry."
      );
    } finally {
      // 2.5 second cooldown to give user time to withdraw QR code
      setTimeout(() => {
        isProcessing = false;
        if (cooldownIndicator) cooldownIndicator.style.display = "none";
      }, 2500);
    }
  }

  // ---------------------------------------------------------------------------
  // 4. Camera QR Scanner Controller
  // ---------------------------------------------------------------------------
  function checkSecureContext() {
    const isLocalhost = location.hostname === "localhost" || location.hostname === "127.0.0.1";
    if (window.isSecureContext === false && !isLocalhost) {
      if (cameraNotice) {
        const httpsUrl = `https://${location.host}${location.pathname}${location.search}`;
        cameraNotice.innerHTML = `
          <div class="alert alert-warning" style="margin-bottom: 1rem; line-height: 1.5; font-size: 0.88rem;">
            <strong>⚠️ Mobile Camera Security Notice:</strong><br>
            Mobile browsers (Android Chrome, iOS Safari) strictly disable camera hardware on unencrypted HTTP.<br>
            <div style="margin-top: 8px;">
              <a href="${httpsUrl}" class="btn btn-primary btn-sm" style="font-weight: 700;">Switch to HTTPS (${location.hostname}) &rarr;</a>
              <a href="/ca.crt" class="btn btn-outline btn-sm" style="margin-left: 6px;">Download Root CA</a>
            </div>
          </div>`;
      }
      return false;
    }
    return true;
  }

  async function startScanner() {
    if (!checkSecureContext()) return;
    if (isScanning) return;

    if (typeof Html5Qrcode === "undefined") {
      alert("QR Scanner library failed to load. Please check internet connection.");
      return;
    }

    try {
      if (!html5QrCode) {
        html5QrCode = new Html5Qrcode("reader");
      }

      // UI state transition to scanning
      if (idleState) idleState.style.display = "none";
      if (activeState) activeState.style.display = "block";
      if (btnStartScan) btnStartScan.style.display = "none";
      if (btnStopScan) btnStopScan.style.display = "inline-flex";

      const qrConfig = {
        fps: 12,
        qrbox: function (viewfinderWidth, viewfinderHeight) {
          const minEdge = Math.min(viewfinderWidth, viewfinderHeight);
          const boxSize = Math.floor(minEdge * 0.72);
          return { width: Math.max(180, boxSize), height: Math.max(180, boxSize) };
        },
        aspectRatio: 1.0
      };

      const onScanSuccess = (decodedText) => {
        if (isProcessing) return;
        submitAttendance({ token: decodedText });
      };

      const onScanFailure = () => {
        // Continuous frame analysis without QR code; no-op
      };

      // Query available cameras
      try {
        availableCameras = await Html5Qrcode.getCameras();
      } catch (e) {
        availableCameras = [];
      }

      if (availableCameras && availableCameras.length > 1 && btnSwitchCamera) {
        btnSwitchCamera.style.display = "inline-flex";
      }

      // Prefer rear/environment camera
      let cameraConfig = { facingMode: "environment" };
      if (availableCameras && availableCameras.length > 0) {
        const backCameraIndex = availableCameras.findIndex((cam) =>
          /back|rear|environment/i.test(cam.label)
        );
        if (backCameraIndex !== -1) {
          currentCameraIndex = backCameraIndex;
          cameraConfig = availableCameras[backCameraIndex].id;
        } else {
          currentCameraIndex = 0;
          cameraConfig = availableCameras[0].id;
        }
      }

      await html5QrCode.start(cameraConfig, qrConfig, onScanSuccess, onScanFailure);
      isScanning = true;
      if (cameraNotice) cameraNotice.innerHTML = "";
    } catch (err) {
      console.error("Camera startup failed:", err);
      stopScanner();

      let friendlyMsg = "Unable to start camera. Please check permissions.";
      if (err.name === "NotAllowedError" || err.message.includes("Permission")) {
        friendlyMsg = "Camera permission was denied. Tap browser address bar settings to allow camera access.";
      } else if (err.name === "NotFoundError" || err.message.includes("NotReadableError")) {
        friendlyMsg = "Camera is busy or in use by another application. Close other camera apps and retry.";
      }

      if (cameraNotice) {
        cameraNotice.innerHTML = `
          <div class="alert alert-danger" style="margin-bottom: 1rem; font-size: 0.88rem; line-height: 1.5;">
            <strong>Camera Error:</strong> ${friendlyMsg}<br>
            <div style="margin-top: 6px;">
              <em>You can use the <strong>Manual Student ID Entry</strong> form below!</em>
            </div>
          </div>`;
      }
    }
  }

  async function stopScanner() {
    if (html5QrCode && isScanning) {
      try {
        await html5QrCode.stop();
        html5QrCode.clear();
      } catch (e) {
        console.warn("Error stopping scanner:", e);
      }
    }
    isScanning = false;

    if (idleState) idleState.style.display = "flex";
    if (activeState) activeState.style.display = "none";
    if (btnStartScan) btnStartScan.style.display = "inline-flex";
    if (btnStopScan) btnStopScan.style.display = "none";
    if (btnSwitchCamera) btnSwitchCamera.style.display = "none";
  }

  async function switchCamera() {
    if (!availableCameras || availableCameras.length <= 1) return;
    await stopScanner();
    currentCameraIndex = (currentCameraIndex + 1) % availableCameras.length;
    await startScanner();
  }

  // Bind Camera Action Buttons
  if (btnStartScan) btnStartScan.addEventListener("click", startScanner);
  if (btnStopScan) btnStopScan.addEventListener("click", stopScanner);
  if (btnSwitchCamera) btnSwitchCamera.addEventListener("click", switchCamera);

  // Cleanly release camera stream when navigating away or minimizing browser
  window.addEventListener("pagehide", stopScanner);
  window.addEventListener("beforeunload", stopScanner);

  // ---------------------------------------------------------------------------
  // 5. Manual Student ID Fallback Handler
  // ---------------------------------------------------------------------------
  if (manualForm) {
    manualForm.addEventListener("submit", async function (e) {
      e.preventDefault();
      const rawId = manualInput ? manualInput.value.trim() : "";

      if (!rawId) {
        if (manualInputError) {
          manualInputError.textContent = "Please enter a valid Student ID.";
          manualInputError.style.display = "block";
        }
        if (manualInput) manualInput.focus();
        return;
      }

      if (manualInputError) manualInputError.style.display = "none";
      if (btnManualSubmit) {
        btnManualSubmit.disabled = true;
        btnManualSubmit.textContent = "Verifying...";
      }

      await submitAttendance({ student_id: rawId, source: "MANUAL" });

      if (btnManualSubmit) {
        btnManualSubmit.disabled = false;
        btnManualSubmit.textContent = "Mark Attendance →";
      }
      if (manualInput) {
        manualInput.value = "";
      }
    });

    if (manualInput) {
      manualInput.addEventListener("input", function () {
        if (manualInputError) manualInputError.style.display = "none";
      });
    }
  }

  // Initial secure context check on load
  checkSecureContext();
});
