"""สำรองฐานข้อมูลก่อนนำเข้า และย้อนกลับไปสำรองล่าสุด (ใช้ SQLite backup API)"""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from . import audit
from .db import connect


def make_backup(db_path: str | Path, backup_dir: str | Path, tag: str) -> Path:
    backup_dir = Path(backup_dir)
    backup_dir.mkdir(parents=True, exist_ok=True)
    dest = backup_dir / f"visit-{datetime.now():%Y%m%d-%H%M%S-%f}-{tag}.db"
    src = connect(db_path)
    dst = sqlite3.connect(dest)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return dest


def latest_rollback_target(conn) -> sqlite3.Row | None:
    """การนำเข้าล่าสุดที่ยังไม่ถูกย้อนกลับ และไฟล์สำรองยังอยู่"""
    for r in conn.execute("SELECT * FROM import_batches WHERE status = 'applied' AND backup_path IS NOT NULL "
                          "ORDER BY id DESC"):
        return r if Path(r["backup_path"]).is_file() else None
    return None


def rollback_latest(db_path: str | Path, backup_dir: str | Path, user_id: int | None) -> dict:
    """คืนฐานข้อมูลเป็นสำรองก่อนการนำเข้าล่าสุด

    ประวัติ (audit_log) และรายการนำเข้าที่เกิดหลังสำรองจะถูกคัดลอกกลับมา จึงไม่หาย
    สถานะทั้งหมดก่อนย้อนกลับเก็บไว้ในไฟล์สำรองอีกชุด (before-rollback)
    """
    conn = connect(db_path)
    try:
        target = latest_rollback_target(conn)
    finally:
        conn.close()
    if target is None:
        raise LookupError("ไม่มีการนำเข้าที่ย้อนกลับได้ (หรือไม่พบไฟล์สำรอง)")
    safety = make_backup(db_path, backup_dir, f"before-rollback-{target['id']}")

    src = sqlite3.connect(target["backup_path"])
    dst = connect(db_path)
    try:
        src.backup(dst)
        src.close()
        dst.execute("PRAGMA foreign_keys = OFF")  # ผู้ใช้ที่อ้างอิงอาจถูกสร้างหลังสำรอง
        dst.execute("ATTACH DATABASE ? AS cur", (str(safety),))
        dst.execute("BEGIN IMMEDIATE")
        dst.execute("INSERT INTO audit_log SELECT * FROM cur.audit_log "
                    "WHERE id > (SELECT coalesce(max(id), 0) FROM main.audit_log)")
        dst.execute("INSERT OR IGNORE INTO import_batches SELECT * FROM cur.import_batches")
        dst.execute("UPDATE import_batches SET status = 'rolled_back' WHERE id = ?", (target["id"],))
        audit.record(dst, user_id, "import_rollback", "import_batch", target["id"],
                     restored_from=target["backup_path"], saved_current_as=str(safety))
        dst.execute("COMMIT")
        dst.execute("DETACH DATABASE cur")
        dst.execute("PRAGMA foreign_keys = ON")
    except BaseException:
        if dst.in_transaction:
            dst.execute("ROLLBACK")
        raise
    finally:
        dst.close()
    return {"batch_id": target["id"], "restored_from": target["backup_path"], "safety": str(safety)}
