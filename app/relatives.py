"""หน้าจอ 4 เพิ่ม/แก้ไขญาติ (สูงสุดตามไฟล์ตั้งค่า, ผู้ประสานงานหลักได้คนเดียว)"""
from __future__ import annotations

import functools
import json
import re
import sqlite3
from pathlib import Path

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, url_for

from . import audit
from .db import get_db

bp = Blueprint("relatives", __name__, url_prefix="/bookings/<int:bid>/relatives")

GEO_PATH = Path(__file__).parent / "static" / "thai_geo.json"
FIELDS = ("title", "first_name", "last_name", "national_id", "relationship", "phone", "address", "province",
          "district", "is_primary")
MAX_LEN = 100
ADDRESS_MAX = 300  # ที่อยู่เต็ม (ไม่บังคับ) ใช้พิมพ์ในแบบฟอร์มจองเยี่ยม ผู้ใช้ยืนยัน 9 ธ.ค. 2569


class RelativeError(ValueError):
    pass


@functools.lru_cache(maxsize=1)
def geo() -> dict[str, list[str]]:
    """จังหวัด → อำเภอ จากไฟล์ในเครื่อง (ไม่โหลดจากอินเทอร์เน็ต)"""
    return json.loads(GEO_PATH.read_text(encoding="utf-8"))


def nid_checksum_ok(nid: str) -> bool:
    """หลักที่ 13 ของเลขประจำตัวประชาชน = (11 - ผลรวมถ่วงน้ำหนัก 12 หลักแรก mod 11) mod 10"""
    total = sum(int(c) * (13 - i) for i, c in enumerate(nid[:12]))
    return (11 - total % 11) % 10 == int(nid[12])


def format_nid(nid) -> str:
    """แสดงแบบ 1-2345-67890-12-3 (ค่าว่างแสดง "")"""
    if not nid:
        return ""
    n = str(nid)
    if len(n) != 13 or not n.isdigit():
        return n
    return f"{n[0]}-{n[1:5]}-{n[5:10]}-{n[10:12]}-{n[12]}"


def clean_nid(raw) -> str | None:
    n = re.sub(r"[\s\-]", "", raw or "")
    if not n:
        return None
    if not re.fullmatch(r"\d{13}", n):
        raise RelativeError("เลขประจำตัวประชาชนต้องเป็นตัวเลข 13 หลัก (ไม่บังคับ เว้นว่างได้)")
    return n


def clean(s, form) -> dict:
    def txt(k):
        return " ".join((form.get(k) or "").split())

    d = {k: txt(k) for k in FIELDS if k not in ("is_primary", "national_id")}
    d["national_id"] = clean_nid(form.get("national_id"))
    if d["title"] not in s.relative_titles:
        raise RelativeError("กรุณาเลือกคำนำหน้า")
    for k, label in (("first_name", "ชื่อ"), ("last_name", "นามสกุล"), ("relationship", "ความสัมพันธ์")):
        if not d[k]:
            raise RelativeError(f"กรุณากรอก{label}")
        if len(d[k]) > MAX_LEN:
            raise RelativeError(f"{label}ยาวเกินไป")
    if d["phone"]:
        if not re.fullmatch(r"[0-9+\- ]+", d["phone"]) or not 9 <= len(re.sub(r"\D", "", d["phone"])) <= 15:
            raise RelativeError("เบอร์โทรไม่ถูกต้อง (ไม่บังคับ เว้นว่างได้)")
        d["phone"] = re.sub(r"[^0-9+]", "", d["phone"])
    if d["province"] and d["province"] not in geo():
        raise RelativeError("จังหวัดไม่ถูกต้อง")
    if d["district"]:
        if not d["province"]:
            raise RelativeError("กรุณาเลือกจังหวัดก่อนเลือกอำเภอ")
        if d["district"] not in geo()[d["province"]]:
            raise RelativeError(f"อำเภอ “{d['district']}” ไม่อยู่ในจังหวัด{d['province']}")
    if len(d["address"]) > ADDRESS_MAX:
        raise RelativeError(f"ที่อยู่ยาวเกินไป (ไม่เกิน {ADDRESS_MAX} ตัวอักษร)")
    for k in ("phone", "address", "province", "district"):
        d[k] = d[k] or None
    d["is_primary"] = 1 if form.get("is_primary") in ("1", "on", "yes", 1, True) else 0
    return d


def _check_dup_in_booking(conn, bid: int, nid: str | None, rid: int | None) -> None:
    if nid and conn.execute("SELECT 1 FROM relatives WHERE booking_id = ? AND national_id = ? AND id IS NOT ?",
                            (bid, nid, rid)).fetchone():
        raise RelativeError(f"เลขประจำตัวประชาชน {format_nid(nid)} ซ้ำกับญาติอีกคนในการจองนี้ (ข้อมูลนี้ยังไม่ถูกบันทึก)")


