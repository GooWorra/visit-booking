"""หน้าจอ 9 ตัวอย่างการพิมพ์"""
import json

from conftest import csrf
from test_reports import NID_TEXT, seed


def test_preview_defaults_and_page_breaks(staff, conn):
    seed(conn)
    html = staff.get("/reports/print").get_data(as_text=True)
    # ค่าเริ่มต้น: ตัวกลาง แนวนอน (มีคอลัมน์เลขประจำตัวประชาชน แนวตั้งแคบเกิน)
    assert "size: A4 landscape" in html and "font-size: 13pt" in html
    assert "เลขประจำตัวประชาชน" in html and NID_TEXT in html
    # แนวตั้ง: ตัดบรรทัดเลขบัตรได้เฉพาะหลังขีด
    assert "0-<wbr>1234-<wbr>56789-<wbr>01-<wbr>6" in staff.get("/reports/print?orient=portrait").get_data(as_text=True)
    assert html.count('<section class="sheet">') == conn.execute("SELECT count(*) FROM rounds").fetchone()[0]
    assert "2570" in html and "รอบเช้า" in html and "ไม่มีผู้จองในรอบนี้" in html
    assert "ชั้นดี" not in html


def test_font_sizes_and_orientation(staff):
    assert "font-size: 11pt" in staff.get("/reports/print?font=small").get_data(as_text=True)
    html = staff.get("/reports/print?font=large&orient=landscape").get_data(as_text=True)
    assert "font-size: 15pt" in html and "size: A4 landscape" in html
    assert staff.get("/reports/print?font=huge").status_code == 400


def test_preview_and_print_are_audited(staff, conn):
    r1, _ = seed(conn)
    staff.get(f"/reports/print?round={r1}&font=large")
    token = csrf(staff, f"/reports/print?round={r1}")
    assert staff.post("/reports/print/log", data={"csrf_token": token, "round": r1, "font": "large",
                                                  "orient": "portrait"}).status_code == 204
    rows = {r["action"]: json.loads(r["detail"]) for r in conn.execute(
        "SELECT action, detail FROM audit_log WHERE entity = 'report'")}
    assert rows["report_print"] == {"rounds": [r1], "bookings": 3, "relatives": 3, "font": "large",
                                    "orient": "portrait", "content": "full"}
    assert "report_print_preview" in rows


def test_print_log_requires_csrf(staff):
    assert staff.post("/reports/print/log", data={}).status_code == 400


def test_admin_can_print(admin):
    assert admin.get("/reports/print").status_code == 200
