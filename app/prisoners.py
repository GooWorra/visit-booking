"""หน้าจอ 2 แก้ไขผู้ต้องขัง (เทียบค่า Excel + ประวัติ) และ 2.1 ยืนยันคืนค่าจาก Excel"""
from __future__ import annotations

import json

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, url_for

from . import audit, eligibility
from .db import get_db
from .excel_import import FIELD_LABELS

bp = Blueprint("prisoners", __name__, url_prefix="/prisoners")

EDITABLE = {"admin": ("full_name", "ptype", "grade", "ward"), "staff": ("grade", "ward")}
EXCEL_FIELDS = ("full_name", "ptype", "grade")
ACTION_LABELS = {"prisoner_edit": "แก้ไข", "prisoner_restore": "คืนค่าจาก Excel",
                 "prisoner_import_new": "นำเข้าใหม่", "prisoner_import_update": "อัปเดตจาก Excel",
                 "conflict_keep_manual": "ยืนยันใช้ค่าแก้มือ", "review_resolved": "ตรวจสอบแล้ว"}


class EditError(ValueError):
    pass


def load(conn, pid: int) -> dict | None:
    r = conn.execute(
        "SELECT p.*, e.full_name AS x_full_name, e.ptype AS x_ptype, e.grade AS x_grade, "
        "e.prisoner_id IS NOT NULL AS has_excel, e.imported_at AS x_imported_at "
        "FROM prisoners p LEFT JOIN prisoner_excel_values e ON e.prisoner_id = p.id WHERE p.id = ?",
        (pid,)).fetchone()
    if r is None:
        return None
    d = dict(r)
    d["locks"] = {x[0] for x in conn.execute("SELECT field FROM prisoner_locks WHERE prisoner_id = ?", (pid,))}
    return d


def _clean(s, f: str, v: str):
    v = " ".join((v or "").split())
    if f == "full_name":
        if not v:
            raise EditError("ต้องกรอกชื่อ–นามสกุล")
        return v
    if f == "ptype":
        if v not in s.prisoner_types:
            raise EditError("ประเภทไม่ถูกต้อง")
        return v
    if f == "grade":
        if v in ("", eligibility.NO_GRADE):
            return None
        if v not in s.grade_order:
            raise EditError("ชั้นไม่ถูกต้อง")
        return v
    if f == "ward":
        if v == "":
            return None
        if v not in s.wards:
            raise EditError("แดนไม่ถูกต้อง")
        return v
    raise EditError("ช่องไม่ถูกต้อง")


def apply_fields(conn, s, pid: int, values: dict, *, user_id: int, reason: str = "") -> dict:
    """แก้ค่าในธุรกรรมที่เปิดอยู่แล้ว (ไม่ตรวจสิทธิ์บทบาท) ค่าที่แก้จะถูกล็อก"""
    p = load(conn, pid)
    if p is None:
        raise LookupError
    changed = {}
    for f, raw in values.items():
        new = _clean(s, f, raw)
        if new == p[f]:
            continue
        conn.execute(f"UPDATE prisoners SET {f} = ?, updated_at = datetime('now') WHERE id = ?", (new, pid))
        if f in EXCEL_FIELDS and p["has_excel"] and new == p["x_" + f]:
            conn.execute("DELETE FROM prisoner_locks WHERE prisoner_id = ? AND field = ?", (pid, f))
        else:
            conn.execute("INSERT INTO prisoner_locks(prisoner_id, field, locked_by) VALUES (?, ?, ?) "
                         "ON CONFLICT(prisoner_id, field) DO UPDATE SET locked_at = datetime('now'), "
                         "locked_by = excluded.locked_by, acked_at = NULL, acked_by = NULL, "
                         "ack_excel_value = NULL", (pid, f, user_id))
        audit.record(conn, user_id, "prisoner_edit", "prisoner", pid, field=f, old=p[f], new=new,
                     reason=reason or None)
        changed[f] = (p[f], new)
    return changed


def update_fields(conn, s, pid: int, values: dict, *, role: str, user_id: int, reason: str = "") -> dict:
    """แก้ค่าหลายช่องพร้อมกัน ค่าที่แก้จะถูกล็อก (ถ้าแก้กลับให้ตรง Excel จะปลดล็อก)"""
    allowed = EDITABLE[role]
    bad = [f for f in values if f not in allowed]
    if bad:
        raise PermissionError("บทบาทนี้แก้ไขช่อง " + ", ".join(FIELD_LABELS.get(f, f) for f in bad) + " ไม่ได้")
    conn.execute("BEGIN IMMEDIATE")
    try:
        changed = apply_fields(conn, s, pid, values, user_id=user_id, reason=reason)
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return changed