def warnings_for(conn, bid: int, nid: str | None) -> list[str]:
    """คำเตือนหลังบันทึก (ไม่ห้ามบันทึก ตามที่ผู้ใช้ตัดสิน 9 ธ.ค. 2569)"""
    if not nid:
        return []
    out = []
    if not nid_checksum_ok(nid):
        out.append(f"เลขประจำตัวประชาชน {format_nid(nid)} หลักสุดท้ายไม่ถูกต้อง อาจพิมพ์ผิด กรุณาตรวจกับบัตรอีกครั้ง")
    others = conn.execute(
        "SELECT DISTINCT p.code FROM relatives r JOIN bookings b ON b.id = r.booking_id "
        "JOIN prisoners p ON p.id = b.prisoner_id "
        "WHERE r.national_id = ? AND r.booking_id <> ? AND b.status = 'active' ORDER BY p.code",
        (nid, bid)).fetchall()
    if others:
        out.append(f"เลขประจำตัวประชาชน {format_nid(nid)} เป็นญาติของผู้ต้องขังรหัส "
                   f"{', '.join(o[0] for o in others)} อยู่แล้ว (บันทึกแล้ว กรุณาตรวจสอบ)")
    return out


def list_for(conn, bid: int) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT * FROM relatives WHERE booking_id = ? ORDER BY is_primary DESC, id", (bid,))]


def full_name(r) -> str:
    t = "" if r["title"] == "ไม่ระบุ" else r["title"]
    return f"{t}{r['first_name']} {r['last_name']}"


def _active_booking(conn, bid: int) -> None:
    b = conn.execute("SELECT status FROM bookings WHERE id = ?", (bid,)).fetchone()
    if b is None:
        raise LookupError
    if b["status"] != "active":
        raise RelativeError("การจองนี้ถูกยกเลิกแล้ว แก้ไขรายชื่อญาติไม่ได้")


def _get(conn, bid: int, rid: int) -> dict:
    r = conn.execute("SELECT * FROM relatives WHERE id = ? AND booking_id = ?", (rid, bid)).fetchone()
    if r is None:
        raise LookupError
    return dict(r)


def _take_primary(conn, bid: int, rid: int | None, user_id: int) -> None:
    """ยกเลิกสถานะผู้ประสานงานหลักของคนเดิม (ถ้ามี)"""
    old = conn.execute("SELECT * FROM relatives WHERE booking_id = ? AND is_primary = 1 AND id IS NOT ?",
                       (bid, rid)).fetchone()
    if old:
        conn.execute("UPDATE relatives SET is_primary = 0 WHERE id = ?", (old["id"],))
        audit.record(conn, user_id, "relative_primary", "booking", bid, old=full_name(old),
                     old_id=old["id"], new_id=rid)


def _tx(fn):
    @functools.wraps(fn)
    def wrapped(conn, *a, **kw):
        conn.execute("BEGIN IMMEDIATE")
        try:
            out = fn(conn, *a, **kw)
            conn.execute("COMMIT")
            return out
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    return wrapped


@_tx
def add(conn, s, bid: int, data: dict, *, user_id: int) -> int:
    return add_in_tx(conn, s, bid, data, user_id=user_id)


def add_in_tx(conn, s, bid: int, data: dict, *, user_id: int) -> int:
    """เพิ่มญาติ 1 คน (ต้องอยู่ในธุรกรรมของผู้เรียก) ใช้ร่วมกับการนำเข้าจาก Google Form"""
    _active_booking(conn, bid)
    n = conn.execute("SELECT count(*) FROM relatives WHERE booking_id = ?", (bid,)).fetchone()[0]
    if n >= s.max_relatives:
        raise RelativeError(f"เพิ่มญาติคนที่ {n + 1} ไม่ได้: การจองหนึ่งครั้งมีญาติได้สูงสุด {s.max_relatives} คน "
                            "(ข้อมูลนี้ยังไม่ถูกบันทึก)")
    _check_dup_in_booking(conn, bid, data["national_id"], None)
    try:
        rid = conn.execute(f"INSERT INTO relatives(booking_id, {', '.join(FIELDS)}) VALUES (?{', ?' * len(FIELDS)})",
                           (bid, *(data[k] if k != "is_primary" else 0 for k in FIELDS))).lastrowid
    except sqlite3.IntegrityError as e:  # trigger ในฐานข้อมูลกันเกิน 5 คน
        raise RelativeError(f"เพิ่มญาติไม่ได้: {e}") from None
    if data["is_primary"]:
        _take_primary(conn, bid, rid, user_id)
        conn.execute("UPDATE relatives SET is_primary = 1 WHERE id = ?", (rid,))
    audit.record(conn, user_id, "relative_add", "booking", bid, relative_id=rid, name=full_name(data),
                 **{k: data[k] for k in FIELDS if k not in ("title", "first_name", "last_name")})
    return rid


