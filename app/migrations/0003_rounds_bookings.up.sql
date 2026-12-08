CREATE TABLE rounds (
  id INTEGER PRIMARY KEY,
  visit_date TEXT NOT NULL,      -- YYYY-MM-DD (ค.ศ.)
  period_key TEXT NOT NULL,
  label TEXT NOT NULL,
  start_time TEXT NOT NULL,
  end_time TEXT NOT NULL,
  quota INTEGER NOT NULL CHECK (quota > 0),
  active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
  UNIQUE (visit_date, period_key)
);

CREATE TABLE bookings (
  id INTEGER PRIMARY KEY,
  prisoner_id INTEGER NOT NULL REFERENCES prisoners(id),
  round_id INTEGER NOT NULL REFERENCES rounds(id),
  channel TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'cancelled')),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  created_by INTEGER REFERENCES users(id),
  updated_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_by INTEGER REFERENCES users(id),
  cancelled_at TEXT,
  cancelled_by INTEGER REFERENCES users(id),
  cancel_reason TEXT,
  cancel_note TEXT,
  CHECK (status = 'active' OR (cancelled_at IS NOT NULL AND cancel_reason IS NOT NULL))
);
-- 1 การจองที่ยังมีผลต่อผู้ต้องขัง
CREATE UNIQUE INDEX ux_bookings_one_active ON bookings(prisoner_id) WHERE status = 'active';
CREATE INDEX ix_bookings_round ON bookings(round_id, status);

CREATE TABLE relatives (
  id INTEGER PRIMARY KEY,
  booking_id INTEGER NOT NULL REFERENCES bookings(id) ON DELETE CASCADE,
  title TEXT NOT NULL,
  first_name TEXT NOT NULL CHECK (trim(first_name) <> ''),
  last_name TEXT NOT NULL CHECK (trim(last_name) <> ''),
  relationship TEXT NOT NULL CHECK (trim(relationship) <> ''),
  phone TEXT,
  province TEXT,
  district TEXT,
  is_primary INTEGER NOT NULL DEFAULT 0 CHECK (is_primary IN (0, 1)),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
-- ผู้ประสานงานหลักได้คนเดียวต่อการจอง
CREATE UNIQUE INDEX ux_relatives_one_primary ON relatives(booking_id) WHERE is_primary = 1;
-- ญาติสูงสุด 5 คนต่อการจอง (กันซ้ำที่ชั้นฐานข้อมูล แอปตรวจและแจ้งสาเหตุก่อน)
CREATE TRIGGER tr_relatives_max5 BEFORE INSERT ON relatives
WHEN (SELECT count(*) FROM relatives WHERE booking_id = NEW.booking_id) >= 5
BEGIN SELECT RAISE(ABORT, 'ญาติเกิน 5 คนต่อการจอง'); END;
