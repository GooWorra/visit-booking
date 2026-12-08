import sqlite3

import pytest

from app import audit, backup
from conftest import add_prisoner


def test_make_backup_is_full_copy(conn, app, tmp_path):
    add_prisoner(conn, "9900000001")
    path = backup.make_backup(app.config["DATABASE"], tmp_path / "bk", "before-import")
    assert path.is_file() and path.name.endswith("before-import.db")
    c = sqlite3.connect(path)
    assert c.execute("SELECT code FROM prisoners").fetchone()[0] == "9900000001"
    c.close()


def test_rollback_without_batch(app, tmp_path):
    with pytest.raises(LookupError):
        backup.rollback_latest(app.config["DATABASE"], tmp_path, None)


def test_rollback_skips_missing_backup_file(conn, tmp_path):
    conn.execute("INSERT INTO import_batches(filename, file_sha256, backup_path) VALUES ('a', 'x', ?)",
                 (str(tmp_path / "gone.db"),))
    assert backup.latest_rollback_target(conn) is None


def test_rollback_latest(conn, app, tmp_path):
    db = app.config["DATABASE"]
    bk = backup.make_backup(db, tmp_path, "before-import")
    conn.execute("INSERT INTO import_batches(filename, file_sha256, backup_path) VALUES ('a', 'x', ?)", (str(bk),))
    add_prisoner(conn, "9900000001")
    audit.record(conn, None, "after_backup")
    r = backup.rollback_latest(db, tmp_path, None)
    assert conn.execute("SELECT count(*) FROM prisoners").fetchone()[0] == 0
    assert conn.execute("SELECT status FROM import_batches").fetchone()[0] == "rolled_back"
    acts = [x[0] for x in conn.execute("SELECT action FROM audit_log ORDER BY id")]
    assert acts[-2:] == ["after_backup", "import_rollback"]
    s = sqlite3.connect(r["safety"])  # สถานะก่อนย้อนกลับถูกเก็บไว้
    assert s.execute("SELECT count(*) FROM prisoners").fetchone()[0] == 1
    s.close()
