"""นำเข้ารายชื่อผู้ต้องขังจาก Excel: อ่านไฟล์ → วางแผน (ตัวอย่าง) → นำเข้าแบบ all-or-nothing

- อ่านเฉพาะคอลัมน์ รหัส / ชื่อ / ประเภท / ชั้น ไม่อ่านค่าคอลัมน์เลขบัตรประชาชนและสถานะเลย
- ไม่แก้ไฟล์ต้นฉบับ (อ่านจากไบต์ในหน่วยความจำแบบ read-only)
- ค่าที่ล็อก (แก้มือ) ไม่ถูกทับ, ไม่แตะตารางการจอง
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field

from . import audit, eligibility
from .config import Settings

COL_CODE = "รหัสผู้ต้องขัง"
COL_NAME = "ชื่อ-นามสกุล"
COL_TYPE = "ประเภทผู้ต้องขัง"
COL_GRADE = "ชั้นผู้ต้องขัง"
REQUIRED = (COL_CODE, COL_NAME, COL_TYPE, COL_GRADE)
HEADER_SEARCH_ROWS = 10           # หัวคอลัมน์ไฟล์จริงอยู่แถว 3 แต่ยอมให้เลื่อนได้เล็กน้อย
FIELDS = ("full_name", "ptype", "grade")
FIELD_LABELS = {"full_name": "ชื่อ–นามสกุล", "ptype": "ประเภท", "grade": "ชั้น", "ward": "แดน"}
_CODE = re.compile(r"^\d{10}$")


class ImportFileError(ValueError):
    """ไฟล์ทั้งไฟล์ใช้ไม่ได้ (ไม่ใช่ปัญหารายแถว)"""


@dataclass
class Row:
    row_no: int
    code: str
    full_name: str
    ptype: str
    grade: str | None

    def as_list(self) -> list:
        return [self.row_no, self.code, self.full_name, self.ptype, self.grade]


@dataclass
class Parsed:
    rows: list[Row] = field(default_factory=list)
    problems: list[tuple[int, str | None, str]] = field(default_factory=list)  # (แถว, รหัส, ข้อความ)

    def to_json(self) -> dict:
        return {"rows": [r.as_list() for r in self.rows], "problems": [list(p) for p in self.problems]}

    @classmethod
    def from_json(cls, d: dict) -> "Parsed":
        return cls([Row(*r) for r in d["rows"]], [tuple(p) for p in d["problems"]])


def _text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return " ".join(str(v).split())


def parse(data: bytes, s: Settings) -> Parsed:
    from openpyxl import load_workbook

    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as e:  # ไฟล์เสีย/ไม่ใช่ xlsx
        raise ImportFileError("เปิดไฟล์ไม่ได้ ต้องเป็นไฟล์ Excel (.xlsx)") from e
    try:
        ws = wb.worksheets[0]
        it = ws.iter_rows(values_only=True)
        idx = None
        header_row = 0
        for header_row, cells in enumerate(it, start=1):
            names = [_text(c) for c in cells]
            if COL_CODE in names:
                missing = [c for c in REQUIRED if c not in names]
                if missing:
                    raise ImportFileError("ไม่พบคอลัมน์: " + ", ".join(missing))
                idx = [names.index(c) for c in REQUIRED]
                break
            if header_row >= HEADER_SEARCH_ROWS:
                break
        if idx is None:
            raise ImportFileError(f"ไม่พบหัวคอลัมน์ “{COL_CODE}” ใน {HEADER_SEARCH_ROWS} แถวแรก (ไฟล์ปกติอยู่แถว 3)")

        out = Parsed()
        seen: dict[str, int] = {}
        grades = set(s.grade_order)
        width = max(idx) + 1
        for row_no, cells in enumerate(it, start=header_row + 1):
            cells = tuple(cells[:width]) + (None,) * (width - len(cells[:width]))
            code, name, ptype, grade = (_text(cells[i]) for i in idx)  # อ่านเฉพาะ 4 คอลัมน์นี้
            if not (code or name or ptype or grade):
                continue
            errs = []
            if not _CODE.match(code):
                errs.append("รหัสต้องเป็นตัวเลข 10 หลัก")
            if not name:
                errs.append("ไม่มีชื่อ–นามสกุล")
            if ptype not in s.prisoner_types:
                errs.append(f"ไม่รู้จักประเภท “{ptype}”" if ptype else "ไม่มีประเภท")
            g = None if grade in ("", eligibility.NO_GRADE) else grade
            if g is not None and g not in grades:
                errs.append(f"ไม่รู้จักชั้น “{grade}”")
            if errs:
                out.problems.append((row_no, code or None, "; ".join(errs)))
                continue
            if code in seen:
                out.problems.append((row_no, code, f"รหัสซ้ำกับแถว {seen[code]}"))
                continue
            seen[code] = row_no
            out.rows.append(Row(row_no, code, name, ptype, g))
        # รหัสซ้ำ: ไม่รู้ว่าแถวไหนถูก จึงไม่นำเข้าทั้งสองแถว
        dup = {p[1] for p in out.problems if p[2].startswith("รหัสซ้ำ")}
        for r in [r for r in out.rows if r.code in dup]:
            out.problems.append((r.row_no, r.code, "รหัสซ้ำในไฟล์"))
        out.rows = [r for r in out.rows if r.code not in dup]
        out.problems.sort(key=lambda p: p[0])
        if not out.rows and not out.problems:
            raise ImportFileError("ไม่มีข้อมูลผู้ต้องขังในไฟล์")
        return out
    finally:
        wb.close()


@dataclass
class Plan:
    new: list[Row] = field(default_factory=list)
    updated: list[tuple[Row, dict]] = field(default_factory=list)        # changes: field -> (เดิม, ใหม่)
    review: list[tuple[str, str, list[str]]] = field(default_factory=list)  # (รหัส, ชื่อ, เหตุผล)
    conflicts: list[tuple[str, str, str, str | None, str | None]] = field(default_factory=list)
    unchanged: int = 0
    problems: list = field(default_factory=list)

    @property
    def counts(self) -> dict:
        return {"new": len(self.new), "updated": len(self.updated), "problem": len(self.problems),
                "review": len(self.review), "conflict": len(self.conflicts), "unchanged": self.unchanged}


def _existing(conn) -> dict[str, dict]:
    sql = """
    SELECT p.id, p.code, p.full_name, p.ptype, p.grade, p.pending_review,
           e.prisoner_id IS NOT NULL AS has_excel,
           (SELECT group_concat(field) FROM prisoner_locks l WHERE l.prisoner_id = p.id) AS locks,
           EXISTS (SELECT 1 FROM bookings b WHERE b.prisoner_id = p.id AND b.status = 'active') AS booked
    FROM prisoners p LEFT JOIN prisoner_excel_values e ON e.prisoner_id = p.id"""
    out = {}
    for r in conn.execute(sql):
        d = dict(r)
        d["locks"] = set((d["locks"] or "").split(",")) - {""}
        out[d["code"]] = d
    return out


def plan(conn, s: Settings, parsed: Parsed) -> Plan:
    pl = Plan(problems=list(parsed.problems))
    existing = _existing(conn)
    in_file = set()
    label = FIELD_LABELS
    for row in parsed.rows:
        in_file.add(row.code)
        cur = existing.get(row.code)
        if cur is None:
            pl.new.append(row)
            continue
        changes, reasons = {}, []
        effective = {}
        for f in FIELDS:
            new = getattr(row, f)
            if f in cur["locks"]:
                effective[f] = cur[f]
                if cur[f] != new:
                    pl.conflicts.append((row.code, cur["full_name"], f, cur[f], new))
            else:
                effective[f] = new
                if cur[f] != new:
                    changes[f] = (cur[f], new)
        if "full_name" in changes:
            reasons.append(f"ชื่อเปลี่ยนจาก “{cur['full_name']}” เป็น “{row.full_name}” (รหัสเดิม)")
        if cur["booked"] and ("ptype" in changes or "grade" in changes):
            e = eligibility.check(s, effective["ptype"], effective["grade"], ward="-")
            if e.reasons:
                reasons.append("มีการจองอยู่แต่ข้อมูลใหม่ไม่ผ่านเกณฑ์: " + "; ".join(e.reasons))
        if reasons:
            pl.review.append((row.code, row.full_name, reasons))
        if changes:
            pl.updated.append((row, changes))
        elif not reasons:
            pl.unchanged += 1
    for code, cur in existing.items():
        if code not in in_file and cur["has_excel"]:
            pl.review.append((code, cur["full_name"], ["ไม่พบในไฟล์ Excel ที่นำเข้า (อาจพ้นโทษ/ย้าย)"]))
    return pl


def apply(conn, s: Settings, parsed: Parsed, *, user_id: int | None, filename: str,
          sha256: str, backup_path: str | None) -> tuple[int, Plan]:
    """นำเข้าทั้งหมดในธุรกรรมเดียว ถ้าพังกลางทางจะไม่มีอะไรเปลี่ยน"""
    conn.execute("BEGIN IMMEDIATE")
    try:
        pl = plan(conn, s, parsed)
        c = pl.counts
        batch = conn.execute(
            "INSERT INTO import_batches(filename, file_sha256, imported_by, backup_path, count_new, "
            "count_updated, count_problem, count_review) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (filename, sha256, user_id, backup_path, c["new"], c["updated"], c["problem"], c["review"]),
        ).lastrowid
        for r in pl.new:
            pid = conn.execute("INSERT INTO prisoners(code, full_name, ptype, grade) VALUES (?, ?, ?, ?)",
                               (r.code, r.full_name, r.ptype, r.grade)).lastrowid
            audit.record(conn, user_id, "prisoner_import_new", "prisoner", pid, batch=batch)
        for r, changes in pl.updated:
            sets = ", ".join(f"{f} = ?" for f in changes)
            pid = conn.execute(f"UPDATE prisoners SET {sets}, updated_at = datetime('now') WHERE code = ? "
                               "RETURNING id", (*(v[1] for v in changes.values()), r.code)).fetchone()[0]
            for f, (old, new) in changes.items():
                audit.record(conn, user_id, "prisoner_import_update", "prisoner", pid,
                             field=f, old=old, new=new, batch=batch)
        conn.executemany(
            "INSERT INTO prisoner_excel_values(prisoner_id, full_name, ptype, grade, import_batch_id, imported_at) "
            "SELECT id, ?, ?, ?, ?, datetime('now') FROM prisoners WHERE code = ? "
            "ON CONFLICT(prisoner_id) DO UPDATE SET full_name = excluded.full_name, ptype = excluded.ptype, "
            "grade = excluded.grade, import_batch_id = excluded.import_batch_id, imported_at = excluded.imported_at",
            [(r.full_name, r.ptype, r.grade, batch, r.code) for r in parsed.rows])
        conn.executemany("INSERT INTO import_issues(batch_id, row_no, prisoner_code, kind, message) "
                         "VALUES (?, ?, ?, 'problem', ?)", [(batch, *p) for p in pl.problems])
        for code, _name, reasons in pl.review:
            for msg in reasons:
                if conn.execute("SELECT 1 FROM import_issues WHERE prisoner_code = ? AND kind = 'review' "
                                "AND message = ? AND resolved_at IS NULL", (code, msg)).fetchone():
                    continue
                conn.execute("INSERT INTO import_issues(batch_id, prisoner_code, kind, message) "
                             "VALUES (?, ?, 'review', ?)", (batch, code, msg))
            conn.execute("UPDATE prisoners SET pending_review = 1 WHERE code = ?", (code,))
        audit.record(conn, user_id, "excel_import", "import_batch", batch, filename=filename,
                     sha256=sha256, backup=backup_path, **c)
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return batch, pl
