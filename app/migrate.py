"""migration แบบ up/down ไฟล์ละขั้น: app/migrations/NNNN_name.{up,down}.sql

ใช้: python -m app.migrate [up|down [N]|status]
"""
from __future__ import annotations

import os
import re
import sqlite3
import sys
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
_NAME = re.compile(r"^(\d{4})_(\w+)\.up\.sql$")


def available() -> list[tuple[int, str]]:
    out = []
    for p in sorted(MIGRATIONS_DIR.glob("*.up.sql")):
        m = _NAME.match(p.name)
        if not m:
            continue
        if not p.with_name(p.name.replace(".up.sql", ".down.sql")).exists():
            raise RuntimeError(f"migration {p.name} ไม่มีไฟล์ .down.sql")
        out.append((int(m.group(1)), p.name[: -len(".up.sql")]))
    return out


def _ensure_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        "version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL DEFAULT (datetime('now')))"
    )


def applied(conn: sqlite3.Connection) -> list[int]:
    _ensure_table(conn)
    return [r[0] for r in conn.execute("SELECT version FROM schema_migrations ORDER BY version")]


def _run(conn: sqlite3.Connection, sql: str, after: str, params: tuple) -> None:
    # executescript จะ COMMIT ก่อนเสมอ จึงห่อ BEGIN/COMMIT ไว้ในสคริปต์เดียวเพื่อให้ย้อนกลับได้ทั้งชุดถ้าพัง
    try:
        conn.executescript("BEGIN;\n" + sql + "\n")
        conn.execute(after, params)
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def upgrade(conn: sqlite3.Connection, target: int | None = None) -> list[int]:
    done = set(applied(conn))
    ran = []
    for ver, name in available():
        if ver in done or (target is not None and ver > target):
            continue
        sql = (MIGRATIONS_DIR / f"{name}.up.sql").read_text(encoding="utf-8")
        _run(conn, sql, "INSERT INTO schema_migrations(version, name) VALUES (?, ?)", (ver, name))
        ran.append(ver)
    return ran


def downgrade(conn: sqlite3.Connection, steps: int = 1) -> list[int]:
    names = dict(available())
    ran = []
    for ver in sorted(applied(conn), reverse=True)[:steps]:
        sql = (MIGRATIONS_DIR / f"{names[ver]}.down.sql").read_text(encoding="utf-8")
        _run(conn, sql, "DELETE FROM schema_migrations WHERE version = ?", (ver,))
        ran.append(ver)
    return ran


def main(argv: list[str]) -> int:
    from .db import connect
    from . import default_db_path

    conn = connect(os.environ.get("VISIT_DB") or default_db_path())
    cmd = argv[0] if argv else "up"
    if cmd == "up":
        print("ใช้ migration:", upgrade(conn) or "ไม่มีใหม่")
    elif cmd == "down":
        steps = int(argv[1]) if len(argv) > 1 else 1
        print("ย้อนกลับ migration:", downgrade(conn, steps) or "ไม่มี")
    elif cmd == "status":
        done = set(applied(conn))
        for ver, name in available():
            print(("[x] " if ver in done else "[ ] ") + name)
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
