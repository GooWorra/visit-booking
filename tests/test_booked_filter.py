"""กรองรายชื่อตามวันที่ลงจอง (วันที่เจ้าหน้าที่บันทึก) — ใช้ได้กับหน้าจอ Excel พิมพ์ A4 และแบบฟอร์ม A5 · ข้อมูลปลอม"""
import io
import json

from conftest import csrf
from openpyxl import load_workbook
from test_reports import seed

from app import reports


def _set_dates(conn):
    # เวลา UTC เที่ยงวัน → วันที่ตามเวลาเครื่องเป็นวันเดียวกัน (ไม่ขึ้นกับเขตเวลาของเครื่องทดสอบ)
    r1, r2 = seed(conn)
    for code, ts in (("9900000001", "2026-12-08 12:00:00"), ("9900000002", "2026-12-09 12:00:00"),
                     ("9900000003", "2026-12-09 12:00:00"), ("9900000005", "2026-12-10 12:00:00")):
        conn.execute("UPDATE bookings SET created_at = ? WHERE prisoner_id = (SELECT id FROM prisoners WHERE code = ?)",
                     (ts, code))
    return r1, r2


def _codes(groups):
    return sorted(b["code"] for g in groups for b in g["bookings"])


def test_roster_filter_by_booking_date(conn):
    r1, r2 = _set_dates(conn)
    assert _codes(reports.roster(conn, None, ("2026-12-09", "2026-12-09"))) == ["9900000002", "9900000003"]
    groups = reports.roster(conn, None, ("2026-12-09", "2026-12-10"))
    assert _codes(groups) == ["9900000002", "9900000003", "9900000005"]
    assert {g["round"]["id"] for g in groups} == {r1, r2}           # รอบที่ไม่มีการจองในช่วงนี้ไม่แสดง
    assert _codes(reports.roster(conn, [r2], ("2026-12-09", "2026-12-09"))) == []   # ใช้ร่วมกับเลือกรอบ
    assert reports.roster(conn, None, ("2026-12-01", "2026-12-01")) == []
    # ลำดับนับใหม่ในชุดที่กรอง และมีวันที่ลงจองทุกแถว
    [g] = reports.roster(conn, [r1], ("2026-12-09", "2026-12-09"))
    assert [b["no"] for b in g["bookings"]] == [1, 2] and all("2569" in b["booked_on"] for b in g["bookings"])
    assert reports.COLUMNS[-1] == "วันที่ลงจอง" and reports.flat_rows(g)[0][-1] == g["bookings"][0]["booked_on"]


def test_roster_page_filter(staff, conn):
    _set_dates(conn)
    html = staff.get("/reports/roster?from=2026-12-09").get_data(as_text=True)
    assert "กรองตามลงจองวันที่ 9 ธ.ค. 2569 · พบผู้ต้องขัง 2 คน" in html
    assert "เอก ทดสอบ" in html and "ไก่ ทดสอบ" not in html and "ปลา ทดสอบ" not in html
    assert 'type="date" name="from" value="2026-12-09"' in html and 'data-label="วันที่ลงจอง"' in html
    # ใส่กลับด้าน = สลับให้ · วันที่ผิดรูปแบบ = 400 · ไม่มีผล = ข้อความบอก
    assert "ลงจองวันที่ 8 ธ.ค. 2569 – 10 ธ.ค. 2569" in staff.get(
        "/reports/roster?from=2026-12-10&to=2026-12-08").get_data(as_text=True)
    assert staff.get("/reports/roster?from=9/12/2569").status_code == 400
    assert "ไม่มีการจองที่ลงจองวันที่ 1 ธ.ค. 2569" in staff.get("/reports/roster?from=2026-12-01").get_data(as_text=True)
    # ไม่ใส่วันที่ = เหมือนเดิม
    assert "ปลา ทดสอบ" in staff.get("/reports/roster").get_data(as_text=True)


def test_excel_and_print_use_filter_and_audit(staff, conn):
    _set_dates(conn)
    resp = staff.get("/reports/roster.xlsx?from=2026-12-09&layout=single")
    ws = load_workbook(io.BytesIO(resp.data))["รายชื่อ"]
    assert ws["A2"].value.startswith("ลงจองวันที่ 9 ธ.ค. 2569 · 1 รอบ · ผู้ต้องขัง 2 คน")
    headers = [c.value for c in ws[3]]
    assert headers[-1] == "วันที่ลงจอง" and ws.max_row == 3 + 2
    html = staff.get("/reports/print?from=2026-12-09&to=2026-12-09").get_data(as_text=True)
    assert "ลงจองวันที่ 9 ธ.ค. 2569 · ผู้ต้องขัง 2 คน" in html and "ไก่ ทดสอบ" not in html
    assert '<input type="hidden" name="from" value="2026-12-09">' in html and 'class="booked"' in html
    token = csrf(staff, "/reports/print")
    assert staff.post("/reports/print/log", data={"csrf_token": token, "from": "2026-12-09",
                                                  "to": "2026-12-09"}).status_code == 204
    rows = [(a, json.loads(d)) for a, d in conn.execute(
        "SELECT action, detail FROM audit_log WHERE entity = 'report' ORDER BY id")]
    for action in ("report_export_excel", "report_print_preview", "report_print"):
        detail = next(d for a, d in rows if a == action)
        assert detail["booked"] == ["2026-12-09", "2026-12-09"] and detail["bookings"] == 2, action


def test_forms_use_filter(staff, conn):
    _set_dates(conn)
    html = staff.get("/reports/forms?from=2026-12-09").get_data(as_text=True)
    assert html.count('<div class="sheet">') == 2 and "ลงจองวันที่ 9 ธ.ค. 2569" in html
    assert '<input type="hidden" name="from" value="2026-12-09">' in html
    token = csrf(staff, "/reports/forms?from=2026-12-09")
    assert staff.post("/reports/forms/log", data={"csrf_token": token, "from": "2026-12-09"}).status_code == 204
    detail = json.loads(conn.execute("SELECT detail FROM audit_log WHERE action = 'report_form_print'").fetchone()[0])
    assert detail["booked"] == ["2026-12-09", "2026-12-09"] and len(detail["bookings"]) == 2
    # พิมพ์ทีละใบไม่สนตัวกรองวันที่
    bid = conn.execute("SELECT b.id FROM bookings b JOIN prisoners p ON p.id = b.prisoner_id "
                       "WHERE p.code = '9900000001'").fetchone()[0]
    assert staff.get(f"/reports/forms?booking={bid}&from=2026-12-09").get_data(as_text=True).count(
        '<div class="sheet">') == 1
