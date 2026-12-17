"""สร้างข้อมูลปลอมสำหรับพัฒนา/ทดสอบ (ห้ามใช้ข้อมูลจริง)

รหัสผู้ต้องขังปลอมขึ้นต้นด้วย FAKE_PREFIX เสมอ เพื่อแยกจากข้อมูลจริง
"""
from __future__ import annotations

import random

from . import audit
from .auth import create_user
from .config import Settings
from .rounds import ensure_default_rounds

FAKE_PREFIX = "99"
DEMO_USERS = (("demo-admin", "ผู้ดูแล (ทดสอบ)", "admin"), ("demo-staff", "เจ้าหน้าที่ (ทดสอบ)", "staff"))
DEMO_PASSWORD = "demo-pass-1234"  # ใช้กับข้อมูลปลอมเท่านั้น

FIRST = ("สมชาย สมศักดิ์ ประเสริฐ วิชัย สุริยา อนุชา ธนากร กิตติ ชัยวัฒน์ บุญมี ทองดี มานพ "
         "ศักดิ์ชัย พงศกร ณัฐวุฒิ อำนาจ สมพงษ์ จักรพันธ์ วีระ สุเมธ เอกชัย ปิยะ ธีรวัฒน์ นพดล").split()
LAST = ("ใจดี สุขใจ ศรีสุข มั่นคง ทองคำ แก้วมณี บุญเรือง คำแสน อินทร์แก้ว ปัญญาดี จันทร์เพ็ญ "
        "สายสุวรรณ ดวงดี ศรีวงศ์ วงศ์ใหญ่ ชัยมงคล ทิพย์มาศ พรหมมา เรืองศรี กาวิละ").split()
REL_FIRST = ("มาลี สมใจ บุญศรี ประไพ วันเพ็ญ สุดา อรุณี นงลักษณ์ ศรีนวล ทองใบ "
             "สมหมาย บุญส่ง ประยูร สมบัติ").split()
RELATIONSHIPS = ("บิดา", "มารดา", "ภรรยา", "สามี", "บุตร", "พี่", "น้อง")
PLACES = {"เชียงใหม่": ("เมืองเชียงใหม่", "สันทราย", "หางดง", "แม่ริม", "ฝาง"),
          "ลำพูน": ("เมืองลำพูน", "ป่าซาง"), "เชียงราย": ("เมืองเชียงราย", "แม่สาย"),
          "ลำปาง": ("เมืองลำปาง", "เกาะคา")}


def ensure_demo_users(conn) -> None:
    for username, name, role in DEMO_USERS:
        if not conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
            create_user(conn, username, name, DEMO_PASSWORD, role)


def has_real_data(conn) -> bool:
    return conn.execute("SELECT 1 FROM prisoners WHERE code NOT LIKE ? LIMIT 1",
                        (FAKE_PREFIX + "%",)).fetchone() is not None


