"""แบบฟอร์มจองเยี่ยม A5 (A4 แนวนอน 2 ชุด) + ผู้ลงนามแก้ได้ในหน้าตั้งค่า — ข้อมูลปลอมเท่านั้น"""
import json

from conftest import csrf
from test_reports import NID_TEXT, seed

from app import signers, thai


def _bid(conn, code):
    return conn.execute("SELECT b.id FROM bookings b JOIN prisoners p ON p.id = b.prisoner_id "
                        "WHERE p.code = ? AND b.status = 'active'", (code,)).fetchone()[0]


def test_thai_date_long():
    assert thai.thai_date_long("2027-01-18") == "18 มกราคม 2570"
    assert thai.thai_date_long("2027-01-18", weekday=True) == "วันจันทร์ที่ 18 มกราคม 2570"


def test_round_forms_one_sheet_per_booking(staff, conn):
    r1, _ = seed(conn)
    conn.execute("UPDATE relatives SET address = '99/9 หมู่ 9 ต.ทดสอบ', phone = '0899999999' WHERE first_name = 'ดาว'")
    html = staff.get(f"/reports/forms?round={r1}").get_data(as_text=True)
    assert html.count('<div class="sheet">') == 3          # การจองที่ยังมีผล 3 รายการ (ไม่รวมที่ยกเลิก)
    assert html.count('<section class="copy">') == 6        # ซ้าย–ขวา
    assert "size: A4 landscape" in (staff.get("/static/form_print.css").get_data(as_text=True))
    # ข้อมูลจากระบบ: ญาติคนแรก = ผู้ประสานงานหลัก (ดาว) พร้อมที่อยู่เต็ม/เบอร์ · คนที่ 2 มะลิ พร้อมเลขบัตร
    i = html.index("ไก่ ทดสอบ")
    sheet = html[html.rindex('<div class="sheet">', 0, i):html.index('<div class="cut"', i)]
    assert sheet.index("ดาว") < sheet.index("มะลิ") < sheet.index(NID_TEXT)
    assert "99/9 หมู่ 9 ต.ทดสอบ" in sheet and "0899999999" in sheet and "0812345678" not in sheet
    assert 'class="f gap cnt">2<' in sheet
    assert "ผู้ต้องขังแดน 10" in sheet and "รอบเช้า เวลา" in sheet and "มกราคม 2570" in sheet
    assert "ลำดับที่" in sheet and f"3 / {_bid(conn, '9900000001')}" in sheet   # ลำดับในรอบ / เลขการจอง
    assert "ขิง ทดสอบ" not in html  # การจองที่ยกเลิกไม่พิมพ์
    assert "เจ้าหน้าที่ตรวจสอบหลักฐาน/รับรอง" in html and "ชั้นดี" not in html


def test_single_booking_form_and_buttons(staff, conn):
    seed(conn)
    bid = _bid(conn, "9900000003")
    html = staff.get(f"/reports/forms?booking={bid}").get_data(as_text=True)
    assert html.count('<div class="sheet">') == 1 and "กบ ทดสอบ" in html and "ไก่ ทดสอบ" not in html
    assert f'/reports/forms?booking={bid}' in staff.get(f"/bookings/{bid}").get_data(as_text=True)
    assert "/reports/forms" in staff.get("/reports/roster").get_data(as_text=True)
    cancelled = conn.execute("SELECT id FROM bookings WHERE status = 'cancelled'").fetchone()[0]
    assert staff.get(f"/reports/forms?booking={cancelled}").status_code == 400
    assert staff.get("/reports/forms?booking=99999").status_code == 404
    assert staff.get("/reports/forms?booking=abc").status_code == 400


def test_form_print_is_audited(staff, conn):
    r1, _ = seed(conn)
    staff.get(f"/reports/forms?round={r1}")
    token = csrf(staff, f"/reports/forms?round={r1}")
    assert staff.post("/reports/forms/log", data={"csrf_token": token, "round": r1}).status_code == 204
    assert staff.post("/reports/forms/log", data={"round": r1}).status_code == 400
    rows = {r["action"]: json.loads(r["detail"]) for r in conn.execute(
        "SELECT action, detail FROM audit_log WHERE action LIKE 'report_form%'")}
    assert rows["report_form_print"]["rounds"] == [r1] and len(rows["report_form_print"]["bookings"]) == 3
    assert "report_form_preview" in rows


