"""หน้าจอ 6 นำเข้า Excel (ผู้ดูแลเท่านั้น): อัปโหลด → ตัวอย่าง → ยืนยัน, และย้อนกลับไปสำรองล่าสุด

ไฟล์ที่อัปโหลดไม่ถูกบันทึกลงดิสก์ เก็บเฉพาะค่าที่อ่านได้ (รหัส ชื่อ ประเภท ชั้น) ไว้ชั่วคราวจนยืนยัน/ยกเลิก
"""
from __future__ import annotations

import hashlib
import json
import secrets
import time
from pathlib import Path

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, url_for

from . import backup, excel_import
from .auth import role_required
from .db import get_db

bp = Blueprint("imports", __name__, url_prefix="/import")
PREVIEW_LIMIT = 100
PENDING_MAX_AGE = 24 * 3600


def backup_dir() -> Path:
    from .daily_backup import resolve_backup_dir
    return resolve_backup_dir(current_app.config["DATABASE"], current_app.config["SETTINGS"],
                              current_app.config.get("BACKUP_DIR"))


def _pending_dir() -> Path:
    d = Path(current_app.config.get("IMPORT_DIR") or Path(current_app.config["DATABASE"]).parent / "imports_pending")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _pending_path(token: str) -> Path:
    if not token or not token.replace("-", "").replace("_", "").isalnum():
        abort(400, "รายการนำเข้าไม่ถูกต้อง")
    return _pending_dir() / f"{token}.json"


def _cleanup_old() -> None:
    now = time.time()
    for f in _pending_dir().glob("*.json"):
        if now - f.stat().st_mtime > PENDING_MAX_AGE:
            f.unlink(missing_ok=True)


def _load_pending(token: str) -> dict:
    p = _pending_path(token)
    if not p.is_file():
        abort(400, "ไม่พบรายการรอยืนยัน (อาจยืนยันหรือยกเลิกไปแล้ว) กรุณาอัปโหลดใหม่")
    d = json.loads(p.read_text(encoding="utf-8"))
    if d["user_id"] != g.user["id"]:
        abort(403)
    return d


@bp.route("/")
@role_required("admin")
def index():
    conn = get_db()
    batches = conn.execute("SELECT b.*, u.display_name FROM import_batches b LEFT JOIN users u "
                           "ON u.id = b.imported_by ORDER BY b.id DESC LIMIT 20").fetchall()
    return render_template("import.html", batches=batches, target=backup.latest_rollback_target(conn))


@bp.route("/preview", methods=["POST"])
@role_required("admin")
def preview():
    f = request.files.get("file")
    if f is None or not f.filename:
        flash("กรุณาเลือกไฟล์ Excel", "error")
        return redirect(url_for(".index"))
    filename = Path(f.filename).name
    if not filename.lower().endswith(".xlsx"):
        flash("รองรับเฉพาะไฟล์ .xlsx", "error")
        return redirect(url_for(".index"))
    data = f.read()
    try:
        parsed = excel_import.parse(data, current_app.config["SETTINGS"])
    except excel_import.ImportFileError as e:
        flash(f"นำเข้าไม่ได้: {e}", "error")
        return redirect(url_for(".index"))
    sha = hashlib.sha256(data).hexdigest()
    del data
    _cleanup_old()
    token = secrets.token_urlsafe(16)
    _pending_path(token).write_text(json.dumps(
        {"user_id": g.user["id"], "filename": filename, "sha256": sha, "parsed": parsed.to_json()},
        ensure_ascii=False), encoding="utf-8")
    pl = excel_import.plan(get_db(), current_app.config["SETTINGS"], parsed)
    dup = get_db().execute("SELECT imported_at FROM import_batches WHERE file_sha256 = ? AND status = 'applied' "
                           "ORDER BY id DESC LIMIT 1", (sha,)).fetchone()
    return render_template("import_preview.html", token=token, filename=filename, pl=pl, limit=PREVIEW_LIMIT,
                           labels=excel_import.FIELD_LABELS, total=len(parsed.rows), dup=dup)


@bp.route("/confirm", methods=["POST"])
@role_required("admin")
def confirm():
    token = request.form.get("token", "")
    d = _load_pending(token)
    db_path = current_app.config["DATABASE"]
    bk = backup.make_backup(db_path, backup_dir(), "before-import")
    batch, pl = excel_import.apply(get_db(), current_app.config["SETTINGS"],
                                   excel_import.Parsed.from_json(d["parsed"]), user_id=g.user["id"],
                                   filename=d["filename"], sha256=d["sha256"], backup_path=str(bk))
    _pending_path(token).unlink(missing_ok=True)
    c = pl.counts
    flash(f"นำเข้าแล้ว: ใหม่ {c['new']} · อัปเดต {c['updated']} · มีปัญหา (ไม่นำเข้า) {c['problem']} · "
          f"รอตรวจสอบ {c['review']} · ค่าล็อกต่างจาก Excel {c['conflict']} (สำรองไว้แล้วก่อนนำเข้า)", "info")
    return redirect(url_for("conflicts.index") if c["review"] or c["conflict"] or c["problem"] else url_for(".index"))


@bp.route("/cancel", methods=["POST"])
@role_required("admin")
def cancel():
    token = request.form.get("token", "")
    _load_pending(token)
    _pending_path(token).unlink(missing_ok=True)
    flash("ยกเลิกการนำเข้าแล้ว ไม่มีข้อมูลเปลี่ยน", "info")
    return redirect(url_for(".index"))


@bp.route("/rollback", methods=["POST"])
@role_required("admin")
def rollback():
    if request.form.get("confirm") != "yes":
        flash("ต้องติ๊กยืนยันก่อนย้อนกลับ", "error")
        return redirect(url_for(".index"))
    # ปิดการเชื่อมต่อของคำขอนี้ก่อนเขียนทับฐานข้อมูล
    db = g.pop("db", None)
    if db is not None:
        db.close()
    try:
        r = backup.rollback_latest(current_app.config["DATABASE"], backup_dir(), g.user["id"])
    except LookupError as e:
        flash(str(e), "error")
        return redirect(url_for(".index"))
    flash(f"ย้อนกลับการนำเข้าครั้งที่ {r['batch_id']} แล้ว (สถานะก่อนย้อนกลับเก็บไว้ที่ {Path(r['safety']).name})",
          "info")
    return redirect(url_for(".index"))
