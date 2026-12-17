# ระบบจองเยี่ยมญาติใกล้ชิด (Flask + Waitress + SQLite WAL)

- สเปคเต็ม: `docs/brief.md` · สถานะล่าสุด: `docs/phase*-summary.md` (อ่านไฟล์สรุปเฟสล่าสุดก่อนเริ่ม)
- ทำทีละเฟสตามบรีฟข้อ 15 แก้เฉพาะจุด ถ้าบรีฟขัดกันเองให้ถามผู้ใช้ ห้ามเดา
- ตอบผู้ใช้ภาษาไทย วันที่แสดงเป็น พ.ศ. (`app/thai.py`)

## ไฟล์หลัก
- `app/__init__.py` create_app · `run.py` เซิร์ฟเวอร์ Waitress
- `app/migrations/NNNN_name.up.sql` / `.down.sql` + `app/migrate.py` (ทุก migration ต้องย้อนกลับได้)
- `config/settings.toml` ค่าที่เปลี่ยนได้ทั้งหมด (เกณฑ์ชั้น ประเภทที่เปิดรับ โควตา รอบ แดน ช่องทาง เหตุผลยกเลิก)
- `deploy/*.ps1` ติดตั้งบริการ NSSM + firewall + Task Scheduler (`-DryRun` ไม่แก้ระบบ) · คู่มือ `docs/install.md`
- ฟีเจอร์ละไฟล์ใน `app/` และเทสละไฟล์ใน `tests/test_<feature>.py`

## คำสั่ง
- เทส: `.venv\Scripts\python -m pytest -q` (ส่งเฉพาะข้อผิดพลาด)
- ข้อมูลปลอม: `.venv\Scripts\python scripts\seed_fake.py --reset` · ไฟล์ Excel ปลอม: `scripts\make_fake_excel.py` · ไฟล์คำตอบ Google Form ปลอม: `scripts\make_fake_form_excel.py`
- รัน: `.venv\Scripts\python run.py` แล้วเปิด http://127.0.0.1:8080

## ห้าม
- ห้ามใช้ข้อมูลจริงในการพัฒนา/ทดสอบ ใช้ข้อมูลปลอม (รหัสปลอมขึ้นต้น `99`)
- ห้ามเก็บ/นำเข้าเลขบัตรประชาชนของ**ผู้ต้องขัง** (เลขบัตรของญาติเก็บได้ ไม่บังคับ ผู้ใช้ยืนยัน 9 ธ.ค. 2569 · เลขปลอมขึ้นต้น `0`)
- ห้าม log ข้อมูลส่วนบุคคลลงไฟล์ข้อความหรือ stdout ประวัติการแก้ไขเก็บในตาราง `audit_log` เท่านั้น
- ห้ามส่งข้อมูลออกนอกเครื่อง/ห้ามโหลดไฟล์จาก CDN (ใช้ในเครือข่ายภายใน)
- ห้ามเปิด/อ่าน/query ฐานข้อมูล ไฟล์สำรอง ไฟล์ Excel และโฟลเดอร์ `instance/` ด้วยวิธีใดก็ตาม (รวมถึง python/sqlite ผ่าน shell) เพราะเครื่องจริงมีข้อมูลผู้ต้องขัง · กฎ deny อยู่ใน `.claude/settings.json` · แก้ปัญหาบนเครื่องจริงให้ดู `instance/logs/service.log` โดยขอให้ผู้ใช้คัดลอกมาให้ และสถานะบริการ/Task Scheduler