def seed(conn, s: Settings, n: int = 300, rng_seed: int = 2570) -> dict:
    rng = random.Random(rng_seed)
    ensure_demo_users(conn)
    ensure_default_rounds(conn, s)
    staff_id = conn.execute("SELECT id FROM users WHERE username = 'demo-staff'").fetchone()[0]
    rounds = [r[0] for r in conn.execute("SELECT id FROM rounds ORDER BY visit_date, start_time")]
    other_types = [t for t in s.prisoner_types if t not in s.open_types] or list(s.prisoner_types)
    grades = list(s.grade_order) + [None]
    grade_w = [6, 14, 30, 22, 8, 4, 16][: len(grades) - 1] + [16]

    stats = {"prisoners": 0, "bookings": 0, "cancelled": 0, "relatives": 0, "locks": 0}
    conn.execute("BEGIN")
    codes = rng.sample(range(10 ** 7, 10 ** 8), n)
    eligible = []
    for i, num in enumerate(codes):
        code = f"{FAKE_PREFIX}{num:08d}"
        name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
        ptype = s.open_types[0] if rng.random() < 0.72 else rng.choice(other_types)
        grade = rng.choices(grades, weights=grade_w)[0]
        pending = 1 if i % 60 == 7 else 0
        pid = conn.execute(
            "INSERT INTO prisoners(code, full_name, ptype, grade, pending_review) VALUES (?, ?, ?, ?, ?)",
            (code, name, ptype, grade, pending)).lastrowid
        conn.execute("INSERT INTO prisoner_excel_values(prisoner_id, full_name, ptype, grade) VALUES (?, ?, ?, ?)",
                     (pid, name, ptype, grade))
        stats["prisoners"] += 1
        # ค่าแก้มือที่ล็อกไว้ และต่างจาก Excel (ไว้ทดสอบหน้าความขัดแย้งเฟส 2)
        if i % 40 == 3:
            new_grade = s.grade_minimum if grade != s.grade_minimum else s.grade_order[0]
            conn.execute("UPDATE prisoners SET grade = ? WHERE id = ?", (new_grade, pid))
            conn.execute("INSERT INTO prisoner_locks(prisoner_id, field, locked_by) VALUES (?, 'grade', ?)",
                         (pid, staff_id))
            audit.record(conn, staff_id, "prisoner_edit", "prisoner", pid, field="grade",
                         old=grade, new=new_grade, reason="ข้อมูลปลอม")
            grade = new_grade
            stats["locks"] += 1
        rank = s.grade_rank(grade) if grade else None
        if ptype in s.open_types and rank is not None and rank <= s.grade_rank(s.grade_minimum):
            eligible.append(pid)

    rng.shuffle(eligible)
    load = {r: 0 for r in rounds}
    for j, pid in enumerate(eligible[: int(len(eligible) * 0.45)]):
        rid = rng.choice([r for r in rounds if load[r] < s.quota_per_round])
        ward = rng.choice(s.wards)
        conn.execute("UPDATE prisoners SET ward = ? WHERE id = ?", (ward, pid))
        if j % 9 == 0:  # ยกเลิกเพราะวินัย
            _booking(conn, rng, s, pid, rid, staff_id, stats, cancel=s.discipline_reason)
            if j % 18 == 0:  # บางคนจองใหม่แล้ว
                _booking(conn, rng, s, pid, rid, staff_id, stats)
                load[rid] += 1
        elif j % 13 == 0:
            _booking(conn, rng, s, pid, rid, staff_id, stats, cancel=s.note_required_reason,
                     note="ญาติขอเลื่อน (ข้อมูลปลอม)")
        else:
            _booking(conn, rng, s, pid, rid, staff_id, stats)
            load[rid] += 1
    audit.record(conn, None, "seed_fake", detail=f"{stats}")
    conn.execute("COMMIT")
    return stats


def fake_nid(rng) -> str:
    """เลขประจำตัวประชาชนปลอม: ขึ้นต้นด้วย 0 (ไม่มีบัตรจริงขึ้นต้น 0) หลักสุดท้ายคำนวณถูกต้อง"""
    head = "0" + "".join(str(rng.randint(0, 9)) for _ in range(11))
    total = sum(int(c) * (13 - i) for i, c in enumerate(head))
    return head + str((11 - total % 11) % 10)


def _booking(conn, rng, s, pid, rid, uid, stats, cancel=None, note=None):
    bid = conn.execute("INSERT INTO bookings(prisoner_id, round_id, channel, created_by, updated_by) "
                       "VALUES (?, ?, ?, ?, ?)", (pid, rid, rng.choice(s.channels), uid, uid)).lastrowid
    k = rng.randint(1, s.max_relatives)
    primary = rng.randrange(k)
    for i in range(k):
        prov = rng.choice(list(PLACES))
        conn.execute(
            "INSERT INTO relatives(booking_id, title, first_name, last_name, national_id, relationship, phone, "
            "province, district, is_primary) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (bid, rng.choice(s.relative_titles), rng.choice(REL_FIRST), rng.choice(LAST),
             fake_nid(rng) if rng.random() < .6 else None,
             rng.choice(RELATIONSHIPS), f"0{rng.randint(6, 9)}{rng.randint(0, 99999999):08d}" if rng.random() < .8 else None,
             prov, rng.choice(PLACES[prov]), int(i == primary)))
        stats["relatives"] += 1
    # ที่อยู่เต็มปลอม ~ครึ่งหนึ่ง (ไม่ใช้ rng เพื่อไม่ให้ลำดับสุ่มเดิมเปลี่ยน)
    conn.execute("UPDATE relatives SET address = (id % 97 + 1) || '/' || (id % 9 + 1) || ' หมู่ ' || (id % 12 + 1) "
                 "|| ' ต.ทดสอบ อ.' || district || ' จ.' || province WHERE booking_id = ? AND id % 2 = 0", (bid,))
    stats["bookings"] += 1
    if cancel:
        conn.execute("UPDATE bookings SET status = 'cancelled', cancelled_at = datetime('now'), cancelled_by = ?, "
                     "cancel_reason = ?, cancel_note = ? WHERE id = ?", (uid, cancel, note, bid))
        stats["cancelled"] += 1
    return bid


