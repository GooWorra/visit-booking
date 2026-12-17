-- นำเข้าการจองจาก Google Form (ผู้ใช้ขอ 17 ธ.ค. 2569): จำแถวที่นำเข้าแล้ว กันจองซ้ำเมื่อนำเข้าไฟล์เดิมอีกครั้ง
-- row_key = sha256 ของ (ประทับเวลา + ชื่อผู้ต้องขัง + ชื่อผู้ขอ) ไม่เก็บข้อมูลส่วนบุคคลตรง ๆ
CREATE TABLE form_import_rows (
  row_key TEXT PRIMARY KEY,
  booking_id INTEGER REFERENCES bookings(id),
  imported_at TEXT NOT NULL DEFAULT (datetime('now')),
  imported_by INTEGER REFERENCES users(id)
);
