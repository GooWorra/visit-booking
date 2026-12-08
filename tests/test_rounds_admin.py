"""หน้าจอ 11 ตั้งค่าวันและรอบ + กำหนดแดนแบบกลุ่ม (ข้อมูลปลอมเท่านั้น)"""
from datetime import date

import pytest
from conftest import add_prisoner, csrf

from app import booking, rounds
from app.rounds import RoundError
from app.rounds_admin import bulk_set_ward


def rnd(**kw):
    d = {"visit_date": "2027-02-01", "label": "รอบพิเศษ", "start_time": "09:00", "end_time": "10:00", "quota": "30"}
    d.update(kw)
    return d


def first_round(conn):
    return conn.execute("SELECT id FROM rounds ORDER BY visit_date, start_time LIMIT 1").fetchone()[0]


@pytest.mark.parametrize("kw, msg", [({"visit_date": "x"}, "วันที่"), ({"label": ""}, "ชื่อรอบ"),
                                     ({"start_time": "25:00"}, "เวลา"), ({"end_time": "08:00"}, "หลังเวลาเริ่ม"),
                                     ({"quota": "0"}, "โควตา")])
def test_clean(kw, msg):
    with pytest.raises(RoundError, match=msg):
        rounds.clean(rnd(**kw))


def test_add_and_overlap(conn):
    rid = rounds.add_round(conn, rounds.clean(rnd()), user_id=1)
    assert conn.execute("SELECT quota FROM rounds WHERE id = ?", (rid,)).fetchone()[0] == 30
    with pytest.raises(RoundError, match="ซ้อน"):
        rounds.add_round(conn, rounds.clean(rnd(start_time="09:30", end_time="11:00")), user_id=1)
    assert conn.execute("SELECT 1 FROM audit_log WHERE action = 'round_add'").fetchone()


def test_add_range_skips_existing(conn, settings):
    made, skipped = rounds.add_range(conn, settings, date(2027, 1, 21), date(2027, 1, 24), 50, user_id=1)
    assert (made, skipped) == (4, 4)
    with pytest.raises(RoundError):
        rounds.add_range(conn, settings, date(2027, 1, 24), date(2027, 1, 21), 50, user_id=1)


def test_quota_not_below_booked(conn, settings):
    rid = first_round(conn)
    booking.create(conn, settings, add_prisoner(conn, "9900000301"), rid, "เพจ", "3", user_id=1)
    booking.create(conn, settings, add_prisoner(conn, "9900000302"), rid, "เพจ", "3", user_id=1)
    r = dict(conn.execute("SELECT * FROM rounds WHERE id = ?", (rid,)).fetchone())
    with pytest.raises(RoundError, match=r"ไม่น้อยกว่าจำนวนที่จองแล้ว \(2 คน\)"):
        rounds.update_round(conn, rid, rounds.clean(r | {"quota": "1"}), user_id=1)
    ch = rounds.update_round(conn, rid, rounds.clean(r | {"quota": "2", "label": "รอบเช้า (ปรับ)"}), user_id=1)
    assert set(ch) == {"quota", "label"}


def test_close_keeps_bookings_and_blocks_new(conn, settings):
    rid = first_round(conn)
    bid = booking.create(conn, settings, add_prisoner(conn, "9900000303"), rid, "เพจ", "3", user_id=1)
    assert rounds.set_active(conn, rid, False, user_id=1) == 1
    assert booking.load(conn, bid)["status"] == "active"
    with pytest.raises(booking.BookingError, match="ปิดรับจอง"):
        booking.create(conn, settings, add_prisoner(conn, "9900000304"), rid, "เพจ", "3", user_id=1)
    # ผู้ที่จองรอบที่ปิดแล้วยังแก้ช่องทางได้โดยไม่ต้องย้ายรอบ
    assert booking.update(conn, settings, bid, rid, "โทรศัพท์", "3", user_id=1)
    rounds.set_active(conn, rid, True, user_id=1)
    assert conn.execute("SELECT count(*) FROM audit_log WHERE action IN ('round_close', 'round_open')").fetchone()[0] == 2


def test_bulk_ward(conn, settings):
    a = add_prisoner(conn, "9900000305")
    b = add_prisoner(conn, "9900000306", ward="5")
    blocked = add_prisoner(conn, "9900000307", grade="ชั้นกลาง")
    with pytest.raises(RoundError, match="เฉพาะผู้ที่เปิดรับจองได้"):
        bulk_set_ward(conn, settings, [a, blocked], "8", user_id=1)
    assert conn.execute("SELECT ward FROM prisoners WHERE id = ?", (a,)).fetchone()[0] is None
    assert bulk_set_ward(conn, settings, [a, b], "5", user_id=1) == 1
    assert {r[0] for r in conn.execute("SELECT ward FROM prisoners WHERE id IN (?, ?)", (a, b))} == {"5"}
    assert conn.execute("SELECT 1 FROM prisoner_locks WHERE prisoner_id = ? AND field = 'ward'", (a,)).fetchone()
    with pytest.raises(RoundError, match="แดน"):
        bulk_set_ward(conn, settings, [a], "1", user_id=1)


def test_admin_only(staff):
    assert staff.get("/settings/rounds/").status_code == 403
    assert staff.get("/settings/rounds/wards").status_code == 403


def test_pages(admin, conn):
    html = admin.get("/settings/rounds/").get_data(as_text=True)
    assert "✔ เปิดรับจอง" in html and "18 ม.ค. 2570" in html
    token = csrf(admin, "/settings/rounds/")
    r = admin.post("/settings/rounds/add", data={"csrf_token": token, **rnd()}, follow_redirects=True)
    assert "เพิ่มรอบแล้ว" in r.get_data(as_text=True)
    rid = first_round(conn)
    r = admin.post(f"/settings/rounds/{rid}/toggle", data={"csrf_token": token, "active": "0"}, follow_redirects=True)
    assert "ปิดรับจองรอบนี้แล้ว" in r.get_data(as_text=True) and "✖ ปิดรับจอง" in r.get_data(as_text=True)
    r = admin.post(f"/settings/rounds/{rid}", data={"csrf_token": token, **rnd(quota="0")})
    assert r.status_code == 400
    pid = add_prisoner(conn, "9900000308")
    assert "9900000308" in admin.get("/settings/rounds/wards?no_ward=1").get_data(as_text=True)
    r = admin.post("/settings/rounds/wards", data={"csrf_token": token, "pid": [pid], "ward": "9"},
                   follow_redirects=True)
    assert "กำหนดแดน 9 แล้ว 1 ราย" in r.get_data(as_text=True)
