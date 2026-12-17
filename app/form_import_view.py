"""นำเข้าการจองจาก Google Form: อัปโหลด → ตรวจทีละแถว (เลือกผู้ต้องขังเมื่อชื่อซ้ำ) → ยืนยัน

ผู้ดูแลและเจ้าหน้าที่รับจองใช้ได้ · ไฟล์ที่อัปโหลดไม่ถูกบันทึกลงดิสก์ เก็บเฉพาะค่าที่อ่านได้ไว้ชั่วคราว
(โฟลเดอร์ instance) จนยืนยัน/ยกเลิก หรือครบ 24 ชั่วโมง · สำรองฐานข้อมูลก่อนนำเข้าทุกครั้ง
"""
from __future__ import annotations

import io
import json
import secrets
import time
from datetime import datetime
from pathlib import Path

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, send_file, url_for
from openpyxl import Workbook
from openpyxl.styles import Font

from . import audit, backup, form_import
from .auth import role_required
from .db import get_db

bp = Blueprint("form_import", __name__, url_prefix="/form-import")
PENDING_MAX_AGE = 24 * 3600
ORDER = {"choose": 0, "problem": 1, "ok": 2, "done": 3}
STATUS = {"ok": "พร้อมนำเข้า", "choose": "ต้องเลือกผู้ต้องขัง", "problem": "มีปัญหา (ข้าม)", "done": "นำเข้าไปแล้ว"}


def _dir() -> Path:
    d = Path(current_app.config.get("IMPORT_DIR") or Path(current_app.config["DATABASE"]).parent / "imports_pending")
    d = d / "form"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _path(token: str) -> Path:
    if not token or not token.replace("-", "").replace("_", "").isalnum():
        abort(400, "รายการนำเข้าไม่ถูกต้อง")
    return _dir() / f"{token}.json"


def _cleanup() -> None:
    now = time.time()
    for f in _dir().glob("*.json"):
        if now - f.stat().st_mtime > PENDING_MAX_AGE:
            f.unlink(missing_ok=True)


def _load(token: str) -> dict:
    p = _path(token)
    if not p.is_file():
        abort(400, "ไม่พบรายการรอยืนยัน (อาจยืนยันหรือยกเลิกไปแล้ว) กรุณาอัปโหลดใหม่")
    d = json.loads(p.read_text(encoding="utf-8"))
    if d["user_id"] != g.user["id"]:
        abort(403)
    return d


def _picks() -> dict[int, int]:
    out = {}
    for k, v in request.form.items():
        if k.startswith("pick_") and v:
            try:
                out[int(k[5:])] = int(v)
            except ValueError:
                abort(400, "ตัวเลือกไม่ถูกต้อง")
    return out


def _render_preview(token: str, d: dict, picks: dict[int, int]):
    items = form_import.plan(get_db(), current_app.config["SETTINGS"], d["rows"], picks)
    items.sort(key=lambda it: (ORDER[it.status], it.row))
    return render_template("form_import_preview.html", token=token, filename=d["filename"], items=items,
                           c=form_import.counts(items), picks=picks, status=STATUS)


@bp.route("/")
@role_required("admin", "staff")
def index():
    rows = get_db().execute(
        "SELECT a.at, a.detail, u.display_name FROM audit_log a LEFT JOIN users u ON u.id = a.user_id "
        "WHERE a.action = 'form_import' ORDER BY a.id DESC LIMIT 20").fetchall()
    history = [{**dict(r), "d": json.loads(r["detail"] or "{}")} for r in rows]
    return render_template("form_import.html", history=history)


@bp.route("/preview", methods=["POST"])
@role_required("admin", "staff")
def preview():
    f = request.files.get("file")
    if f is None or not f.filename:
        flash("กรุณาเลือกไฟล์คำตอบ (.xlsx)", "error")
        return redirect(url_for(".index"))
    filename = Path(f.filename).name
    if not filename.lower().endswith(".xlsx"):
        flash("รองรับเฉพาะไฟล์ .xlsx (ใน Google Sheet: ไฟล์ → ดาวน์โหลด → Microsoft Excel)", "error")
        return redirect(url_for(".index"))
    try:
        rows = form_import.parse(f.read())
    except form_import.FormFileError as e:
        flash(f"นำเข้าไม่ได้: {e}", "error")
        return redirect(url_for(".index"))
    _cleanup()
    token = secrets.token_urlsafe(16)
    d = {"user_id": g.user["id"], "filename": filename, "rows": rows}
    _path(token).write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return _render_preview(token, d, {})


@bp.route("/review", methods=["POST"])
@role_required("admin", "staff")
def review():
    token = request.form.get("token", "")
    return _render_preview(token, _load(token), _picks())


@bp.route("/confirm", methods=["POST"])
@role_required("admin", "staff")
def confirm():
    token = request.form.get("token", "")
    d = _load(token)
    from .import_view import backup_dir
    backup.make_backup(current_app.config["DATABASE"], backup_dir(), "before-form-import")
    res = form_import.apply(get_db(), current_app.config["SETTINGS"], d["rows"], _picks(),
                            user_id=g.user["id"], filename=d["filename"])
    _path(token).unlink(missing_ok=True)
    return render_template("form_import_done.html", res=res, filename=d["filename"])


@bp.route("/cancel", methods=["POST"])
@role_required("admin", "staff")
def cancel():
    token = request.form.get("token", "")
    _load(token)
    _path(token).unlink(missing_ok=True)
    flash("ยกเลิกการนำเข้าแล้ว ไม่มีข้อมูลเปลี่ยน", "info")
    return redirect(url_for(".index"))


@bp.route("/problems.xlsx", methods=["POST"])
@role_required("admin", "staff")
def problems_excel():
    """รายการที่นำเข้าไม่ได้ สำหรับโทรแจ้งญาติ (บันทึกประวัติการส่งออก)"""
    token = request.form.get("token", "")
    d = _load(token)
    items = form_import.plan(get_db(), current_app.config["SETTINGS"], d["rows"], _picks())
    bad = [it for it in items if it.status in ("problem", "choose")]
    by_row = {r["row"]: r for r in d["rows"]}
    wb = Workbook()
    ws = wb.active
    ws.title = "นำเข้าไม่ได้"
    ws.append(["แถวในไฟล์", "ประทับเวลา", "ชื่อผู้ต้องขัง (ที่กรอก)", "แดน", "วัน/รอบที่ขอ", "ผู้ขออนุญาต",
               "เบอร์โทร", "เหตุผล"])
    for c in ws[1]:
        c.font = Font(bold=True)
    for it in bad:
        r = by_row[it.row]
        p0 = r["persons"][0] if r["persons"] else {}
        ws.append([it.row, r["ts"], it.prisoner, it.ward_text, it.when_text, p0.get("name", ""),
                   p0.get("phone", ""), "; ".join(it.problems or it.warnings)])
    for col, w in zip("ABCDEFGH", (9, 20, 26, 7, 40, 26, 14, 60)):
        ws.column_dimensions[col].width = w
    for row in ws.iter_rows(min_row=2):
        for c in row:
            if isinstance(c.value, str) and c.value.startswith("="):
                c.data_type = "s"
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    audit.record(get_db(), g.user["id"], "form_import_problems_export", "booking", None,
                 filename=d["filename"], rows=[it.row for it in bad])
    return send_file(buf, as_attachment=True, download_name=f"นำเข้าไม่ได้-{datetime.now():%Y%m%d-%H%M}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
