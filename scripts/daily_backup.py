"""สำรองฐานข้อมูลรายวัน (ให้ Task Scheduler เรียกวันละครั้ง): python scripts/daily_backup.py

รหัสออก: 0 = สำเร็จ · 2 = สำเร็จแต่พื้นที่ดิสก์เหลือน้อย · 1 = สำรองไม่สำเร็จ
ไฟล์สำรองเก็บตลอด ไม่ลบ · ผลการสำรองบันทึกใน audit_log และหน้าเว็บเตือนผู้ดูแลเมื่อมีปัญหา
ไม่พิมพ์ข้อมูลส่วนบุคคล (พิมพ์เฉพาะชื่อไฟล์ ขนาด และจำนวนแถว)"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import config, default_db_path  # noqa: E402
from app import daily_backup  # noqa: E402

settings = config.load()
db = os.environ.get("VISIT_DB") or str(default_db_path())
if not Path(db).is_file():
    sys.exit(f"ไม่พบฐานข้อมูล {db}")
try:
    r = daily_backup.run(db, settings, os.environ.get("BACKUP_DIR"))
except Exception as e:  # noqa: BLE001
    print(f"สำรองไม่สำเร็จ: {type(e).__name__}: {e}", file=sys.stderr)
    sys.exit(1)
print(f"สำรองแล้ว {r['file']} ({r['size_kb']} KB, {r['tables']} ตาราง {r['rows']} แถว) "
      f"พื้นที่ว่าง {r['free_mb']} MB · ไฟล์สำรองทั้งหมด {r['backup_count']} ไฟล์")
if r["low_disk"]:
    print(f"คำเตือน: พื้นที่ว่างน้อยกว่า {r['min_free_mb']} MB", file=sys.stderr)
    sys.exit(2)
