"""หน้าจอ 6 นำเข้า Excel + สำรอง/ย้อนกลับผ่านหน้าเว็บ"""
import hashlib
from pathlib import Path

from conftest import OPEN_TYPE, add_prisoner, csrf, make_xlsx, pending_token, upload

C1, C2 = "9900000001", "9900000002"
ROWS = [(C1, "สมชาย ใจดี", OPEN_TYPE, "ชั้นดีมาก"), (C2, "วีระ ศรีสุข", OPEN_TYPE, None), ("12", "ผิด", OPEN_TYPE, "ชั้นดี")]


def test_staff_cannot_import(staff):
    assert staff.get("/import/").status_code == 403
    assert staff.post("/import/preview", data={"csrf_token": csrf(staff, "/")}).status_code == 403


def test_preview_then_confirm(admin, conn, app):
    add_prisoner(conn, C1, grade="ชั้นดี")
    r = upload(admin, make_xlsx(ROWS))
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and "ตัวอย่างก่อนนำเข้า" in html and "มีปัญหา" in html
    assert conn.execute("SELECT count(*) FROM prisoners").fetchone()[0] == 1  # ยังไม่เปลี่ยน
    pending = list((Path(app.config["DATABASE"]).parent / "imports_pending").glob("*.json"))
    assert len(pending) == 1 and "0000000000001" not in pending[0].read_text(encoding="utf-8")

    token = pending_token(r)
    r = admin.post("/import/confirm", data={"csrf_token": csrf(admin, "/import/"), "token": token})
    assert r.status_code == 302
    assert conn.execute("SELECT count(*) FROM prisoners").fetchone()[0] == 2
    b = conn.execute("SELECT * FROM import_batches").fetchone()
    assert (b["count_new"], b["count_updated"], b["count_problem"]) == (1, 1, 1)
    assert Path(b["backup_path"]).is_file()
    assert not pending[0].exists()
    assert conn.execute("SELECT 1 FROM audit_log WHERE action = 'excel_import'").fetchone()
    # ยืนยันซ้ำด้วย token เดิมไม่ได้
    assert admin.post("/import/confirm", data={"csrf_token": csrf(admin, "/import/"), "token": token}).status_code == 400


def test_cancel(admin, conn):
    r = upload(admin, make_xlsx(ROWS))
    r = admin.post("/import/cancel", data={"csrf_token": csrf(admin, "/import/"), "token": pending_token(r)})
    assert r.status_code == 302
    assert conn.execute("SELECT count(*) FROM prisoners").fetchone()[0] == 0


def test_source_file_not_modified(admin, tmp_path):
    f = tmp_path / "fake.xlsx"
    f.write_bytes(make_xlsx(ROWS))
    before = hashlib.sha256(f.read_bytes()).hexdigest()
    r = upload(admin, f.read_bytes())
    admin.post("/import/confirm", data={"csrf_token": csrf(admin, "/import/"), "token": pending_token(r)})
    assert hashlib.sha256(f.read_bytes()).hexdigest() == before


def test_bad_file_rejected(admin, conn):
    r = upload(admin, b"garbage")
    assert r.status_code == 302
    assert "นำเข้าไม่ได้" in admin.get("/import/").get_data(as_text=True)
    r = upload(admin, make_xlsx(ROWS), filename="x.csv")
    assert r.status_code == 302


def test_rollback_restores_and_keeps_history(admin, conn):
    pid = add_prisoner(conn, C1, grade="ชั้นดี")
    r = upload(admin, make_xlsx(ROWS))
    admin.post("/import/confirm", data={"csrf_token": csrf(admin, "/import/"), "token": pending_token(r)})
    assert conn.execute("SELECT count(*) FROM prisoners").fetchone()[0] == 2

    tok = csrf(admin, "/import/")
    assert admin.post("/import/rollback", data={"csrf_token": tok}).status_code == 302  # ไม่ติ๊ก
    assert conn.execute("SELECT count(*) FROM prisoners").fetchone()[0] == 2

    assert admin.post("/import/rollback", data={"csrf_token": tok, "confirm": "yes"}).status_code == 302
    assert conn.execute("SELECT count(*) FROM prisoners").fetchone()[0] == 1
    assert conn.execute("SELECT grade FROM prisoners WHERE id = ?", (pid,)).fetchone()[0] == "ชั้นดี"
    assert conn.execute("SELECT status FROM import_batches").fetchone()[0] == "rolled_back"
    acts = {r[0] for r in conn.execute("SELECT action FROM audit_log")}
    assert {"excel_import", "import_rollback", "prisoner_import_new"} <= acts
    html = admin.get("/import/").get_data(as_text=True)
    assert "ย้อนกลับแล้ว" in html and "ไม่มีการนำเข้าที่ย้อนกลับได้" in html
