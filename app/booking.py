"""หน้าจอ 3 รับจองและแก้ไข · หน้าจอ 5 ยกเลิกการจอง"""
from __future__ import annotations

import json
import sqlite3

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, url_for

from . import audit, eligibility, relatives
from .db import get_db
from .prisoners import apply_fields
from .rounds import list_rounds
from .search import check_one

bp = Blueprint("booking", __name__, url_prefix="/bookings")

ACTION_LABELS = {"booking_create": "รับจอง", "booking_update": "แก้ไขการจอง", "booking_cancel": "ยกเลิกการจอง",
                 "relative_add": "เพิ่มญาติ", "relative_update": "แก้ไขญาติ", "relative_delete": "ลบญาติ",
                 "relative_primary": "เปลี่ยนผู้ประสานงานหลัก"}
FIELD_LABELS = {"round": "รอบ", "channel": "ช่องทางรับเรื่อง", "ward": "แดน"}


class BookingError(ValueError):
    pass


def round_text(r) -> str:
    return eligibility.booking_text(dict(r))


def _check_round(conn, round_id, exclude_booking: int | None = None):
    """ตรวจว่ารอบรับจองได้ ต้องเรียกภายใน BEGIN IMMEDIATE เพื่อกันจองชนกันเกินโควตา"""
    try:
        round_id = int(round_id)
    except (TypeError, ValueError):
        raise BookingError("กรุณาเลือกรอบ") from None
    r = conn.execute("SELECT * FROM rounds WHERE id = ?", (round_id,)).fetchone()
    if r is None:
        raise BookingError("ไม่พบรอบที่เลือก")
    if not r["active"]:
        raise BookingError(f"{round_text(r)} ปิดรับจองแล้ว กรุณาเลือกรอบอื่น")
    booked = conn.execute("SELECT count(*) FROM bookings WHERE round_id = ? AND status = 'active' AND id IS NOT ?",
                          (round_id, exclude_booking)).fetchone()[0]
    if booked >= r["quota"]:
        raise BookingError(f"{round_text(r)} เต็มแล้ว (จองแล้ว {booked}/{r['quota']} คน) กรุณาเลือกรอบอื่น")
    return r


def _check_common(s, channel: str, ward: str) -> None:
    if channel not in s.channels:
        raise BookingError("กรุณาเลือกช่องทางรับเรื่อง")
    if ward not in s.wards:
        raise BookingError("กรุณาเลือกแดน")


def create_in_tx(conn, s, pid: int, round_id, channel: str, ward: str, *, user_id: int, **audit_extra) -> int:
    """รับจอง 1 ราย (ต้องอยู่ในธุรกรรม BEGIN IMMEDIATE ของผู้เรียก) ใช้ร่วมกับการนำเข้าจาก Google Form"""
    row = check_one(conn, s, pid)
    if row is None:
        raise LookupError
    if not row["elig"].can_book:
        raise BookingError("จองไม่ได้: " + "; ".join(row["elig"].reasons))
    _check_common(s, channel, ward)
    r = _check_round(conn, round_id)
    apply_fields(conn, s, pid, {"ward": ward}, user_id=user_id, reason="กำหนดแดนตอนรับจอง")
    bid = conn.execute("INSERT INTO bookings(prisoner_id, round_id, channel, created_by, updated_by) "
                       "VALUES (?, ?, ?, ?, ?)", (pid, r["id"], channel, user_id, user_id)).lastrowid
    audit.record(conn, user_id, "booking_create", "booking", bid, prisoner_id=pid, round=round_text(r),
                 channel=channel, ward=ward, **audit_extra)
    return bid


def create(conn, s, pid: int, round_id, channel: str, ward: str, *, user_id: int) -> int:
    conn.execute("BEGIN IMMEDIATE")
    try:
        bid = create_in_tx(conn, s, pid, round_id, channel, ward, user_id=user_id)
        conn.execute("COMMIT")
    except sqlite3.IntegrityError:
        conn.execute("ROLLBACK")
        raise BookingError("ผู้ต้องขังนี้มีการจองอยู่แล้ว (จองได้ 1 ครั้งต่อผู้ต้องขัง)") from None
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return bid


