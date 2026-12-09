"""รอบเยี่ยม: สร้างรอบเริ่มต้นจากไฟล์ตั้งค่าครั้งแรก"""
from __future__ import annotations

from datetime import timedelta

from .config import Settings


def ensure_default_rounds(conn, s: Settings) -> int:
    if conn.execute("SELECT 1 FROM rounds LIMIT 1").fetchone():
        return 0
    n = 0
    d = s.round_start
    conn.execute("BEGIN")
    while d <= s.round_end:
        for p in s.periods:
            conn.execute(
                "INSERT INTO rounds(visit_date, period_key, label, start_time, end_time, quota) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (d.isoformat(), p.key, s.round_label(d, p), p.start, p.end, s.quota_per_round),
            )
            n += 1
        d += timedelta(days=1)
    conn.execute("COMMIT")
    return n


def list_rounds(conn):
    return conn.execute(
        "SELECT r.*, (SELECT count(*) FROM bookings b WHERE b.round_id = r.id AND b.status = 'active') AS booked "
        "FROM rounds r ORDER BY visit_date, start_time"
    ).fetchall()


# ---------- หน้าจอ 11: เพิ่ม แก้ ปิดรอบ ----------
import re  # noqa: E402
import sqlite3  # noqa: E402
from datetime import date  # noqa: E402

from . import audit  # noqa: E402

_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class RoundError(ValueError):
    pass


def clean(form) -> dict:
    try:
        d = date.fromisoformat((form.get("visit_date") or "").strip())
    except ValueError:
        raise RoundError("วันที่ไม่ถูกต้อง") from None
    label = " ".join((form.get("label") or "").split())
    if not label:
        raise RoundError("กรุณากรอกชื่อรอบ เช่น รอบเช้า")
    start, end = (form.get("start_time") or "").strip()[:5], (form.get("end_time") or "").strip()[:5]
    if not (_TIME.match(start) and _TIME.match(end)):
        raise RoundError("เวลาไม่ถูกต้อง (รูปแบบ ชช:นน)")
    if end <= start:
        raise RoundError("เวลาสิ้นสุดต้องหลังเวลาเริ่ม")
    try:
        quota = int(form.get("quota") or 0)
    except ValueError:
        quota = 0
    if quota < 1:
        raise RoundError("โควตาต้องเป็นจำนวนเต็มตั้งแต่ 1 ขึ้นไป")
    return {"visit_date": d.isoformat(), "label": label, "start_time": start, "end_time": end, "quota": quota}


def _overlap(conn, d: dict, exclude: int | None):
    return conn.execute("SELECT * FROM rounds WHERE visit_date = ? AND start_time < ? AND ? < end_time "
                        "AND id IS NOT ?", (d["visit_date"], d["end_time"], d["start_time"], exclude)).fetchone()


def _booked(conn, rid: int) -> int:
    return conn.execute("SELECT count(*) FROM bookings WHERE round_id = ? AND status = 'active'", (rid,)).fetchone()[0]


def _tx(conn, fn):
    conn.execute("BEGIN IMMEDIATE")
    try:
        out = fn()
        conn.execute("COMMIT")
        return out
    except sqlite3.IntegrityError:
        conn.execute("ROLLBACK")
        raise RoundError("มีรอบนี้ในวันนั้นแล้ว") from None
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def add_round(conn, d: dict, *, user_id: int, period_key: str | None = None) -> int:
    def run():
        if _overlap(conn, d, None):
            raise RoundError("เวลาซ้อนกับรอบอื่นในวันเดียวกัน")
        rid = conn.execute("INSERT INTO rounds(visit_date, period_key, label, start_time, end_time, quota) "
                           "VALUES (?, ?, ?, ?, ?, ?)",
                           (d["visit_date"], period_key or "t" + d["start_time"].replace(":", ""), d["label"],
                            d["start_time"], d["end_time"], d["quota"])).lastrowid
        audit.record(conn, user_id, "round_add", "round", rid, **d)
        return rid
    return _tx(conn, run)


def add_range(conn, s: Settings, start: date, end: date, quota: int, *, user_id: int) -> tuple[int, int]:
    """สร้างรอบตามช่วงวัน ใช้รอบ (เช้า/บ่าย) จากไฟล์ตั้งค่า ข้ามรอบที่มีอยู่แล้วหรือเวลาซ้อน"""
    if end < start:
        raise RoundError("วันสิ้นสุดต้องไม่ก่อนวันเริ่ม")
    if (end - start).days > 60:
        raise RoundError("สร้างได้ครั้งละไม่เกิน 61 วัน")
    made = skipped = 0
    d = start
    while d <= end:
        for p in s.periods:
            row = {"visit_date": d.isoformat(), "label": s.round_label(d, p), "start_time": p.start, "end_time": p.end,
                   "quota": quota}
            try:
                add_round(conn, row, user_id=user_id, period_key=p.key)
                made += 1
            except RoundError:
                skipped += 1
        d += timedelta(days=1)
    return made, skipped


def update_round(conn, rid: int, d: dict, *, user_id: int) -> dict:
    def run():
        old = conn.execute("SELECT * FROM rounds WHERE id = ?", (rid,)).fetchone()
        if old is None:
            raise LookupError
        booked = _booked(conn, rid)
        if d["quota"] < booked:
            raise RoundError(f"โควตาต้องไม่น้อยกว่าจำนวนที่จองแล้ว ({booked} คน)")
        if _overlap(conn, d, rid):
            raise RoundError("เวลาซ้อนกับรอบอื่นในวันเดียวกัน")
        changes = {k: {"old": old[k], "new": v} for k, v in d.items() if old[k] != v}
        if changes:
            conn.execute("UPDATE rounds SET visit_date = ?, label = ?, start_time = ?, end_time = ?, quota = ? "
                         "WHERE id = ?", (d["visit_date"], d["label"], d["start_time"], d["end_time"], d["quota"], rid))
            audit.record(conn, user_id, "round_update", "round", rid, changes=changes, booked=booked)
        return changes
    return _tx(conn, run)


def set_active(conn, rid: int, active: bool, *, user_id: int) -> int:
    """ปิด/เปิดรับจอง การจองเดิมในรอบที่ปิดยังคงอยู่ คืนจำนวนการจองที่มีผลในรอบนั้น"""
    def run():
        if conn.execute("UPDATE rounds SET active = ? WHERE id = ?", (int(active), rid)).rowcount == 0:
            raise LookupError
        booked = _booked(conn, rid)
        audit.record(conn, user_id, "round_open" if active else "round_close", "round", rid, booked=booked)
        return booked
    return _tx(conn, run)
