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
