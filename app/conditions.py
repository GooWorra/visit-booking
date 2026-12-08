"""หน้าจอ 13 เงื่อนไขการเยี่ยม — ผู้ดูแลพิมพ์เอง ทุกบทบาทเปิดอ่านได้"""
from __future__ import annotations

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from . import audit
from .db import get_db

bp = Blueprint("conditions", __name__, url_prefix="/conditions")
MAX_LEN = 20000


def get(conn) -> dict:
    r = conn.execute("SELECT c.*, u.display_name FROM visit_conditions c LEFT JOIN users u ON u.id = c.updated_by "
                     "WHERE c.id = 1").fetchone()
    return dict(r) if r else {"body": "", "updated_at": None, "display_name": None}


def save(conn, body: str, *, user_id: int) -> bool:
    body = (body or "").replace("\r\n", "\n").strip()
    if len(body) > MAX_LEN:
        raise ValueError(f"ข้อความยาวเกิน {MAX_LEN:,} ตัวอักษร")
    conn.execute("BEGIN IMMEDIATE")
    try:
        old = conn.execute("SELECT body FROM visit_conditions WHERE id = 1").fetchone()["body"]
        if old == body:
            conn.execute("COMMIT")
            return False
        conn.execute("UPDATE visit_conditions SET body = ?, updated_at = datetime('now'), updated_by = ? WHERE id = 1",
                     (body, user_id))
        audit.record(conn, user_id, "conditions_update", "visit_conditions", 1, old=old, new=body)
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return True


@bp.route("/", methods=["GET", "POST"])
def index():
    conn = get_db()
    editing = request.args.get("edit") == "1" or request.method == "POST"
    if editing and g.user["role"] != "admin":
        abort(403)
    error = None
    if request.method == "POST":
        try:
            changed = save(conn, request.form.get("body", ""), user_id=g.user["id"])
        except ValueError as e:
            error = str(e)
        else:
            flash("บันทึกเงื่อนไขการเยี่ยมแล้ว" if changed else "ไม่มีค่าที่เปลี่ยน", "info")
            return redirect(url_for(".index"))
    c = get(conn)
    if error:
        c["body"] = request.form.get("body", "")
    return render_template("conditions.html", c=c, editing=editing, error=error, max_len=MAX_LEN), \
        (400 if error else 200)
