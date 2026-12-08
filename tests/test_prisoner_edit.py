"""หน้าจอ 2 แก้ไขผู้ต้องขัง และ 2.1 คืนค่าจาก Excel"""
import json

from conftest import OPEN_TYPE, OTHER_TYPE, add_prisoner, csrf

C1 = "9900000001"


def _post(client, url, **data):
    return client.post(url, data={"csrf_token": csrf(client, "/"), **data})


def locks(conn, pid):
    return {r[0] for r in conn.execute("SELECT field FROM prisoner_locks WHERE prisoner_id = ?", (pid,))}


def test_page_shows_excel_compare_and_history(staff, conn):
    pid = add_prisoner(conn, C1)
    html = staff.get(f"/prisoners/{pid}").get_data(as_text=True)
    assert "เทียบกับค่าใน Excel" in html and "ตรงกับ Excel" in html and "ประวัติ" in html
    assert 'name="full_name"' not in html and 'name="grade"' in html  # เจ้าหน้าที่แก้ชื่อไม่ได้
    assert staff.get("/prisoners/99999").status_code == 404


def test_staff_edits_grade_and_ward_locks(staff, conn):
    pid = add_prisoner(conn, C1, grade="ชั้นดี")
    r = _post(staff, f"/prisoners/{pid}", grade="ชั้นเยี่ยม", ward="3", reason="ทดสอบ")
    assert r.status_code == 302
    row = conn.execute("SELECT grade, ward FROM prisoners WHERE id = ?", (pid,)).fetchone()
    assert tuple(row) == ("ชั้นเยี่ยม", "3")
    assert locks(conn, pid) == {"grade", "ward"}
    a = conn.execute("SELECT detail FROM audit_log WHERE action = 'prisoner_edit' AND detail LIKE '%grade%'").fetchone()
    assert json.loads(a[0]) == {"field": "grade", "old": "ชั้นดี", "new": "ชั้นเยี่ยม", "reason": "ทดสอบ"}
    html = staff.get(f"/prisoners/{pid}").get_data(as_text=True)
    assert "แก้มือ (ล็อก)" in html and "ต่างจาก Excel" in html and "เหตุผล: ทดสอบ" in html


def test_staff_cannot_edit_name_or_type(staff, conn):
    pid = add_prisoner(conn, C1)
    assert _post(staff, f"/prisoners/{pid}", full_name="ชื่อใหม่ ทดสอบ").status_code == 403
    assert _post(staff, f"/prisoners/{pid}", ptype=OTHER_TYPE).status_code == 403
    assert conn.execute("SELECT full_name FROM prisoners").fetchone()[0] == "สมชาย ใจดี"


def test_admin_edits_all_and_edit_back_unlocks(admin, conn):
    pid = add_prisoner(conn, C1)
    _post(admin, f"/prisoners/{pid}", full_name="สมชาย  ใจงาม", ptype=OTHER_TYPE, grade="ชั้นดี", ward="")
    assert tuple(conn.execute("SELECT full_name, ptype FROM prisoners").fetchone()) == ("สมชาย ใจงาม", OTHER_TYPE)
    assert locks(conn, pid) == {"full_name", "ptype"}
    _post(admin, f"/prisoners/{pid}", full_name="สมชาย ใจดี", ptype=OTHER_TYPE, grade="ชั้นดี", ward="")
    assert locks(conn, pid) == {"ptype"}


def test_invalid_values_rejected(admin, conn):
    pid = add_prisoner(conn, C1)
    for data in ({"grade": "ชั้นปลอม"}, {"ward": "1"}, {"full_name": "  "}, {"ptype": "ไม่มี"}):
        _post(admin, f"/prisoners/{pid}", **data)
    assert tuple(conn.execute("SELECT full_name, ptype, grade, ward FROM prisoners").fetchone()) == (
        "สมชาย ใจดี", OPEN_TYPE, "ชั้นดี", None)
    assert not locks(conn, pid)


def test_restore_requires_reason_and_confirm(staff, conn):
    pid = add_prisoner(conn, C1, grade="ชั้นดี")
    _post(staff, f"/prisoners/{pid}", grade="ชั้นเยี่ยม", ward="")
    url = f"/prisoners/{pid}/restore?field=grade"
    assert "ยืนยันคืนค่าจาก Excel" in staff.get(url).get_data(as_text=True)
    assert "ต้องระบุเหตุผล" in _post(staff, url, confirm="yes").get_data(as_text=True)
    assert "ต้องติ๊กยืนยัน" in _post(staff, url, reason="ผิด").get_data(as_text=True)
    assert conn.execute("SELECT grade FROM prisoners").fetchone()[0] == "ชั้นเยี่ยม"

    assert _post(staff, url, reason="กรอกผิด", confirm="yes").status_code == 302
    assert conn.execute("SELECT grade FROM prisoners").fetchone()[0] == "ชั้นดี"
    assert locks(conn, pid) == set()
    d = json.loads(conn.execute("SELECT detail FROM audit_log WHERE action = 'prisoner_restore'").fetchone()[0])
    assert d == {"field": "grade", "old": "ชั้นเยี่ยม", "new": "ชั้นดี", "reason": "กรอกผิด"}


def test_staff_cannot_restore_name(staff, conn):
    pid = add_prisoner(conn, C1)
    assert staff.get(f"/prisoners/{pid}/restore?field=full_name").status_code == 403
    assert staff.get(f"/prisoners/{pid}/restore?field=ward").status_code == 400


def test_restore_needs_excel_values(admin, conn):
    pid = add_prisoner(conn, C1, excel=False)
    assert admin.get(f"/prisoners/{pid}/restore?field=grade").status_code == 400


def test_search_links_to_edit(staff, conn):
    pid = add_prisoner(conn, C1)
    assert f"/prisoners/{pid}" in staff.get("/?q=" + C1).get_data(as_text=True)
