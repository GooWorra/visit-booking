-- ที่อยู่เต็มของญาติ (ไม่บังคับ) ใช้พิมพ์ในแบบฟอร์มจองเยี่ยม A5 · ผู้ใช้ยืนยัน 9 ธ.ค. 2569
ALTER TABLE relatives ADD COLUMN address TEXT CHECK (address IS NULL OR length(address) <= 300);

-- ชื่อ/ตำแหน่งผู้ลงนามในแบบฟอร์ม แก้ได้ในหน้าตั้งค่า (ผู้ดูแล) ประวัติการแก้อยู่ใน audit_log
CREATE TABLE form_signers (
  key TEXT PRIMARY KEY CHECK (key IN ('head_name', 'head_position', 'approver_name', 'approver_position')),
  value TEXT NOT NULL DEFAULT '' CHECK (length(value) <= 300),
  updated_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_by INTEGER REFERENCES users(id)
);
