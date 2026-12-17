"""นำเข้าการจองจาก Google Form (ข้อมูลปลอมเท่านั้น รหัสขึ้นต้น 99 เลขบัตรขึ้นต้น 0)"""
import io
import json
import re
from datetime import date

import pytest
from conftest import OTHER_TYPE, add_booking, add_prisoner, csrf

from app import form_import
from app.fake_data import FORM_HEADERS, fake_nid, form_row, form_visit_texts, write_fake_form_excel

DAY = "จันทร์ 18 มกราคม 2570"
AM = "รอบเช้า เวลา 08.30 น. – 11.00 น."
PM = "รอบบ่าย เวลา 13.00 น. – 15.30 น."


def P(name="มาลี ใจดี", title="นาง", rel="มารดา", nid="", **kw):
    return {"title": title, "name": name, "nid": nid, "age": 50, "relationship": rel, **kw}


def xlsx(rows) -> bytes:
    buf = io.BytesIO()
    write_fake_form_excel(buf, rows)
    return buf.getvalue()


def parse(rows):
    return form_import.parse(xlsx(rows))


def uid(conn):
    return conn.execute("SELECT id FROM users WHERE username = 'staff1'").fetchone()[0]


def am_round(conn):
    return conn.execute("SELECT * FROM rounds WHERE visit_date = '2027-01-18' AND start_time < '12:00'").fetchone()


# ---------- อ่านไฟล์ ----------
def test_headers_match_real_form():
    assert len(FORM_HEADERS) == 37 and FORM_HEADERS[0] == "ประทับเวลา" and FORM_HEADERS[-1] == "คำรับรอง"


def test_parse_by_position_and_skip_unchecked_companions():
    ppl = [P(address="1 หมู่ 2 อ.สันทราย จ.เชียงใหม่", phone="0812345678"), P("สมใจ ใจดี", "นางสาว", "พี่")]
    row = form_row("2026-12-01 09:00:00", "สมชาย ใจดี", "3", DAY, AM, ppl)
    row[15 + 1] = "ไม่ได้ติ๊กแต่กรอกชื่อ ทิ้งไว้"  # คนที่ 3: ตอบ "ไม่ใช่" แต่มีชื่อค้าง → ไม่นับ
    (r,) = parse([row])
    assert [p["name"] for p in r["persons"]] == ["มาลี ใจดี", "สมใจ ใจดี"]
    assert r["persons"][0]["phone"] == "0812345678" and r["persons"][1]["address"] == ""
    assert (r["prisoner"], r["ward"], r["date"], r["round"]) == ("สมชาย ใจดี", "3", DAY, AM)
    assert "age" not in r["persons"][0]


@pytest.mark.parametrize("data, msg", [(b"not excel", "เปิดไฟล์ไม่ได้"), (None, "ประทับเวลา")])
def test_bad_files(data, msg):
    if data is None:
        from openpyxl import Workbook
        wb, buf = Workbook(), io.BytesIO()
        wb.active.append(["a", "b"])
        wb.save(buf)
        data = buf.getvalue()
    with pytest.raises(form_import.FormFileError, match=msg):
        form_import.parse(data)


@pytest.mark.parametrize("text, expect", [
    ("จันทร์ 18 มกราคม 2570", date(2027, 1, 18)), ("18 ม.ค. 2570", date(2027, 1, 18)),
    ("๑๘ มกราคม ๒๕๗๐", date(2027, 1, 18)), ("18/1/2027", date(2027, 1, 18)), ("2027-01-18", date(2027, 1, 18)),
    ("วันจันทร์", None), ("31 กุมภาพันธ์ 2570", None)])
def test_parse_visit_date(text, expect):
    assert form_import.parse_visit_date(text) == expect


def test_name_key_strips_titles_and_spaces():
    assert form_import.name_key("นาย  สมชาย   ใจดี") == form_import.name_key("สมชาย ใจดี") == "สมชายใจดี"
    assert form_import.name_key("ผู้ต้องขัง น.ช.สมชาย ใจดี") == "สมชายใจดี"


