"""หน้าจอ 7 ตรวจสอบความขัดแย้ง + รอตรวจสอบ"""
from app import conflicts, excel_import as ei
from conftest import OPEN_TYPE, OTHER_TYPE, add_prisoner, csrf, make_xlsx

C1, C2 = "9900000001", "9900000002"


def _lock(conn, pid, field, value):
    conn.execute(f"UPDATE prisoners SET {field} = ? WHERE id = ?", (value, pid))
    conn.execute("INSERT INTO prisoner_locks(prisoner_id, field) VALUES (?, ?)", (pid, field))


def _import(conn, settings, rows):
    ei.apply(conn, settings, ei.parse(make_xlsx(rows), settings), user_id=None, filename="f.xlsx",
             sha256="x", backup_path=None)


def test_conflict_listed_and_keep_manual(conn, settings):
    pid = add_prisoner(conn, C1, grade="ชั้นดี")
    _lock(conn, pid, "grade", "ชั้นเยี่ยม")
    assert [(c["code"], c["current"], c["excel"]) for c in conflicts.list_conflicts(conn)] == [
        (C1, "ชั้นเยี่ยม", "ชั้นดี")]
    conflicts.keep_manual(conn, pid, "grade", None)
    assert conflicts.list_conflicts(conn) == []
    # Excel เปลี่ยนอีก -> กลับมาแสดง
    _import(conn, settings, [(C1, "สมชาย ใจดี", OPEN_TYPE, "ชั้นกลาง")])
    assert [c["excel"] for c in conflicts.list_conflicts(conn)] == ["ชั้นกลาง"]
    assert conn.execute("SELECT 1 FROM audit_log WHERE action = 'conflict_keep_manual'").fetchone()


def test_conflict_with_null_grade(conn):
    pid = add_prisoner(conn, C1, grade=None)
    _lock(conn, pid, "grade", "ชั้นดี")
    assert len(conflicts.list_conflicts(conn)) == 1
    conflicts.keep_manual(conn, pid, "grade", None)
    assert conflicts.list_conflicts(conn) == []


def test_page_and_review_resolve(staff, conn, settings):
    pid = add_prisoner(conn, C1, grade="ชั้นดี")
    _lock(conn, pid, "grade", "ชั้นเยี่ยม")
    add_prisoner(conn, C2, name="วีระ ศรีสุข")
    _import(conn, settings, [(C1, "สมชาย ใจดี", OPEN_TYPE, "ชั้นดี"), ("1", "ผิด", OPEN_TYPE, "ชั้นดี")])
    html = staff.get("/conflicts/").get_data(as_text=True)
    assert "สมชาย ใจดี" in html and "วีระ ศรีสุข" in html and "ไม่พบในไฟล์ Excel" in html
    assert "แถวที่มีปัญหา" in html and "10 หลัก" in html
    assert conflicts.count_open(conn) == 2

    pid2 = conn.execute("SELECT id FROM prisoners WHERE code = ?", (C2,)).fetchone()[0]
    r = staff.post("/conflicts/review", data={"csrf_token": csrf(staff, "/"), "pid": pid2, "note": "ย้ายเรือนจำ"})
    assert r.status_code == 302
    assert conn.execute("SELECT pending_review FROM prisoners WHERE id = ?", (pid2,)).fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM import_issues WHERE kind = 'review' AND resolved_at IS NULL").fetchone()[0] == 0

    r = staff.post("/conflicts/keep", data={"csrf_token": csrf(staff, "/"), "pid": pid, "field": "grade"})
    assert r.status_code == 302 and conflicts.count_open(conn) == 0


def test_staff_cannot_keep_type_conflict(staff, conn):
    pid = add_prisoner(conn, C1)
    _lock(conn, pid, "ptype", OTHER_TYPE)
    assert "ผู้ดูแลเท่านั้น" in staff.get("/conflicts/").get_data(as_text=True)
    r = staff.post("/conflicts/keep", data={"csrf_token": csrf(staff, "/"), "pid": pid, "field": "ptype"})
    assert r.status_code == 403