def load(conn, bid: int) -> dict | None:
    r = conn.execute(
        "SELECT b.*, p.code, p.full_name, p.ptype, p.grade, p.ward, r.label, r.visit_date, r.start_time, "
        "r.end_time, r.active AS round_active, uc.display_name AS created_name, ux.display_name AS cancelled_name "
        "FROM bookings b JOIN prisoners p ON p.id = b.prisoner_id JOIN rounds r ON r.id = b.round_id "
        "LEFT JOIN users uc ON uc.id = b.created_by LEFT JOIN users ux ON ux.id = b.cancelled_by WHERE b.id = ?",
        (bid,)).fetchone()
    return dict(r) if r else None


def _active(conn, bid: int) -> dict:
    b = load(conn, bid)
    if b is None:
        raise LookupError
    if b["status"] != "active":
        raise BookingError("การจองนี้ถูกยกเลิกแล้ว แก้ไขไม่ได้")
    return b


def update(conn, s, bid: int, round_id, channel: str, ward: str, *, user_id: int) -> dict:
    conn.execute("BEGIN IMMEDIATE")
    try:
        b = _active(conn, bid)
        _check_common(s, channel, ward)
        changed = {}
        if str(round_id) != str(b["round_id"]):
            r = _check_round(conn, round_id, exclude_booking=bid)
            changed["round"] = (round_text(b), round_text(r))
            round_id = r["id"]
        else:
            round_id = b["round_id"]
        if channel != b["channel"]:
            changed["channel"] = (b["channel"], channel)
        if apply_fields(conn, s, b["prisoner_id"], {"ward": ward}, user_id=user_id, reason="แก้ไขการจอง"):
            changed["ward"] = (b["ward"], ward)
        if changed:
            conn.execute("UPDATE bookings SET round_id = ?, channel = ?, updated_at = datetime('now'), "
                         "updated_by = ? WHERE id = ?", (round_id, channel, user_id, bid))
            audit.record(conn, user_id, "booking_update", "booking", bid, prisoner_id=b["prisoner_id"],
                         changes={k: {"old": o, "new": n} for k, (o, n) in changed.items()})
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return changed


def cancel(conn, s, bid: int, reason: str, note: str, *, user_id: int) -> None:
    note = (note or "").strip()
    if reason not in s.cancel_reasons:
        raise BookingError("กรุณาเลือกเหตุผลการยกเลิก")
    if reason == s.note_required_reason and not note:
        raise BookingError(f"เลือกเหตุผล “{reason}” ต้องกรอกหมายเหตุ")
    conn.execute("BEGIN IMMEDIATE")
    try:
        b = _active(conn, bid)
        conn.execute("UPDATE bookings SET status = 'cancelled', cancelled_at = datetime('now'), cancelled_by = ?, "
                     "cancel_reason = ?, cancel_note = ?, updated_at = datetime('now'), updated_by = ? WHERE id = ?",
                     (user_id, reason, note or None, user_id, bid))
        audit.record(conn, user_id, "booking_cancel", "booking", bid, prisoner_id=b["prisoner_id"],
                     reason=reason, note=note or None)
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def history(conn, bid: int) -> list[dict]:
    out = []
    for r in conn.execute("SELECT a.at, a.action, a.detail, u.display_name FROM audit_log a "
                          "LEFT JOIN users u ON u.id = a.user_id WHERE a.entity = 'booking' AND a.entity_id = ? "
                          "ORDER BY a.id DESC LIMIT 200", (str(bid),)):
        d = dict(r)
        d["detail"] = json.loads(d["detail"]) if d["detail"] else {}
        d["label"] = ACTION_LABELS.get(d["action"], d["action"])
        out.append(d)
    return out


