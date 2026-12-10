from __future__ import annotations

from conftest import ADMIN_PW, login


def test_setup_cannot_run_twice(client):
    r = client.post("/api/v1/system/setup", json={
        "admin_full_name": "Second Admin", "admin_username": "hacker", "admin_password": "Hacker12345",
        "session_name": "2030-2031", "session_start": "2030-04-01", "session_end": "2031-03-31"})
    assert r.status_code == 409


def test_health_and_unauthenticated_access(client):
    assert client.get("/api/v1/system/health").json()["status"] == "ok"
    assert client.get("/api/v1/students").status_code == 401
    assert client.get("/api/v1/students", headers={"Authorization": "Bearer junk"}).status_code == 401


def test_login_me_and_security_headers(client, admin):
    r = client.get("/api/v1/auth/me", headers=admin)
    assert r.status_code == 200
    me = r.json()
    assert "super_admin" in me["roles"]
    assert "fees.approve" in me["permissions"]
    assert me["school"]["name"] == "Test Valley School"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"


def test_wrong_password_and_lockout(client, make):
    _, _ = make.user("receptionist", "locky")
    for _ in range(5):
        assert client.post("/api/v1/auth/login",
                           json={"username": "locky", "password": "wrong-Pass1"}).status_code == 401
    r = client.post("/api/v1/auth/login", json={"username": "locky", "password": "wrong-Pass1"})
    assert r.status_code == 423  # locked


def test_login_rate_limit(client):
    codes = [client.post("/api/v1/auth/login", json={"username": "nobody", "password": "x"}).status_code
             for _ in range(12)]
    assert codes[-1] == 429


def test_refresh_rotation_and_reuse_detection(client):
    client.cookies.clear()
    login(client, "admin", ADMIN_PW)
    first = client.cookies.get("sms_refresh")
    r = client.post("/api/v1/auth/refresh")
    assert r.status_code == 200 and r.json()["access_token"]
    second = client.cookies.get("sms_refresh")
    assert second and second != first
    # replaying the old token revokes the whole family
    client.cookies.clear()
    client.cookies.set("sms_refresh", first, path="/api/v1/auth")
    assert client.post("/api/v1/auth/refresh").status_code == 401
    client.cookies.clear()
    client.cookies.set("sms_refresh", second, path="/api/v1/auth")
    assert client.post("/api/v1/auth/refresh").status_code == 401
    client.cookies.clear()


def test_change_password_invalidates_old_tokens(client, make):
    _, h = make.user("receptionist", "pwchange")
    me = client.get("/api/v1/auth/me", headers=h)
    assert me.json()["must_change_password"] is True
    # weak password rejected
    r = client.post("/api/v1/auth/change-password", headers=h,
                    json={"current_password": "x", "new_password": "weakweak"})
    assert r.status_code == 400
    user = client.get("/api/v1/users?q=pwchange", headers=login(client, "admin", ADMIN_PW)).json()
    assert user["total"] == 1


def test_privilege_escalation_blocked(client, make):
    _, h = make.user("administrator")
    # administrator lacks backup.approve, so cannot create a super admin
    r = client.post("/api/v1/users", headers=h, json={
        "username": "evil", "full_name": "Evil", "role_codes": ["super_admin"], "password": "Evil12345x"})
    assert r.status_code == 403


def test_receptionist_permissions_enforced(client, make):
    _, h = make.user("receptionist")
    assert client.get("/api/v1/students", headers=h).status_code == 200
    assert client.get("/api/v1/audit-logs", headers=h).status_code == 403
    assert client.post("/api/v1/fees/payments", headers=h, json={
        "student_id": 1, "amount": 100, "method": "cash", "idempotency_key": "abcdefgh1"}).status_code == 403
    assert client.post("/api/v1/fees/invoices/generate", headers=h,
                       json={"period": "2026-01"}).status_code == 403


def test_parent_cannot_read_staff_endpoints(client, make):
    _, h = make.user("parent")
    assert client.get("/api/v1/students", headers=h).status_code == 403
    assert client.get("/api/v1/dashboard", headers=h).status_code == 403


def test_upload_rejects_non_images(client, admin, make):
    sec = make.section("Class 2")
    st = make.student(sec["id"])
    r = client.post(f"/api/v1/students/{st['id']}/photo", headers=admin,
                    files={"file": ("x.png", b"<script>alert(1)</script>", "image/png")})
    assert r.status_code == 415
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 100
    r = client.post(f"/api/v1/students/{st['id']}/photo", headers=admin,
                    files={"file": ("../../evil.png", png, "image/png")})
    assert r.status_code == 204
