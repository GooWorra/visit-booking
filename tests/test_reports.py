"""หน้าจอ 8 สรุปยอดตามรอบ และหน้าจอ 10 รายชื่อแยกรอบ (ข้อมูลปลอม รหัสขึ้นต้น 99)"""
from conftest import add_prisoner

from app import reports, thai


def _rounds(conn):
    return [r[0] for r in conn.execute("SELECT id FROM rounds ORDER BY visit_date, start_time")]


def book(conn, code, name, rid, ward, rels=(), status="active"):
    pid = add_prisoner(conn, code, name=name, ward=ward)
    if status == "active":
        bid = conn.execute("INSERT INTO bookings(prisoner_id, round_id, channel) VALUES (?, ?, 'เพจ')",
                           (pid, rid)).lastrowid
    else:
        bid = conn.execute("INSERT INTO bookings(prisoner_id, round_id, channel, status, cancelled_at, cancel_reason)"
                           " VALUES (?, ?, 'เพจ', 'cancelled', datetime('now'), 'อื่น ๆ')", (pid, rid)).lastrowid
    for i, (first, rel, phone) in enumerate(rels):
        conn.execute("INSERT INTO relatives(booking_id, title, first_name, last_name, relationship, phone, province,"
                     " district, is_primary) VALUES (?, 'นาง', ?, 'ทดสอบ', ?, ?, 'เชียงใหม่', 'เมืองเชียงใหม่', ?)",
                     (bid, first, rel, phone, int(i == 1)))
    return bid


NID = "0123456789016"  # เลขปลอม ขึ้นต้น 0 หลักตรวจสอบถูก
NID_TEXT = "0-1234-56789-01-6"


def seed(conn):
    r1, r2 = _rounds(conn)[:2]
    book(conn, "9900000001", "ไก่ ทดสอบ", r1, "10", [("มะลิ", "มารดา", "0812345678"), ("ดาว", "ภรรยา", None)])
    book(conn, "9900000002", "เอก ทดสอบ", r1, "2", [("ฟ้า", "บุตร", None)])
    book(conn, "9900000003", "กบ ทดสอบ", r1, "2")
    book(conn, "9900000004", "ขิง ทดสอบ", r1, "3", [("ยกเลิก", "บิดา", None)], status="cancelled")
    book(conn, "9900000005", "ปลา ทดสอบ", r2, "5", [("น้ำ", "พี่", None)])
    conn.execute("UPDATE relatives SET national_id = ? WHERE first_name = 'มะลิ'", (NID,))
    return r1, r2


def test_sort_key_thai_lead_vowel():
    names = ["เอก", "กบ", "ไก่", "ขิง"]
    assert sorted(names, key=thai.sort_key) == ["กบ", "ไก่", "ขิง", "เอก"]


def test_summary_counts_only_active(conn):
    r1, r2 = seed(conn)
    data = reports.summary(conn)
    row = {r["id"]: r for r in data["rows"]}
    assert (row[r1]["prisoners"], row[r1]["relatives"], row[r1]["free"]) == (3, 3, row[r1]["quota"] - 3)
    assert (row[r2]["prisoners"], row[r2]["relatives"]) == (1, 1)
    assert data["total"]["prisoners"] == 4 and data["total"]["relatives"] == 4


def test_roster_sorted_by_ward_then_name(conn):
    r1, _ = seed(conn)
    [gr] = reports.roster(conn, [r1])
    assert [(b["ward"], b["full_name"]) for b in gr["bookings"]] == [
        ("2", "กบ ทดสอบ"), ("2", "เอก ทดสอบ"), ("10", "ไก่ ทดสอบ")]
    assert [b["no"] for b in gr["bookings"]] == [1, 2, 3]
    assert gr["bookings"][2]["relatives"][0]["primary"] is True  # ผู้ประสานงานหลักขึ้นก่อน
    rows = reports.flat_rows(gr)
    assert len(rows) == 4  # 1 แถวต่อญาติ คนไม่มีญาติได้ 1 แถว
    assert rows[0][4:10] == ["", "", "", "", "", ""]
    assert reports.COLUMNS.index("เลขประจำตัวประชาชน") == reports.COLUMNS.index("ชื่อญาติ") + 1
    assert len(rows[0]) == len(reports.COLUMNS)


def test_roster_has_relative_nid_but_no_grade(staff, conn):
    seed(conn)
    html = staff.get("/reports/roster").get_data(as_text=True)
    body = html.split("</form>")[-1]
    assert "ไก่ ทดสอบ" in body and "ยกเลิก" not in body
    assert "ชั้นดี" not in html
    assert "เลขประจำตัวประชาชน" in body and NID_TEXT in body


def test_summary_page_both_roles(staff, conn):
    seed(conn)
    html = staff.get("/reports/").get_data(as_text=True)
    assert "รวมทุกรอบ" in html and "ที่ว่าง" in html


def test_admin_sees_reports(admin):
    assert admin.get("/reports/").status_code == 200
    assert admin.get("/reports/roster").status_code == 200


def test_login_required(client):
    assert client.get("/reports/").status_code == 302


def test_bad_round_param(staff):
    assert staff.get("/reports/roster?round=x").status_code == 400