def round_options(conn, current: int | None = None) -> list[dict]:
    out = []
    for r in list_rounds(conn):
        d = dict(r)
        d["text"] = round_text(r)
        free = d["quota"] - d["booked"]
        d["selectable"] = d["id"] == current or (d["active"] and free > 0)
        if not d["active"]:
            d["state"] = "ปิดรับจอง"
        elif free <= 0:
            d["state"] = f"เต็ม ({d['booked']}/{d['quota']})"
        else:
            d["state"] = f"ว่าง {free}/{d['quota']}"
        out.append(d)
    return out


# ---------- หน้าจอ ----------
def _form():
    f = request.form
    return f.get("round_id", ""), f.get("channel", ""), f.get("ward", "")


@bp.route("/new/<int:pid>", methods=["GET", "POST"])
def new(pid: int):
    s = current_app.config["SETTINGS"]
    conn = get_db()
    row = check_one(conn, s, pid)
    if row is None:
        abort(404)
    if row["booking_id"]:
        flash("ผู้ต้องขังนี้จองแล้ว (จองได้ 1 ครั้งต่อผู้ต้องขัง)", "warning")
        return redirect(url_for(".detail", bid=row["booking_id"]))
    error = None
    form = {"round_id": "", "channel": "", "ward": row["ward"] or ""}
    if request.method == "POST":
        form = dict(zip(("round_id", "channel", "ward"), _form()))
        try:
            bid = create(conn, s, pid, *_form(), user_id=g.user["id"])
        except BookingError as e:
            error = str(e)
        else:
            flash("รับจองแล้ว — เพิ่มรายชื่อญาติได้ด้านล่าง", "info")
            return redirect(url_for(".detail", bid=bid))
    return render_template("booking_form.html", p=row, s=s, rounds=round_options(conn), form=form, error=error,
                           grade_label=eligibility.grade_label), (400 if error else 200)


@bp.route("/<int:bid>")
def detail(bid: int):
    s = current_app.config["SETTINGS"]
    conn = get_db()
    b = load(conn, bid)
    if b is None:
        abort(404)
    return render_template("booking_detail.html", b=b, s=s, rounds=round_options(conn, b["round_id"]),
                           rels=relatives.list_for(conn, bid), history=history(conn, bid),
                           field_labels=FIELD_LABELS, grade_label=eligibility.grade_label,
                           round_text=round_text(b))


@bp.route("/<int:bid>/edit", methods=["POST"])
def edit(bid: int):
    s = current_app.config["SETTINGS"]
    try:
        changed = update(get_db(), s, bid, *_form(), user_id=g.user["id"])
    except LookupError:
        abort(404)
    except BookingError as e:
        flash(str(e), "error")
    else:
        flash(("บันทึกแล้ว: " + ", ".join(FIELD_LABELS[k] for k in changed)) if changed else "ไม่มีค่าที่เปลี่ยน",
              "info")
    return redirect(url_for(".detail", bid=bid))


@bp.route("/<int:bid>/cancel", methods=["GET", "POST"])
def cancel_view(bid: int):
    s = current_app.config["SETTINGS"]
    conn = get_db()
    b = load(conn, bid)
    if b is None:
        abort(404)
    if b["status"] != "active":
        flash("การจองนี้ถูกยกเลิกแล้ว", "warning")
        return redirect(url_for(".detail", bid=bid))
    error = None
    reason, note = request.form.get("reason", ""), request.form.get("note", "")
    if request.method == "POST":
        try:
            cancel(conn, s, bid, reason, note, user_id=g.user["id"])
        except BookingError as e:
            error = str(e)
        else:
            flash("ยกเลิกการจองแล้ว", "info")
            return redirect(url_for(".detail", bid=bid))
    return render_template("booking_cancel.html", b=b, s=s, error=error, reason=reason, note=note,
                           round_text=round_text(b)), (400 if error else 200)
