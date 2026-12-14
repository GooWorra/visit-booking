"""ส่งออกรายชื่อแยกรอบเป็น Excel (หน้าจอ 10)"""
import io
import json

from openpyxl import load_workbook
from test_reports import NID_TEXT, _rounds, book, seed

from app import reports
from app.report_excel import build


def _wb(resp):
    assert resp.status_code == 200
    assert resp.mimetype.endswith("spreadsheetml.sheet")
    return load_workbook(io.BytesIO(resp.data))


def test_per_round_sheets(staff, conn):
    r1, r2 = seed(conn)
    wb = _wb(staff.get(f"/reports/roster.xlsx?layout=per_round&round={r1}&round={r2}"))
    assert len(wb.sheetnames) == 2
    ws = wb[wb.sheetnames[0]]
    assert "รอบเช้า" in ws["A2"].value and "2570" in ws["A2"].value
    assert [c.value for c in ws[4]] == list(reports.COLUMNS)
    assert ws.max_row == 4 + 4
    assert ws["B5"].value == "9900000003" and ws["H8"].value == "0812345678"
    assert ws["J7"].value == "ใช่"


def test_single_sheet(admin, conn):
    seed(conn)
    wb = _wb(admin.get("/reports/roster.xlsx?layout=single"))
    assert wb.sheetnames == ["รายชื่อ"]
    ws = wb["รายชื่อ"]
    assert [c.value for c in ws[3]][:3] == ["วันที่", "รอบ", "ลำดับ"]
    assert ws.max_row == 3 + 5  # 4 แถวรอบแรก + 1 แถวรอบสอง (รอบว่างไม่มีแถว)


def test_relative_nid_as_text_and_no_grade(staff, conn):
    seed(conn)
    wb = _wb(staff.get("/reports/roster.xlsx"))
    text = " ".join(str(c.value) for ws in wb for row in ws.iter_rows() for c in row if c.value is not None)
    assert "ชั้น" not in text and "เลขประจำตัวประชาชน" in text
    cells = [c for ws in wb for row in ws.iter_rows() for c in row if c.value == NID_TEXT]
    assert cells and all(c.data_type == "s" and c.number_format == "@" for c in cells)


def test_export_is_audited_without_personal_data(staff, conn):
    r1, _ = seed(conn)
    staff.get(f"/reports/roster.xlsx?layout=single&round={r1}")
    row = conn.execute("SELECT * FROM audit_log WHERE action = 'report_export_excel'").fetchone()
    d = json.loads(row["detail"])
    assert d == {"rounds": [r1], "bookings": 3, "relatives": 3, "layout": "single", "content": "full"}
    assert row["user_id"] is not None


def test_formula_like_text_stays_text(conn):
    rid = _rounds(conn)[0]
    book(conn, "9900000009", "=1+1 ทดสอบ", rid, "2")
    wb = load_workbook(build(reports.roster(conn, [rid]), "per_round"))
    ws = wb.active
    assert ws["C5"].value == "=1+1 ทดสอบ" and ws["C5"].data_type == "s"


def test_bad_layout(staff):
    assert staff.get("/reports/roster.xlsx?layout=pdf").status_code == 400
