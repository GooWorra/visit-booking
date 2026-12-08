"""อ่านไฟล์ / วางแผน / นำเข้า (ไฟล์ Excel ปลอมสร้างด้วยโค้ด ไม่ใช้ไฟล์จริง)"""
import io
import json

import pytest
from openpyxl import Workbook

from app import audit, excel_import as ei
from conftest import OPEN_TYPE, OTHER_TYPE, add_booking, add_prisoner, make_xlsx

C1, C2, C3 = "9900000001", "9900000002", "9900000003"


def test_parse_reads_header_row_3_and_only_allowed_columns(settings):
    data = make_xlsx([(C1, "สมชาย  ใจดี", OPEN_TYPE, "ชั้นดี"), (C2, "วีระ ศรีสุข", OTHER_TYPE, None)])
    p = ei.parse(data, settings)
    assert [(r.row_no, r.code, r.full_name, r.ptype, r.grade) for r in p.rows] == [
        (4, C1, "สมชาย ใจดี", OPEN_TYPE, "ชั้นดี"), (5, C2, "วีระ ศรีสุข", OTHER_TYPE, None)]
    assert p.problems == []
    dumped = json.dumps(p.to_json(), ensure_ascii=False)
    assert "0000000000001" not in dumped and "ปกติ" not in dumped  # เลขบัตร/สถานะปลอมไม่ถูกอ่าน


def test_parse_problem_rows(settings):
    data = make_xlsx([
        ("12345", "ก ข", OPEN_TYPE, "ชั้นดี"),
        (C1, "", OPEN_TYPE, "ชั้นดี"),
        (C2, "ก ข", "ประเภทแปลก", "ชั้นดี"),
        (C3, "ก ข", OPEN_TYPE, "ชั้นแปลก"),
        ("9900000004", "ซ้ำ หนึ่ง", OPEN_TYPE, "ชั้นดี"),
        ("9900000004", "ซ้ำ สอง", OPEN_TYPE, "ชั้นดี"),
        ("9900000005", "ปกติ ดี", OPEN_TYPE, "ชั้นดี"),
    ])
    p = ei.parse(data, settings)
    assert [r.code for r in p.rows] == ["9900000005"]
    msgs = {row: msg for row, _code, msg in p.problems}
    assert "10 หลัก" in msgs[4] and "ชื่อ" in msgs[5] and "ประเภท" in msgs[6] and "ชั้น" in msgs[7]
    assert 8 in msgs and 9 in msgs  # รหัสซ้ำ: ไม่นำเข้าทั้งสองแถว


def test_parse_numeric_code_cell(settings):
    wb = Workbook()
    ws = wb.active
    ws.append(["หัวรายงาน"]); ws.append([])
    ws.append(["รหัสผู้ต้องขัง", "ชื่อ-นามสกุล", "ประเภทผู้ต้องขัง", "ชั้นผู้ต้องขัง"])
    ws.append([9900000009, "ก ข", OPEN_TYPE, "ยังไม่ระบุชั้น"])
    buf = io.BytesIO(); wb.save(buf)
    r = ei.parse(buf.getvalue(), settings).rows[0]
    assert (r.code, r.grade) == ("9900000009", None)


@pytest.mark.parametrize("headers", [["รหัสผู้ต้องขัง", "ชื่อ-นามสกุล"], ["อะไรก็ไม่รู้"]])
def test_parse_bad_header(settings, headers):
    wb = Workbook()
    wb.active.append(headers)
    buf = io.BytesIO(); wb.save(buf)
    with pytest.raises(ei.ImportFileError):
        ei.parse(buf.getvalue(), settings)


def test_parse_not_excel(settings):
    with pytest.raises(ei.ImportFileError):
        ei.parse(b"not an excel file", settings)


def _apply(conn, settings, rows):
    return ei.apply(conn, settings, ei.parse(make_xlsx(rows), settings), user_id=None,
                    filename="fake.xlsx", sha256="x", backup_path=None)


def test_apply_new_update_and_excel_values(conn, settings):
    pid = add_prisoner(conn, C1, grade="ชั้นดี")
    batch, pl = _apply(conn, settings, [(C1, "สมชาย ใจดี", OPEN_TYPE, "ชั้นดีมาก"), (C2, "ใหม่ มาก", OTHER_TYPE, None)])
    assert pl.counts["new"] == 1 and pl.counts["updated"] == 1
    assert conn.execute("SELECT grade FROM prisoners WHERE id = ?", (pid,)).fetchone()[0] == "ชั้นดีมาก"
    new = conn.execute("SELECT p.grade, e.ptype, e.import_batch_id FROM prisoners p JOIN prisoner_excel_values e "
                       "ON e.prisoner_id = p.id WHERE code = ?", (C2,)).fetchone()
    assert tuple(new) == (None, OTHER_TYPE, batch)
    b = conn.execute("SELECT count_new, count_updated FROM import_batches WHERE id = ?", (batch,)).fetchone()
    assert tuple(b) == (1, 1)
    acts = [r[0] for r in conn.execute("SELECT action FROM audit_log")]
    assert {"excel_import", "prisoner_import_new", "prisoner_import_update"} <= set(acts)


