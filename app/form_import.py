"""นำเข้าการจองจากไฟล์คำตอบ Google Form (.xlsx) — ผู้ใช้ขอ 17 ธ.ค. 2569

อ่านไฟล์ → ตรวจทีละแถวด้วยกฎเดียวกับการรับจอง → เจ้าหน้าที่เลือกผู้ต้องขังเมื่อชื่อซ้ำ → ยืนยัน
- ฟอร์มไม่มีรหัสผู้ต้องขัง: จับคู่จากชื่อ–สกุล (ตัดคำนำหน้าและช่องว่าง) ต้องตรงทุกตัวอักษร ไม่เดาชื่อที่คล้ายกัน
  ชื่อซ้ำหลายคนใช้แดนช่วยแยก ถ้ายังแยกไม่ได้ให้เจ้าหน้าที่เลือก
- วัน "จันทร์ 18 มกราคม 2570" + รอบ "รอบเช้า เวลา 08.30 น. – 11.00 น." → รอบในระบบ (วันที่ + เวลาเริ่ม)
- ช่องทางรับเรื่อง = เพจ · ไม่ใช้อายุและคำรับรอง (ผู้ใช้ตอบ 17 ธ.ค. 2569)
- แถวที่นำเข้าแล้วจำด้วย sha256 (ตาราง form_import_rows) นำเข้าไฟล์เดิมซ้ำจะข้าม
"""
from __future__ import annotations

import hashlib
import io
import re
import sqlite3
from dataclasses import asdict, dataclass, field
from datetime import date, datetime

from openpyxl import load_workbook

from . import audit, booking, relatives, thai
from .search import check_one

CHANNEL = "เพจ"
HEADER_SEARCH_ROWS = 5
MAX_ROWS = 5000
PRIMARY_ONLY = ("address", "phone")  # ฟอร์มถามที่อยู่/เบอร์เฉพาะผู้ขออนุญาต (คนที่ 1)

TOP = {"ประทับเวลา": "ts", "ชื่อ-สกุลผู้ต้องขัง": "prisoner", "แดน": "ward",
       "วันที่เข้าเยี่ยม": "date", "รอบเวลาเข้าเยี่ยม": "round"}
PERSON = {"คำนำหน้า": "title", "ชื่อ-สกุล": "name", "เลขบัตรประจำตัวประชาชน": "nid", "อายุ (ปี)": "age",
          "ความสัมพันธ์กับผู้ต้องขัง": "relationship", "ที่อยู่": "address", "เบอร์โทรศัพท์": "phone"}
REQUIRED_TOP = ("ts", "prisoner", "ward", "date", "round")
TITLE_MAP = {"นาย": "นาย", "นาง": "นาง", "นางสาว": "นส.", "น.ส.": "นส.", "นส.": "นส.",
             "เด็กชาย": "ดช.", "ด.ช.": "ดช.", "ดช.": "ดช.", "เด็กหญิง": "ดญ.", "ด.ญ.": "ดญ.", "ดญ.": "ดญ."}
# คำนำหน้าที่ตัดออกจากชื่อผู้ต้องขังก่อนเทียบ (ทำทั้งชื่อในฟอร์มและชื่อในระบบ ผลจึงสอดคล้องกัน)
NAME_PREFIXES = sorted({"นาย", "นางสาว", "นาง", "น.ส.", "นส.", "เด็กชาย", "เด็กหญิง", "ด.ช.", "ด.ญ.", "ดช.", "ดญ.",
                        "น.ช.", "นช.", "ผู้ต้องขัง"}, key=len, reverse=True)
_THAI_DIGITS = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")
_ZW = re.compile(r"[​-‍﻿]")


class FormFileError(ValueError):
    pass


def _header(v) -> str:
    t = re.sub(r"[‐-―\-]", "-", str(v or ""))
    return " ".join(t.split())


def _text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return " ".join(_ZW.sub("", str(v)).split())


def _layout(headers: list[str]) -> tuple[dict, list[dict], dict]:
    top, persons, flags, cur = {}, [], {}, None
    for i, h in enumerate(headers):
        if h in TOP:
            top[TOP[h]], cur = i, None
        elif h == "คำนำหน้า":
            cur = {"title": i}
            persons.append(cur)
        elif h in PERSON and cur is not None and PERSON[h] not in cur:
            cur[PERSON[h]] = i
        elif h.startswith("จำนวนผู้เข้าเยี่ยม"):
            top["count"], cur = i, None
        elif h.startswith("มีผู้ร่วมเยี่ยม"):
            flags[len(persons)], cur = i, None  # คำถาม "มีคนที่ N หรือไม่" ใช้กับกลุ่มถัดไป
        else:
            cur = None
    return top, persons, flags


