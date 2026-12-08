"""หน้าจอ 7 ตรวจสอบความขัดแย้ง (ค่าแก้มือที่ล็อกต่างจาก Excel) รวมรายการรอตรวจสอบ"""
from __future__ import annotations

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from . import audit, eligibility
from .db import get_db
from .excel_import import FIELD_LABELS
from .prisoners import EDITABLE

bp = Blueprint("conflicts", __name__, url_prefix="/conflicts")

_CUR = "CASE l.field WHEN 'full_name' THEN p.full_name WHEN 'ptype' THEN p.ptype ELSE p.grade END"
_XV = "CASE l.field WHEN 'full_name' THEN e.full_name WHEN 'ptype' THEN e.ptype ELSE e.grade END"
CONFLICT_SQL = f"""
SELECT p.id, p.code, p.full_name, l.field, {_CUR} AS current, {_XV} AS excel, l.locked_at
FROM prisoner_locks l
JOIN prisoners p ON p.id = l.prisoner_id
JOIN prisoner_excel_values e ON e.prisoner_id = p.id
WHERE l.field IN ('full_name', 'ptype', 'grade')
  AND {_CUR} IS NOT {_XV}
  AND NOT (l.acked_at IS NOT NULL AND l.ack_excel_value IS {_XV})
ORDER BY p.full_name, p.code, l.field
"""


def list_conflicts(conn) -> list[dict]:
    return [dict(r) for r in conn.execute(CONFLICT_SQL)]


def list_reviews(conn) -> list[dict]:
    out = []
    for r in conn.execute("SELECT id, code, full_name, ptype, grade FROM prisoners WHERE pending_review = 1 "
                          "ORDER BY full_name, code"):
        d = dict(r)
        d["messages"] = [x[0] for x in conn.execute(
            "SELECT message FROM import_issues WHERE prisoner_code = ? AND kind = 'review' "
            "AND resolved_at IS NULL ORDER BY id", (d["code"],))]
        out.append(d)
    return out


def latest_problems(conn) -> tuple[dict | None, list[dict]]:
    b = conn.execute("SELECT * FROM import_batches WHERE status = 'applied' ORDER BY id DESC LIMIT 1").fetchone()
    if b is None:
        return None, []
    rows = conn.execute("SELECT row_no, prisoner_code, message FROM import_issues WHERE batch_id = ? "
                        "AND kind = 'problem' ORDER BY row_no LIMIT 500", (b["id"],))
    return dict(b), [dict(r) for r in rows]


def count_open(conn) -> int:
    n = conn.execute(f"SELECT count(*) FROM ({CONFLICT_SQL})").fetchone()[0]
    return n + conn.execute("SELECT count(*) FROM prisoners WHERE pending_review = 1").fetchone()[0]


def keep_manual(conn, pid: int, field: str, user_id: int) -> None:
    """ยืนยันใช้ค่าแก้มือกับค่า Excel ปัจจุบัน (ถ้า Excel เปลี่ยนอีกจะกลับมาแสดง)"""
    conn.execute("BEGIN IMMEDIATE")
    try:
        r = conn.execute(f"SELECT {_CUR} AS current, {_XV} AS excel FROM prisoner_locks l "
                         "JOIN prisoners p ON p.id = l.prisoner_id JOIN prisoner_excel_values e ON e.prisoner_id = p.id "
                         "WHERE l.prisoner_id = ? AND l.field = ?", (pid, field)).fetchone()
        if r is None:
            raise LookupError
        conn.execute("UPDATE prisoner_locks SET acked_at = datetime('now'), acked_by = ?, ack_excel_value = ? "
                     "WHERE prisoner_id = ? AND field = ?", (user_id, r["excel"], pid, field))
        audit.record(conn, user_id, "conflict_keep_manual", "prisoner", pid, field=field,
                     current=r["current"], excel=r["excel"])
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def resolve_review(conn, pid: int, user_id: int, note: str = "") -> None:
    conn.execute("BEGIN IMMEDIATE")
    try:
        r = conn.execute("SELECT code FROM prisoners WHERE id = ? AND pending_review = 1", (pid,)).fetchone()
        if r is None:
            raise LookupError
        conn.execute("UPDATE prisoners SET pending_review = 0 WHERE id = ?", (pid,))
        conn.execute("UPDATE import_issues SET resolved_at = datetime('now'), resolved_by = ? "
                     "WHERE prisoner_code = ? AND kind = 'review' AND resolved_at IS NULL", (user_id, r["code"]))
        audit.record(conn, user_id, "review_resolved", "prisoner", pid, note=note or None)
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


@bp.route("/")
def index():
    conn = get_db()
    batch, problems = latest_problems(conn)
    return render_template("conflicts.html", conflicts=list_conflicts(conn), reviews=list_reviews(conn),
                           batch=batch, problems=problems, labels=FIELD_LABELS,
                           editable=EDITABLE[g.user["role"]], grade_label=eligibility.grade_label)


@bp.route("/keep", methods=["POST"])
def keep():
    field = request.form.get("field", "")
    if field not in EDITABLE[g.user["role"]]:
        abort(403)
    try:
        keep_manual(get_db(), int(request.form.get("pid", 0)), field, g.user["id"])
    except (LookupError, ValueError):
        abort(404)
    flash("ยืนยันใช้ค่าแก้มือแล้ว", "info")
    return redirect(url_for(".index"))


@bp.route("/review", methods=["POST"])
def review():
    try:
        resolve_review(get_db(), int(request.form.get("pid", 0)), g.user["id"], request.form.get("note", "").strip())
    except (LookupError, ValueError):
        abort(404)
    flash("บันทึกว่าตรวจสอบแล้ว", "info")
    return redirect(url_for(".index"))
