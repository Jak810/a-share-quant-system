PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS mobile_sessions (
  session_hash TEXT PRIMARY KEY,
  expires_at INTEGER NOT NULL,
  created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_mobile_sessions_expiry ON mobile_sessions(expires_at);

CREATE TABLE IF NOT EXISTS mobile_login_attempts (
  ip_hash TEXT PRIMARY KEY,
  window_started_at INTEGER NOT NULL,
  attempts INTEGER NOT NULL CHECK(attempts >= 0)
);
CREATE INDEX IF NOT EXISTS idx_mobile_login_attempts_window ON mobile_login_attempts(window_started_at);

-- Mirrors only the read-model fields needed by the phone dashboard.
-- No broker credentials, live orders, or real-account data belong here.
CREATE TABLE IF NOT EXISTS paper_accounts (
  account_id TEXT PRIMARY KEY,
  initial_cash REAL NOT NULL CHECK(initial_cash > 0),
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_sessions (
  account_id TEXT NOT NULL REFERENCES paper_accounts(account_id),
  session_date TEXT NOT NULL,
  cash REAL NOT NULL,
  market_value REAL NOT NULL,
  total_asset REAL NOT NULL,
  realized_pnl REAL NOT NULL,
  unrealized_pnl REAL NOT NULL,
  positions_json TEXT NOT NULL,
  data_sha256 TEXT NOT NULL,
  calendar_sha256 TEXT NOT NULL,
  payload_sha256 TEXT NOT NULL,
  PRIMARY KEY(account_id, session_date)
);
CREATE INDEX IF NOT EXISTS idx_paper_sessions_latest
  ON paper_sessions(account_id, session_date DESC);

-- Import idempotency and recoverable PAPER backup packages.
CREATE TABLE IF NOT EXISTS paper_import_batches (
  batch_id TEXT PRIMARY KEY,
  account_id TEXT NOT NULL,
  payload_sha256 TEXT NOT NULL,
  imported_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_paper_import_batches_account ON paper_import_batches(account_id);
CREATE TABLE IF NOT EXISTS paper_backups (
  backup_id TEXT PRIMARY KEY,
  account_id TEXT NOT NULL,
  payload_sha256 TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_paper_backups_account_created ON paper_backups(account_id, created_at DESC);

CREATE TABLE IF NOT EXISTS paper_orders (
  order_id TEXT PRIMARY KEY,
  account_id TEXT NOT NULL,
  code TEXT NOT NULL,
  side TEXT NOT NULL,
  quantity INTEGER NOT NULL,
  status TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_alerts (
  alert_id TEXT PRIMARY KEY,
  severity TEXT NOT NULL,
  message TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_reports (
  report_id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_approvals (
  request_sha256 TEXT NOT NULL,
  approver_id TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  PRIMARY KEY(request_sha256, approver_id)
);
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