def restore_from_excel(conn, pid: int, fields, *, user_id: int, reason: str) -> dict:
    """แทนที่ค่าปัจจุบันด้วยค่าจาก Excel ทันที (ไม่มีกู้คืน) ปลดล็อก และบันทึกค่าเดิม/ใหม่"""
    if not reason.strip():
        raise EditError("ต้องระบุเหตุผล")
    conn.execute("BEGIN IMMEDIATE")
    try:
        p = load(conn, pid)
        if p is None or not p["has_excel"]:
            raise EditError("ไม่มีค่าจาก Excel ให้คืน")
        done = {}
        for f in fields:
            if f not in EXCEL_FIELDS:
                raise EditError("ช่องนี้ไม่มีใน Excel")
            old, new = p[f], p["x_" + f]
            conn.execute(f"UPDATE prisoners SET {f} = ?, updated_at = datetime('now') WHERE id = ?", (new, pid))
            conn.execute("DELETE FROM prisoner_locks WHERE prisoner_id = ? AND field = ?", (pid, f))
            audit.record(conn, user_id, "prisoner_restore", "prisoner", pid, field=f, old=old, new=new,
                         reason=reason.strip())
            done[f] = (old, new)
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return done


def history(conn, pid: int) -> list[dict]:
    out = []
    for r in conn.execute("SELECT a.at, a.action, a.detail, u.display_name FROM audit_log a "
                          "LEFT JOIN users u ON u.id = a.user_id WHERE a.entity = 'prisoner' AND a.entity_id = ? "
                          "ORDER BY a.id DESC LIMIT 200", (str(pid),)):
        d = dict(r)
        d["detail"] = json.loads(d["detail"]) if d["detail"] else {}
        d["label"] = ACTION_LABELS.get(d["action"], d["action"])
        d["field_label"] = FIELD_LABELS.get(d["detail"].get("field"), "")
        out.append(d)
    return out


def _get_or_404(pid: int) -> dict:
    p = load(get_db(), pid)
    if p is None:
        abort(404)
    return p


@bp.route("/<int:pid>", methods=["GET", "POST"])
def edit(pid: int):
    s = current_app.config["SETTINGS"]
    role = g.user["role"]
    p = _get_or_404(pid)
    if request.method == "POST":
        values = {f: request.form.get(f, "") for f in EDITABLE["admin"] if f in request.form}
        try:
            changed = update_fields(get_db(), s, pid, values, role=role, user_id=g.user["id"],
                                    reason=request.form.get("reason", "").strip())
        except PermissionError as e:
            abort(403, str(e))
        except EditError as e:
            flash(str(e), "error")
            return redirect(url_for(".edit", pid=pid))
        flash(("บันทึกแล้ว: " + ", ".join(FIELD_LABELS[f] for f in changed)) if changed else "ไม่มีค่าที่เปลี่ยน",
              "info")
        return redirect(url_for(".edit", pid=pid))
    return render_template("prisoner_edit.html", p=p, s=s, editable=EDITABLE[role], labels=FIELD_LABELS,
                           excel_fields=EXCEL_FIELDS, history=history(get_db(), pid),
                           grade_label=eligibility.grade_label)


@bp.route("/<int:pid>/restore", methods=["GET", "POST"])
def restore(pid: int):
    role = g.user["role"]
    p = _get_or_404(pid)
    req = request.values.getlist("field")
    fields = [f for f in EXCEL_FIELDS if f in req and f in EDITABLE[role]]
    if not fields or len(fields) != len(set(req)):
        abort(403 if any(f in EXCEL_FIELDS for f in req) else 400, "เลือกช่องที่คืนค่าไม่ถูกต้อง")
    if not p["has_excel"]:
        abort(400, "ผู้ต้องขังนี้ไม่มีค่าจาก Excel")
    error = None
    if request.method == "POST":
        reason = request.form.get("reason", "").strip()
        if not reason:
            error = "ต้องระบุเหตุผล"
        elif request.form.get("confirm") != "yes":
            error = "ต้องติ๊กยืนยันก่อน"
        else:
            restore_from_excel(get_db(), pid, fields, user_id=g.user["id"], reason=reason)
            flash("คืนค่าจาก Excel แล้ว: " + ", ".join(FIELD_LABELS[f] for f in fields), "info")
            return redirect(url_for(".edit", pid=pid))
    return render_template("prisoner_restore.html", p=p, fields=fields, labels=FIELD_LABELS, error=error,
                           reason=request.form.get("reason", ""), grade_label=eligibility.grade_label)
