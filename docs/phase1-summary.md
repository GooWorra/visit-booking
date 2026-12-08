# สรุปเฟส 1 (8 ธ.ค. 2569)

**เสร็จ:** โครง Flask + Waitress + SQLite WAL, migration 4 ชุดที่ย้อนกลับได้, ล็อกอิน 2 บทบาท + หมดเวลา, ไฟล์ตั้งค่า, ข้อมูลปลอม 300 ราย, หน้า "ค้นหาและตรวจสิทธิ" (responsive) · เทส 71 ข้อผ่าน (`pytest -q`) · ลองรันจริงแล้ว ล็อกอิน `demo-staff` ค้นหาได้ทั้งเดสก์ท็อป แท็บเล็ต และมือถือ

## โครงสร้าง
- `app/__init__.py` create_app (รัน migration + สร้างรอบเริ่มต้นจาก config อัตโนมัติ)
- `app/migrate.py` + `app/migrations/000N_*.{up,down}.sql`
  - 0001 users, audit_log · 0002 prisoners, prisoner_excel_values, prisoner_locks · 0003 rounds, bookings, relatives · 0004 import_batches, import_issues
- `app/config.py` ← `config/settings.toml` (ตรวจค่าตอนโหลด, ใช้ไฟล์อื่นได้ด้วย `VISIT_SETTINGS`)
- `app/auth.py` ล็อกอิน/ออก, `role_required`, หมดเวลา (`security.idle_timeout_minutes`), CSRF ทุก POST
- `app/eligibility.py` `check()` ฟังก์ชันล้วน คืนสถานะ open/blocked/booked + reasons + notes
- `app/search.py` หน้าจอ 1 · `app/settings_view.py` ดูค่าตั้ง (admin, อ่านอย่างเดียว) · `app/rounds.py`
- `app/audit.py` บันทึกลงตาราง `audit_log` เท่านั้น · `app/thai.py` วันที่ พ.ศ.
- `app/fake_data.py` + `scripts/seed_fake.py` (รหัสปลอมขึ้นต้น `99`, ปฏิเสธถ้าพบรหัสที่ไม่ใช่ข้อมูลปลอม)

## กฎที่บังคับแล้วในฐานข้อมูล
รหัส 10 หลักเป็นข้อความ · การจองที่มีผลได้ 1 ครั้งต่อคน (partial unique index; ยกเลิกแล้วจองใหม่ได้) · ยกเลิกต้องมีเวลาและเหตุผล · ญาติ ≤5 (trigger) · ผู้ประสานงานหลัก 1 คนต่อการจอง · ไม่มีคอลัมน์เลขบัตรประชาชน

## เตรียมไว้สำหรับเฟสถัดไป
- เฟส 2: `prisoner_excel_values` (ค่าจาก Excel), `prisoner_locks` (field: full_name/ptype/grade/ward), `prisoners.pending_review`, `import_batches`/`import_issues` · ข้อมูลปลอมมีล็อกชั้นที่ต่างจาก Excel 8 ราย
- เฟส 3: `rounds` (สร้างจาก config ครั้งแรก), `bookings` (channel, cancel_*), `relatives`

## ผู้ใช้ยืนยันแล้ว (8 ธ.ค. 2569)
1. ชื่อประเภทและชั้นสะกดตามไฟล์ Excel จริงแล้วใน `config/settings.toml` (ชั้นใน Excel คือ "ชั้นต้องปรับปรุง" / "ชั้นต้องปรับปรุงมาก" ไม่ใช่ "ชั้นปรับปรุง" ตามบรีฟ)
2. ผู้ต้องขังที่ "รอตรวจสอบ" ยังจองได้ (แสดงเป็นหมายเหตุเท่านั้น)
3. บรีฟไม่มีข้อ 14 ไม่เป็นไร
4. หน้าจัดการบัญชีใช้ `scripts/create_user.py` ไปก่อนได้

## รูปแบบไฟล์ Excel จริง (สำหรับเฟส 2, ตรวจเฉพาะหัวคอลัมน์และค่าหมวด ไม่ได้คัดลอกข้อมูลบุคคล)
- ชีตเดียว `Sheet1` · แถว 1 ชื่อรายงาน, แถว 2 ว่าง, **แถว 3 เป็นหัวคอลัมน์**, ข้อมูลเริ่มแถว 4 (~6,561 แถว)
- คอลัมน์: `รหัสผู้ต้องขัง` (ข้อความ 10 หลัก ไม่ซ้ำ) · `ชื่อ-นามสกุล` · `เลขประจำตัวประชาชน` (**ห้ามนำเข้า**) · `สถานะ` (ห้ามนำเข้า) · `ประเภทผู้ต้องขัง` · `ชั้นผู้ต้องขัง`
- ชั้น "ยังไม่ระบุชั้น" เป็นข้อความในเซลล์ ให้เก็บเป็น NULL (`eligibility.check` รับได้ทั้งสองแบบ)
- ไฟล์จริงห้ามคัดลอกเข้า repo หรือใช้ในเทส ให้สร้างไฟล์ Excel ปลอมรูปแบบเดียวกันสำหรับเทส
