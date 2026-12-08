"""สำรองรายวัน (เรียกจาก Task Scheduler), ตรวจไฟล์สำรอง, ตรวจพื้นที่ดิสก์, คืนค่าจากสำรอง

ไฟล์สำรองเก็บตลอด ไม่มีโค้ดลบไฟล์สำรอง
ผลการสำรองบันทึกใน audit_log (ไม่มีข้อมูลส่วนบุคคล) และหน้าเว็บเตือนผู้ดูแลเมื่อมีปัญหา
"""
from __future__ import annotations

import json
import shutil
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import audit
from .backup import make_backup
from .config import Settings
from .db import connect

ACTION_OK = "daily_backup"
ACTION_FAIL = "daily_backup_failed"


def resolve_backup_dir(db_path: str | Path, settings: Settings, override: str | Path | None = None) -> Path:
    if override:
        return Path(override)
    if settings.backup_dir:
        return Path(settings.backup_dir)
    return Path(db_path).parent / "backups"


def free_mb(path: str | Path) -> int:
    p = Path(path)
    while not p.exists() and p.parent != p:
        p = p.parent
    return shutil.disk_usage(p).free // (1024 * 1024)


def table_counts(conn: sqlite3.Connection) -> dict[str, int]:
    names = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    return {n: conn.execute(f'SELECT count(*) FROM "{n}"').fetchone()[0] for n in names}


def verify_backup(path: str | Path) -> dict[str, int]:
    """เปิดไฟล์สำรองแบบอ่านอย่างเดียว ตรวจ integrity แล้วคืนจำนวนแถวต่อตาราง"""
    c = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
    try:
        res = c.execute("PRAGMA integrity_check").fetchone()[0]
        if res != "ok":
            raise ValueError(f"ไฟล์สำรองเสีย: {res}")
        return table_counts(c)
    finally:
        c.close()


def run(db_path: str | Path, settings: Settings, backup_dir: str | Path | None = None) -> dict:
    """สำรอง 1 ชุด ตรวจว่าครบ แล้วตรวจพื้นที่ดิสก์ คืนผลเป็น dict (ไม่มีข้อมูลส่วนบุคคล)"""
    bdir = resolve_backup_dir(db_path, settings, backup_dir)
    try:
        dest = make_backup(db_path, bdir, "daily")
        counts = verify_backup(dest)
        conn = connect(db_path)
        try:
            live = table_counts(conn)
        finally:
            conn.close()
        # ระหว่างสำรองอาจมีคนบันทึกเพิ่ม จึงตรวจว่ามีตารางครบและไม่มีตารางใดหายแถว
        missing = [t for t in live if t not in counts]
        if missing:
            raise ValueError(f"ไฟล์สำรองขาดตาราง: {', '.join(missing)}")
    except Exception as e:  # noqa: BLE001 — บันทึกความล้มเหลวให้ผู้ดูแลเห็นในหน้าเว็บ
        _record(db_path, ACTION_FAIL, error=type(e).__name__, message=str(e)[:300])
        raise
    free = free_mb(bdir)
    result = {
        "file": dest.name,
        "size_kb": dest.stat().st_size // 1024,
        "tables": len(counts),
        "rows": sum(counts.values()),
        "free_mb": free,
        "min_free_mb": settings.backup_min_free_mb,
        "low_disk": free < settings.backup_min_free_mb,
        "backup_count": len(list(bdir.glob("visit-*.db"))),
    }
    _record(db_path, ACTION_OK, **result)
    return result


def _record(db_path, action: str, **detail) -> None:
    try:
        conn = connect(db_path)
        try:
            audit.record(conn, None, action, "backup", None, **detail)
        finally:
            conn.close()
    except sqlite3.Error:
        pass  # ฐานข้อมูลเปิดไม่ได้: Task Scheduler จะเห็นรหัสออกที่ไม่ใช่ 0 แทน


def status(conn: sqlite3.Connection, settings: Settings, now: datetime | None = None) -> list[str]:
    """ข้อความเตือนสำหรับผู้ดูแล (ว่าง = ปกติ) · now เป็นเวลา UTC"""
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)  # audit_log.at เป็น UTC
    warnings: list[str] = []
    ok = conn.execute("SELECT id, at, detail FROM audit_log WHERE action = ? ORDER BY id DESC LIMIT 1",
                      (ACTION_OK,)).fetchone()
    fail = conn.execute("SELECT id FROM audit_log WHERE action = ? ORDER BY id DESC LIMIT 1",
                        (ACTION_FAIL,)).fetchone()
    ok_at = _parse_ts(ok["at"]) if ok else None
    if fail and (ok is None or fail["id"] > ok["id"]):
        warnings.append("สำรองข้อมูลรายวันครั้งล่าสุดไม่สำเร็จ กรุณาตรวจสอบ (ดูคู่มือ docs/install.md)")
    if ok_at is None:
        warnings.append("ยังไม่มีการสำรองข้อมูลรายวัน กรุณาตั้ง Task Scheduler ตามคู่มือ docs/install.md")
    elif now - ok_at > timedelta(hours=settings.backup_max_age_hours):
        warnings.append(f"ไม่มีการสำรองข้อมูลรายวันที่สำเร็จเกิน {settings.backup_max_age_hours} ชั่วโมง")
    if ok:
        d = json.loads(ok["detail"] or "{}")
        if d.get("low_disk"):
            warnings.append(f"พื้นที่ดิสก์ที่เก็บสำรองเหลือ {d.get('free_mb')} MB "
                            f"(น้อยกว่า {d.get('min_free_mb')} MB) กรุณาย้ายไฟล์สำรองเก่าไปเก็บที่อื่นหรือเพิ่มดิสก์")
    return warnings


def _parse_ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("T", " ")[:19])


def restore(backup_path: str | Path, db_path: str | Path, backup_dir: str | Path) -> Path:
    """คืนฐานข้อมูลจากไฟล์สำรอง (ต้องหยุดบริการก่อน) เก็บสถานะปัจจุบันไว้เป็น before-restore ก่อนเสมอ"""
    backup_path = Path(backup_path)
    verify_backup(backup_path)
    safety = make_backup(db_path, backup_dir, "before-restore") if Path(db_path).exists() else None
    src = sqlite3.connect(f"file:{backup_path.as_posix()}?mode=ro", uri=True)
    dst = connect(db_path)
    try:
        src.backup(dst)
        audit.record(dst, None, "backup_restore", "backup", None,
                     restored_from=backup_path.name, saved_current_as=safety.name if safety else None)
    finally:
        src.close()
        dst.close()
    return safety
