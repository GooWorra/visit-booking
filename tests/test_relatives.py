"""หน้าจอ 4 ญาติ (ข้อมูลปลอมเท่านั้น)"""
import pytest
from conftest import add_prisoner, csrf

from app import booking, relatives
from app.relatives import RelativeError


@pytest.fixture
def bid(conn, settings):
    rid = conn.execute("SELECT id FROM rounds ORDER BY id LIMIT 1").fetchone()[0]
    return booking.create(conn, settings, add_prisoner(conn, "9900000201"), rid, "เพจ", "3", user_id=1)


def form(**kw):
    d = {"title": "นาง", "first_name": "มาลี", "last_name": "ทดสอบ", "relationship": "มารดา", "phone": "",
         "province": "เชียงใหม่", "district": "สันทราย"}
    d.update(kw)
    return d


def test_geo_file_is_local_and_complete():
    g = relatives.geo()
    assert len(g) == 77 and sum(map(len, g.values())) == 928
    assert "กัลยาณิวัฒนา" in g["เชียงใหม่"] and len(g["กรุงเทพมหานคร"]) == 50


@pytest.mark.parametrize("kw, msg", [
    ({"title": "ด.ต."}, "คำนำหน้า"), ({"first_name": " "}, "ชื่อ"), ({"last_name": ""}, "นามสกุล"),
    ({"relationship": ""}, "ความสัมพันธ์"), ({"phone": "abc"}, "เบอร์โทร"), ({"phone": "123"}, "เบอร์โทร"),
    ({"province": "ไม่มีจังหวัดนี้"}, "จังหวัด"), ({"district": "หาดใหญ่"}, "ไม่อยู่ในจังหวัด"),
    ({"province": "", "district": "สันทราย"}, "เลือกจังหวัดก่อน"),
])
def test_validation(settings, kw, msg):
    with pytest.raises(RelativeError, match=msg):
        relatives.clean(settings, form(**kw))


def test_optional_fields(settings):
    d = relatives.clean(settings, form(phone="", province="", district="", title="ไม่ระบุ"))
    assert (d["phone"], d["province"], d["district"], d["is_primary"]) == (None, None, None, 0)
    assert relatives.clean(settings, form(phone="081-234-5678"))["phone"] == "0812345678"


def test_max_relatives_sixth_rejected(conn, settings, bid):
    for i in range(settings.max_relatives):
        relatives.add(conn, settings, bid, relatives.clean(settings, form(first_name=f"ญาติ{i}")), user_id=1)
    with pytest.raises(RelativeError, match=r"คนที่ 6 ไม่ได้.*สูงสุด 5 คน.*ยังไม่ถูกบันทึก"):
        relatives.add(conn, settings, bid, relatives.clean(settings, form(first_name="คนที่หก")), user_id=1)
    assert conn.execute("SELECT count(*) FROM relatives WHERE booking_id = ?", (bid,)).fetchone()[0] == 5
    assert not conn.execute("SELECT 1 FROM relatives WHERE first_name = 'คนที่หก'").fetchone()


def test_single_primary(conn, settings, bid):
    a = relatives.add(conn, settings, bid, relatives.clean(settings, form(first_name="ก", is_primary="1")), user_id=1)
    b = relatives.add(conn, settings, bid, relatives.clean(settings, form(first_name="ข", is_primary="1")), user_id=1)
    prim = lambda: [r["id"] for r in relatives.list_for(conn, bid) if r["is_primary"]]  # noqa: E731
    assert prim() == [b]
    relatives.set_primary(conn, bid, a, user_id=1)
    assert prim() == [a]
    relatives.update(conn, settings, bid, b, relatives.clean(settings, form(first_name="ข", is_primary="1")),
                     user_id=1)
    assert prim() == [b]
    assert conn.execute("SELECT count(*) FROM audit_log WHERE action = 'relative_primary'").fetchone()[0] >= 3


def test_update_delete_audited(conn, settings, bid):
    rid = relatives.add(conn, settings, bid, relatives.clean(settings, form()), user_id=1)
    ch = relatives.update(conn, settings, bid, rid, relatives.clean(settings, form(phone="0899999999")), user_id=1)
    assert ch == {"phone": {"old": None, "new": "0899999999"}}
    relatives.delete(conn, bid, rid, user_id=1)
    acts = [r[0] for r in conn.execute("SELECT action FROM audit_log WHERE entity = 'booking' AND entity_id = ? "
                                       "ORDER BY id", (str(bid),))]
    assert acts[-3:] == ["relative_add", "relative_update", "relative_delete"]


def test_cancelled_booking_relatives_locked(conn, settings, bid):
    rid = relatives.add(conn, settings, bid, relatives.clean(settings, form()), user_id=1)
    booking.cancel(conn, settings, bid, "ข้อมูลไม่ถูกต้อง", "", user_id=1)
    with pytest.raises(RelativeError, match="ถูกยกเลิกแล้ว"):
        relatives.add(conn, settings, bid, relatives.clean(settings, form()), user_id=1)
    with pytest.raises(RelativeError, match="ถูกยกเลิกแล้ว"):
        relatives.delete(conn, bid, rid, user_id=1)