# ---------- ตรวจทีละแถว ----------
def test_plan_ok_row_maps_round_ward_relatives(conn, settings):
    pid = add_prisoner(conn, "9900000101", "สมชาย ใจดี")
    nid = fake_nid(__import__("random").Random(1))
    rows = parse([form_row("2026-12-01 09:00:00", "นาย สมชาย  ใจดี", "แดน 3", DAY, AM,
                           [P(nid=nid, address="9 หมู่ 1 ต.ทดสอบ อ.สันทราย จ.เชียงใหม่", phone="812345678"),
                            P("ด.ช.ต้น ใจดี", "เด็กชาย", "บุตร")])])
    (it,) = form_import.plan(conn, settings, rows)
    assert it.status == "ok", it.problems
    assert (it.pid, it.ward, it.round_id) == (pid, "3", am_round(conn)["id"])
    r0, r1 = it.rels
    assert (r0["title"], r0["first_name"], r0["last_name"], r0["national_id"], r0["is_primary"]) == \
        ("นาง", "มาลี", "ใจดี", nid, 1)
    assert (r0["phone"], r0["province"], r0["district"]) == ("0812345678", "เชียงใหม่", "สันทราย")
    assert (r1["title"], r1["first_name"], r1["is_primary"], r1["phone"]) == ("ดช.", "ต้น", 0, None)


def test_plan_problems(conn, settings):
    add_prisoner(conn, "9900000102", "สมชาย ใจดี")
    add_prisoner(conn, "9900000103", "ปิยะ ทองคำ", ptype=OTHER_TYPE)
    add_prisoner(conn, "9900000104", "วีระ มั่นคง")
    rows = parse([
        form_row("t1", "ไม่มี ในระบบ", "3", DAY, AM, [P()]),
        form_row("t2", "สมชาย ใจดี", "99", DAY, AM, [P()]),
        form_row("t3", "สมชาย ใจดี", "3", "เสาร์ 23 มกราคม 2570", AM, [P()]),
        form_row("t4", "ปิยะ ทองคำ", "3", DAY, AM, [P()]),
        form_row("t5", "วีระ มั่นคง", "3", DAY, AM, [P("มาลี")]),
        form_row("t6", "วีระ มั่นคง", "3", DAY, AM, [P(rel="")]),
    ])
    items = form_import.plan(conn, settings, rows)
    assert [it.status for it in items] == ["problem"] * 6
    msgs = [" ".join(it.problems) for it in items]
    assert "ไม่พบชื่อผู้ต้องขัง" in msgs[0]
    assert "แดน “99”" in msgs[1]
    assert "ไม่พบรอบ" in msgs[2]
    assert "จองไม่ได้" in msgs[3]
    assert "ไม่มีนามสกุล" in msgs[4]
    assert "ความสัมพันธ์" in msgs[5]


def test_plan_warnings_do_not_block(conn, settings):
    add_prisoner(conn, "9900000105", "สมชาย ใจดี")
    rows = parse([form_row("t", "สมชาย ใจดี", "3", DAY, PM,
                           [P(nid="0123456789012", phone="12", title="ดร."), P("สมใจ ใจดี", nid="12")], count=3)])
    (it,) = form_import.plan(conn, settings, rows)
    assert it.status == "ok", it.problems
    w = " ".join(it.warnings)
    assert "หลักสุดท้ายไม่ถูกต้อง" in w and "เบอร์โทร" in w and "ไม่ใช่ 13 หลัก" in w
    assert "แจ้งจำนวนผู้เยี่ยม 3 คน แต่กรอกชื่อ 2 คน" in w and "“ดร.”" in w
    assert it.rels[0]["title"] == "ไม่ระบุ" and it.rels[1]["national_id"] is None


def test_same_prisoner_twice_in_file_and_already_booked(conn, settings):
    add_prisoner(conn, "9900000106", "สมชาย ใจดี")
    pid = add_prisoner(conn, "9900000107", "วีระ มั่นคง")
    add_booking(conn, pid)
    rows = parse([form_row("a", "สมชาย ใจดี", "3", DAY, AM, [P()]),
                  form_row("b", "สมชาย ใจดี", "3", DAY, PM, [P()]),
                  form_row("c", "วีระ มั่นคง", "3", DAY, AM, [P()])])
    items = form_import.plan(conn, settings, rows)
    assert [it.status for it in items] == ["ok", "problem", "problem"]
    assert "คนเดียวกับแถว 2" in items[1].problems[0]
    assert "จองไม่ได้" in items[2].problems[0]


def test_quota_counts_rows_in_same_file(conn, settings):
    r = am_round(conn)
    conn.execute("UPDATE rounds SET quota = 1 WHERE id = ?", (r["id"],))
    add_prisoner(conn, "9900000108", "สมชาย ใจดี")
    add_prisoner(conn, "9900000109", "วีระ มั่นคง")
    rows = parse([form_row("a", "สมชาย ใจดี", "3", DAY, AM, [P()]),
                  form_row("b", "วีระ มั่นคง", "3", DAY, AM, [P()])])
    items = form_import.plan(conn, settings, rows)
    assert [it.status for it in items] == ["ok", "problem"] and "เต็มแล้ว" in items[1].problems[0]


