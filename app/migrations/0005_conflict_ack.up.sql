-- ยืนยันใช้ค่าแก้มือต่อค่า Excel หนึ่งค่า (ถ้า Excel เปลี่ยนอีก จะขึ้นหน้าความขัดแย้งใหม่)
ALTER TABLE prisoner_locks ADD COLUMN acked_at TEXT;
ALTER TABLE prisoner_locks ADD COLUMN acked_by INTEGER;
ALTER TABLE prisoner_locks ADD COLUMN ack_excel_value TEXT;
CREATE INDEX ix_import_issues_code ON import_issues(prisoner_code, kind);
