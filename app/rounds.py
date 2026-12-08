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
                (d.isoformat(), p.key, p.label, p.start, p.end, s.quota_per_round),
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