@_tx
def update(conn, s, bid: int, rid: int, data: dict, *, user_id: int) -> dict:
    _active_booking(conn, bid)
    old = _get(conn, bid, rid)
    changes = {k: {"old": old[k], "new": data[k]} for k in FIELDS if old[k] != data[k]}
    if not changes:
        return {}
    _check_dup_in_booking(conn, bid, data["national_id"], rid)
    if data["is_primary"] and not old["is_primary"]:
        _take_primary(conn, bid, rid, user_id)
    conn.execute(f"UPDATE relatives SET {', '.join(k + ' = ?' for k in FIELDS)} WHERE id = ?",
                 (*(data[k] for k in FIELDS), rid))
    audit.record(conn, user_id, "relative_update", "booking", bid, relative_id=rid, name=full_name(data),
                 changes=changes)
    return changes


@_tx
def delete(conn, bid: int, rid: int, *, user_id: int) -> None:
    _active_booking(conn, bid)
    old = _get(conn, bid, rid)
    conn.execute("DELETE FROM relatives WHERE id = ?", (rid,))
    audit.record(conn, user_id, "relative_delete", "booking", bid, relative_id=rid, name=full_name(old),
                 **{k: old[k] for k in FIELDS if k not in ("title", "first_name", "last_name")})


@_tx
def set_primary(conn, bid: int, rid: int, *, user_id: int) -> None:
    _active_booking(conn, bid)
    r = _get(conn, bid, rid)
    if r["is_primary"]:
        return
    _take_primary(conn, bid, rid, user_id)
    conn.execute("UPDATE relatives SET is_primary = 1 WHERE id = ?", (rid,))
    audit.record(conn, user_id, "relative_primary", "booking", bid, new=full_name(r), new_id=rid)


# ---------- หน้าจอ ----------
def _booking_or_404(conn, bid: int) -> dict:
    from .booking import load, round_text
    b = load(conn, bid)
    if b is None:
        abort(404)
    b["round_text"] = round_text(b)
    return b


def _render(b, rel, error, count):
    s = current_app.config["SETTINGS"]
    return render_template("relative_form.html", b=b, rel=rel, s=s, error=error, count=count,
                           provinces=list(geo()), districts=geo().get(rel.get("province") or "", [])), \
        (400 if error else 200)


@bp.route("/new", methods=["GET", "POST"])
def new(bid: int):
    s = current_app.config["SETTINGS"]
    conn = get_db()
    b = _booking_or_404(conn, bid)
    count = len(list_for(conn, bid))
    if b["status"] != "active":
        flash("การจองนี้ถูกยกเลิกแล้ว แก้ไขรายชื่อญาติไม่ได้", "warning")
        return redirect(url_for("booking.detail", bid=bid))
    rel, error = {"is_primary": 0 if count else 1}, None
    if request.method == "POST":
        rel = request.form.to_dict()
        try:
            data = clean(s, request.form)
            add(conn, s, bid, data, user_id=g.user["id"])
        except RelativeError as e:
            error = str(e)
        else:
            flash("เพิ่มญาติแล้ว", "info")
            for w in warnings_for(conn, bid, data["national_id"]):
                flash(w, "warning")
            return redirect(url_for("booking.detail", bid=bid) + "#relatives")
    elif count >= s.max_relatives:
        error = f"ญาติครบ {s.max_relatives} คนแล้ว เพิ่มอีกไม่ได้ (ลบหรือแก้ไขคนเดิมแทน)"
    return _render(b, rel, error, count)


@bp.route("/<int:rid>", methods=["GET", "POST"])
def edit(bid: int, rid: int):
    s = current_app.config["SETTINGS"]
    conn = get_db()
    b = _booking_or_404(conn, bid)
    try:
        rel = _get(conn, bid, rid)
    except LookupError:
        abort(404)
    error = None
    if request.method == "POST":
        rel = request.form.to_dict() | {"id": rid}
        try:
            data = clean(s, request.form)
            changes = update(conn, s, bid, rid, data, user_id=g.user["id"])
        except RelativeError as e:
            error = str(e)
        else:
            flash("บันทึกข้อมูลญาติแล้ว" if changes else "ไม่มีค่าที่เปลี่ยน", "info")
            if "national_id" in changes:
                for w in warnings_for(conn, bid, data["national_id"]):
                    flash(w, "warning")
            return redirect(url_for("booking.detail", bid=bid) + "#relatives")
    return _render(b, rel, error, len(list_for(conn, bid)))


def _post_action(bid: int, rid: int, fn, ok: str):
    try:
        fn(get_db(), bid, rid, user_id=g.user["id"])
    except LookupError:
        abort(404)
    except RelativeError as e:
        flash(str(e), "error")
    else:
        flash(ok, "info")
    return redirect(url_for("booking.detail", bid=bid) + "#relatives")


@bp.route("/<int:rid>/delete", methods=["POST"])
def delete_view(bid: int, rid: int):
    return _post_action(bid, rid, delete, "ลบญาติแล้ว")


@bp.route("/<int:rid>/primary", methods=["POST"])
def primary_view(bid: int, rid: int):
    return _post_action(bid, rid, set_primary, "เปลี่ยนผู้ประสานงานหลักแล้ว (คนเดิมถูกยกเลิกสถานะ)")
