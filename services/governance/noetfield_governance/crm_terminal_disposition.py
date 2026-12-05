"""Keep terminal, deal-scoped Founder dispositions effective across CRM writers.

Existing accepted customer commitments are not cancelled. No address-wide
suppression is created. The append-only decision remains the authority.
"""

INSTALL_SQL = r"""CREATE OR REPLACE FUNCTION noetfield.crm_enforce_terminal_decision()
RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,noetfield AS $$
DECLARE
  prior_decision text;
  incoming_decision text;
BEGIN
  IF NEW.kind <> 'RELATIONSHIP_DECISION' THEN RETURN NEW; END IF;
  incoming_decision := NEW.decision_data->>'decision';
  PERFORM 1 FROM noetfield.corp_crm_deals WHERE id=NEW.deal_id FOR UPDATE;
  SELECT a.decision_data->>'decision' INTO prior_decision
    FROM noetfield.corp_crm_activities a
    WHERE a.deal_id=NEW.deal_id AND a.kind='RELATIONSHIP_DECISION'
    ORDER BY a.created_at DESC,a.id DESC LIMIT 1;
  IF prior_decision IN ('ARCHIVE','EXCLUDE_PROJECT','DO_NOT_REENGAGE','STOP_ADDRESS')
     AND (COALESCE(incoming_decision,'') NOT IN ('ARCHIVE','EXCLUDE_PROJECT','DO_NOT_REENGAGE','STOP_ADDRESS')
          OR (prior_decision<>'ARCHIVE' AND incoming_decision IS DISTINCT FROM prior_decision)) THEN
    RAISE EXCEPTION 'CLOSED_RELATIONSHIP_REQUIRES_FOUNDER_REVERSAL' USING ERRCODE='23514';
  END IF;
  IF incoming_decision IN ('ARCHIVE','EXCLUDE_PROJECT','DO_NOT_REENGAGE','STOP_ADDRESS') THEN
    UPDATE noetfield.corp_crm_deals
      SET stage='LOST', next_date=NULL, next_action=COALESCE(NULLIF(NEW.decision_data->>'next_action',''),next_action),
          revision=revision+1,updated_at=now()
      WHERE id=NEW.deal_id AND source_intake_id IS NULL AND accepted_scope_url=''
        AND stage IN ('NEW','QUALIFYING','DISCOVERY','SCOPE_SENT','NEGOTIATING');
  END IF;
  RETURN NEW;
END
$$;
CREATE OR REPLACE FUNCTION noetfield.crm_prevent_closed_deal_reopen()
RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,noetfield AS $$
DECLARE latest_decision text;
BEGIN
  IF OLD.source_intake_id IS NOT NULL OR OLD.accepted_scope_url<>'' THEN RETURN NEW; END IF;
  IF NEW.stage='LOST' AND NEW.next_date IS NULL THEN RETURN NEW; END IF;
  SELECT a.decision_data->>'decision' INTO latest_decision
    FROM noetfield.corp_crm_activities a
    WHERE a.deal_id=OLD.id AND a.kind='RELATIONSHIP_DECISION'
    ORDER BY a.created_at DESC,a.id DESC LIMIT 1;
  IF latest_decision IN ('ARCHIVE','EXCLUDE_PROJECT','DO_NOT_REENGAGE','STOP_ADDRESS') THEN
    RAISE EXCEPTION 'CLOSED_RELATIONSHIP_REQUIRES_FOUNDER_REVERSAL' USING ERRCODE='23514';
  END IF;
  RETURN NEW;
END
$$;
DROP TRIGGER IF EXISTS crm_enforce_terminal_decision ON noetfield.corp_crm_activities;
CREATE TRIGGER crm_enforce_terminal_decision BEFORE INSERT ON noetfield.corp_crm_activities
FOR EACH ROW EXECUTE FUNCTION noetfield.crm_enforce_terminal_decision();
DROP TRIGGER IF EXISTS crm_prevent_closed_deal_reopen ON noetfield.corp_crm_deals;
CREATE TRIGGER crm_prevent_closed_deal_reopen BEFORE UPDATE OF stage,next_date,source_intake_id,accepted_scope_url ON noetfield.corp_crm_deals
FOR EACH ROW EXECUTE FUNCTION noetfield.crm_prevent_closed_deal_reopen();"""

async def ensure_terminal_disposition(db):
    """Install once after the native CRM tables exist, including fresh databases."""
    query = """SELECT count(*) FROM pg_catalog.pg_trigger
       WHERE NOT tgisinternal AND tgenabled='O' AND
       ((tgrelid='noetfield.corp_crm_activities'::regclass AND tgname='crm_enforce_terminal_decision')
       OR (tgrelid='noetfield.corp_crm_deals'::regclass AND tgname='crm_prevent_closed_deal_reopen'))"""
    if await db.fetchval(query) == 2:
        return
    async with db.transaction():
        await db.execute("SELECT pg_advisory_xact_lock(hashtext('noetfield.crm.terminal.disposition.v1'))")
        if await db.fetchval(query) != 2:
            await db.execute(INSTALL_SQL)
