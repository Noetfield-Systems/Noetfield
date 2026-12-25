-- DEMAND TO DEAL + Noetfield Corporate CRM on the existing Cloudflare D1 database.
-- This migration is SQLite/D1-native. No Supabase, Postgres, Railway or external DB.
-- DTD leads remain the durable intake source; these tables add canonical CRM entities.

CREATE TABLE IF NOT EXISTS corp_crm_accounts (
  id TEXT PRIMARY KEY NOT NULL,
  normalized_name TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  website TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL DEFAULT 'buyer',
  sector TEXT NOT NULL DEFAULT 'other',
  country TEXT NOT NULL DEFAULT '',
  owner TEXT NOT NULL,
  notes TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS corp_crm_people (
  id TEXT PRIMARY KEY NOT NULL,
  account_id TEXT NOT NULL REFERENCES corp_crm_accounts(id),
  full_name TEXT NOT NULL,
  email TEXT NOT NULL DEFAULT '',
  role TEXT NOT NULL DEFAULT '',
  consent_marketing INTEGER NOT NULL DEFAULT 0 CHECK (consent_marketing IN (0,1)),
  source_ref TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_corp_crm_people_email
  ON corp_crm_people(account_id, lower(email)) WHERE email <> '';

CREATE TABLE IF NOT EXISTS corp_crm_deals (
  id TEXT PRIMARY KEY NOT NULL,
  account_id TEXT NOT NULL REFERENCES corp_crm_accounts(id),
  person_id TEXT REFERENCES corp_crm_people(id),
  source_intake_id TEXT UNIQUE REFERENCES leads(id),
  referrer_account_id TEXT REFERENCES corp_crm_accounts(id),
  offer TEXT NOT NULL,
  stage TEXT NOT NULL DEFAULT 'NEW',
  estimated_minor INTEGER NOT NULL DEFAULT 0 CHECK (estimated_minor >= 0),
  currency TEXT NOT NULL DEFAULT 'cad' CHECK (currency IN ('cad','usd')),
  owner TEXT NOT NULL,
  next_action TEXT NOT NULL,
  next_date TEXT,
  source_channel TEXT NOT NULL DEFAULT 'manual',
  summary TEXT NOT NULL DEFAULT '',
  accepted_scope_url TEXT NOT NULL DEFAULT '',
  revision INTEGER NOT NULL DEFAULT 0,
  engineering_stream TEXT NOT NULL DEFAULT '',
  engineering_practice TEXT NOT NULL DEFAULT '',
  engineering_offer TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_corp_crm_deals_pipeline
  ON corp_crm_deals(stage,next_date,owner);
CREATE INDEX IF NOT EXISTS idx_corp_crm_deals_account
  ON corp_crm_deals(account_id,updated_at DESC);

CREATE TABLE IF NOT EXISTS corp_crm_activities (
  id TEXT PRIMARY KEY NOT NULL,
  deal_id TEXT NOT NULL REFERENCES corp_crm_deals(id),
  kind TEXT NOT NULL,
  actor TEXT NOT NULL,
  note TEXT NOT NULL,
  evidence_url TEXT NOT NULL DEFAULT '',
  source_status TEXT NOT NULL DEFAULT 'OPERATOR_REPORTED',
  external_event_id TEXT UNIQUE,
  decision_data TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_corp_crm_activities_timeline
  ON corp_crm_activities(deal_id,created_at DESC);

CREATE TABLE IF NOT EXISTS corp_crm_dtd_events (
  event_id TEXT PRIMARY KEY NOT NULL,
  source_system TEXT NOT NULL DEFAULT 'demand-to-deal',
  lead_id TEXT NOT NULL UNIQUE REFERENCES leads(id),
  payload_sha256 TEXT NOT NULL,
  account_id TEXT NOT NULL REFERENCES corp_crm_accounts(id),
  person_id TEXT NOT NULL REFERENCES corp_crm_people(id),
  deal_id TEXT NOT NULL UNIQUE REFERENCES corp_crm_deals(id),
  callback_url TEXT NOT NULL,
  current_dtd_stage TEXT NOT NULL,
  notification_status TEXT NOT NULL DEFAULT 'not_configured',
  notification_message_id TEXT NOT NULL DEFAULT '',
  notification_error TEXT NOT NULL DEFAULT '',
  callback_status TEXT NOT NULL DEFAULT 'not_attempted',
  callback_http_status INTEGER,
  callback_attempted_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_corp_crm_dtd_created
  ON corp_crm_dtd_events(created_at DESC);

-- Keep terminal relationship dispositions effective across operator writes.
CREATE TRIGGER IF NOT EXISTS crm_enforce_terminal_decision
BEFORE INSERT ON corp_crm_activities
WHEN NEW.kind = 'RELATIONSHIP_DECISION'
BEGIN
  SELECT CASE
    WHEN EXISTS (
      SELECT 1
      FROM corp_crm_activities prior
      WHERE prior.deal_id = NEW.deal_id
        AND prior.kind = 'RELATIONSHIP_DECISION'
        AND json_extract(prior.decision_data,'$.decision')
            IN ('ARCHIVE','EXCLUDE_PROJECT','DO_NOT_REENGAGE','STOP_ADDRESS')
      ORDER BY prior.created_at DESC, prior.id DESC
      LIMIT 1
    )
    AND json_extract(NEW.decision_data,'$.decision')
        NOT IN ('ARCHIVE','EXCLUDE_PROJECT','DO_NOT_REENGAGE','STOP_ADDRESS')
    THEN RAISE(ABORT,'CLOSED_RELATIONSHIP_REQUIRES_FOUNDER_REVERSAL')
  END;

  UPDATE corp_crm_deals
  SET stage='LOST', next_date=NULL, revision=revision+1, updated_at=NEW.created_at
  WHERE id=NEW.deal_id
    AND source_intake_id IS NULL
    AND accepted_scope_url=''
    AND stage IN ('NEW','QUALIFYING','DISCOVERY','SCOPE_SENT','NEGOTIATING')
    AND json_extract(NEW.decision_data,'$.decision')
        IN ('ARCHIVE','EXCLUDE_PROJECT','DO_NOT_REENGAGE','STOP_ADDRESS');
END;

CREATE TRIGGER IF NOT EXISTS crm_prevent_closed_deal_reopen
BEFORE UPDATE OF stage,next_date,source_intake_id,accepted_scope_url ON corp_crm_deals
WHEN OLD.source_intake_id IS NULL
  AND OLD.accepted_scope_url=''
  AND NOT (NEW.stage='LOST' AND NEW.next_date IS NULL)
  AND EXISTS (
    SELECT 1
    FROM corp_crm_activities decision
    WHERE decision.deal_id=OLD.id
      AND decision.kind='RELATIONSHIP_DECISION'
      AND json_extract(decision.decision_data,'$.decision')
          IN ('ARCHIVE','EXCLUDE_PROJECT','DO_NOT_REENGAGE','STOP_ADDRESS')
    ORDER BY decision.created_at DESC,decision.id DESC
    LIMIT 1
  )
BEGIN
  SELECT RAISE(ABORT,'CLOSED_RELATIONSHIP_REQUIRES_FOUNDER_REVERSAL');
END;