def parse(data: bytes) -> list[dict]:
    """อ่านไฟล์คำตอบ คืนรายการแถว (เก็บเป็น JSON ชั่วคราวระหว่างรอยืนยันได้)"""
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:  # noqa: BLE001 - ไฟล์เสีย/ไม่ใช่ xlsx
        raise FormFileError("เปิดไฟล์ไม่ได้ ต้องเป็นไฟล์ .xlsx ที่ดาวน์โหลดจาก Google Sheet") from None
    try:
        for ws in wb.worksheets:
            it = ws.iter_rows(values_only=True)
            for hrow_no in range(1, HEADER_SEARCH_ROWS + 1):
                row = next(it, None)
                if row is None:
                    break
                headers = [_header(v) for v in row]
                if "ประทับเวลา" in headers:
                    return _rows(it, headers, hrow_no)
    finally:
        wb.close()
    raise FormFileError("ไม่พบหัวคอลัมน์ “ประทับเวลา” — ต้องเป็นไฟล์คำตอบของแบบจองเยี่ยมญาติใกล้ชิด")


def _rows(it, headers: list[str], hrow_no: int) -> list[dict]:
    top, persons, flags = _layout(headers)
    missing = [k for k, v in TOP.items() if v in REQUIRED_TOP and v not in top]
    if not persons or "name" not in persons[0]:
        missing.append("ชื่อ–สกุล (ผู้ขออนุญาต)")
    if missing:
        raise FormFileError("ไม่พบคอลัมน์: " + ", ".join(missing))
    out = []
    for n, row in enumerate(it, start=hrow_no + 1):
        cells = [_text(v) for v in row]
        if not any(cells):
            continue
        if len(out) >= MAX_ROWS:
            raise FormFileError(f"ไฟล์มีคำตอบเกิน {MAX_ROWS} แถว")

        def cell(i):
            return cells[i] if i is not None and i < len(cells) else ""
        ppl = []
        for k, p in enumerate(persons):
            if k in flags and cell(flags[k]).startswith("ไม่"):
                continue
            person = {key: cell(p.get(key)) for key in PERSON.values() if key != "age"}
            if person["name"]:
                ppl.append(person)
        out.append({"row": n, **{k: cell(top.get(k)) for k in (*REQUIRED_TOP, "count")}, "persons": ppl})
    if not out:
        raise FormFileError("ไม่มีคำตอบในไฟล์")
    return out


# ---------- แปลงค่า ----------
def name_key(text: str) -> str:
    """ชื่อสำหรับเทียบ: ตัดคำนำหน้าและช่องว่างทั้งหมด"""
    t = _ZW.sub("", text or "").strip()
    changed = True
    while changed:
        changed = False
        for p in NAME_PREFIXES:
            if t.startswith(p) and len(t) > len(p) + 1:
                t, changed = t[len(p):].lstrip(), True
                break
    return re.sub(r"\s+", "", t)


def parse_visit_date(text: str) -> date | None:
    t = (text or "").translate(_THAI_DIGITS)
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", t)  # เซลล์วันที่ของ Excel
    if m:
        y, mo, d = map(int, m.groups())
    else:
        m = re.search(r"(\d{1,2})\s*/\s*(\d{1,2})\s*/\s*(\d{4})", t)
        if m:
            d, mo, y = map(int, m.groups())
        else:
            m = re.search(r"(\d{1,2})\s*([ก-๙.]+)\s*(\d{4})", t)
            if not m:
                return None
            d, mon, y = int(m.group(1)), m.group(2).replace(" ", ""), int(m.group(3))
            if mon in thai.MONTHS_FULL:
                mo = thai.MONTHS_FULL.index(mon) + 1
            elif mon in thai.MONTHS_SHORT:
                mo = thai.MONTHS_SHORT.index(mon) + 1
            else:
                return None
    if y > 2400:
        y -= 543
    try:
        return date(y, mo, d)
    except ValueError:
        return None


def match_round(rounds: list, visit: date, text: str):
    """รอบของวันนั้นจากเวลาเริ่ม (08.30) หรือคำว่า เช้า/บ่าย ถ้าระบุได้รอบเดียว"""
    day = [r for r in rounds if r["visit_date"] == visit.isoformat()]
    t = (text or "").translate(_THAI_DIGITS)
    m = re.search(r"(\d{1,2})\s*[.:]\s*(\d{2})", t)
    if m:
        start = f"{int(m.group(1)):02d}:{m.group(2)}"
        hit = [r for r in day if r["start_time"] == start]
        if len(hit) == 1:
            return hit[0]
    if "เช้า" in t:
        hit = [r for r in day if r["start_time"] < "12:00"]
    elif "บ่าย" in t:
        hit = [r for r in day if r["start_time"] >= "12:00"]
    else:
        hit = []
    return hit[0] if len(hit) == 1 else None


