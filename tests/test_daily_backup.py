import dataclasses
import json
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app import config as config_mod
from app import daily_backup as db_
from app.fake_data import seed
from conftest import login

ROOT = Path(__file__).resolve().parent.parent


def dump(path) -> dict[str, list]:
    """เนื้อหาทุกแถวของทุกตาราง (ใช้เทียบว่าคืนค่าได้ครบ)"""
    c = sqlite3.connect(path)
    try:
        tables = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' "
                                          "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        return {t: c.execute(f'SELECT * FROM "{t}" ORDER BY rowid').fetchall() for t in tables}
    finally:
        c.close()


@pytest.fixture
def seeded(app, conn, settings):
    seed(conn, settings, n=60)
    return app.config["DATABASE"]


def test_run_makes_verified_backup_and_audits(seeded, conn, settings, tmp_path):
    r = db_.run(seeded, settings, tmp_path / "bk")
    f = tmp_path / "bk" / r["file"]
    assert f.is_file() and f.name.endswith("-daily.db")
    assert r["rows"] > 60 and r["low_disk"] is False
    row = conn.execute("SELECT detail FROM audit_log WHERE action='daily_backup'").fetchone()
    d = json.loads(row[0])
    assert d["file"] == r["file"] and "full_name" not in row[0]


def test_backups_are_never_deleted(seeded, settings, tmp_path):
    for _ in range(3):
        db_.run(seeded, settings, tmp_path)
    assert len(list(tmp_path.glob("visit-*-daily.db"))) == 3


def test_restore_gives_identical_data(seeded, conn, settings, tmp_path):
    before = dump(seeded)
    r = db_.run(seeded, settings, tmp_path)
    expected = dump(tmp_path / r["file"])
    # ทำให้ข้อมูลเปลี่ยน/เสียหลังสำรอง
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("DELETE FROM relatives")
    conn.execute("DELETE FROM bookings")
    conn.execute("UPDATE prisoners SET full_name = 'แก้หลังสำรอง'")
    safety = db_.restore(tmp_path / r["file"], seeded, tmp_path)
    after = dump(seeded)
    after["audit_log"] = after["audit_log"][:-1]  # แถว backup_restore ที่เพิ่งเพิ่ม
    assert after == expected
    for t in before:  # ข้อมูลหลักตรงกับก่อนสำรองทุกแถว
        if t != "audit_log":
            assert after[t] == before[t], t
    assert dump(safety)["bookings"] == []  # สถานะก่อนคืนค่าถูกเก็บไว้
    assert conn.execute("SELECT action FROM audit_log ORDER BY id DESC").fetchone()[0] == "backup_restore"


def test_restore_rejects_corrupt_file(seeded, tmp_path):
    bad = tmp_path / "bad.db"
    bad.write_bytes(b"not a database" * 100)
    with pytest.raises(sqlite3.DatabaseError):
        db_.restore(bad, seeded, tmp_path)


def test_low_disk_warning(seeded, conn, settings, tmp_path):
    s = dataclasses.replace(settings, backup_min_free_mb=10**12)
    r = db_.run(seeded, s, tmp_path)
    assert r["low_disk"] is True
    w = db_.status(conn, s)
    assert any("พื้นที่ดิสก์" in x for x in w)


def test_status_messages(conn, settings):
    assert any("ยังไม่มีการสำรอง" in x for x in db_.status(conn, settings))
    conn.execute("INSERT INTO audit_log(at, action, detail) VALUES (?, 'daily_backup', '{}')",
                 ((datetime.now(timezone.utc) - timedelta(hours=40)).strftime("%Y-%m-%d %H:%M:%S"),))
    assert any("เกิน 36 ชั่วโมง" in x for x in db_.status(conn, settings))
    conn.execute("INSERT INTO audit_log(action, detail) VALUES ('daily_backup', '{}')")
    assert db_.status(conn, settings) == []
    conn.execute("INSERT INTO audit_log(action) VALUES ('daily_backup_failed')")
    assert any("ไม่สำเร็จ" in x for x in db_.status(conn, settings))


def test_failure_is_recorded(app, conn, settings, tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    with pytest.raises(Exception):
        db_.run(app.config["DATABASE"], settings, blocker / "sub")  # สร้างโฟลเดอร์ไม่ได้
    assert conn.execute("SELECT count(*) FROM audit_log WHERE action='daily_backup_failed'").fetchone()[0] == 1


def test_banner_only_for_admin(client):
    login(client, "admin1")
    assert "ยังไม่มีการสำรองข้อมูลรายวัน" in client.get("/").get_data(as_text=True)
    client.post("/logout", data={})
    c2 = client.application.test_client()
    login(c2, "staff1")
    assert "สำรองข้อมูล:" not in c2.get("/").get_data(as_text=True)


def test_backup_config_defaults_and_validation():
    s = config_mod.load()
    assert s.backup_min_free_mb == 2048 and s.backup_max_age_hours == 36
    import tomllib
    raw = tomllib.loads((ROOT / "config" / "settings.toml").read_text(encoding="utf-8"))
    raw.pop("backup")
    assert config_mod.parse(raw).backup_dir == ""
    raw["backup"] = {"min_free_mb": 0}
    with pytest.raises(config_mod.ConfigError):
        config_mod.parse(raw)


def test_resolve_backup_dir(settings, tmp_path):
    assert db_.resolve_backup_dir(tmp_path / "v.db", settings) == tmp_path / "backups"
    s = dataclasses.replace(settings, backup_dir="D:/bk")
    assert db_.resolve_backup_dir(tmp_path / "v.db", s) == Path("D:/bk")
    assert db_.resolve_backup_dir(tmp_path / "v.db", s, tmp_path / "x") == tmp_path / "x"


def test_scripts_end_to_end(seeded, tmp_path):
    env = {"VISIT_DB": seeded, "BACKUP_DIR": str(tmp_path / "bk"), "SYSTEMROOT": "C:\\Windows",
           "PYTHONIOENCODING": "utf-8"}
    p = subprocess.run([sys.executable, "scripts/daily_backup.py"], cwd=ROOT, env=env,
                       capture_output=True, text=True, encoding="utf-8")
    assert p.returncode == 0, p.stderr
    f = next((tmp_path / "bk").glob("*-daily.db"))
    expected = dump(f)
    p = subprocess.run([sys.executable, "scripts/restore_backup.py", f.name, "--yes"], cwd=ROOT, env=env,
                       capture_output=True, text=True, encoding="utf-8")
    assert p.returncode == 0, p.stderr
    got = dump(seeded)
    assert got["prisoners"] == expected["prisoners"] and got["relatives"] == expected["relatives"]
