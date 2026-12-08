DROP INDEX ix_import_issues_code;
ALTER TABLE prisoner_locks DROP COLUMN ack_excel_value;
ALTER TABLE prisoner_locks DROP COLUMN acked_by;
ALTER TABLE prisoner_locks DROP COLUMN acked_at;
