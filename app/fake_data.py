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


def _booking(conn, rng, s, pid, rid, uid, stats, cancel=None, note=None):
    bid = conn.execute("INSERT INTO bookings(prisoner_id, round_id, channel, created_by, updated_by) "
                       "VALUES (?, ?, ?, ?, ?)", (pid, rid, rng.choice(s.channels), uid, uid)).lastrowid
    k = rng.randint(1, s.max_relatives)
    primary = rng.randrange(k)
    for i in range(k):
        prov = rng.choice(list(PLACES))
        conn.execute(
            "INSERT INTO relatives(booking_id, title, first_name, last_name, relationship, phone, "
            "province, district, is_primary) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (bid, rng.choice(s.relative_titles), rng.choice(REL_FIRST), rng.choice(LAST),
             rng.choice(RELATIONSHIPS), f"0{rng.randint(6, 9)}{rng.randint(0, 99999999):08d}" if rng.random() < .8 else None,
             prov, rng.choice(PLACES[prov]), int(i == primary)))
        stats["relatives"] += 1
    stats["bookings"] += 1
    if cancel:
        conn.execute("UPDATE bookings SET status = 'cancelled', cancelled_at = datetime('now'), cancelled_by = ?, "
                     "cancel_reason = ?, cancel_note = ? WHERE id = ?", (uid, cancel, note, bid))
        stats["cancelled"] += 1
    return bid
