"""Permanent visual and functional regression suite for SmartAttendance."""

import os
import sys
import urllib.request
from playwright.sync_api import sync_playwright

BASE_URL = os.environ.get("SMARTATTENDANCE_URL", "https://smart-attendance-web-zkwl.onrender.com")


def run() -> None:
    # 1. Verify unauthorized dashboard redirects to /login
    with urllib.request.urlopen(f"{BASE_URL}/teacher/dashboard", timeout=30) as resp:
        assert "/login" in resp.geturl(), f"Unauthenticated /teacher/dashboard did not redirect: {resp.geturl()}"

    # 2. Verify /demo/scenarios API returns 25 scenarios, 405 events, ARDUINO_ENABLED=false
    import json
    with urllib.request.urlopen(f"{BASE_URL}/demo/scenarios", timeout=30) as resp:
        data = json.loads(resp.read().decode())
    assert len(data.get("scenarios", [])) == 25, "Expected 25 scenarios"
    assert data.get("attendance_events_count", 0) >= 405, "Expected >= 405 events"
    assert data.get("arduino_enabled") is False, "Expected ARDUINO_ENABLED=false"

    # 3. Verify Teacher & Student demo flows + responsive layout in fresh isolated contexts
    with sync_playwright() as p:
        browser = p.chromium.launch()

        # Teacher context
        ct = browser.new_context(viewport={"width": 1440, "height": 900})
        pt = ct.new_page()
        pt.goto(f"{BASE_URL}/login", wait_until="networkidle", timeout=60000)
        pt.locator("button, a").filter(has_text="Teacher & QR Demo").first.click()
        pt.wait_for_url("**/teacher/dashboard", timeout=30000)
        body_t = pt.inner_text("body")
        assert "Prof. S. Patil" in body_t and "35 Enrolled Students" in body_t
        overflow_t = pt.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
        assert overflow_t <= 1, f"Teacher desktop overflow: {overflow_t}"
        ct.close()

        # Student context (isolated)
        cs = browser.new_context(viewport={"width": 390, "height": 844})
        ps = cs.new_page()
        ps.goto(f"{BASE_URL}/login", wait_until="networkidle", timeout=60000)
        ps.locator("button, a").filter(has_text="Synthetic Student Demo").first.click()
        ps.wait_for_url("**/student/dashboard", timeout=30000)
        assert "Aarav Kulkarni" in ps.inner_text("body")
        ps.locator("a, button").filter(has_text="My QR Badge").first.click()
        ps.wait_for_url("**/student/badge", timeout=30000)
        assert "STU-101" in ps.inner_text("body")
        overflow_s = ps.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
        assert overflow_s <= 1, f"Student mobile overflow: {overflow_s}"
        cs.close()

        browser.close()

    print(f"SMARTATTENDANCE_VISUAL_OK | url={BASE_URL} | scenarios=25 | events={data.get('attendance_events_count')}")


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        print(f"SMARTATTENDANCE_VISUAL_FAIL: {exc}", file=sys.stderr)
        sys.exit(1)
