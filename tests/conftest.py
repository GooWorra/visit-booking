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
