"""คืนฐานข้อมูลจากไฟล์สำรอง: python scripts/restore_backup.py <ไฟล์สำรอง.db> [--yes]

ต้องหยุดบริการก่อน (PowerShell แบบ admin: Stop-Service VisitBooking) แล้ว Start-Service VisitBooking หลังคืนค่า
สถานะปัจจุบันถูกเก็บเป็นไฟล์สำรอง before-restore ก่อนเสมอ จึงย้อนกลับได้
--list แสดงไฟล์สำรองที่มี (ใหม่สุดก่อน)"""
import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import config, default_db_path  # noqa: E402
from app import daily_backup  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("file", nargs="?")
ap.add_argument("--yes", action="store_true", help="ไม่ถามยืนยัน")
ap.add_argument("--list", action="store_true")
a = ap.parse_args()

settings = config.load()
db = os.environ.get("VISIT_DB") or str(default_db_path())
bdir = daily_backup.resolve_backup_dir(db, settings, os.environ.get("BACKUP_DIR"))
if a.list or not a.file:
    files = sorted(bdir.glob("visit-*.db"), reverse=True)
    print(f"โฟลเดอร์สำรอง: {bdir} ({len(files)} ไฟล์)")
    for f in files[:30]:
        print(f"  {f.name}  {f.stat().st_size // 1024} KB")
    sys.exit(0)

src = Path(a.file)
if not src.is_file():
    src = bdir / a.file
if not src.is_file():
    sys.exit(f"ไม่พบไฟล์ {a.file}")
counts = daily_backup.verify_backup(src)
print(f"ไฟล์สำรองตรวจแล้วสมบูรณ์: {len(counts)} ตาราง {sum(counts.values())} แถว")
if not a.yes and input("หยุดบริการแล้ว และต้องการคืนค่าจากไฟล์นี้? พิมพ์ y เพื่อยืนยัน: ").strip().lower() != "y":
    sys.exit("ยกเลิก")
safety = daily_backup.restore(src, db, bdir)
print("คืนค่าเรียบร้อย" + (f" · สถานะก่อนคืนค่าเก็บไว้ที่ {safety.name}" if safety else ""))
