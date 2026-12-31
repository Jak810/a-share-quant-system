CREATE TABLE IF NOT EXISTS paper_market (
  code TEXT PRIMARY KEY,
  price REAL NOT NULL,
  exchange_timestamp TEXT NOT NULL,
  received_timestamp TEXT NOT NULL,
  label TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_strategies (
  strategy_id TEXT PRIMARY KEY,
  family TEXT NOT NULL,
  status TEXT NOT NULL,
  label TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_signals (
  signal_id TEXT PRIMARY KEY,
  code TEXT NOT NULL,
  family TEXT NOT NULL,
  label TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_risk (
  risk_id TEXT PRIMARY KEY,
  summary TEXT NOT NULL,
  label TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_notifications (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  notification_id TEXT NOT NULL UNIQUE,
  body TEXT NOT NULL,
  label TEXT NOT NULL,
  created_at TEXT NOT NULL
);
