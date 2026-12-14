"""รูปแบบรายชื่อ: ผู้ต้องขังอย่างเดียว / ผู้ต้องขัง + ญาติ (หน้าจอ Excel พิมพ์ A4) · ข้อมูลปลอม"""
import io
import json

from conftest import csrf
from openpyxl import load_workbook
from test_reports import seed

from app import reports


def test_flat_rows_prisoners_only(conn):
    r1, _ = seed(conn)
    [g] = reports.roster(conn, [r1])
    rows = reports.flat_rows(g, "prisoners")
    assert len(rows) == len(g["bookings"])                        # 1 แถวต่อผู้ต้องขัง
    assert all(len(r) == len(reports.PRISONER_COLUMNS) for r in rows)
    assert [r[4] for r in rows] == [len(b["relatives"]) for b in g["bookings"]]   # จำนวนญาติ
    assert len(reports.flat_rows(g)) >= len(rows)                 # แบบเดิมยังเป็นค่าเริ่มต้น


def test_roster_page_prisoners_only(staff, conn):
    seed(conn)
    html = staff.get("/reports/roster?content=prisoners").get_data(as_text=True)
    assert '<option value="prisoners" selected>ผู้ต้องขังอย่างเดียว</option>' in html
    assert "<th>จำนวนญาติ</th>" in html and "<th>ชื่อญาติ</th>" not in html
    assert "ดาว ทดสอบ" not in html and "เอก ทดสอบ" in html        # ไม่มีชื่อญาติ มีชื่อผู้ต้องขัง
    full = staff.get("/reports/roster").get_data(as_text=True)
    assert "<th>ชื่อญาติ</th>" in full and "ดาว ทดสอบ" in full
    assert staff.get("/reports/roster?content=x").status_code == 400


def test_excel_prisoners_only(staff, conn):
    seed(conn)
    resp = staff.get("/reports/roster.xlsx?content=prisoners&layout=single")
    ws = load_workbook(io.BytesIO(resp.data))["รายชื่อ"]
    assert [c.value for c in ws[3]] == ["วันที่", "รอบ", *reports.PRISONER_COLUMNS]
    names = [r[4].value for r in ws.iter_rows(min_row=4)]
    assert len(names) == len(set(names))                          # ผู้ต้องขังไม่ซ้ำแถว
    wb = load_workbook(io.BytesIO(staff.get("/reports/roster.xlsx?content=prisoners").data))
    assert [c.value for c in wb.worksheets[0][4]] == list(reports.PRISONER_COLUMNS)


def test_print_prisoners_only_and_audit(staff, conn):
    seed(conn)
    html = staff.get("/reports/print?content=prisoners").get_data(as_text=True)
    assert "<th>จำนวนญาติ</th>" in html and "ดาว ทดสอบ" not in html and "เอก ทดสอบ" in html
    assert '<input type="hidden" name="content" value="prisoners">' in html      # ส่งต่อไปตอนสั่งพิมพ์
    assert "content=prisoners" in html                                         # ลิงก์กลับคงรูปแบบ
    token = csrf(staff, "/reports/print?content=prisoners")
    assert staff.post("/reports/print/log", data={"csrf_token": token, "content": "prisoners"}).status_code == 204
    staff.get("/reports/roster.xlsx?content=prisoners")
    rows = {a: json.loads(d) for a, d in conn.execute(
        "SELECT action, detail FROM audit_log WHERE entity = 'report' ORDER BY id")}
    for action in ("report_print_preview", "report_print", "report_export_excel"):
        assert rows[action]["content"] == "prisoners", action
