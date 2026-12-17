import sqlite3

import pytest

from app import migrate
from app.db import connect

TABLES = {"users", "audit_log", "prisoners", "prisoner_excel_values", "prisoner_locks",
          "rounds", "bookings", "relatives", "import_batches", "import_issues", "visit_conditions", "form_signers",
          "form_import_rows"}


def tables(c):
    return {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")} - {"schema_migrations"}


def test_every_migration_has_down():
    assert [v for v, _ in migrate.available()] == [1, 2, 3, 4, 5, 6, 7, 8, 9]


def test_up_down_up(tmp_path):
    c = connect(tmp_path / "m.db")
    migrate.upgrade(c)
    assert tables(c) == TABLES
    assert c.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert c.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    cols = lambda: {r[1] for r in c.execute("PRAGMA table_info(relatives)")}  # noqa: E731
    assert {"national_id", "address"} <= cols()
    assert migrate.downgrade(c, 1) == [9]
    assert "form_import_rows" not in tables(c)
    assert migrate.downgrade(c, 1) == [8]
    assert "address" not in cols() and "form_signers" not in tables(c)
    assert migrate.downgrade(c, 1) == [7]
    assert "national_id" not in cols()
    assert migrate.downgrade(c, 1) == [6]
    assert "visit_conditions" not in tables(c)
    assert migrate.downgrade(c, 2) == [5, 4]
    assert "import_batches" not in tables(c)
    migrate.downgrade(c, 10)
    assert tables(c) == set()
    assert migrate.applied(c) == []
    migrate.upgrade(c)
    assert tables(c) == TABLES
    assert migrate.upgrade(c) == []  # ไม่ซ้ำ


def test_upgrade_to_target(tmp_path):
    c = connect(tmp_path / "m.db")
    assert migrate.upgrade(c, target=2) == [1, 2]
    assert "bookings" not in tables(c)


def test_failed_migration_rolls_back(tmp_path, monkeypatch):
    bad = tmp_path / "mig"
    bad.mkdir()
    (bad / "0001_x.up.sql").write_text("CREATE TABLE a(x);\nCREATE TABLE a(x);", encoding="utf-8")
    (bad / "0001_x.down.sql").write_text("DROP TABLE a;", encoding="utf-8")
    monkeypatch.setattr(migrate, "MIGRATIONS_DIR", bad)
    c = connect(tmp_path / "m.db")
    with pytest.raises(sqlite3.OperationalError):
        migrate.upgrade(c)
    assert tables(c) == set() and migrate.applied(c) == []


@pytest.fixture
def db(tmp_path):
    c = connect(tmp_path / "m.db")
    migrate.upgrade(c)
    c.execute("INSERT INTO rounds(visit_date, period_key, label, start_time, end_time, quota) "
              "VALUES ('2027-01-18','morning','รอบเช้า','08:30','11:00',80)")
    c.execute("INSERT INTO prisoners(code, full_name, ptype) VALUES ('9900000001','ทดสอบ ปลอม','นักโทษเด็ดขาด')")
    return c


@pytest.mark.parametrize("code", ["123", "99000000011", "99000000a1"])
def test_code_must_be_10_digits(db, code):
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO prisoners(code, full_name, ptype) VALUES (?, 'x', 'y')", (code,))


def test_code_keeps_leading_zero(db):
    db.execute("INSERT INTO prisoners(code, full_name, ptype) VALUES ('0012345678','x','y')")
    assert db.execute("SELECT code FROM prisoners WHERE code='0012345678'").fetchone()[0] == "0012345678"


def test_one_active_booking_but_rebook_after_cancel(db):
    db.execute("INSERT INTO bookings(prisoner_id, round_id, channel) VALUES (1,1,'โทรศัพท์')")
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO bookings(prisoner_id, round_id, channel) VALUES (1,1,'โทรศัพท์')")
    db.execute("UPDATE bookings SET status='cancelled', cancelled_at=datetime('now'), "
               "cancel_reason='ไม่ผ่านเงื่อนไขวินัย'")
    db.execute("INSERT INTO bookings(prisoner_id, round_id, channel) VALUES (1,1,'โทรศัพท์')")


def test_cancel_requires_reason(db):
    db.execute("INSERT INTO bookings(prisoner_id, round_id, channel) VALUES (1,1,'เพจ')")
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("UPDATE bookings SET status='cancelled'")


def test_relatives_max5_and_one_primary(db):
    db.execute("INSERT INTO bookings(prisoner_id, round_id, channel) VALUES (1,1,'เพจ')")
    ins = ("INSERT INTO relatives(booking_id, title, first_name, last_name, relationship, is_primary) "
           "VALUES (1,'นาง','ก','ข','มารดา',?)")
    db.execute(ins, (1,))
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(ins, (1,))
    for _ in range(4):
        db.execute(ins, (0,))
    with pytest.raises(sqlite3.IntegrityError, match="เกิน 5"):
        db.execute(ins, (0,))


def test_foreign_keys_enforced(db):
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO bookings(prisoner_id, round_id, channel) VALUES (999,1,'เพจ')")