def test_duplicate_names_resolved_by_ward_or_choice(conn, settings):
    a = add_prisoner(conn, "9900000110", "สมชาย ใจดี", ward="3")
    b = add_prisoner(conn, "9900000111", "สมชาย ใจดี", ward="5")
    rows = parse([form_row("a", "สมชาย ใจดี", "5", DAY, AM, [P()])])
    (it,) = form_import.plan(conn, settings, rows)
    assert (it.status, it.pid) == ("ok", b)
    add_prisoner(conn, "9900000112", "สมชาย ใจดี", ward="5")
    (it,) = form_import.plan(conn, settings, rows)
    assert it.status == "choose" and len(it.candidates) == 3
    (it,) = form_import.plan(conn, settings, rows, {rows[0]["row"]: a})
    assert (it.status, it.pid) == ("ok", a)


def test_ward_match_that_cannot_book_asks_staff(conn, settings):
    add_prisoner(conn, "9900000122", "สมชาย ใจดี", ward="3")
    b = add_prisoner(conn, "9900000123", "สมชาย ใจดี", ward="5")
    add_booking(conn, b)
    (it,) = form_import.plan(conn, settings, parse([form_row("a", "สมชาย ใจดี", "5", DAY, AM, [P()])]))
    assert it.status == "choose"
    assert [c["can_book"] for c in it.candidates] == [True, False]


# ---------- นำเข้า ----------
def test_apply_creates_bookings_relatives_and_skips_on_reimport(conn, settings):
    pid = add_prisoner(conn, "9900000113", "สมชาย ใจดี")
    add_prisoner(conn, "9900000114", "ไม่ผ่าน เกณฑ์", grade="ชั้นกลาง")
    data = [form_row("2026-12-01 09:00:00", "สมชาย ใจดี", "3", DAY, AM,
                     [P(phone="0812345678"), P("สมใจ ใจดี", "นางสาว", "พี่")]),
            form_row("2026-12-01 09:05:00", "ไม่ผ่าน เกณฑ์", "3", DAY, AM, [P()])]
    res = form_import.apply(conn, settings, parse(data), {}, user_id=uid(conn), filename="f.xlsx")
    assert len(res["created"]) == 1 and res["counts"]["problem"] == 1
    b = conn.execute("SELECT * FROM bookings WHERE prisoner_id = ?", (pid,)).fetchone()
    assert (b["channel"], b["round_id"], b["status"]) == ("เพจ", am_round(conn)["id"], "active")
    assert conn.execute("SELECT ward FROM prisoners WHERE id = ?", (pid,)).fetchone()[0] == "3"
    rel = conn.execute("SELECT first_name, is_primary, phone FROM relatives WHERE booking_id = ? ORDER BY id",
                       (b["id"],)).fetchall()
    assert [tuple(r) for r in rel] == [("มาลี", 1, "0812345678"), ("สมใจ", 0, None)]
    a = json.loads(conn.execute("SELECT detail FROM audit_log WHERE action = 'form_import'").fetchone()[0])
    assert (a["created"], a["problem"], a["filename"]) == (1, 1, "f.xlsx")
    created = json.loads(conn.execute("SELECT detail FROM audit_log WHERE action = 'booking_create'").fetchone()[0])
    assert created["source"] == "google_form"
    # นำเข้าไฟล์เดิม (ดาวน์โหลดใหม่มีแถวเพิ่ม) → แถวเดิมข้าม
    pid2 = add_prisoner(conn, "9900000115", "วีระ มั่นคง")
    data.append(form_row("2026-12-02 10:00:00", "วีระ มั่นคง", "4", DAY, PM, [P("บุญมี มั่นคง", "นาย", "บิดา")]))
    res = form_import.apply(conn, settings, parse(data), {}, user_id=uid(conn), filename="f2.xlsx")
    assert len(res["created"]) == 1 and res["counts"]["done"] == 1
    assert conn.execute("SELECT count(*) FROM bookings WHERE prisoner_id = ?", (pid2,)).fetchone()[0] == 1