def ward_of(text: str, wards) -> str | None:
    m = re.search(r"\d+", (text or "").translate(_THAI_DIGITS))
    if not m:
        return None
    w = m.group(0).lstrip("0") or "0"
    return w if w in wards else None


def _place(address: str) -> tuple[str, str]:
    """อ่าน จ./อ. จากที่อยู่ (ถ้าตรงกับรายชื่อจังหวัด/อำเภอในเครื่อง)"""
    geo = relatives.geo()
    m = re.search(r"(?:จ\.|จังหวัด)\s*([ก-๙]+)", address or "")
    prov = m.group(1) if m and m.group(1) in geo else ""
    if not prov:
        return "", ""
    m = re.search(r"(?:อ\.|อำเภอ|เขต)\s*([ก-๙]+)", address)
    dist = ""
    if m:
        d = m.group(1)
        for cand in (d, "เมือง" + prov if d == "เมือง" else None):
            if cand and cand in geo[prov]:
                dist = cand
                break
    return prov, dist


def _relative(s, p: dict, k: int, warns: list[str]) -> dict:
    """แปลงผู้เยี่ยม 1 คนเป็นข้อมูลญาติ (ผิดรูปแบบบางช่อง = ตัดช่องนั้นทิ้งแล้วเตือน) · ข้อผิดพลาดร้ายแรง raise"""
    who = "ผู้ขออนุญาต" if k == 0 else f"ผู้ร่วมเยี่ยมคนที่ {k + 1}"
    raw_title = p["title"].replace(" ", "")
    title = TITLE_MAP.get(raw_title) or (raw_title if raw_title in s.relative_titles else "ไม่ระบุ")
    if title == "ไม่ระบุ" and raw_title:
        warns.append(f"{who}: คำนำหน้า “{p['title']}” ไม่รู้จัก ใช้ “ไม่ระบุ”")
    name = p["name"]
    for t in sorted(TITLE_MAP, key=len, reverse=True):  # ญาติพิมพ์คำนำหน้าซ้ำในช่องชื่อ
        if name.startswith(t) and len(name) > len(t) + 1:
            name = name[len(t):].lstrip()
            break
    first, _, last = name.partition(" ")
    if not last.strip():
        raise relatives.RelativeError(f"{who}: “{p['name']}” ไม่มีนามสกุล")
    phone = re.sub(r"\D", "", p.get("phone", ""))
    if len(phone) == 9 and phone[0] in "689":  # เบอร์ที่ถูกเก็บเป็นตัวเลขจนเลข 0 หาย
        phone = "0" + phone
    address = p.get("address", "")
    prov, dist = _place(address) if address else ("", "")
    form = {"title": title, "first_name": first, "last_name": last, "national_id": p["nid"],
            "relationship": p["relationship"], "phone": phone if k == 0 else "",
            "address": address if k == 0 else "", "province": prov if k == 0 else "",
            "district": dist if k == 0 else "", "is_primary": "1" if k == 0 else ""}
    for _ in range(4):
        try:
            data = relatives.clean(s, form)
            break
        except relatives.RelativeError as e:
            msg = str(e)
            if "เลขประจำตัวประชาชน" in msg and form["national_id"]:
                warns.append(f"{who}: เลขบัตร “{form['national_id']}” ไม่ใช่ 13 หลัก ไม่ได้บันทึกเลขบัตร")
                form["national_id"] = ""
            elif "เบอร์โทร" in msg and form["phone"]:
                warns.append(f"{who}: เบอร์โทร “{p.get('phone')}” ไม่ถูกต้อง ไม่ได้บันทึกเบอร์")
                form["phone"] = ""
            elif "ที่อยู่ยาวเกินไป" in msg:
                warns.append(f"{who}: ที่อยู่ยาวเกิน {relatives.ADDRESS_MAX} ตัวอักษร ตัดท้ายออก")
                form["address"] = form["address"][:relatives.ADDRESS_MAX]
            elif "ความสัมพันธ์" in msg:
                raise relatives.RelativeError(f"{who}: ไม่ได้ระบุความสัมพันธ์กับผู้ต้องขัง") from None
            else:
                raise relatives.RelativeError(f"{who}: {msg}") from None
    else:
        raise relatives.RelativeError(f"{who}: ข้อมูลไม่ถูกต้อง")
    if data["national_id"] and not relatives.nid_checksum_ok(data["national_id"]):
        warns.append(f"{who}: เลขบัตร {relatives.format_nid(data['national_id'])} หลักสุดท้ายไม่ถูกต้อง อาจพิมพ์ผิด")
    return data


