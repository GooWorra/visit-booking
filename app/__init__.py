"""ระบบจองเยี่ยมญาติใกล้ชิด"""
from __future__ import annotations

import os
import secrets
from datetime import timedelta
from pathlib import Path

from flask import Flask, render_template

from . import config as config_mod

ROOT = Path(__file__).resolve().parent.parent


def default_db_path() -> Path:
    return ROOT / "instance" / "visit.db"


def _secret_key(instance: Path) -> str:
    instance.mkdir(parents=True, exist_ok=True)
    f = instance / "secret_key"
    if not f.exists():
        f.write_text(secrets.token_hex(32), encoding="ascii")
    return f.read_text(encoding="ascii").strip()


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__, instance_path=str(ROOT / "instance"))
    settings = config_mod.load((test_config or {}).get("SETTINGS_PATH"))
    app.config.update(
        DATABASE=os.environ.get("VISIT_DB") or str(default_db_path()),
        SETTINGS=settings,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(minutes=settings.idle_timeout_minutes),
        MAX_CONTENT_LENGTH=20 * 1024 * 1024,  # ไฟล์ Excel
    )
    if test_config:
        app.config.update(test_config)
    if not app.config.get("SECRET_KEY"):
        app.config["SECRET_KEY"] = _secret_key(Path(app.instance_path))

    from . import (auth, booking, conditions, conflicts, db, eligibility, form_import_view, import_view, migrate,
                   prisoners, relatives, reports, rounds, rounds_admin, search, settings_view, thai)

    conn = db.connect(app.config["DATABASE"])
    try:
        migrate.upgrade(conn)
        rounds.ensure_default_rounds(conn, settings)
    finally:
        conn.close()

    app.teardown_appcontext(db.close_db)
    app.register_blueprint(auth.bp)
    app.register_blueprint(search.bp)
    app.register_blueprint(settings_view.bp)
    app.register_blueprint(import_view.bp)
    app.register_blueprint(prisoners.bp)
    app.register_blueprint(conflicts.bp)
    app.register_blueprint(form_import_view.bp)
    for mod in (booking, relatives, rounds_admin, conditions, reports):
        app.register_blueprint(mod.bp)
    app.add_template_filter(thai.thai_date, "thai_date")
    app.add_template_filter(thai.thai_time, "thai_time")
    app.add_template_filter(thai.thai_datetime, "thai_datetime")
    from .relatives import format_nid
    app.add_template_filter(format_nid, "nid")
    app.jinja_env.globals.update(csrf_token=auth.csrf_token, ROLES=auth.ROLES,
                                 STATUS=eligibility.STATUS_LABELS)

    @app.context_processor
    def backup_warnings():
        from flask import g
        if not (g.get("user") and g.user["role"] == "admin"):
            return {}
        from . import daily_backup
        return {"backup_warnings": daily_backup.status(db.get_db(), app.config["SETTINGS"])}

    @app.errorhandler(403)
    def forbidden(_e):
        return render_template("error.html", code=403, message="บัญชีนี้ไม่มีสิทธิ์ใช้หน้านี้"), 403

    @app.errorhandler(404)
    def not_found(_e):
        return render_template("error.html", code=404, message="ไม่พบหน้าที่ต้องการ"), 404

    @app.errorhandler(413)
    def too_large(_e):
        return render_template("error.html", code=413, message="ไฟล์ใหญ่เกินไป (สูงสุด 20 MB)"), 413

    @app.errorhandler(400)
    def bad_request(e):
        return render_template("error.html", code=400, message=e.description), 400

    return app
