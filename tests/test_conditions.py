"""หน้าจอ 13 เงื่อนไขการเยี่ยม"""
from conftest import csrf

from app import conditions


def test_save_and_audit(conn):
    assert conditions.get(conn)["body"] == ""
    assert conditions.save(conn, "ข้อ 1 ทดสอบ\r\nข้อ 2 ทดสอบ", user_id=1) is True
    assert conditions.get(conn)["body"] == "ข้อ 1 ทดสอบ\nข้อ 2 ทดสอบ"
    assert conditions.save(conn, "ข้อ 1 ทดสอบ\nข้อ 2 ทดสอบ", user_id=1) is False
    assert conn.execute("SELECT count(*) FROM audit_log WHERE action = 'conditions_update'").fetchone()[0] == 1


def test_staff_reads_only(staff):
    assert "ยังไม่มีเงื่อนไขการเยี่ยม" in staff.get("/conditions/").get_data(as_text=True)
    assert staff.get("/conditions/?edit=1").status_code == 403
    token = csrf(staff, "/conditions/")
    assert staff.post("/conditions/", data={"csrf_token": token, "body": "x"}).status_code == 403


def test_admin_edits(admin):
    token = csrf(admin, "/conditions/?edit=1")
    r = admin.post("/conditions/", data={"csrf_token": token, "body": "ข้อความทดสอบ"}, follow_redirects=True)
    assert "บันทึกเงื่อนไขการเยี่ยมแล้ว" in r.get_data(as_text=True) and "ข้อความทดสอบ" in r.get_data(as_text=True)
    r = admin.post("/conditions/", data={"csrf_token": token, "body": "ก" * (conditions.MAX_LEN + 1)})
    assert r.status_code == 400
