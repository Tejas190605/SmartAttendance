/*
 * =====================================================================
 * Smart Attendance System - Arduino Uno + 16x2 I2C LCD Firmware
 * =====================================================================
 * 
 * Hardware Setup:
 * - Board: Arduino Uno R3 (or Uno clone / ATmega328P)
 * - Display: 16x2 Character LCD with PCF8574 I2C Backpack
 * - I2C Address: 0x27 (or 0x3F)
 * 
 * Wiring:
 *   LCD GND  --> Arduino GND
 *   LCD VCC  --> Arduino 5V
 *   LCD SDA  --> Arduino A4 (or dedicated SDA pin)
 *   LCD SCL  --> Arduino A5 (or dedicated SCL pin)
 * 
 * Serial Configuration:
 *   Baud rate: 9600 baud, 8 data bits, no parity, 1 stop bit (8-N-1)
 * 
 * Protocol Specification:
 *   Incoming packet format: CMD:<TYPE>:<LINE1>:<LINE2>\n
 * 
 *   Fields:
 *   - "CMD:"    : Mandatory protocol prefix (packets lacking this are discarded).
 *   - <TYPE>    : Command type (STANDBY, COUNTDOWN, SUCCESS, STATE, DUPLICATE, INVALID, ERROR).
 *   - <LINE1>   : Text for LCD Row 0 (rendered padded to 16 printable characters).
 *   - <LINE2>   : Text for LCD Row 1 (rendered padded to 16 printable characters).
 *                 Note: <LINE2> may contain colons (e.g. "TIME LEFT 09:59"). The parser
 *                 preserves everything after the second colon as <LINE2>.
 * 
 * Standard User-Facing Display States:
 *   1. Standby:
 *      CMD:STANDBY:SMART ATTENDANCE:SYSTEM STANDBY\n
 *      Row 0: [SMART ATTENDANCE]
 *      Row 1: [SYSTEM STANDBY  ]
 * 
 *   2. Lecture Active (1-Hz countdown):
 *      CMD:COUNTDOWN:DATA STRUCTURES:TIME LEFT 09:59\n
 *      Row 0: [DATA STRUCTURES ]
 *      Row 1: [TIME LEFT 09:59 ]
 * 
 *   3. Successful Scan (5-second confirmation):
 *      CMD:SUCCESS:ATTEND MARKED:TEJAS PRESENT\n
 *      Row 0: [ATTEND MARKED   ]
 *      Row 1: [TEJAS PRESENT   ]
 * 
 *   4. Attendance Expired:
 *      CMD:STATE:TIME IS UP:AWAIT TEACHER\n
 *      Row 0: [TIME IS UP      ]
 *      Row 1: [AWAIT TEACHER   ]
 * 
 *   5. Attendance Closed (Lecture in progress):
 *      CMD:STATE:LECTURE IN PROG:ATTENDANCE DONE\n
 *      Row 0: [LECTURE IN PROG ]
 *      Row 1: [ATTENDANCE DONE ]
 * 
 *   6. Lecture Ended:
 *      Transitions back to Standby screen.
 * 
 *   7. Invalid Attendance Scan:
 *      CMD:INVALID:INVALID ATTEND:SCAN NOT MARKED\n
 *      Row 0: [INVALID ATTEND  ]
 *      Row 1: [SCAN NOT MARKED ]
 * 
 *   8. Specific Rejections (Duplicate, Unknown, Wrong Class, Attendance Over):
 *      CMD:INVALID:UNKNOWN STUDENT:CONTACT TEACHER\n
 *      CMD:DUPLICATE:DUPLICATE SCAN:ALREADY MARKED\n
 *      CMD:INVALID:WRONG CLASS:NOT ENROLLED\n
 *      CMD:INVALID:ATTENDANCE OVER:SCAN NOT ALLOWED\n
 * 
 * CRITICAL SAFETY RULES:
 *   - The parser NEVER prints protocol headers ("CMD:") or command names (<TYPE>) to the LCD.
 *   - Cursor is explicitly reset to column 0 on every row update.
 *   - All rows are padded with spaces to exactly 16 columns to eliminate leftover characters.
 * =====================================================================
 */

#include <Wire.h>
#include <LiquidCrystal_I2C.h>

// Initialize LCD with address 0x27, 16 columns, 2 rows
// If your display uses address 0x3F, change 0x27 to 0x3F below:
LiquidCrystal_I2C lcd(0x27, 16, 2);

// Serial input buffer
const int MAX_BUF = 96;
char serialBuffer[MAX_BUF];
int bufferIndex = 0;

// Temporary message timer and watchdog fallback
unsigned long messageDisplayTime = 0;
const unsigned long DISPLAY_DURATION_MS = 6000; // Watchdog fallback (Flask ticker manages 5s overlay)
bool isShowingTemporaryMessage = false;

// ---------------------------------------------------------------------
// LCD Display Helpers
// ---------------------------------------------------------------------

/**
 * Prints exactly 16 characters to the specified LCD row.
 * Guarantees cursor is positioned at column 0, filters non-printable ASCII,
 * clamps length to 16, and fills any remaining columns with spaces to wipe
 * leftover characters from previous messages.
 */
