"""ดูค่าตั้งค่าปัจจุบัน (ผู้ดูแลเท่านั้น) — หน้าแก้วันและรอบอยู่ในเฟส 3"""
from __future__ import annotations

from flask import Blueprint, current_app, render_template

from .auth import role_required
from .db import get_db
from .rounds import list_rounds

bp = Blueprint("settings", __name__, url_prefix="/settings")


@bp.route("/")
@role_required("admin")
def index():
    return render_template("settings.html", s=current_app.config["SETTINGS"], rounds=list_rounds(get_db()))
