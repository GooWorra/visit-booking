-- หน้าจอ 13: เงื่อนไขการเยี่ยม (ผู้ดูแลพิมพ์เอง แถวเดียว)
CREATE TABLE visit_conditions (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  body TEXT NOT NULL DEFAULT '',
  updated_at TEXT,
  updated_by INTEGER REFERENCES users(id)
);
INSERT INTO visit_conditions(id, body) VALUES (1, '');