void printPadded(uint8_t row, const char* text) {
  lcd.setCursor(0, row);
  int len = text ? strlen(text) : 0;
  for (int i = 0; i < 16; i++) {
    if (i < len && text[i] >= 32 && text[i] <= 126) {
      lcd.print(text[i]);
    } else {
      lcd.print(' '); // Overwrite leftover characters with space
    }
  }
}

/**
 * Renders the default standby screen.
 */
void showReadyScreen() {
  printPadded(0, "SMART ATTENDANCE");
  printPadded(1, "SYSTEM STANDBY");
  isShowingTemporaryMessage = false;
}

// ---------------------------------------------------------------------
// Command Processing & Robust Protocol Parser
// ---------------------------------------------------------------------

/**
 * Parses and executes an incoming serial command line.
 * Protocol: CMD:<TYPE>:<LINE1>:<LINE2>
 *
 * Guarantees:
 * - Drops any line not beginning with "CMD:" (never prints raw lines to LCD)
 * - Safely extracts <TYPE>, <LINE1>, and <LINE2>
 * - Preserves colons within <LINE2> (essential for "TIME LEFT MM:SS")
 * - Trims carriage returns and newlines
 * - Emits serial acknowledgment: ACK:<TYPE>
 */
void processCommand(char* input) {
  // 1. Strict protocol header validation
  if (strncmp(input, "CMD:", 4) != 0) {
    // Drop malformed or unrecognized serial text immediately
    return;
  }

  char* pType = input + 4; // Advance past "CMD:"

  // 2. Find delimiter between <TYPE> and <LINE1>
  char* colType = strchr(pType, ':');
  if (!colType) {
    return; // Malformed packet: missing LINE1 delimiter
  }
  *colType = '\0'; // Terminate TYPE string
  char* type = pType;

  // 3. Find delimiter between <LINE1> and <LINE2>
  char* pLine1 = colType + 1;
  char* colLine1 = strchr(pLine1, ':');
  if (!colLine1) {
    return; // Malformed packet: missing LINE2 delimiter
  }
  *colLine1 = '\0'; // Terminate LINE1 string
  char* line1 = pLine1;

  // 4. LINE2 is everything after colLine1 up to end-of-string.
  //    Crucial: We do NOT use strchr on line2 so that colons in
  //    "TIME LEFT MM:SS" (e.g. 09:59) are fully preserved.
  char* line2 = colLine1 + 1;

  // 5. Strip trailing CR, LF, or newline garbage
  int len1 = strlen(line1);
  while (len1 > 0 && (line1[len1 - 1] == '\r' || line1[len1 - 1] == '\n')) {
    line1[--len1] = '\0';
  }

  int len2 = strlen(line2);
  while (len2 > 0 && (line2[len2 - 1] == '\r' || line2[len2 - 1] == '\n')) {
    line2[--len2] = '\0';
  }

  // 6. Render exclusively user-facing display rows to LCD
  //    (Protocol header "CMD:" and command <TYPE> are NEVER passed to printPadded)
  printPadded(0, line1);
  printPadded(1, line2);

  // 7. Manage temporary message overlay vs steady states
  if (strcmp(type, "STANDBY") == 0 || strcmp(type, "READY") == 0 ||
      strcmp(type, "COUNTDOWN") == 0 || strcmp(type, "STATE") == 0) {
    isShowingTemporaryMessage = false;
  } else {
    // Temporary overlay (SUCCESS, DUPLICATE, INVALID, ERROR, LATE, etc.)
    messageDisplayTime = millis();
    isShowingTemporaryMessage = true;
  }

  // 8. Send ACK back over serial for confirmation
  Serial.print("ACK:");
  Serial.println(type);
}

// ---------------------------------------------------------------------
// Arduino Setup & Main Loop
// ---------------------------------------------------------------------

void setup() {
  Serial.begin(9600);
  while (!Serial && millis() < 3000) {
    // Wait for serial interface on native USB boards
  }

  // Initialize LCD hardware
  lcd.init();
  lcd.backlight();
  lcd.clear();

  // Startup splash
  printPadded(0, "SMART ATTENDANCE");
  printPadded(1, "INITIALIZING...");
  delay(1200);

  // Transition to default Standby screen
  showReadyScreen();

  // Announce ready over serial to host Flask server
  Serial.println("READY:ARDUINO_LCD_OK");
}

void loop() {
  // 1. Read serial stream characters
  while (Serial.available() > 0) {
    char c = Serial.read();

    if (c == '\r') {
      continue; // Ignore carriage returns in CRLF sequences
    }

    if (c == '\n') {
      serialBuffer[bufferIndex] = '\0';
      if (bufferIndex > 0) {
        processCommand(serialBuffer);
      }
      bufferIndex = 0; // Reset buffer for next packet
    } else {
      if (bufferIndex < MAX_BUF - 1) {
        serialBuffer[bufferIndex++] = c;
      } else {
        // Prevent buffer overrun by resetting on oversized packets
        bufferIndex = 0;
      }
    }
  }

  // 2. Hardware watchdog safety fallback:
  //    If a temporary message was displayed and no host command arrives
  //    before DISPLAY_DURATION_MS, safely revert back to standby screen.
  if (isShowingTemporaryMessage && (millis() - messageDisplayTime >= DISPLAY_DURATION_MS)) {
    showReadyScreen();
  }
}
