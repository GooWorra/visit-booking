"""สร้างไฟล์คำตอบ Google Form ปลอม (หัวคอลัมน์เหมือนฟอร์มจริง) จากฐานข้อมูลปลอม สำหรับลองหน้านำเข้าการจอง

python scripts/make_fake_form_excel.py [ไฟล์ปลายทาง]   (ค่าเริ่มต้น instance/fake-form.xlsx)"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import create_app  # noqa: E402
from app.db import connect  # noqa: E402
from app.fake_data import fake_form_rows_from_db, write_fake_form_excel  # noqa: E402

app = create_app()
dest = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(app.instance_path) / "fake-form.xlsx"
conn = connect(app.config["DATABASE"])
rows = fake_form_rows_from_db(conn, app.config["SETTINGS"])
write_fake_form_excel(dest, rows)
print(f"สร้าง {dest} ({len(rows)} แถว ข้อมูลปลอม)")
