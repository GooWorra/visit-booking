"""หน้าจอ 1: ค้นหาและตรวจสิทธิ"""
from __future__ import annotations

from flask import Blueprint, current_app, render_template, request

from . import eligibility
from .db import get_db

bp = Blueprint("search", __name__)
PAGE_SIZE = 50

_SQL = """
SELECT p.id, p.code, p.full_name, p.ptype, p.grade, p.ward, p.pending_review,
       b.id AS booking_id, r.label, r.visit_date, r.start_time, r.end_time,
       EXISTS (SELECT 1 FROM bookings c WHERE c.prisoner_id = p.id AND c.status = 'cancelled'
               AND c.cancel_reason = :discipline) AS discipline_cancelled
FROM prisoners p
LEFT JOIN bookings b ON b.prisoner_id = p.id AND b.status = 'active'
LEFT JOIN rounds r ON r.id = b.round_id
{where}
ORDER BY p.full_name, p.code
"""


def _where(q: str) -> tuple[str, dict]:
    q = " ".join(q.split())
    if not q:
        return "", {}
    if q.isdigit():
        return "WHERE p.code LIKE :code", {"code": f"%{q}%"}
    terms = q.split(" ")
    parts = [f"p.full_name LIKE :t{i}" for i in range(len(terms))]
    params = {f"t{i}": f"%{t}%" for i, t in enumerate(terms)}
    return "WHERE " + " AND ".join(parts), params


def search(conn, settings, q: str, status: str = "") -> list[dict]:
    where, params = _where(q)
    return _run(conn, settings, where, params, status)


def check_one(conn, settings, pid: int) -> dict | None:
    """ผู้ต้องขังหนึ่งคนพร้อมผลตรวจสิทธิ (ใช้ตอนรับจอง)"""
    rows = _run(conn, settings, "WHERE p.id = :pid", {"pid": pid})
    return rows[0] if rows else None


def _run(conn, settings, where: str, params: dict, status: str = "") -> list[dict]:
    params["discipline"] = settings.discipline_reason
    out = []
    for r in conn.execute(_SQL.format(where=where), params):
        row = dict(r)
        booking = row if row["booking_id"] else None
        row["elig"] = eligibility.check(
            settings, row["ptype"], row["grade"], active_booking=booking,
            discipline_cancelled=bool(row["discipline_cancelled"]),
            pending_review=bool(row["pending_review"]), ward=row["ward"])
        row["grade_label"] = eligibility.grade_label(row["grade"])
        if status and row["elig"].status != status:
            continue
        out.append(row)
    return out


@bp.route("/")
def index():
    s = current_app.config["SETTINGS"]
    q = request.args.get("q", "").strip()
    status = request.args.get("status", "")
    if status not in eligibility.STATUS_LABELS:
        status = ""
    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        page = 1
    rows = search(get_db(), s, q, status)
    total = len(rows)
    pages = max(1, -(-total // PAGE_SIZE))
    page = min(page, pages)
    shown = rows[(page - 1) * PAGE_SIZE: page * PAGE_SIZE]
    # แผงรายละเอียดด้านขวา (แบบหน้า 1): ผู้ที่เลือก (?sel=) หรือคนแรกเมื่อมีคำค้น
    try:
        sel_id = int(request.args.get("sel", 0))
    except ValueError:
        sel_id = 0
    selected = next((r for r in shown if r["id"] == sel_id), None) or (shown[0] if q and shown else None)
    open_rounds = []
    if selected and selected["elig"].can_book:
        from .booking import round_options  # หลีกเลี่ยง import วน (booking ใช้ search)
        open_rounds = [r for r in round_options(get_db()) if r["selectable"]][:4]
    return render_template("search.html", q=q, status=status, rows=shown, selected=selected,
                           open_rounds=open_rounds, total=total, page=page, pages=pages, settings=s)