# ---------- ไฟล์ Excel ปลอม (รูปแบบเดียวกับไฟล์จริง: หัวคอลัมน์แถว 3) ----------
EXCEL_HEADERS = ("รหัสผู้ต้องขัง", "ชื่อ-นามสกุล", "เลขประจำตัวประชาชน", "สถานะ",
                 "ประเภทผู้ต้องขัง", "ชั้นผู้ต้องขัง")


def write_fake_excel(dest, rows) -> None:
    """rows: (รหัส, ชื่อ, ประเภท, ชั้นหรือ None) — เลขบัตรและสถานะเป็นค่าปลอมเพื่อทดสอบว่าไม่ถูกนำเข้า"""
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.append(["รายชื่อผู้ต้องขัง (ข้อมูลปลอม)"])
    ws.append([])
    ws.append(list(EXCEL_HEADERS))
    for i, (code, name, ptype, grade) in enumerate(rows, start=1):
        ws.append([code, name, f"0{i:012d}", "ปกติ", ptype, grade or "ยังไม่ระบุชั้น"])
    for row in ws.iter_rows(min_row=4, min_col=1, max_col=1):
        row[0].number_format = "@"
    wb.save(dest)


def fake_excel_rows_from_db(conn, s: Settings, rng_seed: int = 2571) -> list[tuple]:
    """สร้างรายการจากฐานข้อมูลปลอมปัจจุบัน + การเปลี่ยนแปลงตัวอย่าง (ชั้นเปลี่ยน คนใหม่ คนหาย แถวผิด)"""
    if has_real_data(conn):
        raise RuntimeError("พบข้อมูลที่ไม่ใช่ข้อมูลปลอม")
    rng = random.Random(rng_seed)
    rows = [tuple(r) for r in conn.execute(
        "SELECT p.code, e.full_name, e.ptype, e.grade FROM prisoners p "
        "JOIN prisoner_excel_values e ON e.prisoner_id = p.id ORDER BY p.code")]
    grades = list(s.grade_order)
    out = []
    for i, (code, name, ptype, grade) in enumerate(rows):
        if i % 50 == 11:
            continue  # หายจากไฟล์ -> รอตรวจสอบ
        if i % 15 == 4:
            grade = rng.choice([g for g in grades if g != grade])  # ชั้นเปลี่ยน
        out.append((code, name, ptype, grade))
    for k in range(10):  # คนใหม่
        out.append((f"{FAKE_PREFIX}{rng.randint(0, 10 ** 8 - 1):08d}", f"{rng.choice(FIRST)} {rng.choice(LAST)}",
                    rng.choice(s.prisoner_types), rng.choice(grades + [None])))
    out.append(("12345", "แถวผิด ทดสอบ", s.prisoner_types[0], grades[0]))         # รหัสไม่ครบ
    out.append((f"{FAKE_PREFIX}00000001", "แถวผิด ทดสอบ", "ประเภทไม่มีจริง", grades[0]))  # ประเภทไม่รู้จัก
    return out


# ---------- ไฟล์คำตอบ Google Form ปลอม (หัวคอลัมน์ 37 ช่องตรงกับฟอร์มจริง ผู้ใช้ส่งมา 17 ธ.ค. 2569) ----------
_P5 = ("คำนำหน้า", "ชื่อ–สกุล", "เลขบัตรประจำตัวประชาชน", "อายุ (ปี)", "ความสัมพันธ์กับผู้ต้องขัง")
FORM_HEADERS = (("ประทับเวลา",) + _P5 + ("ที่อยู่", "เบอร์โทรศัพท์", "จำนวนผู้เข้าเยี่ยมทั้งหมด (รวมผู้ขออนุญาต)")
                + _P5
                + sum((("มีผู้ร่วมเยี่ยมคนที่ %d หรือไม่" % n,) + _P5 for n in (3, 4, 5)), ())
                + ("ชื่อ–สกุลผู้ต้องขัง", "แดน", "วันที่เข้าเยี่ยม", "รอบเวลาเข้าเยี่ยม", "คำรับรอง"))
FORM_TITLES = ("นาย", "นาง", "นางสาว", "เด็กชาย", "เด็กหญิง")


