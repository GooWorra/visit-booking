import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import create_app  # noqa: E402
from app import config as config_mod  # noqa: E402
from app.auth import create_user  # noqa: E402
from app.db import connect  # noqa: E402

PW = "test-pass-1234"


@pytest.fixture
def settings():
    return config_mod.load()


@pytest.fixture
def app(tmp_path):
    app = create_app({"TESTING": True, "DATABASE": str(tmp_path / "t.db"), "SECRET_KEY": "test"})
    conn = connect(app.config["DATABASE"])
    create_user(conn, "admin1", "ผู้ดูแลทดสอบ", PW, "admin")
    create_user(conn, "staff1", "เจ้าหน้าที่ทดสอบ", PW, "staff")
    conn.close()
    return app


@pytest.fixture
def conn(app):
    c = connect(app.config["DATABASE"])
    yield c
    c.close()


@pytest.fixture
def client(app):
    return app.test_client()


def csrf(client, path="/login"):
    html = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def login(client, username="staff1", password=PW):
    token = csrf(client)
    return client.post("/login", data={"username": username, "password": password, "csrf_token": token})


@pytest.fixture
def staff(client):
    assert login(client).status_code == 302
    return client


@pytest.fixture
def admin(client):
    assert login(client, "admin1").status_code == 302
    return client


# ---------- ตัวช่วยเฟส 2 (ข้อมูลปลอมเท่านั้น รหัสขึ้นต้น 99) ----------
OPEN_TYPE = "นักโทษเด็ดขาด"
OTHER_TYPE = "ผู้ต้องขังระหว่าง สอบสวน"


def make_xlsx(rows) -> bytes:
    import io

    from app.fake_data import write_fake_excel
    buf = io.BytesIO()
    write_fake_excel(buf, rows)
    return buf.getvalue()


def add_prisoner(conn, code, name="สมชาย ใจดี", ptype=OPEN_TYPE, grade="ชั้นดี", excel=True, ward=None):
    pid = conn.execute("INSERT INTO prisoners(code, full_name, ptype, grade, ward) VALUES (?, ?, ?, ?, ?)",
                       (code, name, ptype, grade, ward)).lastrowid
    if excel:
        conn.execute("INSERT INTO prisoner_excel_values(prisoner_id, full_name, ptype, grade) VALUES (?, ?, ?, ?)",
                     (pid, name, ptype, grade))
    return pid


def add_booking(conn, pid, status="active", reason=None):
    rid = conn.execute("SELECT id FROM rounds LIMIT 1").fetchone()[0]
    if status == "active":
        conn.execute("INSERT INTO bookings(prisoner_id, round_id, channel) VALUES (?, ?, 'โทรศัพท์')", (pid, rid))
    else:
        conn.execute("INSERT INTO bookings(prisoner_id, round_id, channel, status, cancelled_at, cancel_reason) "
                     "VALUES (?, ?, 'โทรศัพท์', 'cancelled', datetime('now'), ?)", (pid, rid, reason))


def upload(client, data: bytes, filename="fake.xlsx"):
    import io
    token = csrf(client, "/import/")
    return client.post("/import/preview", data={"csrf_token": token, "file": (io.BytesIO(data), filename)},
                       content_type="multipart/form-data")


def pending_token(resp) -> str:
    return re.search(r'name="token" value="([^"]+)"', resp.get_data(as_text=True)).group(1)
