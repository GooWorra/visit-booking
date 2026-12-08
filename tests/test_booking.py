"""หน้าจอ 3 รับจองและแก้ไข (ข้อมูลปลอมเท่านั้น)"""
import json
import threading

import pytest
from conftest import OTHER_TYPE, add_prisoner, csrf

from app import booking
from app.booking import BookingError
from app.db import connect


def rounds(conn):
    return [r[0] for r in conn.execute("SELECT id FROM rounds ORDER BY visit_date, start_time")]


def staff_id(conn):
    return conn.execute("SELECT id FROM users WHERE username = 'staff1'").fetchone()[0]


def test_create_sets_ward_lock_and_audit(conn, settings):
    pid = add_prisoner(conn, "9900000001")
    uid = staff_id(conn)
    bid = booking.create(conn, settings, pid, rounds(conn)[0], "เพจ", "3", user_id=uid)
    b = booking.load(conn, bid)
    assert (b["status"], b["channel"], b["ward"], b["created_by"]) == ("active", "เพจ", "3", uid)
    assert conn.execute("SELECT 1 FROM prisoner_locks WHERE prisoner_id = ? AND field = 'ward'", (pid,)).fetchone()
    a = conn.execute("SELECT detail FROM audit_log WHERE action = 'booking_create' AND entity_id = ?",
                     (str(bid),)).fetchone()
    assert json.loads(a[0])["ward"] == "3"


@pytest.mark.parametrize("kw, msg", [
    ({"ptype": OTHER_TYPE}, "ไม่เปิดรับจอง"),
    ({"grade": "ชั้นกลาง"}, "ต่ำกว่าเกณฑ์"),
    ({"grade": None}, "ยังไม่ระบุชั้น"),
])
def test_only_eligible_can_book(conn, settings, kw, msg):
    pid = add_prisoner(conn, "9900000002", **kw)
    with pytest.raises(BookingError, match=msg):
        booking.create(conn, settings, pid, rounds(conn)[0], "เพจ", "3", user_id=staff_id(conn))
    assert conn.execute("SELECT count(*) FROM bookings").fetchone()[0] == 0


def test_one_booking_per_prisoner(conn, settings):
    pid = add_prisoner(conn, "9900000003")
    booking.create(conn, settings, pid, rounds(conn)[0], "เพจ", "3", user_id=1)
    with pytest.raises(BookingError, match="1 ครั้งต่อผู้ต้องขัง"):
        booking.create(conn, settings, pid, rounds(conn)[1], "เพจ", "3", user_id=1)


@pytest.mark.parametrize("channel, ward, msg", [("อีเมล", "3", "ช่องทาง"), ("เพจ", "1", "แดน"), ("เพจ", "", "แดน")])
def test_channel_and_ward_from_config(conn, settings, channel, ward, msg):
    pid = add_prisoner(conn, "9900000004")
    with pytest.raises(BookingError, match=msg):
        booking.create(conn, settings, pid, rounds(conn)[0], channel, ward, user_id=1)


def test_full_round_gives_reason(conn, settings):
    rid = rounds(conn)[0]
    conn.execute("UPDATE rounds SET quota = 1 WHERE id = ?", (rid,))
    booking.create(conn, settings, add_prisoner(conn, "9900000005"), rid, "เพจ", "3", user_id=1)
    with pytest.raises(BookingError, match=r"เต็มแล้ว \(จองแล้ว 1/1 คน\)"):
        booking.create(conn, settings, add_prisoner(conn, "9900000006"), rid, "เพจ", "3", user_id=1)


def test_closed_round(conn, settings):
    rid = rounds(conn)[0]
    conn.execute("UPDATE rounds SET active = 0 WHERE id = ?", (rid,))
    with pytest.raises(BookingError, match="ปิดรับจอง"):
        booking.create(conn, settings, add_prisoner(conn, "9900000007"), rid, "เพจ", "3", user_id=1)


def test_concurrent_booking_never_exceeds_quota(app, conn, settings):
    """ผู้ใช้หลายคนจองรอบสุดท้ายพร้อมกัน ต้องได้แค่ตามโควตา"""
    rid = rounds(conn)[0]
    conn.execute("UPDATE rounds SET quota = 2 WHERE id = ?", (rid,))
    pids = [add_prisoner(conn, f"99000001{i:02d}") for i in range(6)]
    barrier = threading.Barrier(len(pids))
    results = []

    def worker(pid):
        c = connect(app.config["DATABASE"])
        try:
            barrier.wait()
            booking.create(c, settings, pid, rid, "เพจ", "3", user_id=1)
            results.append("ok")
        except BookingError as e:
            results.append(str(e))
        finally:
            c.close()

    threads = [threading.Thread(target=worker, args=(p,)) for p in pids]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count("ok") == 2
    assert all("เต็มแล้ว" in r for r in results if r != "ok")
    assert conn.execute("SELECT count(*) FROM bookings WHERE round_id = ? AND status = 'active'",
                        (rid,)).fetchone()[0] == 2


