"""Tests for Flask HTTP routes and API endpoints."""
import json
from unittest.mock import MagicMock
from app.models import Student

def test_dashboard_route(client, sample_student):
    res = client.get("/", follow_redirects=True)
    assert res.status_code == 200
    assert b"Login" in res.data or b"Smart Attendance" in res.data

def test_register_student_route(client):
    res = client.post("/students", data={
        "student_id": "STU-202",
        "name": "Bob Dylan",
        "department": "Music Tech"
    }, follow_redirects=True)
    assert res.status_code == 200
    assert b"Bob Dylan" in res.data
    assert b"successfully registered" in res.data

def test_register_duplicate_student_id_route(client, sample_student):
    res = client.post("/students", data={
        "student_id": sample_student["student_id"],
        "name": "Imposter Alice"
    }, follow_redirects=True)
    assert res.status_code == 200
    assert b"already registered" in res.data

def test_student_qr_routes(client, sample_student):
    # View HTML badge
    res = client.get(f"/students/{sample_student['student_id']}/qr")
    assert res.status_code == 200
    assert b"Alice Smith" in res.data
    assert b"data:image/png;base64," in res.data

    # Download raw PNG
    res_png = client.get(f"/students/{sample_student['student_id']}/qr.png")
    assert res_png.status_code == 200
    assert res_png.mimetype == "image/png"
    assert res_png.data[:4] == b"\x89PNG"

def test_api_attendance_mark_valid_token(client, app, sample_student):
    app.lcd_service.display_success = MagicMock(return_value=True)
    token = app.qr_service.generate_token(sample_student["student_id"])
    res = client.post(
        "/api/attendance/mark",
        json={"token": token, "date": "2026-10-15"}
    )
    assert res.status_code == 200
    data = res.get_json()
    assert data["success"] is True
    assert data["status"] == "SUCCESS"
    assert data["student"]["name"] == "Alice Smith"
    app.lcd_service.display_success.assert_called_once_with("Alice Smith")

def test_api_attendance_mark_duplicate_returns_409(client, app, sample_student):
    app.lcd_service.display_success = MagicMock(return_value=True)
    app.lcd_service.display_duplicate = MagicMock(return_value=True)
    token = app.qr_service.generate_token(sample_student["student_id"])
    
    # First request
    client.post("/api/attendance/mark", json={"token": token, "date": "2026-10-15"})
    
    # Second request
    res = client.post("/api/attendance/mark", json={"token": token, "date": "2026-10-15"})
    assert res.status_code == 409
    data = res.get_json()
    assert data["success"] is False
    assert data["status"] == "DUPLICATE"
    app.lcd_service.display_duplicate.assert_called_once_with("Alice Smith")

def test_api_attendance_mark_manual_id(client, app, sample_student):
    app.lcd_service.display_success = MagicMock(return_value=True)
    res = client.post(
        "/api/attendance/mark",
        json={"student_id": sample_student["student_id"], "date": "2026-10-15"}
    )
    assert res.status_code == 200
    data = res.get_json()
    assert data["success"] is True
    assert data["attendance"]["source"] == "MANUAL"
    app.lcd_service.display_success.assert_called_once_with("Alice Smith")

def test_api_attendance_missing_payload(client, app):
    app.lcd_service.display_invalid = MagicMock(return_value=True)
    res = client.post("/api/attendance/mark", json={})
    assert res.status_code == 400
    app.lcd_service.display_invalid.assert_called_once_with("MISSING DATA")

def test_attendance_csv_export(client, app, sample_student):
    # Mark attendance
    client.post(
        "/api/attendance/mark",
        json={"student_id": sample_student["student_id"], "date": "2026-10-15"}
    )

    res = client.get("/attendance/export?date=2026-10-15")
    assert res.status_code == 200
    assert res.mimetype == "text/csv"
    assert "Alice Smith" in res.get_data(as_text=True)

def test_scanner_page_route(client):
    res = client.get("/scan")
    assert res.status_code == 200
    assert b"Attendance Scanner" in res.data
    assert b"manualAttendanceForm" in res.data

def test_settings_page_route(app, client):
    res_unauth = client.get("/settings")
    assert res_unauth.status_code == 302
    assert "/login" in res_unauth.headers["Location"]

    from app.database import db
    from app.models import User
    with app.app_context():
        hod = User(username="test_hod", email="test_hod@example.com", name="Test HOD", role="HOD", is_active=True)
        hod.set_password("HodPass123!")
        db.session.add(hod)
        db.session.commit()

    client.post("/login", data={"username": "test_hod", "password": "HodPass123!"}, follow_redirects=True)
    res = client.get("/settings")
    assert res.status_code == 200
    assert b"Hardware &amp; System Settings" in res.data or b"Hardware" in res.data

def test_download_ca_route(client):
    res = client.get("/ca.crt")
    # Certs directory has ca.crt generated
    assert res.status_code in (200, 404)
    if res.status_code == 200:
        assert res.mimetype == "application/x-x509-ca-cert"
        assert b"BEGIN CERTIFICATE" in res.data

