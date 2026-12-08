"""บันทึกประวัติลงตาราง audit_log (ไม่เขียนไฟล์ข้อความ)"""
from __future__ import annotations

import json
import sqlite3


def record(conn: sqlite3.Connection, user_id: int | None, action: str,
           entity: str | None = None, entity_id=None, **detail) -> None:
    conn.execute(
        "INSERT INTO audit_log(user_id, action, entity, entity_id, detail) VALUES (?, ?, ?, ?, ?)",
        (user_id, action, entity, None if entity_id is None else str(entity_id),
         json.dumps(detail, ensure_ascii=False) if detail else None),
    )