def form_visit_texts(r) -> tuple[str, str]:
    """ข้อความวัน/รอบแบบที่ Google Form แสดง เช่น "จันทร์ 18 มกราคม 2570", "รอบเช้า เวลา 08.30 น. – 11.00 น." """
    from datetime import date as _date

    from .thai import MONTHS_FULL
    d = _date.fromisoformat(r["visit_date"])
    day = ("จันทร์", "อังคาร", "พุธ", "พฤหัสบดี", "ศุกร์", "เสาร์", "อาทิตย์")[d.weekday()]
    part = "รอบเช้า" if r["start_time"] < "12:00" else "รอบบ่าย"
    return (f"{day} {d.day} {MONTHS_FULL[d.month - 1]} {d.year + 543}",
            f"{part} เวลา {r['start_time'].replace(':', '.')} น. – {r['end_time'].replace(':', '.')} น.")


def form_row(ts: str, prisoner: str, ward: str, day: str, period: str, persons: list[dict], count=None) -> list:
    """persons: [{title, name, nid, age, relationship, address, phone}] คนแรกคือผู้ขออนุญาต"""
    def five(p):
        return [p.get("title", ""), p.get("name", ""), p.get("nid", ""), p.get("age", ""), p.get("relationship", "")]
    empty = {}
    p = persons + [empty] * (5 - len(persons))
    row = [ts, *five(p[0]), p[0].get("address", ""), p[0].get("phone", ""),
           count if count is not None else len(persons), *five(p[1])]
    for k in (2, 3, 4):
        row += ["ใช่" if p[k] else "ไม่ใช่", *five(p[k])]
    return row + [prisoner, ward, day, period, "ข้าพเจ้ารับรองว่าข้อมูลเป็นความจริง"]


def write_fake_form_excel(dest, rows) -> None:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "การตอบแบบฟอร์ม 1"
    ws.append(list(FORM_HEADERS))
    for r in rows:
        ws.append(r)
    wb.save(dest)


def fake_form_rows_from_db(conn, s: Settings, n: int = 25, rng_seed: int = 2572) -> list[list]:
    """คำตอบปลอมจากผู้ต้องขังปลอมที่ยังไม่มีการจอง + กรณีที่ต้องตรวจ (ชื่อไม่พบ รอบไม่มี แดนผิด)"""
    if has_real_data(conn):
        raise RuntimeError("พบข้อมูลที่ไม่ใช่ข้อมูลปลอม")
    from .search import check_one
    rng = random.Random(rng_seed)
    rounds = conn.execute("SELECT * FROM rounds WHERE active = 1 ORDER BY visit_date, start_time").fetchall()
    free = [r for r in conn.execute(
        "SELECT p.id, p.full_name FROM prisoners p WHERE NOT EXISTS "
        "(SELECT 1 FROM bookings b WHERE b.prisoner_id = p.id AND b.status = 'active') ORDER BY p.code")]
    ok = [r for r in free if check_one(conn, s, r["id"])["elig"].can_book]
    rng.shuffle(ok)
    out = []

    def person(k):
        prov = rng.choice(list(PLACES))
        return {"title": rng.choice(FORM_TITLES[:3]), "name": f"{rng.choice(REL_FIRST)} {rng.choice(LAST)}",
                "nid": fake_nid(rng) if rng.random() < .8 else "", "age": rng.randint(18, 70),
                "relationship": rng.choice(RELATIONSHIPS),
                "address": f"{rng.randint(1, 199)}/{rng.randint(1, 9)} หมู่ {rng.randint(1, 12)} ต.ทดสอบ "
                           f"อ.{rng.choice(PLACES[prov])} จ.{prov}" if k == 0 else "",
                "phone": f"0{rng.randint(6, 9)}{rng.randint(0, 99999999):08d}" if k == 0 else ""}
    for i, p in enumerate(ok[:n]):
        r = rng.choice(rounds)
        day, period = form_visit_texts(r)
        ppl = [person(k) for k in range(rng.randint(1, 4))]
        name = ("นาย " if i % 4 == 0 else "") + p["full_name"]
        out.append(form_row(f"2026-12-{1 + i % 15:02d} {8 + i % 9:02d}:{i % 60:02d}:00", name,
                            rng.choice(s.wards), day, period, ppl))
    day, period = form_visit_texts(rounds[0])
    out.append(form_row("2026-12-16 09:00:00", "ชื่อไม่มีในระบบ ทดสอบ", s.wards[0], day, period, [person(0)]))
    out.append(form_row("2026-12-16 09:05:00", ok[n]["full_name"] if len(ok) > n else "ไม่มี ทดสอบ", s.wards[0],
                        "เสาร์ 23 มกราคม 2570", period, [person(0)]))
    out.append(form_row("2026-12-16 09:10:00", ok[n + 1]["full_name"] if len(ok) > n + 1 else "ไม่มี ทดสอบ", "99",
                        day, period, [person(0), person(1)], count=3))
    return out
