-- เลขประจำตัวประชาชนของญาติ (ไม่บังคับ, เก็บ 13 หลักเป็นข้อความ) ผู้ใช้ยืนยัน 8–9 ธ.ค. 2569
-- เลขบัตรของผู้ต้องขังยังห้ามนำเข้าเหมือนเดิม
ALTER TABLE relatives ADD COLUMN national_id TEXT
  CHECK (national_id IS NULL OR (length(national_id) = 13 AND national_id NOT GLOB '*[^0-9]*'));
CREATE INDEX idx_relatives_national_id ON relatives(national_id);
