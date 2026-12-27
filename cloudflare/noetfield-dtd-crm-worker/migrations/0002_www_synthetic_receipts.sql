-- Synthetic WWW intake probes only. No contact fields or CRM business entities.
CREATE TABLE IF NOT EXISTS corp_crm_www_test_receipts (
  request_id TEXT PRIMARY KEY NOT NULL,
  intake_id TEXT NOT NULL UNIQUE,
  payload_sha256 TEXT NOT NULL CHECK(length(payload_sha256)=64),
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_corp_crm_www_test_receipts_created
  ON corp_crm_www_test_receipts(created_at);
