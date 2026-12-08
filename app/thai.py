"""รูปแบบวันที่ไทย (พ.ศ.)"""
from __future__ import annotations

from datetime import date, datetime

MONTHS_SHORT = ("ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.",
                "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค.")
WEEKDAYS = ("จันทร์", "อังคาร", "พุธ", "พฤหัสบดี", "ศุกร์", "เสาร์", "อาทิตย์")


def _to_date(value) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def thai_date(value, weekday: bool = False) -> str:
    d = _to_date(value)
    if d is None:
        return "-"
    s = f"{d.day} {MONTHS_SHORT[d.month - 1]} {d.year + 543}"
    return f"{WEEKDAYS[d.weekday()]} {s}" if weekday else s


def thai_time(hhmm: str) -> str:
    """'08:30' -> '08.30'"""
    return hhmm.replace(":", ".")
