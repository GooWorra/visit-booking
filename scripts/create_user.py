"""สร้างบัญชีผู้ใช้: python scripts/create_user.py <username> <ชื่อที่แสดง> <admin|staff>
รหัสผ่านถามทางคีย์บอร์ด (ไม่แสดงบนจอ)"""
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import create_app  # noqa: E402
from app.auth import create_user  # noqa: E402
from app.db import connect  # noqa: E402

if len(sys.argv) != 4:
    print(__doc__)
    sys.exit(2)
app = create_app()
pw = getpass.getpass("รหัสผ่าน: ")
if pw != getpass.getpass("ยืนยันรหัสผ่าน: "):
    sys.exit("รหัสผ่านไม่ตรงกัน")
conn = connect(app.config["DATABASE"])
create_user(conn, sys.argv[1], sys.argv[2], pw, sys.argv[3])
print("สร้างบัญชีแล้ว")
