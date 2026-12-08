# ระบบจองเยี่ยมญาติใกล้ชิด เรือนจำกลางเชียงใหม่

เว็บภายในสำหรับเจ้าหน้าที่ (Flask + Waitress + SQLite WAL) สเปค: `docs/brief.md`

## ติดตั้งสำหรับพัฒนา (Python 3.12)

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

## ใช้งาน

```powershell
.venv\Scripts\python scripts\seed_fake.py --reset
```

```powershell
.venv\Scripts\python run.py
```

เปิด http://127.0.0.1:8080 · บัญชีทดสอบ `demo-admin` / `demo-staff` (รหัสผ่านอยู่ใน `app/fake_data.py`, ใช้กับข้อมูลปลอมเท่านั้น)
ให้เครื่องอื่นในเครือข่ายภายในเข้าได้: `run.py --host 0.0.0.0`

สร้างบัญชีจริง: `.venv\Scripts\python scripts\create_user.py <username> <ชื่อ> <admin|staff>`

## ติดตั้งบนเครื่องจริง (บริการ Windows + สำรองรายวัน)

ดู `docs/install.md` · สคริปต์ `deploy/install.ps1`, `deploy/uninstall.ps1` (มี `-DryRun`)
สำรองเอง: `scripts/daily_backup.py` · คืนค่า: `scripts/restore_backup.py --list`

## migration

```powershell
.venv\Scripts\python -m app.migrate status
```

`up` ใช้ทั้งหมด (ทำอัตโนมัติเมื่อเปิดโปรแกรม) · `down N` ย้อนกลับ N ขั้น

## ทดสอบ

```powershell
.venv\Scripts\python -m pytest -q
```