def row_key(row: dict) -> str:
    first = row["persons"][0]["name"] if row["persons"] else ""
    raw = "|".join((row["ts"], name_key(row["prisoner"]), name_key(first)))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# ---------- ตรวจทีละแถว ----------
@dataclass
class Item:
    row: int
    key: str
    prisoner: str
    ward_text: str
    when_text: str
    status: str = "ok"            # ok · choose · problem · done
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    candidates: list[dict] = field(default_factory=list)
    pid: int | None = None
    code: str = ""
    full_name: str = ""
    ward: str | None = None
    round_id: int | None = None
    round_label: str = ""
    rels: list[dict] = field(default_factory=list)

    @property
    def rel_text(self) -> str:
        if not self.rels:
            return "-"
        r0 = self.rels[0]
        extra = f" +{len(self.rels) - 1}" if len(self.rels) > 1 else ""
        return f"{relatives.full_name(r0)} ({r0['relationship']}){extra}"


def plan(conn, s, rows: list[dict], picks: dict[int, int] | None = None) -> list[Item]:
    picks = picks or {}
    by_name: dict[str, list[dict]] = {}
    for p in conn.execute("SELECT id, code, full_name, ptype, grade, ward FROM prisoners"):
        by_name.setdefault(name_key(p["full_name"]), []).append(dict(p))
    rounds = conn.execute("SELECT * FROM rounds").fetchall()
    booked = {r["round_id"]: r["n"] for r in conn.execute(
        "SELECT round_id, count(*) AS n FROM bookings WHERE status = 'active' GROUP BY round_id")}
    done = {r[0] for r in conn.execute("SELECT row_key FROM form_import_rows")}
    planned_pid: dict[int, int] = {}
    planned_round: dict[int, int] = {}
    items = []
    for row in rows:
        it = Item(row=row["row"], key=row_key(row), prisoner=row["prisoner"], ward_text=row["ward"],
                  when_text=f"{row['date']} · {row['round']}".strip(" ·"))
        items.append(it)
        if it.key in done:
            it.status = "done"
            continue
        if not row["prisoner"]:
            it.problems.append("ไม่ได้กรอกชื่อผู้ต้องขัง")
        it.ward = ward_of(row["ward"], s.wards)
        if it.ward is None:
            it.problems.append(f"แดน “{row['ward'] or '-'}” ไม่อยู่ในแดนที่ใช้ได้ ({', '.join(s.wards)})")
        visit = parse_visit_date(row["date"])
        r = match_round(rounds, visit, row["round"]) if visit else None
        if visit is None:
            it.problems.append(f"อ่านวันที่เข้าเยี่ยม “{row['date'] or '-'}” ไม่ได้")
        elif r is None:
            it.problems.append(f"ไม่พบรอบ “{row['round'] or '-'}” ของ{thai.thai_date(visit.isoformat(), weekday=True)}")
        else:
            it.round_id, it.round_label = r["id"], booking.round_text(r)
            if not r["active"]:
                it.problems.append(f"{it.round_label} ปิดรับจองแล้ว")
        # ญาติ
        if not row["persons"]:
            it.problems.append("ไม่มีชื่อผู้ขออนุญาต")
        if len(row["persons"]) > s.max_relatives:
            it.problems.append(f"ผู้เยี่ยม {len(row['persons'])} คน เกินที่กำหนด {s.max_relatives} คน")
        seen_nid = set()
        for k, p in enumerate(row["persons"][:s.max_relatives]):
            try:
                d = _relative(s, p, k, it.warnings)
            except relatives.RelativeError as e:
                it.problems.append(str(e))
                continue
            if d["national_id"] and d["national_id"] in seen_nid:
                it.warnings.append(f"{relatives.full_name(d)}: เลขบัตรซ้ำกับคนก่อนหน้า ไม่ได้บันทึกเลขบัตร")
                d["national_id"] = None
            seen_nid.add(d["national_id"])
            it.rels.append(d)
        m = re.search(r"\d+", row.get("count", "").translate(_THAI_DIGITS))
        if m and row["persons"] and int(m.group(0)) != len(row["persons"]):
            it.warnings.append(f"แจ้งจำนวนผู้เยี่ยม {m.group(0)} คน แต่กรอกชื่อ {len(row['persons'])} คน")
        # ผู้ต้องขัง
        cands = by_name.get(name_key(row["prisoner"]), []) if row["prisoner"] else []
        pick = picks.get(it.row)
        if pick and any(c["id"] == pick for c in cands):
            chosen = [c for c in cands if c["id"] == pick]
        elif len(cands) > 1 and it.ward:
            chosen = [c for c in cands if c["ward"] == it.ward]
            if len(chosen) == 1 and not check_one(conn, s, chosen[0]["id"])["elig"].can_book:
                chosen = cands  # คนแดนเดียวกันจองไม่ได้ อาจเป็นคนชื่อซ้ำอีกคน ให้เจ้าหน้าที่เลือกเอง
            if len(chosen) == 1:
                it.warnings.append(f"ชื่อซ้ำ {len(cands)} คน เลือกคนที่อยู่แดน {it.ward}")
        else:
            chosen = cands
        if row["prisoner"] and not cands:
            it.problems.append(f"ไม่พบชื่อผู้ต้องขัง “{row['prisoner']}” ในระบบ (ต้องสะกดตรงกับรายชื่อ)")
        elif len(chosen) != 1:
            for c in cands:
                chk = check_one(conn, s, c["id"])
                it.candidates.append({**c, "can_book": chk["elig"].can_book, "reasons": chk["elig"].reasons,
                                      "grade_label": chk["grade_label"]})
            if not it.problems:
                it.status = "choose"
                it.warnings.append(f"ชื่อซ้ำ {len(cands)} คน เลือกผู้ต้องขังก่อนนำเข้า")
        else:
            c = chosen[0]
            it.pid, it.code, it.full_name = c["id"], c["code"], c["full_name"]
            chk = check_one(conn, s, c["id"])
            if not chk["elig"].can_book:
                it.problems.append("จองไม่ได้: " + "; ".join(chk["elig"].reasons))
            if c["id"] in planned_pid:
                it.problems.append(f"ผู้ต้องขังคนเดียวกับแถว {planned_pid[c['id']]} (จองได้ 1 ครั้ง)")
        if it.round_id and not it.problems and it.status == "ok":
            r = next(x for x in rounds if x["id"] == it.round_id)
            if booked.get(it.round_id, 0) + planned_round.get(it.round_id, 0) >= r["quota"]:
                it.problems.append(f"{it.round_label} เต็มแล้ว (โควตา {r['quota']} คน)")
        if it.problems:
            it.status = "problem"
        elif it.status == "ok":
            planned_pid[it.pid] = it.row
            planned_round[it.round_id] = planned_round.get(it.round_id, 0) + 1
    return items


