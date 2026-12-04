# Smart Attendance System

A full-stack, hardware-integrated Smart Attendance System built from scratch with **Python (Flask)**, **SQLite**, **Arduino Uno (16×2 I²C LCD)**, and **cryptographically signed QR codes**.


## Live Demo & Screenshots

- **Live Application:** [https://smart-attendance-web-zkwl.onrender.com](https://smart-attendance-web-zkwl.onrender.com)
- **Demo Access:** Cloud software demonstration (`ARDUINO_ENABLED=false`; physical LCD requires local serial hardware)

![SmartAttendance Desktop Overview](docs/screenshots/01-overview.png)

![SmartAttendance Lecture & QR Workflow](docs/screenshots/03-qr-workflow.png)

<details>
<summary>Mobile Responsive View</summary>

![SmartAttendance Mobile View](docs/screenshots/02-mobile-view.png)

</details>

---

## 1. Hardware Architecture & Wiring

This system connects directly to your existing hardware setup with zero breadboard or soldering required:

| Component | Pin | Arduino Uno Pin | Notes |
| :--- | :--- | :--- | :--- |
| **16×2 Character LCD** | **GND** | **GND** | Ground |
| (with I²C Backpack) | **VCC** | **5V** | Regulated 5V supply |
| | **SDA** | **A4** | Hardware I²C Data line |
| | **SCL** | **A5** | Hardware I²C Clock line |

- **I²C Address**: `0x27`
- **Serial Baud Rate**: `9600` baud
- **Connection**: USB cable from Arduino Uno R3 to your Windows laptop.

> [!TIP]
> If your LCD backlight turns on but displays white boxes or blank characters, use a small flathead screwdriver to turn the **blue contrast potentiometer screw** on the back of the I²C backpack.

---

## 2. Project Directory Structure

```text
SmartAttendance/
├── app/
│   ├── __init__.py           # Flask app factory, config & service initialization
│   ├── routes.py             # Web dashboard, scanning, and REST API routes
│   ├── models.py             # SQLAlchemy Student & Attendance SQLite models
│   ├── database.py           # Database singleton
│   ├── services/
│   │   ├── __init__.py
│   │   ├── attendance.py     # Attendance logic, duplicate prevention, statistics
│   │   ├── qr_service.py     # Cryptographic URLSafe token generator & QR images
│   │   └── lcd_service.py    # Resilient pyserial driver with auto-reconnect & fallback
│   ├── templates/
│   │   ├── base.html         # Responsive layout with dynamic hardware status pill
│   │   ├── dashboard.html    # Admin analytics metrics & live activity log
│   │   ├── students.html     # Student registration form & searchable roster
│   │   ├── student_qr.html   # High-resolution printable/downloadable QR badge
│   │   ├── scanner.html      # Mobile camera scanner & manual student ID fallback
│   │   ├── attendance.html   # Date-filterable attendance log with CSV export
│   │   └── settings.html     # COM port switcher & live LCD test trigger
│   └── static/
│       ├── css/
│       │   └── style.css     # Clean, modern design system
│       └── js/
│           └── scanner.js    # Camera stream handler, audio chimes, cooldown logic
├── arduino/
│   └── smart_attendance_lcd/
│       └── smart_attendance_lcd.ino # Arduino Uno firmware for 16x2 I2C LCD
├── tests/
│   ├── conftest.py           # Test fixtures with in-memory SQLite database
│   ├── test_models.py        # Model schema, relations & unique constraints
│   ├── test_qr_service.py    # Token encryption, expiration & tampering checks
│   ├── test_attendance_service.py # Attendance validation & duplicate detection
│   ├── test_lcd_service.py   # Serial disconnection resilience & ASCII padding
│   └── test_routes.py        # Complete HTTP and API integration tests
├── instance/
│   └── smart_attendance.db  # Local persistent SQLite database
├── requirements.txt          # Pinned, tested Python dependencies
├── .env.example              # Environment configuration template
├── .env                      # Local environment settings
├── .gitignore                # Git ignore rules
├── run.py                    # Server startup script with LAN IP detector
└── README.md                 # Setup, verification, and operations manual
```

---

## 3. Quick Start on Windows 11 (PowerShell)

### Step 1: Open PowerShell in the project directory
```powershell
cd <YOUR_PATH>\SmartAttendance
```

### Step 2: Activate the virtual environment
```powershell
.\venv\Scripts\Activate.ps1
```
*(If script execution is disabled, run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` first).*

### Step 3: Run the automated test suite
```powershell
python -m pytest tests/ -q
```
All automated software tests execute against an isolated in-memory SQLite database with Arduino serial hardware disabled (`ARDUINO_ENABLED=false`).

### Step 4: Launch the server
```powershell
python run.py
```
Upon startup, the console displays:
- **Local Web Access**: `http://localhost:5000`
- **Smartphone Scanner**: `http://<YOUR_LOCAL_IP>:5000/scan`
- **Configured LCD Port**: Set via `ARDUINO_PORT` in `.env` (e.g., `COM9` on Windows, `/dev/ttyUSB0` on Linux; set `ARDUINO_ENABLED=false` for software-only mode)

---

## 4. Arduino Firmware Setup & Upload

1. Open **Arduino IDE**.
2. Go to **Sketch** &rarr; **Include Library** &rarr; **Manage Libraries...**
3. Search for `LiquidCrystal I2C` (by Frank de Brabander or Marco Schwartz) and click **Install**.
4. In Arduino IDE, open [`arduino/smart_attendance_lcd/smart_attendance_lcd.ino`](arduino/smart_attendance_lcd/smart_attendance_lcd.ino).
5. Select **Tools** &rarr; **Board** &rarr; **Arduino Uno**.
6. Select **Tools** &rarr; **Port** &rarr; Select your Arduino COM port (e.g., `COM9`).
7. Click **Upload** (the Right Arrow icon).
8. Once uploaded, the LCD displays:
   - Row 0: `SMART ATTENDANCE`
   - Row 1: `LCD Ready: 0x27`
   - After 2 seconds, it changes to: `Ready to Scan...`

> [!IMPORTANT]
> **Windows COM Port Lock**: Always **close the Arduino IDE Serial Monitor** before starting the Python application! On Windows, a serial port can only be opened by one program at a time. If the Serial Monitor is open, Python will receive an `Access is denied` error.

---

## 5. Identifying Your Arduino COM Port

If you unplug and replug the Arduino into a different USB port:
1. In Windows PowerShell, run:
   ```powershell
   [System.IO.Ports.SerialPort]::GetPortNames()
   ```
2. Or open the web dashboard and navigate to **Settings & Hardware** (`http://localhost:5000/settings`).
3. The page automatically lists all currently detected serial ports on your computer. You can switch ports and click **Reconnect to Port** directly from the browser!

---

## 6. How the Serial Text Protocol Works

Communication between Python and Arduino uses clean ASCII packets at `9600` baud:

```text
CMD:<TYPE>:<LINE1>:<LINE2>\n
```

| Command Type | Line 1 | Line 2 | Description |
| :--- | :--- | :--- | :--- |
| `CMD:SUCCESS:...` | Student Name | `ATTENDANCE OK!` | Displays student's name upon successful scan. |
| `CMD:DUPLICATE:...` | Student Name | `ALREADY MARKED` | Informs user they have already checked in today. |
| `CMD:INVALID:...` | `INVALID QR/ID` | `ACCESS DENIED` | Rejected or tampered QR code. |
| `CMD:ERROR:...` | `SYSTEM ERROR` | `PLEASE RETRY` | Hardware or database error. |
| `CMD:READY:...` | `SMART ATTENDANCE`| `READY TO SCAN` | Default standby screen. |

The Arduino holds temporary messages for 3.5 seconds and then automatically reverts to `SMART ATTENDANCE / Ready to Scan...`.

---

## 7. Scanning via Smartphone & HTTPS Setup

### Why Mobile Browsers Block the Camera over HTTP
Under the W3C **Secure Contexts specification**, smartphone browsers (Chrome on Android, Safari on iOS) strictly block hardware APIs such as `navigator.mediaDevices.getUserMedia` when loaded from an insecure HTTP connection over a local LAN IP (e.g. `http://192.168.29.84:5000`). Browsers only permit camera access on:
1. `http://localhost` or `http://127.0.0.1` (local to that device)
2. `https://` (encrypted, secure origin)

To enable live smartphone camera scanning, Smart Attendance includes an automated **Local Certificate Authority (CA)** and **HTTPS server**.

---

### Step-by-Step Instructions to Run the HTTPS Server

#### Step 1: Generate Local Certificates
In PowerShell, run:
```powershell
python scripts/generate_certs.py
```
This generates:
- `certs/ca.crt` (Root CA Certificate, valid for 10 years)
- `certs/server.crt` & `certs/server.key` (Server certificate with Subject Alternative Names for your LAN IP, `localhost`, and `127.0.0.1`).

#### Step 2: Start Flask in HTTPS Mode
```powershell
python run.py --https
```
Output will confirm:
```text
Protocol:              HTTPS (Secure Context active for mobile camera)
Local Web Access:      https://localhost:5000
Smartphone QR Scanner: https://192.168.29.84:5000/scan
Download Root CA:      https://192.168.29.84:5000/ca.crt
```

---

### Installing & Trusting the Local Root CA on Your Smartphone

#### On Android:
1. Connect your phone to the same Wi-Fi network as your laptop.
2. Open your mobile browser and download the certificate:
   ```text
   https://<YOUR-LAPTOP-IP>:5000/ca.crt
   ```
   *(If prompted with a certificate warning in the browser before installing, tap "Advanced" &rarr; "Proceed" to download the file).*
3. Go to phone **Settings** &rarr; **Security & Privacy** &rarr; **More security settings** &rarr; **Encryption & credentials**.
4. Tap **Install a certificate** &rarr; **CA certificate**.
5. Tap **Install anyway** and select the downloaded `smartattendance_ca.crt` file.
6. Open Chrome and navigate to `https://<YOUR-LAPTOP-IP>:5000/scan`. The connection will now show a valid lock icon, and camera permissions can be granted immediately!

#### On iOS (iPhone):
1. Connect your iPhone to the same Wi-Fi network.
2. Open **Safari** and go to `https://<YOUR-LAPTOP-IP>:5000/ca.crt`.
3. Tap **Allow** when prompted to download the configuration profile.
4. Open **Settings** &rarr; Tap **Profile Downloaded** (near the top) &rarr; Tap **Install** &rarr; Enter your passcode &rarr; Tap **Install**.
5. Go to **Settings** &rarr; **General** &rarr; **About** &rarr; Scroll down to **Certificate Trust Settings**.
6. Under *Enable full trust for root certificates*, toggle on **SmartAttendance Local Root CA** and tap **Continue**.
7. In Safari, navigate to `https://<YOUR-LAPTOP-IP>:5000/scan`. The camera stream will start smoothly!

---

### How to Remove the Certificate Trust When Testing is Finished

- **Android**: Go to **Settings** &rarr; **Security** &rarr; **Encryption & credentials** &rarr; **User credentials** (or *Trusted credentials* &rarr; *User* tab) &rarr; Tap **SmartAttendance Local Root CA** &rarr; Tap **Remove** / **Delete**.
- **iOS**: Go to **Settings** &rarr; **General** &rarr; **VPN & Device Management** &rarr; Tap **SmartAttendance Local Root CA** &rarr; Tap **Remove Profile**.

---

### Windows Firewall Configuration

If your smartphone cannot connect to port 5000 on your laptop:
1. Ensure your Wi-Fi network profile on Windows is set to **Private** (Settings &rarr; Network & internet &rarr; Wi-Fi &rarr; Properties &rarr; Private network).
2. To allow incoming connections on port 5000 exclusively on your private network, run in **PowerShell (Run as Administrator)**:
   ```powershell
   New-NetFirewallRule -DisplayName "SmartAttendance Port 5000" -Direction Inbound -LocalPort 5000 -Protocol TCP -Action Allow -Profile Private
   ```
3. To remove this firewall rule when finished:
   ```powershell
   Remove-NetFirewallRule -DisplayName "SmartAttendance Port 5000"
   ```

---

## 8. QR Code Security & Impersonation Limitations

- **Cryptographic Signatures**: QR codes do **not** contain plain student IDs. Instead, they contain an opaque token signed with the server's `SECRET_KEY` using HMAC SHA-256 (`itsdangerous`). Modifying the token in the browser causes server-side verification to fail.
- **Classroom Security Limits**: In a basic classroom setup, a QR code alone cannot prevent one student from screenshotting their QR code and sending it to a friend who is sitting in the room ("buddy punching"). A QR-based system validates that a valid token was presented, but does not physically authenticate biometric identity. For true anti-impersonation, secondary verification (such as instructor confirmation, dynamic short-lived OTPs, or biometrics) would be required.

---

## 9. Software vs. Hardware Verification

To run the automated software test suite (without requiring physical Arduino hardware):
```powershell
python -m pytest tests/ -q
```

- **Software Verification**: Automated tests verify SQLite models, cryptographic QR token generation/tampering checks, attendance duplicate rules, role-based access control (RBAC), CSV exports, and serial disconnection resilience (`pyserial` mocked/disabled when `ARDUINO_ENABLED=false`).
- **Hardware Verification**: Physical Arduino Uno + 16×2 I²C LCD (`0x27`) serial display and smartphone HTTPS camera scanning require a connected USB serial device and local network access; physical hardware tests are not executed in headless CI.