def test_signers_defaults_blank_names(staff, conn):
    seed(conn)
    html = staff.get(f"/reports/forms?booking={_bid(conn, '9900000003')}").get_data(as_text=True)
    assert "หัวหน้าฝ่ายทัณฑปฏิบัติ" in html and "ปฏิบัติราชการแทน ผู้บัญชาการเรือนจำกลางเชียงใหม่" in html
    assert html.count('<p class="signame">(<span class="nd"></span>)</p>') == 6   # ยังไม่ตั้งชื่อ = เส้นจุดให้เขียน (3 ช่อง × 2 ชุด)
    # ช่องลงชื่อ: (ลงชื่อ) อยู่ในเส้นจุด จึงจัดกลางตรงกับชื่อ (ผู้ใช้แจ้ง 11 ธ.ค. 2569) · มีสคริปต์ย่อให้พอดีแผ่น
    assert html.count('<span class="dl"><span class="pre">(ลงชื่อ)</span>') == 8
    assert '<span class="suf">ผู้ขอเยี่ยม</span>' in html and '<span class="suf">ผู้อนุญาต</span>' in html
    assert "form_fit.js" in html


def test_admin_edits_signers_with_audit(admin, conn):
    seed(conn)
    token = csrf(admin, "/settings/")
    r = admin.post("/settings/signers", data={
        "csrf_token": token, "head_name": "  นายทดสอบ   หัวหน้าปลอม ", "head_position": "หัวหน้าฝ่ายทัณฑปฏิบัติ",
        "approver_name": "นางสาวตัวอย่าง ผู้อนุญาตปลอม", "approver_position": "ผู้อำนวยการส่วนปลอม\r\nปฏิบัติราชการแทน"})
    assert r.status_code == 302
    assert signers.get_all(conn)["head_name"] == "นายทดสอบ หัวหน้าปลอม"
    html = admin.get(f"/reports/forms?booking={_bid(conn, '9900000003')}").get_data(as_text=True)
    assert "(นายทดสอบ หัวหน้าปลอม)" in html and "(นางสาวตัวอย่าง ผู้อนุญาตปลอม)" in html
    assert "ผู้อำนวยการส่วนปลอม<br>ปฏิบัติราชการแทน" in html
    [row] = conn.execute("SELECT user_id, detail FROM audit_log WHERE action = 'form_signers_update'").fetchall()
    assert row[0] is not None and json.loads(row[1])["changes"]["head_name"]["new"] == "นายทดสอบ หัวหน้าปลอม"
    # บันทึกซ้ำค่าเดิม: ไม่เพิ่มประวัติ
    admin.post("/settings/signers", data={"csrf_token": token, **signers.get_all(conn)})
    assert conn.execute("SELECT count(*) FROM audit_log WHERE action = 'form_signers_update'").fetchone()[0] == 1
    assert "นายทดสอบ หัวหน้าปลอม" in admin.get("/settings/").get_data(as_text=True)


def test_signers_validation(admin, conn):
    token = csrf(admin, "/settings/")
    r = admin.post("/settings/signers", data={"csrf_token": token, "head_name": "ก" * 301}, follow_redirects=True)
    assert "ยาวเกินไป" in r.get_data(as_text=True) and signers.get_all(conn)["head_name"] == ""
    r = admin.post("/settings/signers", data={"csrf_token": token, "approver_position": "1\n2\n3\n4"},
                   follow_redirects=True)
    assert "ไม่เกิน 3 บรรทัด" in r.get_data(as_text=True)


def test_staff_cannot_edit_signers(staff):
    token = csrf(staff, "/")
    assert staff.post("/settings/signers", data={"csrf_token": token, "head_name": "x"}).status_code == 403
