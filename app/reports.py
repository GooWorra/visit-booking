"""หน้าจอ 8 รายงานสรุปยอดตามรอบ · 10 รายชื่อแยกรอบ · 9 ตัวอย่างการพิมพ์ (ทั้งสองบทบาท)

นับเฉพาะการจองที่ยังมีผล (status = 'active') · รายชื่อไม่มีชั้น (ผู้ใช้ยืนยัน 8 ธ.ค. 2569)
มีเลขประจำตัวประชาชนของญาติ (ไม่บังคับ) แบบ 1-2345-67890-12-3 ถัดจากชื่อญาติ (ผู้ใช้ยืนยัน 9 ธ.ค. 2569)
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from flask import Blueprint, abort, g, render_template, request, send_file

from . import audit, thai
from .db import get_db
from . import signers
from .relatives import format_nid, full_name

bp = Blueprint("reports", __name__, url_prefix="/reports")

FONT_SIZES = {"small": ("เล็ก", "11pt"), "medium": ("กลาง", "13pt"), "large": ("ใหญ่", "15pt")}
# แนวนอนเป็นค่าเริ่มต้นตั้งแต่เพิ่มคอลัมน์เลขประจำตัวประชาชน (แนวตั้งคอลัมน์แคบ เบราว์เซอร์จะย่อทั้งหน้า)
ORIENTATIONS = {"landscape": "แนวนอน", "portrait": "แนวตั้ง"}
EXCEL_LAYOUTS = {"per_round": "แยกชีตต่อรอบ", "single": "รวมชีตเดียว"}
# รูปแบบรายชื่อ (ผู้ใช้ขอ 14 ธ.ค. 2569): ผู้ต้องขังอย่างเดียว 1 แถวต่อคน หรือ ผู้ต้องขัง + ญาติ 1 แถวต่อญาติ
CONTENTS = {"full": "ผู้ต้องขัง + ญาติ", "prisoners": "ผู้ต้องขังอย่างเดียว"}
PRISONER_COLUMNS = ("ลำดับ", "รหัสผู้ต้องขัง", "ชื่อ–นามสกุลผู้ต้องขัง", "แดน", "จำนวนญาติ", "ช่องทาง", "วันที่ลงจอง")
COLUMNS = ("ลำดับ", "รหัสผู้ต้องขัง", "ชื่อ–นามสกุลผู้ต้องขัง", "แดน", "ชื่อญาติ", "เลขประจำตัวประชาชน",
           "ความสัมพันธ์", "เบอร์โทร", "จังหวัด/อำเภอ", "ผู้ประสานงานหลัก", "ช่องทาง", "วันที่ลงจอง")


# ---------- ข้อมูล ----------
def summary(conn) -> dict:
    rows = [dict(r) for r in conn.execute(
        "SELECT r.*, "
        " (SELECT count(*) FROM bookings b WHERE b.round_id = r.id AND b.status = 'active') AS prisoners, "
        " (SELECT count(*) FROM relatives x JOIN bookings b ON b.id = x.booking_id "
        "   WHERE b.round_id = r.id AND b.status = 'active') AS relatives "
        "FROM rounds r ORDER BY visit_date, start_time")]
    for r in rows:
        r["free"] = max(r["quota"] - r["prisoners"], 0)
    total = {k: sum(r[k] for r in rows) for k in ("prisoners", "relatives", "quota", "free")}
    return {"rows": rows, "total": total}


def all_rounds(conn) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM rounds ORDER BY visit_date, start_time")]


def round_title(r) -> str:
    return (f"วัน{thai.thai_date(r['visit_date'], weekday=True)} {r['label']} "
            f"{thai.thai_time(r['start_time'])}–{thai.thai_time(r['end_time'])} น.")


def _ward_key(ward):
    w = (ward or "").strip()
    return (0, int(w), "") if w.isdigit() else (1 if w else 2, 0, w)


def roster(conn, round_ids: list[int] | None = None, booked: tuple[str, str] | None = None) -> list[dict]:
    """รายชื่อแยกรอบ: [{round, bookings: [{code, full_name, ward, channel, booked_on, relatives: [...]}]}]

    booked = (ตั้งแต่, ถึง) วันที่ลงจอง YYYY-MM-DD ตามเวลาเครื่อง (ผู้ใช้ขอ 9 ธ.ค. 2569) · กรองแล้วไม่แสดงรอบที่ว่าง
    """
    rounds = all_rounds(conn)
    if round_ids:
        wanted = set(round_ids)
        rounds = [r for r in rounds if r["id"] in wanted]
    out = []
    for r in rounds:
        sql = ("SELECT b.id, b.channel, b.created_at, p.code, p.full_name, p.ward FROM bookings b "
               "JOIN prisoners p ON p.id = b.prisoner_id WHERE b.round_id = ? AND b.status = 'active'")
        args: tuple = (r["id"],)
        if booked:
            sql += " AND date(b.created_at, 'localtime') BETWEEN ? AND ?"
            args += tuple(booked)
        bookings = [dict(b) for b in conn.execute(sql, args)]
        if booked and not bookings:
            continue
        bookings.sort(key=lambda b: (_ward_key(b["ward"]), thai.sort_key(b["full_name"]), b["code"]))
        for i, b in enumerate(bookings, 1):
            b["no"] = i
            b["booked_on"] = thai.thai_datetime(b["created_at"])
            parts = b["booked_on"].split(" ")  # '9 ธ.ค. 2569 14.05 น.' → วันที่ / เวลา (หน้าพิมพ์แยก 2 บรรทัด)
            b["booked_date"], b["booked_time"] = " ".join(parts[:-2]), " ".join(parts[-2:])
            b["relatives"] = [{
                "name": full_name(x), "nid": format_nid(x["national_id"]), "relationship": x["relationship"], "phone": x["phone"] or "",
                "place": " / ".join(v for v in (x["province"], x["district"]) if v),
                "address": x["address"] or " ".join(v for v in (x["district"] and f"อ.{x['district']}",
                                                                 x["province"] and f"จ.{x['province']}") if v),
                "primary": bool(x["is_primary"]),
            } for x in conn.execute("SELECT * FROM relatives WHERE booking_id = ? ORDER BY is_primary DESC, id",
                                    (b["id"],))]
        out.append({"round": r, "title": round_title(r), "bookings": bookings,
                    "relative_count": sum(len(b["relatives"]) for b in bookings)})
    return out


def columns_for(content: str) -> tuple[str, ...]:
    return PRISONER_COLUMNS if content == "prisoners" else COLUMNS


def flat_rows(group: dict, content: str = "full") -> list[list]:
    """full: 1 แถวต่อญาติ (การจองที่ไม่มีญาติได้ 1 แถว ช่องญาติว่าง) ตาม COLUMNS
    prisoners: 1 แถวต่อผู้ต้องขัง ตาม PRISONER_COLUMNS"""
    if content == "prisoners":
        return [[b["no"], b["code"], b["full_name"], b["ward"] or "-", len(b["relatives"]), b["channel"], b["booked_on"]]
                for b in group["bookings"]]
    rows = []
    for b in group["bookings"]:
        base = [b["no"], b["code"], b["full_name"], b["ward"] or "-"]
        for x in b["relatives"] or [None]:
            rel = (["", "", "", "", "", ""] if x is None else
                   [x["name"], x["nid"], x["relationship"], x["phone"], x["place"], "ใช่" if x["primary"] else ""])
            rows.append(base + rel + [b["channel"], b["booked_on"]])
    return rows


# ---------- หน้าจอ ----------
def _selected_ids() -> list[int]:
    ids = []
    for v in request.values.getlist("round"):
        try:
            ids.append(int(v))
        except ValueError:
            abort(400, "รอบที่เลือกไม่ถูกต้อง")
    return ids


def _booked_range() -> tuple[str, str] | None:
    """วันที่ลงจอง ?from=YYYY-MM-DD&to=YYYY-MM-DD (ใส่ช่องเดียว = วันเดียว · ใส่กลับด้านก็ได้)"""
    vals = []
    for k in ("from", "to"):
        v = (request.values.get(k) or "").strip()
        if v:
            try:
                vals.append(date.fromisoformat(v).isoformat())
            except ValueError:
                abort(400, "วันที่ลงจองไม่ถูกต้อง")
    if not vals:
        return None
    return min(vals), max(vals)


def booked_label(booked: tuple[str, str] | None) -> str:
    if not booked:
        return ""
    lo, hi = (thai.thai_date(x) for x in booked)
    return f"ลงจองวันที่ {lo}" if lo == hi else f"ลงจองวันที่ {lo} – {hi}"


def _choice(name: str, options: dict, default: str) -> str:
    v = request.values.get(name) or default
    if v not in options:
        abort(400, "ตัวเลือกไม่ถูกต้อง")
    return v


def _filter_args(ids, booked, content) -> dict:
    """พารามิเตอร์ตัวกรองสำหรับลิงก์กลับหน้ารายชื่อ"""
    args: dict = {"round": ids}
    if booked:
        args.update({"from": booked[0], "to": booked[1]})
    if content != "full":
        args["content"] = content
    return args


def _audit_export(action: str, groups: list[dict], booked=None, **extra) -> None:
    conn = get_db()
    if booked:
        extra["booked"] = list(booked)
    audit.record(conn, g.user["id"], action, "report", None,
                 rounds=[x["round"]["id"] for x in groups],
                 bookings=sum(len(x["bookings"]) for x in groups),
                 relatives=sum(x["relative_count"] for x in groups), **extra)


@bp.route("/")
def index():
    return render_template("report_summary.html", data=summary(get_db()))


@bp.route("/roster")
def roster_view():
    conn = get_db()
    ids, booked = _selected_ids(), _booked_range()
    content = _choice("content", CONTENTS, "full")
    return render_template("report_roster.html", rounds=all_rounds(conn), selected=set(ids),
                           groups=roster(conn, ids, booked), columns=columns_for(content), fonts=FONT_SIZES,
                           orientations=ORIENTATIONS, layouts=EXCEL_LAYOUTS, booked=booked,
                           booked_text=booked_label(booked), content=content, contents=CONTENTS)


@bp.route("/roster.xlsx")
def roster_excel():
    from .report_excel import build
    layout = _choice("layout", EXCEL_LAYOUTS, "per_round")
    content = _choice("content", CONTENTS, "full")
    booked = _booked_range()
    groups = roster(get_db(), _selected_ids(), booked)
    buf = build(groups, layout, booked_label(booked), content)
    _audit_export("report_export_excel", groups, booked, layout=layout, content=content)
    name = f"รายชื่อเยี่ยมญาติ-{datetime.now():%Y%m%d-%H%M}.xlsx"
    return send_file(buf, as_attachment=True, download_name=name,
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@bp.route("/print")
def print_preview():
    font = _choice("font", FONT_SIZES, "medium")
    orient = _choice("orient", ORIENTATIONS, "landscape")
    content = _choice("content", CONTENTS, "full")
    ids, booked = _selected_ids(), _booked_range()
    groups = roster(get_db(), ids, booked)
    _audit_export("report_print_preview", groups, booked, font=font, orient=orient, content=content)
    return render_template("report_print.html", groups=groups, columns=columns_for(content), font=font,
                           fonts=FONT_SIZES, orient=orient, orientations=ORIENTATIONS, ids=ids, booked=booked,
                           booked_text=booked_label(booked), content=content, contents=CONTENTS,
                           back_args=_filter_args(ids, booked, content),
                           printed_at=thai.thai_datetime(datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")))


@bp.route("/print/log", methods=["POST"])
def print_log():
    """บันทึกเมื่อสั่งพิมพ์จริง (เบราว์เซอร์เรียกตอน beforeprint)"""
    font = _choice("font", FONT_SIZES, "medium")
    orient = _choice("orient", ORIENTATIONS, "landscape")
    content = _choice("content", CONTENTS, "full")
    booked = _booked_range()
    _audit_export("report_print", roster(get_db(), _selected_ids(), booked), booked, font=font, orient=orient,
                  content=content)
    return ("", 204)


# ---------- แบบฟอร์มจองเยี่ยม A5 (A4 แนวนอน 2 ชุดซ้าย–ขวา ฉีกตรงกลาง) ผู้ใช้ยืนยันแบบ 9 ธ.ค. 2569 ----------
def form_items(conn, round_ids: list[int] | None = None, booking_id: int | None = None,
               booked: tuple[str, str] | None = None) -> list[dict]:
    """1 รายการต่อการจอง (เรียงเหมือนรายชื่อแยกรอบ ลำดับที่ = ลำดับในรอบ / เลขการจอง)"""
    if booking_id is not None:
        b = conn.execute("SELECT round_id, status FROM bookings WHERE id = ?", (booking_id,)).fetchone()
        if b is None:
            abort(404)
        if b["status"] != "active":
            abort(400, "การจองนี้ถูกยกเลิกแล้ว พิมพ์แบบฟอร์มไม่ได้")
        round_ids, booked = [b["round_id"]], None
    out = []
    for gr in roster(conn, round_ids, booked):
        r = gr["round"]
        visit = {"date": thai.thai_date_long(r["visit_date"]),
                 "day": thai.thai_date_long(r["visit_date"], weekday=True),
                 "time": f"{r['label']} เวลา {thai.thai_time(r['start_time'])}–{thai.thai_time(r['end_time'])} น.",
                 "year": int(r["visit_date"][:4]) + 543}
        for b in gr["bookings"]:
            if booking_id is None or b["id"] == booking_id:
                out.append({**b, "round_id": r["id"], "visit": visit, "rels": (b["relatives"] + [None] * 5)[:5]})
    return out


def _form_args() -> tuple[list[int], int | None, tuple[str, str] | None]:
    bid = request.values.get("booking")
    if bid is not None:
        try:
            return [], int(bid), None
        except ValueError:
            abort(400, "เลขการจองไม่ถูกต้อง")
    return _selected_ids(), None, _booked_range()


def _audit_form(action: str, items: list[dict], bid, booked) -> None:
    extra = {"booked": list(booked)} if booked else {}
    audit.record(get_db(), g.user["id"], action, "report", bid, rounds=sorted({i["round_id"] for i in items}),
                 bookings=[i["id"] for i in items], relatives=sum(len(i["relatives"]) for i in items), **extra)


@bp.route("/forms")
def form_print():
    ids, bid, booked = _form_args()
    conn = get_db()
    items = form_items(conn, ids, bid, booked)
    _audit_form("report_form_preview", items, bid, booked)
    return render_template("form_print.html", items=items, ids=ids, booking_id=bid, booked=booked,
                           booked_text=booked_label(booked), signers=signers.get_all(conn))


@bp.route("/forms/log", methods=["POST"])
def form_print_log():
    """บันทึกเมื่อสั่งพิมพ์แบบฟอร์มจริง (เบราว์เซอร์เรียกตอน beforeprint)"""
    ids, bid, booked = _form_args()
    _audit_form("report_form_print", form_items(get_db(), ids, bid, booked), bid, booked)
    return ("", 204)
