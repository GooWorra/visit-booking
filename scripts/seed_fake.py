"""สร้างข้อมูลปลอม: python scripts/seed_fake.py [--reset] [-n 300]

--reset ลบฐานข้อมูลเดิมแล้วสร้างใหม่ (ปฏิเสธถ้าพบรหัสที่ไม่ใช่ข้อมูลปลอม)
บัญชีทดสอบ: demo-admin / demo-staff (รหัสผ่านดู app/fake_data.py DEMO_PASSWORD)"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import create_app  # noqa: E402
from app.db import connect  # noqa: E402
from app.fake_data import has_real_data, seed  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--reset", action="store_true")
ap.add_argument("-n", type=int, default=300)
a = ap.parse_args()

app = create_app()
db_path = Path(app.config["DATABASE"])
conn = connect(db_path)
if has_real_data(conn):
    sys.exit("พบข้อมูลที่ไม่ใช่ข้อมูลปลอมในฐานข้อมูล — ยกเลิก")
if a.reset:
    conn.close()
    for suffix in ("", "-wal", "-shm"):
        Path(str(db_path) + suffix).unlink(missing_ok=True)
    app = create_app()
    conn = connect(db_path)
elif conn.execute("SELECT 1 FROM prisoners LIMIT 1").fetchone():
    sys.exit("มีข้อมูลอยู่แล้ว ใช้ --reset เพื่อสร้างใหม่")
print("สร้างข้อมูลปลอม:", seed(conn, app.config["SETTINGS"], n=a.n))