def test_pages(staff, conn, settings, bid):
    page = staff.get(f"/bookings/{bid}/relatives/new").get_data(as_text=True)
    assert "thai_geo.json" in page and "เชียงใหม่" in page and "cdn" not in page.lower()
    token = csrf(staff, f"/bookings/{bid}/relatives/new")
    r = staff.post(f"/bookings/{bid}/relatives/new", data={"csrf_token": token, **form(first_name="")})
    assert r.status_code == 400 and "กรุณากรอกชื่อ" in r.get_data(as_text=True)
    for i in range(5):
        r = staff.post(f"/bookings/{bid}/relatives/new", data={"csrf_token": token, **form(first_name=f"ญาติ{i}", is_primary="1" if i == 0 else "")})
        assert r.status_code == 302
    r = staff.post(f"/bookings/{bid}/relatives/new", data={"csrf_token": token, **form(first_name="เกิน")})
    assert r.status_code == 400 and "คนที่ 6 ไม่ได้" in r.get_data(as_text=True)
    detail = staff.get(f"/bookings/{bid}").get_data(as_text=True)
    assert "ญาติ (5/5 คน)" in detail and "★ ผู้ประสานงานหลัก" in detail and "อ.สันทราย จ.เชียงใหม่" in detail
    assert staff.get("/static/thai_geo.json").status_code == 200


# ---------- เลขประจำตัวประชาชนของญาติ (ไม่บังคับ) ----------
NID = "0123456789016"  # เลขปลอม ขึ้นต้น 0 หลักตรวจสอบถูก
NID_BAD = "0123456789010"  # หลักสุดท้ายผิด


def test_nid_clean_and_format(settings):
    assert relatives.clean(settings, form())["national_id"] is None
    assert relatives.clean(settings, form(national_id=" 0-1234-56789-01-6 "))["national_id"] == NID
    for bad in ("123", "01234567890123", "0123456789O16"):
        with pytest.raises(RelativeError, match="13 หลัก"):
            relatives.clean(settings, form(national_id=bad))
    assert relatives.format_nid(NID) == "0-1234-56789-01-6"
    assert relatives.format_nid(None) == ""
    assert relatives.nid_checksum_ok(NID) and not relatives.nid_checksum_ok(NID_BAD)


def test_nid_db_check(conn, bid):
    import sqlite3
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO relatives(booking_id, title, first_name, last_name, relationship, national_id)"
                     " VALUES (?, 'นาง', 'ก', 'ข', 'มารดา', '12345')", (bid,))


def test_nid_duplicate_in_same_booking_rejected(conn, settings, bid):
    a = relatives.add(conn, settings, bid, relatives.clean(settings, form(national_id=NID)), user_id=1)
    with pytest.raises(RelativeError, match="ซ้ำกับญาติอีกคนในการจองนี้"):
        relatives.add(conn, settings, bid, relatives.clean(settings, form(first_name="ข", national_id=NID)), user_id=1)
    b = relatives.add(conn, settings, bid, relatives.clean(settings, form(first_name="ข")), user_id=1)
    with pytest.raises(RelativeError, match="ซ้ำ"):
        relatives.update(conn, settings, bid, b, relatives.clean(settings, form(first_name="ข", national_id=NID)),
                         user_id=1)
    # แก้คนเดิมโดยคงเลขเดิมได้
    relatives.update(conn, settings, bid, a, relatives.clean(settings, form(phone="0812345678", national_id=NID)),
                     user_id=1)


def test_nid_warnings_but_saved(staff, conn, settings, bid):
    rid = conn.execute("SELECT round_id FROM bookings WHERE id = ?", (bid,)).fetchone()[0]
    other = booking.create(conn, settings, add_prisoner(conn, "9900000202"), rid, "เพจ", "3", user_id=1)
    relatives.add(conn, settings, other, relatives.clean(settings, form(national_id=NID)), user_id=1)
    token = csrf(staff, f"/bookings/{bid}/relatives/new")
    r = staff.post(f"/bookings/{bid}/relatives/new", data={"csrf_token": token, **form(national_id=NID)},
                   follow_redirects=True)
    page = r.get_data(as_text=True)
    assert r.status_code == 200 and "9900000202" in page and "อยู่แล้ว" in page
    assert "0-1234-56789-01-6" in page  # แสดงในหน้ารายละเอียดการจอง
    r = staff.post(f"/bookings/{bid}/relatives/new",
                   data={"csrf_token": token, **form(first_name="ข", national_id=NID_BAD)}, follow_redirects=True)
    assert "หลักสุดท้ายไม่ถูกต้อง" in r.get_data(as_text=True)
    assert conn.execute("SELECT count(*) FROM relatives WHERE booking_id = ? AND national_id IS NOT NULL",
                        (bid,)).fetchone()[0] == 2
    form_page = staff.get(f"/bookings/{bid}/relatives/new").get_data(as_text=True)
    assert 'name="national_id"' in form_page and "ไม่บังคับ" in form_page


def test_address_optional_and_shown(conn, settings, bid, staff):
    d = relatives.clean(settings, form(address="  99/9  หมู่ 9 ต.ทดสอบ  "))
    assert d["address"] == "99/9 หมู่ 9 ต.ทดสอบ"
    assert relatives.clean(settings, form())["address"] is None
    with pytest.raises(RelativeError, match="ที่อยู่ยาวเกินไป"):
        relatives.clean(settings, form(address="ก" * 301))
    rid = relatives.add(conn, settings, bid, d, user_id=1)
    html = staff.get(f"/bookings/{bid}").get_data(as_text=True)
    assert "99/9 หมู่ 9 ต.ทดสอบ" in html
    assert 'name="address"' in staff.get(f"/bookings/{bid}/relatives/{rid}").get_data(as_text=True)
    relatives.update(conn, settings, bid, rid, relatives.clean(settings, form(address="")), user_id=1)
    assert "อ.สันทราย จ.เชียงใหม่" in staff.get(f"/bookings/{bid}").get_data(as_text=True)
