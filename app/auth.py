"""ล็อกอิน 2 บทบาท (admin/staff) หมดเวลาเมื่อไม่ใช้งาน และกัน CSRF"""
from __future__ import annotations

import functools
import hmac
import secrets
import time

from flask import (Blueprint, abort, current_app, flash, g, redirect, render_template,
                   request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from . import audit
from .db import get_db

bp = Blueprint("auth", __name__)

ROLES = {"admin": "ผู้ดูแล", "staff": "เจ้าหน้าที่รับจอง"}
# หน้าที่ไม่ต้องล็อกอิน
PUBLIC_ENDPOINTS = {"auth.login", "static"}


def hash_password(pw: str) -> str:
    return generate_password_hash(pw)


def create_user(conn, username: str, display_name: str, password: str, role: str) -> int:
    if role not in ROLES:
        raise ValueError("บทบาทไม่ถูกต้อง")
    if len(password) < 8:
        raise ValueError("รหัสผ่านต้องยาวอย่างน้อย 8 ตัวอักษร")
    cur = conn.execute(
        "INSERT INTO users(username, display_name, password_hash, role) VALUES (?, ?, ?, ?)",
        (username.strip(), display_name.strip(), hash_password(password), role),
    )
    return cur.lastrowid


def csrf_token() -> str:
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


@bp.before_app_request
def load_user_and_guard():
    g.user = None
    # กัน CSRF ทุกคำขอที่แก้ข้อมูล
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        sent = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token") or ""
        expected = session.get("csrf", "")
        if not expected or not hmac.compare_digest(sent, expected):
            abort(400, "แบบฟอร์มหมดอายุ กรุณาลองใหม่")

    uid = session.get("uid")
    if uid is not None:
        now = time.time()
        idle = current_app.config["SETTINGS"].idle_timeout_minutes * 60
        if now - session.get("last_seen", 0) > idle:
            session.clear()
            flash("หมดเวลาการใช้งาน กรุณาเข้าสู่ระบบอีกครั้ง", "warning")
        else:
            row = get_db().execute(
                "SELECT id, username, display_name, role FROM users WHERE id = ? AND active = 1", (uid,)
            ).fetchone()
            if row is None:
                session.clear()
            else:
                g.user = row
                session["last_seen"] = now

    if g.user is None and request.endpoint not in PUBLIC_ENDPOINTS and request.endpoint is not None:
        return redirect(url_for("auth.login", next=request.full_path if request.method == "GET" else None))


def role_required(*roles: str):
    def deco(view):
        @functools.wraps(view)
        def wrapped(*a, **kw):
            if g.user is None:
                return redirect(url_for("auth.login"))
            if g.user["role"] not in roles:
                abort(403)
            return view(*a, **kw)
        return wrapped
    return deco


def _safe_next(target: str | None) -> str:
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return url_for("search.index")


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        db = get_db()
        row = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        if row is None or not row["active"] or not check_password_hash(row["password_hash"], password):
            audit.record(db, row["id"] if row else None, "login_failed")
            flash("ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง", "error")
            return render_template("login.html", username=username), 401
        session.clear()
        session["uid"] = row["id"]
        session["last_seen"] = time.time()
        csrf_token()
        db.execute("UPDATE users SET last_login_at = datetime('now') WHERE id = ?", (row["id"],))
        audit.record(db, row["id"], "login")
        return redirect(_safe_next(request.args.get("next")))
    if g.user is not None:
        return redirect(url_for("search.index"))
    return render_template("login.html", username="")


@bp.route("/logout", methods=["POST"])
def logout():
    if g.user is not None:
        audit.record(get_db(), g.user["id"], "logout")
    session.clear()
    flash("ออกจากระบบแล้ว", "info")
    return redirect(url_for("auth.login"))
