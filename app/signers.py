"""ชื่อ/ตำแหน่งผู้ลงนามในแบบฟอร์มจองเยี่ยม A5 — แก้ได้ในหน้าตั้งค่า (ผู้ดูแล) ผู้ใช้เลือกแบบนี้ 9 ธ.ค. 2569

เก็บในตาราง form_signers (ไม่ใช่ settings.toml เพราะเปลี่ยนบ่อย เช่น ย้ายตำแหน่ง/รักษาการ)
ประวัติการแก้อยู่ใน audit_log (action = form_signers_update)
ค่าว่าง = พิมพ์เป็นเส้นจุดให้เขียนเอง
"""
from __future__ import annotations

from . import audit

MAX_LEN = 300
MAX_LINES = 3
# key: (ป้ายในหน้าตั้งค่า, ค่าเริ่มต้น, หลายบรรทัดได้)
FIELDS = {
    "head_name": ("ชื่อหัวหน้าฝ่ายทัณฑปฏิบัติ", "", False),
    "head_position": ("ตำแหน่งหัวหน้าฝ่าย (ใต้ชื่อ)", "หัวหน้าฝ่ายทัณฑปฏิบัติ", True),
    "approver_name": ("ชื่อผู้อนุญาต", "", False),
    "approver_position": ("ตำแหน่งผู้อนุญาต (ใต้ชื่อ)",
                          "นักวิชาการอบรมและฝึกวิชาชีพชำนาญการพิเศษ\nปฏิบัติราชการแทน ผู้บัญชาการเรือนจำกลางเชียงใหม่", True),
}


class SignerError(ValueError):
    pass


def get_all(conn) -> dict[str, str]:
    saved = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM form_signers")}
    return {k: saved.get(k, default) for k, (_, default, _) in FIELDS.items()}


def clean(form) -> dict[str, str]:
    out = {}
    for k, (label, _, multi) in FIELDS.items():
        raw = (form.get(k) or "").replace("\r", "")
        lines = [" ".join(x.split()) for x in raw.split("\n")]
        lines = [x for x in lines if x]
        if not multi and len(lines) > 1:
            lines = [" ".join(lines)]
        if len(lines) > MAX_LINES:
            raise SignerError(f"{label} ได้ไม่เกิน {MAX_LINES} บรรทัด")
        v = "\n".join(lines)
        if len(v) > MAX_LEN:
            raise SignerError(f"{label} ยาวเกินไป (ไม่เกิน {MAX_LEN} ตัวอักษร)")
        out[k] = v
    return out


def save(conn, values: dict[str, str], *, user_id: int) -> dict:
    old = get_all(conn)
    changes = {k: {"old": old[k], "new": values[k]} for k in FIELDS if old[k] != values[k]}
    if not changes:
        return {}
    conn.execute("BEGIN IMMEDIATE")
    try:
        for k in changes:
            conn.execute(
                "INSERT INTO form_signers(key, value, updated_by) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_by = excluded.updated_by, "
                "updated_at = datetime('now')", (k, values[k], user_id))
        audit.record(conn, user_id, "form_signers_update", "settings", None, changes=changes)
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return changes