def counts(items: list[Item]) -> dict:
    c = {"ok": 0, "choose": 0, "problem": 0, "done": 0}
    for it in items:
        c[it.status] += 1
    c["relatives"] = sum(len(it.rels) for it in items if it.status == "ok")
    return c


def apply(conn, s, rows: list[dict], picks: dict[int, int], *, user_id: int, filename: str) -> dict:
    """นำเข้าแถวที่พร้อม (ตรวจซ้ำในธุรกรรมเดียวกัน) แถวที่จองไม่ได้ ณ ตอนยืนยันจะถูกข้ามพร้อมเหตุผล"""
    conn.execute("BEGIN IMMEDIATE")
    try:
        items = plan(conn, s, rows, picks)
        created, failed = [], []
        for it in items:
            if it.status != "ok":
                continue
            conn.execute("SAVEPOINT form_row")
            try:
                bid = booking.create_in_tx(conn, s, it.pid, it.round_id, CHANNEL, it.ward, user_id=user_id,
                                           source="google_form", form_row=it.row)
                for d in it.rels:
                    relatives.add_in_tx(conn, s, bid, d, user_id=user_id)
                conn.execute("INSERT INTO form_import_rows(row_key, booking_id, imported_by) VALUES (?, ?, ?)",
                             (it.key, bid, user_id))
                conn.execute("RELEASE form_row")
                created.append({"row": it.row, "booking_id": bid})
            except (booking.BookingError, relatives.RelativeError, LookupError, sqlite3.IntegrityError) as e:
                conn.execute("ROLLBACK TO form_row")
                conn.execute("RELEASE form_row")
                failed.append({"row": it.row, "error": str(e) or "บันทึกไม่ได้"})
        c = counts(items)
        audit.record(conn, user_id, "form_import", "booking", None, filename=filename,
                     created=len(created), failed=len(failed), problem=c["problem"], choose=c["choose"],
                     already=c["done"], bookings=[x["booking_id"] for x in created])
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return {"created": created, "failed": failed, "counts": c}


def item_dict(it: Item) -> dict:
    return asdict(it)
