"""หน้าจอ 11 ตั้งค่าวันและรอบ (ผู้ดูแลเท่านั้น) รวมกำหนดแดนให้หลายคนพร้อมกัน"""
from __future__ import annotations

from datetime import date

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, url_for

from . import eligibility, rounds
from .auth import role_required
from .db import get_db
from .prisoners import apply_fields
from .search import search

bp = Blueprint("rounds", __name__, url_prefix="/settings/rounds")
BULK_STATUSES = (eligibility.OPEN, eligibility.BOOKED)  # แดนกรอกเฉพาะคนที่เปิดรับจองได้/จองแล้ว
BULK_LIMIT = 500


@bp.before_request
@role_required("admin")
def _admin_only():
    return None


def bulk_set_ward(conn, s, pids: list[int], ward: str, *, user_id: int, reason: str = "") -> int:
    if ward not in s.wards:
        raise rounds.RoundError("กรุณาเลือกแดน")
    if not pids:
        raise rounds.RoundError("ยังไม่ได้เลือกผู้ต้องขัง")
    allowed = {r["id"] for r in search(conn, s, "") if r["elig"].status in BULK_STATUSES}
    bad = [p for p in pids if p not in allowed]
    if bad:
        raise rounds.RoundError("กำหนดแดนได้เฉพาะผู้ที่เปิดรับจองได้หรือจองแล้ว")
    n = 0
    conn.execute("BEGIN IMMEDIATE")
    try:
        for pid in pids:
            if apply_fields(conn, s, pid, {"ward": ward}, user_id=user_id,
                            reason=reason or "กำหนดแดนแบบกลุ่ม"):
                n += 1
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return n


@bp.route("/")
def index():
    s = current_app.config["SETTINGS"]
    rows = []
    for r in rounds.list_rounds(get_db()):
        d = dict(r)
        d["text"] = eligibility.booking_text(d)
        rows.append(d)
    return render_template("rounds.html", rows=rows, s=s)


@bp.route("/add", methods=["POST"])
def add():
    try:
        rounds.add_round(get_db(), rounds.clean(request.form), user_id=g.user["id"])
    except rounds.RoundError as e:
        flash(str(e), "error")
    else:
        flash("เพิ่มรอบแล้ว", "info")
    return redirect(url_for(".index"))


@bp.route("/add-range", methods=["POST"])
def add_range():
    s = current_app.config["SETTINGS"]
    try:
        start = date.fromisoformat(request.form.get("start_date", ""))
        end = date.fromisoformat(request.form.get("end_date", ""))
        quota = int(request.form.get("quota") or 0)
        if quota < 1:
            raise rounds.RoundError("โควตาต้องเป็นจำนวนเต็มตั้งแต่ 1 ขึ้นไป")
        made, skipped = rounds.add_range(get_db(), s, start, end, quota, user_id=g.user["id"])
    except ValueError as e:
        flash(str(e) if isinstance(e, rounds.RoundError) else "วันที่หรือโควตาไม่ถูกต้อง", "error")
    else:
        flash(f"สร้างรอบใหม่ {made} รอบ" + (f" · ข้าม {skipped} รอบที่มีอยู่แล้วหรือเวลาซ้อน" if skipped else ""),
              "info")
    return redirect(url_for(".index"))


@bp.route("/<int:rid>", methods=["GET", "POST"])
def edit(rid: int):
    conn = get_db()
    row = next((dict(r) for r in rounds.list_rounds(conn) if r["id"] == rid), None)
    if row is None:
        abort(404)
    error = None
    if request.method == "POST":
        try:
            d = rounds.clean(request.form)
            changes = rounds.update_round(conn, rid, d, user_id=g.user["id"])
        except rounds.RoundError as e:
            error = str(e)
            row.update({k: request.form.get(k, row[k]) for k in ("visit_date", "label", "start_time", "end_time",
                                                                 "quota")})
        else:
            msg = "บันทึกรอบแล้ว" if changes else "ไม่มีค่าที่เปลี่ยน"
            if changes and row["booked"] and ({"visit_date", "start_time", "end_time"} & changes.keys()):
                msg += f" — มีผู้จองแล้ว {row['booked']} ราย กรุณาแจ้งญาติเรื่องวันเวลาที่เปลี่ยน"
            flash(msg, "info")
            return redirect(url_for(".index"))
    return render_template("round_edit.html", r=row, error=error), (400 if error else 200)


@bp.route("/<int:rid>/toggle", methods=["POST"])
def toggle(rid: int):
    active = request.form.get("active") == "1"
    try:
        booked = rounds.set_active(get_db(), rid, active, user_id=g.user["id"])
    except LookupError:
        abort(404)
    if active:
        flash("เปิดรับจองรอบนี้แล้ว", "info")
    else:
        flash("ปิดรับจองรอบนี้แล้ว" + (f" — การจองเดิม {booked} รายยังคงอยู่" if booked else ""), "warning")
    return redirect(url_for(".index"))


@bp.route("/wards", methods=["GET", "POST"])
def wards():
    s = current_app.config["SETTINGS"]
    conn = get_db()
    if request.method == "POST":
        try:
            pids = [int(x) for x in request.form.getlist("pid")]
            n = bulk_set_ward(conn, s, pids, request.form.get("ward", ""), user_id=g.user["id"],
                              reason=request.form.get("reason", "").strip())
        except ValueError as e:
            flash(str(e) if isinstance(e, rounds.RoundError) else "ข้อมูลไม่ถูกต้อง", "error")
        else:
            flash(f"กำหนดแดน {request.form.get('ward')} แล้ว {n} ราย"
                  + (f" (อีก {len(pids) - n} รายเป็นแดนนี้อยู่แล้ว)" if len(pids) > n else ""), "info")
        return redirect(url_for(".wards", **{k: v for k, v in request.args.items()}))
    q = request.args.get("q", "").strip()
    status = request.args.get("status", "")
    no_ward = request.args.get("no_ward") == "1"
    rows = [r for r in search(conn, s, q, status if status in BULK_STATUSES else "")
            if r["elig"].status in BULK_STATUSES and not (no_ward and r["ward"])]
    return render_template("wards_bulk.html", rows=rows[:BULK_LIMIT], total=len(rows), limit=BULK_LIMIT, q=q,
                           status=status, no_ward=no_ward, s=s, statuses=BULK_STATUSES)
