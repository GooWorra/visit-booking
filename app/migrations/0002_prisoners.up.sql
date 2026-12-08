-- ค่าที่ใช้งานจริงของผู้ต้องขัง (อาจเป็นค่าแก้มือที่ถูกล็อก)
CREATE TABLE prisoners (
  id INTEGER PRIMARY KEY,
  code TEXT NOT NULL UNIQUE CHECK (length(code) = 10 AND code NOT GLOB '*[^0-9]*'),
  full_name TEXT NOT NULL CHECK (trim(full_name) <> ''),
  ptype TEXT NOT NULL,
  grade TEXT,            -- NULL = ยังไม่ระบุชั้น
  ward TEXT,             -- กรอกเองตอนรับจอง ไม่มีใน Excel
  pending_review INTEGER NOT NULL DEFAULT 0 CHECK (pending_review IN (0, 1)),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX ix_prisoners_name ON prisoners(full_name);

-- ค่าล่าสุดจากไฟล์ Excel (ใช้เทียบและคืนค่า)
CREATE TABLE prisoner_excel_values (
  prisoner_id INTEGER PRIMARY KEY REFERENCES prisoners(id) ON DELETE CASCADE,
  full_name TEXT NOT NULL,
  ptype TEXT NOT NULL,
  grade TEXT,
  import_batch_id INTEGER,
  imported_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ฟิลด์ที่แก้มือแล้ว ไม่ถูกทับเมื่อนำเข้าใหม่
CREATE TABLE prisoner_locks (
  prisoner_id INTEGER NOT NULL REFERENCES prisoners(id) ON DELETE CASCADE,
  field TEXT NOT NULL CHECK (field IN ('full_name', 'ptype', 'grade', 'ward')),
  locked_at TEXT NOT NULL DEFAULT (datetime('now')),
  locked_by INTEGER REFERENCES users(id),
  PRIMARY KEY (prisoner_id, field)
);
