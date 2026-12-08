"""ตรวจสิทธิการจองเยี่ยม — ฟังก์ชันล้วน ไม่แตะฐานข้อมูล"""
from __future__ import annotations

from dataclasses import dataclass, field

from .config import Settings
from .thai import thai_date, thai_time

OPEN, BLOCKED, BOOKED = "open", "blocked", "booked"
STATUS_LABELS = {OPEN: "เปิดรับจองได้", BLOCKED: "ไม่ผ่านเกณฑ์", BOOKED: "จองแล้ว"}
NO_GRADE = "ยังไม่ระบุชั้น"


@dataclass
class Eligibility:
    status: str
    reasons: list[str] = field(default_factory=list)   # เหตุที่จองไม่ได้
    notes: list[str] = field(default_factory=list)     # ข้อมูลประกอบ ไม่ขวางการจอง

    @property
    def label(self) -> str:
        return STATUS_LABELS[self.status]

    @property
    def can_book(self) -> bool:
        return self.status == OPEN


def grade_label(grade: str | None) -> str:
    return grade if grade and grade.strip() else NO_GRADE


def booking_text(b: dict) -> str:
    return (f"{b['label']} {thai_date(b['visit_date'], weekday=True)} "
            f"{thai_time(b['start_time'])}–{thai_time(b['end_time'])} น.")


def check(s: Settings, ptype: str | None, grade: str | None, *,
          active_booking: dict | None = None,
          discipline_cancelled: bool = False,
          pending_review: bool = False,
          ward: str | None = None) -> Eligibility:
    reasons: list[str] = []
    notes: list[str] = []

    if not ptype:
        reasons.append("ยังไม่ระบุประเภทผู้ต้องขัง")
    elif ptype not in s.open_types:
        reasons.append(f"ประเภท “{ptype}” ไม่เปิดรับจอง (เปิดรับเฉพาะ: {', '.join(s.open_types)})")

    need = f"ต้อง{s.grade_minimum}ขึ้นไป"
    if not grade or grade.strip() == NO_GRADE:  # Excel ใช้คำว่า "ยังไม่ระบุชั้น"
        reasons.append(f"{NO_GRADE} ({need})")
    else:
        rank = s.grade_rank(grade)
        if rank is None:
            reasons.append(f"ชั้น “{grade}” ไม่อยู่ในรายการชั้นที่รู้จัก ({need})")
        elif rank > s.grade_rank(s.grade_minimum):
            reasons.append(f"{grade} ต่ำกว่าเกณฑ์ ({need})")

    if discipline_cancelled and active_booking is None:
        notes.append(f"เคยถูกยกเลิกการจองเพราะ{s.discipline_reason} — จองใหม่ได้")
    if pending_review:
        notes.append("ข้อมูลรอตรวจสอบจากการนำเข้า Excel")

    if active_booking is not None:
        booked = [f"จองแล้ว: {booking_text(active_booking)} (จองได้ 1 ครั้งต่อผู้ต้องขัง)"]
        if reasons:
            notes.append("ปัจจุบันไม่ผ่านเกณฑ์: " + "; ".join(reasons))
        return Eligibility(BOOKED, booked, notes)

    if reasons:
        return Eligibility(BLOCKED, reasons, notes)
    if not ward:
        notes.append("ยังไม่ระบุแดน (กรอกตอนรับจอง)")
    return Eligibility(OPEN, [], notes)
