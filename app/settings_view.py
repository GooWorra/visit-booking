"""ดูค่าตั้งค่าปัจจุบัน (ผู้ดูแลเท่านั้น) — หน้าแก้วันและรอบอยู่ในเฟส 3 · แก้ชื่อ/ตำแหน่งผู้ลงนามในแบบฟอร์มได้ที่นี่"""
from __future__ import annotations

from flask import Blueprint, current_app, flash, g, redirect, render_template, request, url_for

from . import signers
from .auth import role_required
from .db import get_db
from .rounds import list_rounds

bp = Blueprint("settings", __name__, url_prefix="/settings")


@bp.route("/")
@role_required("admin")
def index():
    conn = get_db()
    return render_template("settings.html", s=current_app.config["SETTINGS"], rounds=list_rounds(conn),
                           signers=signers.get_all(conn), signer_fields=signers.FIELDS)


@bp.route("/signers", methods=["POST"])
@role_required("admin")
def signers_save():
    conn = get_db()
    try:
        changes = signers.save(conn, signers.clean(request.form), user_id=g.user["id"])
    except signers.SignerError as e:
        flash(str(e), "error")
    else:
        flash("บันทึกผู้ลงนามในแบบฟอร์มแล้ว" if changes else "ไม่มีค่าที่เปลี่ยน", "info")
    return redirect(url_for("settings.index") + "#signers")
