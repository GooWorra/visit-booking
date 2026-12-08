"""หน้าจอ 5 ยกเลิกการจอง (ข้อมูลปลอมเท่านั้น)"""
import pytest
from conftest import add_prisoner, csrf

from app import booking
from app.booking import BookingError
from app.search import check_one


@pytest.fixture
def bid(conn, settings):
    rid = conn.execute("SELECT id FROM rounds ORDER BY id LIMIT 1").fetchone()[0]
    return booking.create(conn, settings, add_prisoner(conn, "9900000101"), rid, "เพจ", "3", user_id=1)


def test_reason_must_be_from_config(conn, settings, bid):
    with pytest.raises(BookingError, match="เหตุผล"):
        booking.cancel(conn, settings, bid, "ไม่มีเหตุผลนี้", "", user_id=1)


def test_other_requires_note(conn, settings, bid):
    with pytest.raises(BookingError, match="ต้องกรอกหมายเหตุ"):
        booking.cancel(conn, settings, bid, settings.note_required_reason, "   ", user_id=1)
    booking.cancel(conn, settings, bid, settings.note_required_reason, "ญาติขอเลื่อน", user_id=1)
    assert booking.load(conn, bid)["cancel_note"] == "ญาติขอเลื่อน"


def test_records_who_when_why(conn, settings, bid):
    uid = conn.execute("SELECT id FROM users WHERE username = 'staff1'").fetchone()[0]
    booking.cancel(conn, settings, bid, "ข้อมูลไม่ถูกต้อง", "", user_id=uid)
    b = booking.load(conn, bid)
    assert (b["status"], b["cancelled_by"], b["cancel_reason"], b["cancel_note"]) == \
        ("cancelled", uid, "ข้อมูลไม่ถูกต้อง", None)
    assert b["cancelled_at"]
    assert conn.execute("SELECT 1 FROM audit_log WHERE action = 'booking_cancel' AND user_id = ?", (uid,)).fetchone()
    with pytest.raises(BookingError, match="ถูกยกเลิกแล้ว"):
        booking.cancel(conn, settings, bid, "ข้อมูลไม่ถูกต้อง", "", user_id=uid)
    with pytest.raises(BookingError, match="ถูกยกเลิกแล้ว"):
        booking.update(conn, settings, bid, b["round_id"], "เพจ", "3", user_id=uid)


def test_discipline_cancel_can_rebook(conn, settings, bid):
    pid = booking.load(conn, bid)["prisoner_id"]
    booking.cancel(conn, settings, bid, settings.discipline_reason, "", user_id=1)
    row = check_one(conn, settings, pid)
    assert row["elig"].can_book and any("จองใหม่ได้" in n for n in row["elig"].notes)
    rid = conn.execute("SELECT id FROM rounds ORDER BY id DESC LIMIT 1").fetchone()[0]
    new = booking.create(conn, settings, pid, rid, "โทรศัพท์", "3", user_id=1)
    assert new != bid


def test_cancel_frees_quota(conn, settings, bid):
    rid = booking.load(conn, bid)["round_id"]
    conn.execute("UPDATE rounds SET quota = 1 WHERE id = ?", (rid,))
    booking.cancel(conn, settings, bid, "ข้อมูลไม่ถูกต้อง", "", user_id=1)
    booking.create(conn, settings, add_prisoner(conn, "9900000102"), rid, "เพจ", "3", user_id=1)


@pytest.mark.parametrize("who", ["staff", "admin"])
def test_both_roles_can_cancel_via_page(request, conn, bid, who):
    client = request.getfixturevalue(who)
    page = client.get(f"/bookings/{bid}/cancel").get_data(as_text=True)
    assert "อื่น ๆ (ต้องกรอกหมายเหตุ)" in page
    token = csrf(client, f"/bookings/{bid}/cancel")
    r = client.post(f"/bookings/{bid}/cancel", data={"csrf_token": token, "reason": "อื่น ๆ", "note": ""})
    assert r.status_code == 400 and "ต้องกรอกหมายเหตุ" in r.get_data(as_text=True)
    r = client.post(f"/bookings/{bid}/cancel", data={"csrf_token": token, "reason": "ไม่ผ่านเงื่อนไขวินัย",
                                                     "note": "ทดสอบ"}, follow_redirects=True)
    html = r.get_data(as_text=True)
    assert "✖ ยกเลิกแล้ว" in html and "ไม่ผ่านเงื่อนไขวินัย — ทดสอบ" in html and "รับจองใหม่" in html
