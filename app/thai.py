"""รูปแบบวันที่ไทย (พ.ศ.)"""
from __future__ import annotations

from datetime import date, datetime, timezone

MONTHS_SHORT = ("ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.",
                "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค.")
MONTHS_FULL = ("มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน",
               "กรกฎาคม", "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม")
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


def thai_date_long(value, weekday: bool = False) -> str:
    """'2027-01-18' -> '18 มกราคม 2570' (weekday: 'วันจันทร์ที่ 18 มกราคม 2570') ใช้ในแบบฟอร์มที่พิมพ์"""
    d = _to_date(value)
    if d is None:
        return "-"
    s = f"{d.day} {MONTHS_FULL[d.month - 1]} {d.year + 543}"
    return f"วัน{WEEKDAYS[d.weekday()]}ที่ {s}" if weekday else s


def thai_time(hhmm: str) -> str:
    """'08:30' -> '08.30'"""
    return hhmm.replace(":", ".")


def thai_datetime(value) -> str:
    """เวลา UTC จาก SQLite datetime('now') -> '8 ธ.ค. 2569 14.05 น.' ตามเวลาเครื่อง"""
    if not value:
        return "-"
    dt = datetime.fromisoformat(str(value)).replace(tzinfo=timezone.utc).astimezone()
    return f"{thai_date(dt)} {dt:%H.%M} น."


_LEAD_VOWELS = "เแโใไ"


def sort_key(text: str | None) -> str:
    """คีย์เรียงชื่อภาษาไทยแบบพจนานุกรมอย่างง่าย: สระหน้า (เ แ โ ใ ไ) เรียงตามพยัญชนะที่ตามมา"""
    s = list(text or "")
    i = 0
    while i < len(s) - 1:
        if s[i] in _LEAD_VOWELS:
            s[i], s[i + 1] = s[i + 1], s[i]
            i += 2
        else:
            i += 1
    return "".join(s)
