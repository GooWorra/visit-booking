import time

from conftest import PW, csrf, login


def test_requires_login(client):
    r = client.get("/")
    assert r.status_code == 302 and "/login" in r.headers["Location"]


def test_login_ok_and_audit(client, conn):
    r = login(client)
    assert r.status_code == 302
    assert "เจ้าหน้าที่ทดสอบ" in client.get("/").get_data(as_text=True)
    assert conn.execute("SELECT count(*) FROM audit_log WHERE action='login'").fetchone()[0] == 1


def test_login_wrong_password(client, conn):
    r = login(client, password="wrong-password")
    assert r.status_code == 401
    assert "ไม่ถูกต้อง" in r.get_data(as_text=True)
    assert conn.execute("SELECT count(*) FROM audit_log WHERE action='login_failed'").fetchone()[0] == 1


def test_inactive_user_cannot_login(client, conn):
    conn.execute("UPDATE users SET active = 0 WHERE username = 'staff1'")
    assert login(client).status_code == 401


def test_password_is_hashed(conn):
    h = conn.execute("SELECT password_hash FROM users WHERE username='staff1'").fetchone()[0]
    assert PW not in h


def test_post_without_csrf_rejected(client):
    r = client.post("/login", data={"username": "staff1", "password": PW})
    assert r.status_code == 400


def test_staff_cannot_open_admin_page(staff):
    r = staff.get("/settings/")
    assert r.status_code == 403
    assert "ไม่มีสิทธิ์" in r.get_data(as_text=True)


def test_admin_can_open_settings(admin):
    r = admin.get("/settings/")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert "ชั้นดีขึ้นไป" in html and "18 ม.ค. 2570" in html and "08.30–11.00" in html


def test_menu_hides_admin_link_for_staff(staff):
    assert "/settings/" not in staff.get("/").get_data(as_text=True)


def test_idle_timeout(staff, app):
    with staff.session_transaction() as s:
        s["last_seen"] = time.time() - app.config["SETTINGS"].idle_timeout_minutes * 60 - 1
    r = staff.get("/")
    assert r.status_code == 302 and "/login" in r.headers["Location"]
    assert "หมดเวลา" in staff.get("/login").get_data(as_text=True)


def test_activity_refreshes_timeout(staff, app):
    limit = app.config["SETTINGS"].idle_timeout_minutes * 60
    with staff.session_transaction() as s:
        s["last_seen"] = time.time() - limit + 60
    assert staff.get("/").status_code == 200
    with staff.session_transaction() as s:
        assert time.time() - s["last_seen"] < 5


def test_logout(staff, conn):
    token = csrf(staff, "/")
    r = staff.post("/logout", data={"csrf_token": token})
    assert r.status_code == 302
    assert staff.get("/").status_code == 302
    assert conn.execute("SELECT count(*) FROM audit_log WHERE action='logout'").fetchone()[0] == 1


def test_open_redirect_blocked(client):
    token = csrf(client)
    r = client.post("/login?next=//evil.example", data={"username": "staff1", "password": PW, "csrf_token": token})
    assert r.headers["Location"] == "/"


def test_next_redirect_kept(client):
    token = csrf(client)
    r = client.post("/login?next=/?q=abc", data={"username": "staff1", "password": PW, "csrf_token": token})
    assert r.headers["Location"] == "/?q=abc"
