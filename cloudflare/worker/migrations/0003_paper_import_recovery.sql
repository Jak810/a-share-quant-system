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
