from dataclasses import replace

import pytest

from app.eligibility import BLOCKED, BOOKED, OPEN, check

TYPE = "นักโทษเด็ดขาด"
BOOKING = {"label": "รอบเช้า", "visit_date": "2027-01-18", "start_time": "08:30", "end_time": "11:00"}


@pytest.mark.parametrize("grade", ["ชั้นเยี่ยม", "ชั้นดีมาก", "ชั้นดี"])
def test_open_when_type_and_grade_ok(settings, grade):
    e = check(settings, TYPE, grade, ward="3")
    assert e.status == OPEN and e.can_book and e.label == "เปิดรับจองได้" and e.reasons == []


@pytest.mark.parametrize("grade", ["ชั้นกลาง", "ชั้นต้องปรับปรุง", "ชั้นต้องปรับปรุงมาก"])
def test_grade_below_minimum(settings, grade):
    e = check(settings, TYPE, grade)
    assert e.status == BLOCKED and e.label == "ไม่ผ่านเกณฑ์"
    assert e.reasons == [f"{grade} ต่ำกว่าเกณฑ์ (ต้องชั้นดีขึ้นไป)"]


@pytest.mark.parametrize("grade", [None, "", "ยังไม่ระบุชั้น"])
def test_no_grade(settings, grade):
    e = check(settings, TYPE, grade)
    assert e.status == BLOCKED and e.reasons == ["ยังไม่ระบุชั้น (ต้องชั้นดีขึ้นไป)"]


def test_unknown_grade(settings):
    e = check(settings, TYPE, "ชั้นพิเศษ")
    assert e.status == BLOCKED and "ไม่อยู่ในรายการชั้น" in e.reasons[0]


def test_type_not_open(settings):
    e = check(settings, "ผู้ต้องขังระหว่าง สอบสวน", "ชั้นดี")
    assert e.status == BLOCKED
    assert e.reasons == ["ประเภท “ผู้ต้องขังระหว่าง สอบสวน” ไม่เปิดรับจอง (เปิดรับเฉพาะ: นักโทษเด็ดขาด)"]


def test_all_reasons_listed(settings):
    e = check(settings, "ผู้ต้องขังระหว่าง สอบสวน", None)
    assert len(e.reasons) == 2


def test_booked(settings):
    e = check(settings, TYPE, "ชั้นดี", active_booking=BOOKING)
    assert e.status == BOOKED and e.label == "จองแล้ว" and not e.can_book
    assert e.reasons == ["จองแล้ว: รอบเช้า จันทร์ 18 ม.ค. 2570 08.30–11.00 น. (จองได้ 1 ครั้งต่อผู้ต้องขัง)"]


def test_booked_but_now_below_grade_shows_note(settings):
    e = check(settings, TYPE, "ชั้นกลาง", active_booking=BOOKING)
    assert e.status == BOOKED
    assert any("ปัจจุบันไม่ผ่านเกณฑ์" in n for n in e.notes)


def test_discipline_cancel_can_rebook(settings):
    e = check(settings, TYPE, "ชั้นดี", discipline_cancelled=True, ward="2")
    assert e.status == OPEN
    assert e.notes == ["เคยถูกยกเลิกการจองเพราะไม่ผ่านเงื่อนไขวินัย — จองใหม่ได้"]


def test_missing_ward_is_note_not_reason(settings):
    e = check(settings, TYPE, "ชั้นดี")
    assert e.status == OPEN and "ยังไม่ระบุแดน" in e.notes[0]


def test_pending_review_note(settings):
    # ผู้ใช้ยืนยัน 8 ธ.ค. 2569: รอตรวจสอบยังจองได้
    e = check(settings, TYPE, "ชั้นดี", pending_review=True, ward="2")
    assert e.status == OPEN and "รอตรวจสอบ" in e.notes[0]


def test_threshold_from_config_no_code_change(settings):
    s = replace(settings, grade_minimum="ชั้นกลาง", open_types=("นักโทษเด็ดขาด", "ผู้ต้องขังระหว่าง สอบสวน"))
    assert check(s, "ผู้ต้องขังระหว่าง สอบสวน", "ชั้นกลาง").status == OPEN
    assert check(s, TYPE, "ชั้นต้องปรับปรุง").reasons == ["ชั้นต้องปรับปรุง ต่ำกว่าเกณฑ์ (ต้องชั้นกลางขึ้นไป)"]