def test_update_moves_round_and_checks_quota(conn, settings):
    r1, r2 = rounds(conn)[:2]
    conn.execute("UPDATE rounds SET quota = 1 WHERE id = ?", (r2,))
    bid = booking.create(conn, settings, add_prisoner(conn, "9900000008"), r1, "เพจ", "3", user_id=1)
    booking.create(conn, settings, add_prisoner(conn, "9900000009"), r2, "เพจ", "3", user_id=1)
    with pytest.raises(BookingError, match="เต็มแล้ว"):
        booking.update(conn, settings, bid, r2, "เพจ", "3", user_id=1)
    conn.execute("UPDATE rounds SET quota = 2 WHERE id = ?", (r2,))
    changed = booking.update(conn, settings, bid, r2, "โทรศัพท์", "5", user_id=1)
    assert set(changed) == {"round", "channel", "ward"}
    b = booking.load(conn, bid)
    assert (b["round_id"], b["channel"], b["ward"]) == (r2, "โทรศัพท์", "5")
    assert booking.update(conn, settings, bid, r2, "โทรศัพท์", "5", user_id=1) == {}
    # แก้ไขในรอบเดิมที่เต็มได้ (ไม่นับตัวเอง)
    conn.execute("UPDATE rounds SET quota = 2 WHERE id = ?", (r2,))
    assert booking.update(conn, settings, bid, r2, "เพจ", "5", user_id=1) == {"channel": ("โทรศัพท์", "เพจ")}


# ---------- หน้าจอ ----------
def test_search_shows_book_link_and_booking_flow(staff, conn):
    pid = add_prisoner(conn, "9900000010")
    blocked = add_prisoner(conn, "9900000011", grade="ชั้นกลาง")
    html = staff.get("/?q=99000000").get_data(as_text=True)
    assert f"/bookings/new/{pid}" in html and f"/bookings/new/{blocked}" not in html

    page = staff.get(f"/bookings/new/{pid}").get_data(as_text=True)
    assert "บันทึกการจอง" in page and "ว่าง 80/80" in page
    token = csrf(staff, f"/bookings/new/{pid}")
    r = staff.post(f"/bookings/new/{pid}", data={"csrf_token": token, "round_id": rounds(conn)[0],
                                                 "channel": "ที่เรือนจำ", "ward": "7"})
    assert r.status_code == 302 and "/bookings/" in r.headers["Location"]
    detail = staff.get(r.headers["Location"]).get_data(as_text=True)
    assert "✔ จองแล้ว" in detail and "ที่เรือนจำ" in detail and "เพิ่มญาติ" in detail
    assert "ดูการจอง" in staff.get("/?q=9900000010").get_data(as_text=True)


def test_blocked_prisoner_page_shows_reasons(staff, conn):
    pid = add_prisoner(conn, "9900000012", grade="ชั้นกลาง")
    page = staff.get(f"/bookings/new/{pid}").get_data(as_text=True)
    assert "จองไม่ได้" in page and "ต่ำกว่าเกณฑ์" in page and "บันทึกการจอง" not in page
    token = csrf(staff, "/")
    r = staff.post(f"/bookings/new/{pid}", data={"csrf_token": token, "round_id": rounds(conn)[0],
                                                 "channel": "เพจ", "ward": "3"})
    assert r.status_code == 400
    assert conn.execute("SELECT count(*) FROM bookings").fetchone()[0] == 0


def test_full_round_shown_disabled_with_text(staff, conn, settings):
    rid = rounds(conn)[0]
    conn.execute("UPDATE rounds SET quota = 1 WHERE id = ?", (rid,))
    booking.create(conn, settings, add_prisoner(conn, "9900000013"), rid, "เพจ", "3", user_id=1)
    pid = add_prisoner(conn, "9900000014")
    page = staff.get(f"/bookings/new/{pid}").get_data(as_text=True)
    assert "เต็ม (1/1)" in page
    token = csrf(staff, "/")
    r = staff.post(f"/bookings/new/{pid}", data={"csrf_token": token, "round_id": rid, "channel": "เพจ", "ward": "3"})
    assert r.status_code == 400 and "เต็มแล้ว" in r.get_data(as_text=True)


def test_edit_view(staff, conn, settings):
    bid = booking.create(conn, settings, add_prisoner(conn, "9900000015"), rounds(conn)[0], "เพจ", "3", user_id=1)
    token = csrf(staff, f"/bookings/{bid}")
    r = staff.post(f"/bookings/{bid}/edit", data={"csrf_token": token, "round_id": rounds(conn)[3],
                                                  "channel": "เพจ", "ward": "3"}, follow_redirects=True)
    assert "บันทึกแล้ว: รอบ" in r.get_data(as_text=True)
    assert booking.load(conn, bid)["round_id"] == rounds(conn)[3]
