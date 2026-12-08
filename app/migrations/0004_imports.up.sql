CREATE TABLE import_batches (
  id INTEGER PRIMARY KEY,
  filename TEXT NOT NULL,
  file_sha256 TEXT NOT NULL,
  imported_at TEXT NOT NULL DEFAULT (datetime('now')),
  imported_by INTEGER REFERENCES users(id),
  backup_path TEXT,
  count_new INTEGER NOT NULL DEFAULT 0,
  count_updated INTEGER NOT NULL DEFAULT 0,
  count_problem INTEGER NOT NULL DEFAULT 0,
  count_review INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'applied' CHECK (status IN ('applied', 'rolled_back'))
);

CREATE TABLE import_issues (
  id INTEGER PRIMARY KEY,
  batch_id INTEGER NOT NULL REFERENCES import_batches(id) ON DELETE CASCADE,
  row_no INTEGER,
  prisoner_code TEXT,
  kind TEXT NOT NULL CHECK (kind IN ('problem', 'review', 'conflict')),
  message TEXT NOT NULL,
  resolved_at TEXT,
  resolved_by INTEGER REFERENCES users(id)
);
