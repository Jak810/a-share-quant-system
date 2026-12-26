CREATE TABLE IF NOT EXISTS mobile_login_attempts (
  ip_hash TEXT PRIMARY KEY,
  window_started_at INTEGER NOT NULL,
  attempts INTEGER NOT NULL CHECK(attempts >= 0)
);
CREATE INDEX IF NOT EXISTS idx_mobile_login_attempts_window ON mobile_login_attempts(window_started_at);