def test_locked_value_not_overwritten(conn, settings):
    pid = add_prisoner(conn, C1, grade="ชั้นดี")
    conn.execute("UPDATE prisoners SET grade = 'ชั้นเยี่ยม' WHERE id = ?", (pid,))
    conn.execute("INSERT INTO prisoner_locks(prisoner_id, field) VALUES (?, 'grade')", (pid,))
    _, pl = _apply(conn, settings, [(C1, "สมชาย ใจดี", OPEN_TYPE, "ชั้นกลาง")])
    assert conn.execute("SELECT grade FROM prisoners WHERE id = ?", (pid,)).fetchone()[0] == "ชั้นเยี่ยม"
    assert conn.execute("SELECT grade FROM prisoner_excel_values WHERE prisoner_id = ?", (pid,)).fetchone()[0] == "ชั้นกลาง"
    assert pl.conflicts == [(C1, "สมชาย ใจดี", "grade", "ชั้นเยี่ยม", "ชั้นกลาง")]


def test_missing_and_booked_ineligible_go_to_review(conn, settings):
    gone = add_prisoner(conn, C1)
    booked = add_prisoner(conn, C2, name="วีระ ศรีสุข")
    add_booking(conn, booked)
    _, pl = _apply(conn, settings, [(C2, "วีระ ศรีสุข", OPEN_TYPE, "ชั้นกลาง")])
    assert {r[0] for r in pl.review} == {C1, C2}
    rows = dict(conn.execute("SELECT id, pending_review FROM prisoners").fetchall())
    assert rows[gone] == 1 and rows[booked] == 1
    msgs = [r[0] for r in conn.execute("SELECT message FROM import_issues WHERE kind = 'review' AND prisoner_code = ?", (C2,))]
    assert "ไม่ผ่านเกณฑ์" in msgs[0]
    # นำเข้าซ้ำไม่สร้างรายการซ้ำ
    _apply(conn, settings, [(C2, "วีระ ศรีสุข", OPEN_TYPE, "ชั้นกลาง")])
    assert conn.execute("SELECT count(*) FROM import_issues WHERE kind = 'review' AND prisoner_code = ?",
                        (C1,)).fetchone()[0] == 1


def test_discipline_cancelled_does_not_come_back(conn, settings):
    pid = add_prisoner(conn, C1)
    add_booking(conn, pid, status="cancelled", reason=settings.discipline_reason)
    _apply(conn, settings, [(C1, "สมชาย ใจดี", OPEN_TYPE, "ชั้นดีมาก")])
    rows = conn.execute("SELECT status, cancel_reason FROM bookings WHERE prisoner_id = ?", (pid,)).fetchall()
    assert [tuple(r) for r in rows] == [("cancelled", settings.discipline_reason)]


def test_all_or_nothing(conn, settings, monkeypatch):
    add_prisoner(conn, C1, grade="ชั้นดี")
    real = audit.record

    def boom(c, uid, action, *a, **kw):
        if action == "prisoner_import_update":
            raise RuntimeError("ล้มกลางทาง")
        return real(c, uid, action, *a, **kw)
    monkeypatch.setattr(audit, "record", boom)
    with pytest.raises(RuntimeError):
        _apply(conn, settings, [(C2, "ใหม่ มาก", OPEN_TYPE, "ชั้นดี"), (C1, "สมชาย ใจดี", OPEN_TYPE, "ชั้นกลาง")])
    assert conn.execute("SELECT count(*) FROM prisoners").fetchone()[0] == 1
    assert conn.execute("SELECT grade FROM prisoners").fetchone()[0] == "ชั้นดี"
    assert conn.execute("SELECT count(*) FROM import_batches").fetchone()[0] == 0
    assert not conn.in_transaction


def test_problem_rows_recorded(conn, settings):
    batch, pl = _apply(conn, settings, [("123", "ก ข", OPEN_TYPE, "ชั้นดี"), (C1, "ก ข", OPEN_TYPE, "ชั้นดี")])
    assert pl.counts["problem"] == 1 and pl.counts["new"] == 1
    assert conn.execute("SELECT row_no, prisoner_code FROM import_issues WHERE batch_id = ? AND kind = 'problem'",
                        (batch,)).fetchone()[:] == (4, "123")