def test_apply_row_failure_rolls_back_only_that_row(conn, settings, monkeypatch):
    add_prisoner(conn, "9900000116", "สมชาย ใจดี")
    add_prisoner(conn, "9900000117", "วีระ มั่นคง")
    rows = parse([form_row("a", "สมชาย ใจดี", "3", DAY, AM, [P()]),
                  form_row("b", "วีระ มั่นคง", "3", DAY, AM, [P()])])
    real = form_import.relatives.add_in_tx

    def flaky(conn_, s, bid, d, *, user_id):
        if conn_.execute("SELECT p.full_name FROM bookings b JOIN prisoners p ON p.id = b.prisoner_id "
                         "WHERE b.id = ?", (bid,)).fetchone()[0] == "วีระ มั่นคง":
            raise form_import.relatives.RelativeError("จำลองข้อผิดพลาด")
        return real(conn_, s, bid, d, user_id=user_id)
    monkeypatch.setattr(form_import.relatives, "add_in_tx", flaky)
    res = form_import.apply(conn, settings, rows, {}, user_id=uid(conn), filename="f.xlsx")
    assert len(res["created"]) == 1 and res["failed"][0]["error"] == "จำลองข้อผิดพลาด"
    assert conn.execute("SELECT count(*) FROM bookings").fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM form_import_rows").fetchone()[0] == 1


def test_fake_texts_round_trip(conn, settings):
    for r in conn.execute("SELECT * FROM rounds"):
        day, period = form_visit_texts(r)
        rounds = conn.execute("SELECT * FROM rounds").fetchall()
        assert form_import.match_round(rounds, form_import.parse_visit_date(day), period)["id"] == r["id"]


# ---------- หน้าจอ ----------
def _upload(client, data):
    token = csrf(client, "/form-import/")
    return client.post("/form-import/preview", data={"csrf_token": token, "file": (io.BytesIO(data), "คำตอบ.xlsx")},
                       content_type="multipart/form-data")


def _tok(resp):
    return re.search(r'name="token" value="([^"]+)"', resp.get_data(as_text=True)).group(1)


def test_screen_flow_staff_choose_then_confirm(app, staff, conn):
    a = add_prisoner(conn, "9900000118", "สมชาย ใจดี", ward="3")
    add_prisoner(conn, "9900000119", "สมชาย ใจดี", ward="3")
    add_prisoner(conn, "9900000120", "วีระ มั่นคง")
    conn.commit()
    resp = _upload(staff, xlsx([form_row("a", "สมชาย ใจดี", "3", DAY, AM, [P()]),
                                form_row("b", "วีระ มั่นคง", "3", DAY, PM, [P()]),
                                form_row("c", "ไม่มี ในระบบ", "3", DAY, PM, [P()])]))
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200 and "ต้องเลือกผู้ต้องขัง" in html and 'name="pick_2"' in html
    assert "ยืนยันนำเข้า 1 รายการ" in html
    token = _tok(resp)
    c = csrf(staff, "/form-import/")
    resp = staff.post("/form-import/review", data={"csrf_token": c, "token": token, "pick_2": str(a)})
    assert "ยืนยันนำเข้า 2 รายการ" in resp.get_data(as_text=True)
    x = staff.post("/form-import/problems.xlsx", data={"csrf_token": c, "token": token, "pick_2": str(a)})
    assert x.status_code == 200 and x.mimetype.endswith("sheet")
    resp = staff.post("/form-import/confirm", data={"csrf_token": c, "token": token, "pick_2": str(a)})
    assert resp.status_code == 200 and "นำเข้า 2 รายการ" in resp.get_data(as_text=True)
    assert conn.execute("SELECT count(*) FROM bookings").fetchone()[0] == 2
    bid = conn.execute("SELECT id FROM bookings WHERE prisoner_id = ?", (a,)).fetchone()[0]
    assert "นำเข้าจาก Google Form (แถว 2)" in staff.get(f"/bookings/{bid}").get_data(as_text=True)
    # ยืนยันซ้ำด้วย token เดิมไม่ได้
    assert staff.post("/form-import/confirm", data={"csrf_token": c, "token": token}).status_code == 400
    assert "ประวัติการนำเข้า" in staff.get("/form-import/").get_data(as_text=True)


def test_screen_rejects_non_xlsx_and_requires_login(client):
    assert client.get("/form-import/").status_code == 302


def test_cancel_and_other_users_token(app, staff, conn):
    add_prisoner(conn, "9900000121", "สมชาย ใจดี")
    conn.commit()
    token = _tok(_upload(staff, xlsx([form_row("a", "สมชาย ใจดี", "3", DAY, AM, [P()])])))
    c = csrf(staff, "/form-import/")
    assert staff.post("/form-import/cancel", data={"csrf_token": c, "token": token}).status_code == 302
    assert staff.post("/form-import/confirm", data={"csrf_token": c, "token": token}).status_code == 400
    assert conn.execute("SELECT count(*) FROM bookings").fetchone()[0] == 0
