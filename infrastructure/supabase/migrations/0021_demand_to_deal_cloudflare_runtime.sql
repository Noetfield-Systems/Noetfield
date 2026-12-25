-- DEMAND TO DEAL native CRM runtime on Cloudflare Workers + Supabase Postgres.
-- UUIDs are validated using PostgreSQL casts and hashes using length/hex translation, not nested regex syntax.
-- One canonical CRM. Cloudflare Worker is the only public/API edge; these RPCs
-- are callable only with Supabase service_role and do not expose PII to anon/authenticated.

CREATE SCHEMA IF NOT EXISTS noetfield;

-- The CRM table grants are tightened after the relations are created below.
GRANT USAGE ON SCHEMA noetfield TO service_role;


CREATE TABLE IF NOT EXISTS noetfield.corp_crm_accounts (
  id uuid PRIMARY KEY,
  normalized_name text NOT NULL UNIQUE,
  name text NOT NULL,
  website text NOT NULL DEFAULT '',
  kind text NOT NULL,
  sector text NOT NULL,
  country text NOT NULL DEFAULT '',
  owner text NOT NULL,
  notes text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS noetfield.corp_crm_people (
  id uuid PRIMARY KEY,
  account_id uuid NOT NULL REFERENCES noetfield.corp_crm_accounts(id),
  full_name text NOT NULL,
  email text NOT NULL DEFAULT '',
  role text NOT NULL DEFAULT '',
  consent_marketing boolean NOT NULL DEFAULT false,
  source_ref text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS corp_crm_people_email_unique
  ON noetfield.corp_crm_people(account_id, lower(email)) WHERE email <> '';

CREATE TABLE IF NOT EXISTS noetfield.corp_crm_deals (
  id uuid PRIMARY KEY,
  account_id uuid NOT NULL REFERENCES noetfield.corp_crm_accounts(id),
  person_id uuid REFERENCES noetfield.corp_crm_people(id),
  source_intake_id text,
  referrer_account_id uuid REFERENCES noetfield.corp_crm_accounts(id),
  offer text NOT NULL,
  stage text NOT NULL DEFAULT 'NEW',
  estimated_minor bigint NOT NULL DEFAULT 0,
  currency text NOT NULL,
  owner text NOT NULL,
  next_action text NOT NULL,
  next_date date,
  source_channel text NOT NULL DEFAULT 'manual',
  summary text NOT NULL DEFAULT '',
  accepted_scope_url text NOT NULL DEFAULT '',
  revision integer NOT NULL DEFAULT 0,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  engineering_stream text NOT NULL DEFAULT '',
  engineering_practice text NOT NULL DEFAULT '',
  engineering_offer text NOT NULL DEFAULT ''
);

ALTER TABLE noetfield.corp_crm_deals
  ADD COLUMN IF NOT EXISTS source_channel text NOT NULL DEFAULT 'manual',
  ADD COLUMN IF NOT EXISTS summary text NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS accepted_scope_url text NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS revision integer NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS engineering_stream text NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS engineering_practice text NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS engineering_offer text NOT NULL DEFAULT '';

CREATE UNIQUE INDEX IF NOT EXISTS corp_crm_intake_offer_unique
  ON noetfield.corp_crm_deals(source_intake_id,offer)
  WHERE source_intake_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS corp_crm_due_idx
  ON noetfield.corp_crm_deals(stage,next_date,owner);

CREATE TABLE IF NOT EXISTS noetfield.corp_crm_activities (
  id uuid PRIMARY KEY,
  deal_id uuid NOT NULL REFERENCES noetfield.corp_crm_deals(id),
  kind text NOT NULL,
  actor text NOT NULL,
  note text NOT NULL,
  evidence_url text NOT NULL DEFAULT '',
  source_status text NOT NULL DEFAULT 'OPERATOR_REPORTED',
  created_at timestamptz NOT NULL DEFAULT now(),
  decision_data jsonb
);
ALTER TABLE noetfield.corp_crm_activities
  ADD COLUMN IF NOT EXISTS decision_data jsonb;
CREATE INDEX IF NOT EXISTS corp_crm_activity_timeline
  ON noetfield.corp_crm_activities(deal_id,created_at DESC);

CREATE TABLE IF NOT EXISTS noetfield.corp_crm_dtd_events (
  event_id text PRIMARY KEY,
  source_system text NOT NULL,
  lead_id text NOT NULL UNIQUE,
  payload_sha256 text NOT NULL,
  account_id uuid NOT NULL REFERENCES noetfield.corp_crm_accounts(id),
  person_id uuid REFERENCES noetfield.corp_crm_people(id),
  deal_id uuid NOT NULL REFERENCES noetfield.corp_crm_deals(id),
  callback_url text NOT NULL,
  current_dtd_stage text NOT NULL DEFAULT 'new_inquiry',
  notification_status text NOT NULL DEFAULT 'not_configured',
  notification_message_id text NOT NULL DEFAULT '',
  notification_error text NOT NULL DEFAULT '',
  callback_status text NOT NULL DEFAULT 'not_attempted',
  callback_http_status integer,
  callback_attempted_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS corp_crm_dtd_deal_idx
  ON noetfield.corp_crm_dtd_events(deal_id);
CREATE INDEX IF NOT EXISTS corp_crm_dtd_created_idx
  ON noetfield.corp_crm_dtd_events(created_at DESC);

-- CRM relations are intentionally not exposed through the Supabase Data API.
-- Revoke only this venture's CRM relations; do not alter privileges for the
-- other Noetfield schemas/tables that share the same Supabase project.
REVOKE ALL ON TABLE
  noetfield.corp_crm_accounts,
  noetfield.corp_crm_people,
  noetfield.corp_crm_deals,
  noetfield.corp_crm_activities,
  noetfield.corp_crm_dtd_events
FROM PUBLIC, anon, authenticated;

-- Preserve the existing Founder terminal-disposition law for new and existing CRM tables.
CREATE OR REPLACE FUNCTION noetfield.crm_enforce_terminal_decision()
RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,noetfield AS $$
DECLARE prior_decision text; incoming_decision text;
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
      SET stage='LOST', next_date=NULL,
          next_action=COALESCE(NULLIF(NEW.decision_data->>'next_action',''),next_action),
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
CREATE TRIGGER crm_prevent_closed_deal_reopen
BEFORE UPDATE OF stage,next_date,source_intake_id,accepted_scope_url ON noetfield.corp_crm_deals
FOR EACH ROW EXECUTE FUNCTION noetfield.crm_prevent_closed_deal_reopen();

CREATE OR REPLACE FUNCTION public.demand_to_deal_health()
RETURNS jsonb LANGUAGE sql SECURITY DEFINER
SET search_path=pg_catalog,public,noetfield AS $$
  SELECT jsonb_build_object('ok',true,'database','supabase-postgres','crm_schema',
    to_regclass('noetfield.corp_crm_deals') IS NOT NULL);
$$;

CREATE OR REPLACE FUNCTION public.demand_to_deal_ingest(
  p_event jsonb,
  p_payload_sha256 text,
  p_expected_callback_url text
) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,public,noetfield
AS $$
DECLARE
  v_lead jsonb;
  v_consent jsonb;
  v_pipeline jsonb;
  v_attribution jsonb;
  v_id text;
  v_type text;
  v_initial_stage text;
  v_expected_stage text;
  v_callback text;
  v_name text;
  v_email text;
  v_company text;
  v_industry text;
  v_website text;
  v_sector text;
  v_summary text;
  v_account noetfield.corp_crm_accounts%ROWTYPE;
  v_person noetfield.corp_crm_people%ROWTYPE;
  v_deal noetfield.corp_crm_deals%ROWTYPE;
  v_existing noetfield.corp_crm_dtd_events%ROWTYPE;
  v_first jsonb;
  v_last jsonb;
BEGIN
  IF p_event IS NULL OR jsonb_typeof(p_event) <> 'object'
     OR p_event->>'schema' IS DISTINCT FROM 'demand-to-deal.crm-event'
     OR p_event->>'schema_version' IS DISTINCT FROM '1.1.0'
     OR p_event->>'event_type' IS DISTINCT FROM 'lead.created'
     OR p_event->>'event' IS DISTINCT FROM 'lead.created'
     OR p_event->>'source_system' IS DISTINCT FROM 'demand-to-deal'
     OR length(COALESCE(p_payload_sha256,'')) <> 64
     OR translate(COALESCE(p_payload_sha256,''),'0123456789abcdef','') <> '' THEN
    RAISE EXCEPTION 'INVALID_DTD_EVENT' USING ERRCODE='22023';
  END IF;

  v_id := COALESCE(p_event->>'id','');
  v_lead := p_event->'lead';
  v_consent := p_event->'consent';
  v_pipeline := p_event->'pipeline';
  v_attribution := p_event->'attribution';
  v_type := COALESCE(v_lead->>'lead_type','');
  v_expected_stage := CASE WHEN v_type='discovery_call'
    THEN 'discovery_requested' WHEN v_type='diagnostic_request'
    THEN 'diagnostic_requested' ELSE '' END;
  v_initial_stage := COALESCE(v_pipeline->>'initial_stage','');
  v_callback := COALESCE(p_event#>>'{callbacks,stage_update_url}','');

  BEGIN
    PERFORM v_id::uuid;
  EXCEPTION WHEN invalid_text_representation THEN
    RAISE EXCEPTION 'INVALID_DTD_EVENT_FIELDS' USING ERRCODE='22023';
  END;

  IF p_event->>'event_id' IS DISTINCT FROM v_id
     OR p_event->>'idempotency_key' IS DISTINCT FROM v_id
     OR v_lead->>'id' IS DISTINCT FROM v_id
     OR v_expected_stage='' OR v_initial_stage IS DISTINCT FROM v_expected_stage
     OR COALESCE(jsonb_typeof(v_attribution),'')<>'object'
     OR v_consent->>'granted' IS DISTINCT FROM 'true'
     OR v_consent->>'marketing_opt_in' IS DISTINCT FROM 'false'
     OR p_expected_callback_url IS NULL
     OR left(p_expected_callback_url,8) <> 'https://'
     OR right(p_expected_callback_url,14) <> '/api/crm/stage'
     OR v_callback IS DISTINCT FROM p_expected_callback_url THEN
    RAISE EXCEPTION 'INVALID_DTD_EVENT_FIELDS' USING ERRCODE='22023';
  END IF;

  v_name := left(btrim(COALESCE(v_lead->>'name','')),100);
  v_email := lower(left(btrim(COALESCE(v_lead->>'email','')),254));
  v_company := left(btrim(COALESCE(v_lead->>'company','')),200);
  v_industry := left(btrim(COALESCE(v_lead->>'industry','')),100);
  v_website := left(btrim(COALESCE(v_lead->>'website','')),300);
  IF v_name='' OR v_company='' OR v_industry=''
     OR v_email !~ '^[^[:space:]@]+@[^[:space:]@]+[.][^[:space:]@]+$' THEN
    RAISE EXCEPTION 'INVALID_DTD_CONTACT' USING ERRCODE='22023';
  END IF;
  IF left(v_website,8) <> 'https://'
     OR position('@' in v_website) > 0
     OR lower(v_website) LIKE '%localhost%'
     OR v_website LIKE '%127.0.0.1%'
     OR v_website LIKE '%192.168.%'
     OR v_website LIKE '%10.%' THEN
    v_website := '';
  END IF;

  -- Serialize the event identity before account/contact/deal writes.
  PERFORM pg_advisory_xact_lock(hashtext(v_id));
  SELECT * INTO v_existing FROM noetfield.corp_crm_dtd_events
    WHERE lead_id=v_id FOR UPDATE;
  IF FOUND THEN
    IF v_existing.event_id <> v_id OR v_existing.payload_sha256 <> p_payload_sha256 THEN
      RAISE EXCEPTION 'LEAD_ID_PAYLOAD_CONFLICT' USING ERRCODE='23505';
    END IF;
    RETURN jsonb_build_object(
      'duplicate',true,'event_id',v_id,
      'account_id',v_existing.account_id,'person_id',v_existing.person_id,
      'deal_id',v_existing.deal_id,'initial_stage','NEW',
      'notification_status',v_existing.notification_status
    );
  END IF;

  v_sector := CASE
    WHEN lower(v_industry) ~ 'technology|software|saas|b2b tech' THEN 'technology'
    WHEN lower(v_industry) ~ 'professional|consult|services|agency' THEN 'professional_services'
    ELSE 'other' END;
  INSERT INTO noetfield.corp_crm_accounts
    (id,normalized_name,name,website,kind,sector,owner,notes)
  VALUES (
    gen_random_uuid(),
    lower(regexp_replace(v_company,'\s+',' ','g')),
    v_company,v_website,'buyer',v_sector,'Noetfield Revenue',
    'Inbound DEMAND TO DEAL website inquiry; event '||v_id
  )
  ON CONFLICT(normalized_name) DO UPDATE
    SET updated_at=noetfield.corp_crm_accounts.updated_at
  RETURNING * INTO v_account;

  INSERT INTO noetfield.corp_crm_people
    (id,account_id,full_name,email,role,consent_marketing,source_ref)
  VALUES (
    gen_random_uuid(),v_account.id,v_name,v_email,'Inbound business contact',false,
    'https://demand-to-deal.pages.dev/'
  )
  ON CONFLICT(account_id,lower(email)) WHERE email<>''
  DO UPDATE SET full_name=EXCLUDED.full_name,role=EXCLUDED.role,
                source_ref=EXCLUDED.source_ref
  RETURNING * INTO v_person;

  v_first := CASE WHEN jsonb_typeof(v_attribution->'first_touch')='object' THEN v_attribution->'first_touch' ELSE '{}'::jsonb END;
  v_last := CASE WHEN jsonb_typeof(v_attribution->'last_non_direct_touch')='object' THEN v_attribution->'last_non_direct_touch' ELSE '{}'::jsonb END;
  v_summary := left(concat_ws(E'\n',
    'Source: DEMAND TO DEAL website.',
    'Request type: '||v_type,
    'Industry: '||v_industry,
    'Priority: '||left(COALESCE(v_lead->>'priority',''),160),
    'Current CRM: '||left(COALESCE(v_lead->>'crm',''),100),
    'Qualified opportunities/month: '||left(COALESCE(v_lead->>'opportunity_volume',''),80),
    'Indicative investment band: '||left(COALESCE(v_lead->>'budget',''),80),
    'Context: '||left(COALESCE(v_lead->>'goal',''),1200),
    'First touch: '||left(COALESCE(v_first->>'utm_source',''),80)||' / '||left(COALESCE(v_first->>'utm_campaign',''),120),
    'Last non-direct touch: '||left(COALESCE(v_last->>'utm_source',''),80)||' / '||left(COALESCE(v_last->>'utm_campaign',''),120),
    'DTD Lead ID: '||v_id
  ),2200);

  INSERT INTO noetfield.corp_crm_deals
    (id,account_id,person_id,offer,stage,estimated_minor,currency,owner,
     next_action,source_channel,summary)
  VALUES (
    gen_random_uuid(),v_account.id,v_person.id,
    CASE WHEN v_type='diagnostic_request' THEN 'revenue_system_diagnostic'
         ELSE 'revenue_growth_consultation' END,
    'NEW',0,'cad','Noetfield Revenue',
    'Review fit, assign an accountable owner, and confirm the next step',
    'demand-to-deal',v_summary
  )
  RETURNING * INTO v_deal;

  INSERT INTO noetfield.corp_crm_activities
    (id,deal_id,kind,actor,note,evidence_url,source_status)
  VALUES (
    gen_random_uuid(),v_deal.id,'NOTE','DEMAND TO DEAL intake',
    'New inbound request received. Human qualification is required before advancing the opportunity.',
    '', 'SYSTEM_RECORDED'
  );

  INSERT INTO noetfield.corp_crm_dtd_events
    (event_id,source_system,lead_id,payload_sha256,account_id,person_id,deal_id,callback_url,current_dtd_stage)
  VALUES (v_id,'demand-to-deal',v_id,p_payload_sha256,v_account.id,v_person.id,v_deal.id,
          p_expected_callback_url,v_initial_stage);

  RETURN jsonb_build_object(
    'duplicate',false,'event_id',v_id,
    'account_id',v_account.id,'person_id',v_person.id,'deal_id',v_deal.id,
    'initial_stage','NEW','notification_status','not_configured'
  );
END
$$;

CREATE OR REPLACE FUNCTION public.demand_to_deal_summary(p_days integer DEFAULT 90)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path=pg_catalog,public,noetfield AS $$
DECLARE v_metrics jsonb; v_stages jsonb; v_offers jsonb;
        v_notifications jsonb; v_callbacks jsonb;
BEGIN
  IF p_days NOT IN (7,30,90,180,365) THEN
    RAISE EXCEPTION 'INVALID_REPORTING_WINDOW' USING ERRCODE='22023';
  END IF;

  SELECT jsonb_build_object(
    'inquiries',count(*)::integer,
    'accounts',count(DISTINCT account_id)::integer,
    'contacts',count(DISTINCT person_id)::integer,
    'deals',count(DISTINCT deal_id)::integer,
    'internal_notifications_provider_accepted',count(*) FILTER (WHERE notification_status='provider_accepted')::integer,
    'internal_notification_failures',count(*) FILTER (WHERE notification_status='failed')::integer,
    'stage_callbacks_delivered',count(*) FILTER (WHERE callback_status='delivered')::integer,
    'stage_callback_failures',count(*) FILTER (WHERE callback_status='failed')::integer
  ) INTO v_metrics
  FROM noetfield.corp_crm_dtd_events
  WHERE source_system='demand-to-deal' AND created_at>=now()-(p_days*interval '1 day');

  SELECT COALESCE(jsonb_agg(jsonb_build_object(
    'stage',q.stage,'deals',q.deals,'estimated_pipeline_minor',q.amount_minor,'currency',q.currency
  ) ORDER BY q.stage,q.currency),'[]'::jsonb) INTO v_stages
  FROM (
    SELECT d.stage,d.currency,count(*)::integer deals,
           coalesce(sum(d.estimated_minor),0)::bigint amount_minor
    FROM noetfield.corp_crm_dtd_events e
    JOIN noetfield.corp_crm_deals d ON d.id=e.deal_id
    WHERE e.source_system='demand-to-deal' AND e.created_at>=now()-(p_days*interval '1 day')
    GROUP BY d.stage,d.currency
  ) q;

  SELECT COALESCE(jsonb_agg(jsonb_build_object('offer',offer,'deals',deals) ORDER BY deals DESC),'[]'::jsonb)
    INTO v_offers
  FROM (
    SELECT d.offer,count(*)::integer deals
    FROM noetfield.corp_crm_dtd_events e
    JOIN noetfield.corp_crm_deals d ON d.id=e.deal_id
    WHERE e.source_system='demand-to-deal' AND e.created_at>=now()-(p_days*interval '1 day')
    GROUP BY d.offer
  ) q;

  SELECT COALESCE(jsonb_agg(jsonb_build_object('notification_status',notification_status,'events',events)
      ORDER BY notification_status),'[]'::jsonb)
    INTO v_notifications
  FROM (
    SELECT notification_status,count(*)::integer events
    FROM noetfield.corp_crm_dtd_events
    WHERE source_system='demand-to-deal' AND created_at>=now()-(p_days*interval '1 day')
    GROUP BY notification_status
  ) q;

  SELECT COALESCE(jsonb_agg(jsonb_build_object('callback_status',callback_status,'events',events)
      ORDER BY callback_status),'[]'::jsonb)
    INTO v_callbacks
  FROM (
    SELECT callback_status,count(*)::integer events
    FROM noetfield.corp_crm_dtd_events
    WHERE source_system='demand-to-deal' AND created_at>=now()-(p_days*interval '1 day')
    GROUP BY callback_status
  ) q;

  RETURN jsonb_build_object(
    'schema','noetfield.corporate-crm.demand-to-deal-summary.v1',
    'source_system','demand-to-deal','window_days',p_days,
    'generated_at',now(),'metrics',v_metrics,'by_stage',v_stages,'by_offer',v_offers,
    'notification_states',v_notifications,'callback_states',v_callbacks,
    'data_quality',jsonb_build_object(
      'revenue_claims','NOT_INFERRED_FROM_INQUIRY_OR_ESTIMATED_PIPELINE',
      'estimated_amounts','ZERO_UNTIL_A_HUMAN_UPDATES_THE_DEAL',
      'customer_pii_included',false,'source_of_truth','NOETFIELD_CORPORATE_CRM'
    )
  );
END
$$;

CREATE OR REPLACE FUNCTION public.demand_to_deal_deals(p_limit integer DEFAULT 100)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path=pg_catalog,public,noetfield AS $$
DECLARE v_result jsonb;
BEGIN
  IF p_limit < 1 OR p_limit > 200 THEN RAISE EXCEPTION 'INVALID_LIMIT' USING ERRCODE='22023'; END IF;
  SELECT COALESCE(jsonb_agg(row_data ORDER BY updated_at DESC),'[]'::jsonb) INTO v_result
  FROM (
    SELECT d.updated_at,
      jsonb_build_object(
        'id',d.id,'account_name',a.name,'offer',d.offer,'stage',d.stage,
        'estimated_minor',d.estimated_minor,'currency',d.currency,
        'owner',d.owner,'next_action',d.next_action,'next_date',d.next_date,
        'summary',d.summary,'accepted_scope_url',d.accepted_scope_url,
        'revision',d.revision,'created_at',d.created_at,'updated_at',d.updated_at,
        'lead_id',e.lead_id,'notification_status',e.notification_status,
        'callback_status',e.callback_status
      ) AS row_data
    FROM noetfield.corp_crm_dtd_events e
    JOIN noetfield.corp_crm_deals d ON d.id=e.deal_id
    JOIN noetfield.corp_crm_accounts a ON a.id=d.account_id
    WHERE e.source_system='demand-to-deal'
    ORDER BY d.updated_at DESC
    LIMIT p_limit
  ) q;
  RETURN v_result;
END
$$;

CREATE OR REPLACE FUNCTION public.demand_to_deal_stage_callback_for_deal(p_deal_id uuid)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path=pg_catalog,public,noetfield AS $
DECLARE v_row record; v_target text;
BEGIN
  SELECT e.lead_id,e.callback_url,e.current_dtd_stage,d.stage,d.offer,d.revision
    INTO v_row
    FROM noetfield.corp_crm_dtd_events e
    JOIN noetfield.corp_crm_deals d ON d.id=e.deal_id
    WHERE e.deal_id=p_deal_id AND e.source_system='demand-to-deal';
  IF NOT FOUND THEN RETURN NULL; END IF;
  v_target:=CASE v_row.stage
    WHEN 'NEW' THEN 'new_inquiry'
    WHEN 'QUALIFYING' THEN 'triage'
    WHEN 'SCOPE_SENT' THEN CASE WHEN v_row.offer IN ('revenue_engine_build','growth_operating_partnership')
        THEN 'build_proposed' ELSE 'diagnostic_proposed' END
    WHEN 'SIGNED' THEN CASE v_row.offer
        WHEN 'revenue_system_diagnostic' THEN 'diagnostic_won'
        WHEN 'revenue_engine_build' THEN 'build_won'
        WHEN 'growth_operating_partnership' THEN 'operating_partnership'
        ELSE NULL END
    WHEN 'RETAINED' THEN 'operating_partnership'
    WHEN 'LOST' THEN 'closed_lost'
    ELSE NULL END;
  IF v_target IS NULL OR v_target IS NOT DISTINCT FROM v_row.current_dtd_stage THEN
    RETURN NULL;
  END IF;
  RETURN jsonb_build_object(
    'lead_id',v_row.lead_id,'callback_url',v_row.callback_url,
    'previous_stage',v_row.current_dtd_stage,'stage',v_target,
    'revision',v_row.revision,'occurred_at',now()
  );
END
$;

CREATE OR REPLACE FUNCTION public.demand_to_deal_notification_details(p_lead_id text)
RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
SET search_path=pg_catalog,public,noetfield AS $$
  SELECT jsonb_build_object(
    'lead_id',e.lead_id,'event_id',e.event_id,'account_name',a.name,
    'contact_name',p.full_name,'contact_email',p.email,
    'offer',d.offer,'deal_id',d.id,'stage',d.stage,
    'notification_status',e.notification_status
  )
  FROM noetfield.corp_crm_dtd_events e
  JOIN noetfield.corp_crm_accounts a ON a.id=e.account_id
  LEFT JOIN noetfield.corp_crm_people p ON p.id=e.person_id
  JOIN noetfield.corp_crm_deals d ON d.id=e.deal_id
  WHERE e.lead_id=p_lead_id AND e.source_system='demand-to-deal';
$$;

CREATE OR REPLACE FUNCTION public.demand_to_deal_set_notification_status(
  p_lead_id text,p_status text,p_message_id text DEFAULT '',p_error text DEFAULT ''
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,public,noetfield AS $$
BEGIN
  IF p_status NOT IN ('not_configured','provider_accepted','failed') THEN
    RAISE EXCEPTION 'INVALID_NOTIFICATION_STATUS' USING ERRCODE='22023';
  END IF;
  UPDATE noetfield.corp_crm_dtd_events
    SET notification_status=p_status,notification_message_id=left(COALESCE(p_message_id,''),160),
        notification_error=left(COALESCE(p_error,''),120)
    WHERE lead_id=p_lead_id AND source_system='demand-to-deal';
  IF NOT FOUND THEN RAISE EXCEPTION 'DTD_EVENT_NOT_FOUND' USING ERRCODE='P0002'; END IF;
  RETURN jsonb_build_object('ok',true,'lead_id',p_lead_id,'status',p_status);
END
$$;

CREATE OR REPLACE FUNCTION public.demand_to_deal_set_callback_status(
  p_lead_id text,p_status text,p_http_status integer DEFAULT NULL,p_new_stage text DEFAULT NULL
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,public,noetfield AS $$
BEGIN
  IF p_status NOT IN ('delivered','failed','not_attempted','no_equivalent_stage') THEN
    RAISE EXCEPTION 'INVALID_CALLBACK_STATUS' USING ERRCODE='22023';
  END IF;
  UPDATE noetfield.corp_crm_dtd_events
    SET callback_status=p_status,callback_http_status=p_http_status,
        callback_attempted_at=now(),
        current_dtd_stage=CASE WHEN p_status='delivered' AND p_new_stage IS NOT NULL
          THEN p_new_stage ELSE current_dtd_stage END
    WHERE lead_id=p_lead_id AND source_system='demand-to-deal';
  IF NOT FOUND THEN RAISE EXCEPTION 'DTD_EVENT_NOT_FOUND' USING ERRCODE='P0002'; END IF;
  RETURN jsonb_build_object('ok',true,'lead_id',p_lead_id,'status',p_status);
END
$$;

CREATE OR REPLACE FUNCTION public.demand_to_deal_update_stage(
  p_deal_id uuid,p_expected_revision integer,p_stage text,p_owner text,
  p_next_action text,p_next_date date,p_estimated_minor bigint,p_summary text,
  p_accepted_scope_url text
) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,public,noetfield
AS $$
DECLARE
  v_deal noetfield.corp_crm_deals%ROWTYPE;
  v_event noetfield.corp_crm_dtd_events%ROWTYPE;
  v_callback_stage text;
  v_scope text:=COALESCE(p_accepted_scope_url,'');
BEGIN
  IF p_stage NOT IN ('NEW','QUALIFYING','DISCOVERY','SCOPE_SENT','NEGOTIATING',
      'SIGNED','IN_DELIVERY','DELIVERED','RETAINED','LOST')
     OR COALESCE(btrim(p_owner),'')='' OR length(p_owner)>120
     OR COALESCE(btrim(p_next_action),'')='' OR length(p_next_action)>400
     OR p_estimated_minor IS NULL OR p_estimated_minor<0 OR p_estimated_minor>1000000000000 THEN
    RAISE EXCEPTION 'INVALID_DEAL_UPDATE' USING ERRCODE='22023';
  END IF;
  IF p_stage IN ('SIGNED','IN_DELIVERY','DELIVERED','RETAINED')
     AND (v_scope !~ '^https://[^/@[:space:]]+(/[^[:space:]]*)?
    RAISE EXCEPTION 'SIGNED_SCOPE_EVIDENCE_REQUIRED' USING ERRCODE='22023';
  END IF;

  SELECT * INTO v_deal FROM noetfield.corp_crm_deals WHERE id=p_deal_id FOR UPDATE;
  IF NOT FOUND OR v_deal.source_channel<>'demand-to-deal' THEN
    RAISE EXCEPTION 'DTD_DEAL_NOT_FOUND' USING ERRCODE='P0002';
  END IF;
  IF v_deal.revision<>p_expected_revision THEN
    RAISE EXCEPTION 'DEAL_REVISION_CONFLICT' USING ERRCODE='40001';
  END IF;

  UPDATE noetfield.corp_crm_deals SET
    stage=p_stage,owner=btrim(p_owner),next_action=btrim(p_next_action),
    next_date=p_next_date,estimated_minor=p_estimated_minor,
    summary=left(COALESCE(p_summary,''),2200),accepted_scope_url=v_scope,
    revision=revision+1,updated_at=now()
    WHERE id=p_deal_id RETURNING * INTO v_deal;

  INSERT INTO noetfield.corp_crm_activities(id,deal_id,kind,actor,note,evidence_url,source_status)
  VALUES (gen_random_uuid(),v_deal.id,'NOTE','Noetfield Corporate CRM',
    'Deal updated to '||p_stage||'. Next action: '||btrim(p_next_action),
    v_scope,'OPERATOR_REPORTED');

  SELECT * INTO v_event FROM noetfield.corp_crm_dtd_events WHERE deal_id=p_deal_id FOR UPDATE;
  IF FOUND THEN
    v_callback_stage:=CASE p_stage
      WHEN 'NEW' THEN 'new_inquiry'
      WHEN 'QUALIFYING' THEN 'triage'
      WHEN 'SCOPE_SENT' THEN CASE WHEN v_deal.offer IN ('revenue_engine_build','growth_operating_partnership')
          THEN 'build_proposed' ELSE 'diagnostic_proposed' END
      WHEN 'SIGNED' THEN CASE v_deal.offer
          WHEN 'revenue_system_diagnostic' THEN 'diagnostic_won'
          WHEN 'revenue_engine_build' THEN 'build_won'
          WHEN 'growth_operating_partnership' THEN 'operating_partnership'
          ELSE NULL END
      WHEN 'RETAINED' THEN 'operating_partnership'
      WHEN 'LOST' THEN 'closed_lost'
      ELSE NULL END;
  END IF;

  RETURN jsonb_build_object(
    'deal',jsonb_build_object('id',v_deal.id,'stage',v_deal.stage,
      'revision',v_deal.revision,'offer',v_deal.offer),
    'callback',CASE WHEN FOUND AND v_callback_stage IS NOT NULL
        AND v_callback_stage IS DISTINCT FROM v_event.current_dtd_stage
      THEN jsonb_build_object(
        'lead_id',v_event.lead_id,'callback_url',v_event.callback_url,
        'previous_stage',v_event.current_dtd_stage,'stage',v_callback_stage,
        'occurred_at',now()
      ) ELSE NULL END
  );
END
$$;

REVOKE ALL ON FUNCTION public.demand_to_deal_health() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_ingest(jsonb,text,text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_summary(integer) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_deals(integer) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_stage_callback_for_deal(uuid) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_notification_details(text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_set_notification_status(text,text,text,text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_set_callback_status(text,text,integer,text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_update_stage(uuid,integer,text,text,text,date,bigint,text,text) FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION public.demand_to_deal_health() TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_ingest(jsonb,text,text) TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_summary(integer) TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_deals(integer) TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_stage_callback_for_deal(uuid) TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_notification_details(text) TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_set_notification_status(text,text,text,text) TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_set_callback_status(text,text,integer,text) TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_update_stage(uuid,integer,text,text,text,date,bigint,text,text) TO service_role;

NOTIFY pgrst, 'reload schema';
 OR v_scope ~ 'localhost|127[.]0[.]0[.]1|192[.]168[.]') THEN
    RAISE EXCEPTION 'SIGNED_SCOPE_EVIDENCE_REQUIRED' USING ERRCODE='22023';
  END IF;

  SELECT * INTO v_deal FROM noetfield.corp_crm_deals WHERE id=p_deal_id FOR UPDATE;
  IF NOT FOUND OR v_deal.source_channel<>'demand-to-deal' THEN
    RAISE EXCEPTION 'DTD_DEAL_NOT_FOUND' USING ERRCODE='P0002';
  END IF;
  IF v_deal.revision<>p_expected_revision THEN
    RAISE EXCEPTION 'DEAL_REVISION_CONFLICT' USING ERRCODE='40001';
  END IF;

  UPDATE noetfield.corp_crm_deals SET
    stage=p_stage,owner=btrim(p_owner),next_action=btrim(p_next_action),
    next_date=p_next_date,estimated_minor=p_estimated_minor,
    summary=left(COALESCE(p_summary,''),2200),accepted_scope_url=v_scope,
    revision=revision+1,updated_at=now()
    WHERE id=p_deal_id RETURNING * INTO v_deal;

  INSERT INTO noetfield.corp_crm_activities(id,deal_id,kind,actor,note,evidence_url,source_status)
  VALUES (gen_random_uuid(),v_deal.id,'NOTE','Noetfield Corporate CRM',
    'Deal updated to '||p_stage||'. Next action: '||btrim(p_next_action),
    v_scope,'OPERATOR_REPORTED');

  SELECT * INTO v_event FROM noetfield.corp_crm_dtd_events WHERE deal_id=p_deal_id FOR UPDATE;
  IF FOUND THEN
    v_callback_stage:=CASE p_stage
      WHEN 'NEW' THEN 'new_inquiry'
      WHEN 'QUALIFYING' THEN 'triage'
      WHEN 'SCOPE_SENT' THEN CASE WHEN v_deal.offer IN ('revenue_engine_build','growth_operating_partnership')
          THEN 'build_proposed' ELSE 'diagnostic_proposed' END
      WHEN 'SIGNED' THEN CASE v_deal.offer
          WHEN 'revenue_system_diagnostic' THEN 'diagnostic_won'
          WHEN 'revenue_engine_build' THEN 'build_won'
          WHEN 'growth_operating_partnership' THEN 'operating_partnership'
          ELSE NULL END
      WHEN 'RETAINED' THEN 'operating_partnership'
      WHEN 'LOST' THEN 'closed_lost'
      ELSE NULL END;
  END IF;

  RETURN jsonb_build_object(
    'deal',jsonb_build_object('id',v_deal.id,'stage',v_deal.stage,
      'revision',v_deal.revision,'offer',v_deal.offer),
    'callback',CASE WHEN FOUND AND v_callback_stage IS NOT NULL
        AND v_callback_stage IS DISTINCT FROM v_event.current_dtd_stage
      THEN jsonb_build_object(
        'lead_id',v_event.lead_id,'callback_url',v_event.callback_url,
        'previous_stage',v_event.current_dtd_stage,'stage',v_callback_stage,
        'occurred_at',now()
      ) ELSE NULL END
  );
END
$$;

REVOKE ALL ON FUNCTION public.demand_to_deal_health() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_ingest(jsonb,text,text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_summary(integer) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_deals(integer) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_stage_callback_for_deal(uuid) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_notification_details(text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_set_notification_status(text,text,text,text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_set_callback_status(text,text,integer,text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_update_stage(uuid,integer,text,text,text,date,bigint,text,text) FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION public.demand_to_deal_health() TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_ingest(jsonb,text,text) TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_summary(integer) TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_deals(integer) TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_stage_callback_for_deal(uuid) TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_notification_details(text) TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_set_notification_status(text,text,text,text) TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_set_callback_status(text,text,integer,text) TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_update_stage(uuid,integer,text,text,text,date,bigint,text,text) TO service_role;

NOTIFY pgrst, 'reload schema';
 THEN
    RAISE EXCEPTION 'INVALID_DTD_EVENT' USING ERRCODE='22023';
  END IF;

  v_id := COALESCE(p_event->>'id','');
  v_lead := p_event->'lead';
  v_consent := p_event->'consent';
  v_pipeline := p_event->'pipeline';
  v_attribution := p_event->'attribution';
  v_type := COALESCE(v_lead->>'lead_type','');
  v_expected_stage := CASE WHEN v_type='discovery_call'
    THEN 'discovery_requested' WHEN v_type='diagnostic_request'
    THEN 'diagnostic_requested' ELSE '' END;
  v_initial_stage := COALESCE(v_pipeline->>'initial_stage','');
  v_callback := COALESCE(p_event#>>'{callbacks,stage_update_url}','');

  IF v_id !~* '^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$'
     OR p_event->>'event_id' IS DISTINCT FROM v_id
     OR p_event->>'idempotency_key' IS DISTINCT FROM v_id
     OR v_lead->>'id' IS DISTINCT FROM v_id
     OR v_expected_stage='' OR v_initial_stage IS DISTINCT FROM v_expected_stage
     OR COALESCE(jsonb_typeof(v_attribution),'')<>'object'
     OR v_consent->>'granted' IS DISTINCT FROM 'true'
     OR v_consent->>'marketing_opt_in' IS DISTINCT FROM 'false'
     OR p_expected_callback_url IS NULL
     OR v_callback IS DISTINCT FROM p_expected_callback_url
     OR p_expected_callback_url !~ '^https://[^/]+/api/crm/stage$' THEN
    RAISE EXCEPTION 'INVALID_DTD_EVENT_FIELDS' USING ERRCODE='22023';
  END IF;

  v_name := left(btrim(COALESCE(v_lead->>'name','')),100);
  v_email := lower(left(btrim(COALESCE(v_lead->>'email','')),254));
  v_company := left(btrim(COALESCE(v_lead->>'company','')),200);
  v_industry := left(btrim(COALESCE(v_lead->>'industry','')),100);
  v_website := left(btrim(COALESCE(v_lead->>'website','')),300);
  IF v_name='' OR v_company='' OR v_industry=''
     OR v_email !~ '^[^[:space:]@]+@[^[:space:]@]+[.][^[:space:]@]+$' THEN
    RAISE EXCEPTION 'INVALID_DTD_CONTACT' USING ERRCODE='22023';
  END IF;
  IF v_website !~ '^https://[^/[:space:]]+(/[^[:space:]]*)?$'
     OR v_website ~ '@|localhost|127[.]0[.]0[.]1|192[.]168[.]|10[.]' THEN
    v_website := '';
  END IF;

  -- Serialize the event identity before account/contact/deal writes.
  PERFORM pg_advisory_xact_lock(hashtext(v_id));
  SELECT * INTO v_existing FROM noetfield.corp_crm_dtd_events
    WHERE lead_id=v_id FOR UPDATE;
  IF FOUND THEN
    IF v_existing.event_id <> v_id OR v_existing.payload_sha256 <> p_payload_sha256 THEN
      RAISE EXCEPTION 'LEAD_ID_PAYLOAD_CONFLICT' USING ERRCODE='23505';
    END IF;
    RETURN jsonb_build_object(
      'duplicate',true,'event_id',v_id,
      'account_id',v_existing.account_id,'person_id',v_existing.person_id,
      'deal_id',v_existing.deal_id,'initial_stage','NEW',
      'notification_status',v_existing.notification_status
    );
  END IF;

  v_sector := CASE
    WHEN lower(v_industry) ~ 'technology|software|saas|b2b tech' THEN 'technology'
    WHEN lower(v_industry) ~ 'professional|consult|services|agency' THEN 'professional_services'
    ELSE 'other' END;
  INSERT INTO noetfield.corp_crm_accounts
    (id,normalized_name,name,website,kind,sector,owner,notes)
  VALUES (
    gen_random_uuid(),
    lower(regexp_replace(v_company,'\s+',' ','g')),
    v_company,v_website,'buyer',v_sector,'Noetfield Revenue',
    'Inbound DEMAND TO DEAL website inquiry; event '||v_id
  )
  ON CONFLICT(normalized_name) DO UPDATE
    SET updated_at=noetfield.corp_crm_accounts.updated_at
  RETURNING * INTO v_account;

  INSERT INTO noetfield.corp_crm_people
    (id,account_id,full_name,email,role,consent_marketing,source_ref)
  VALUES (
    gen_random_uuid(),v_account.id,v_name,v_email,'Inbound business contact',false,
    'https://demand-to-deal.pages.dev/'
  )
  ON CONFLICT(account_id,lower(email)) WHERE email<>''
  DO UPDATE SET full_name=EXCLUDED.full_name,role=EXCLUDED.role,
                source_ref=EXCLUDED.source_ref
  RETURNING * INTO v_person;

  v_first := CASE WHEN jsonb_typeof(v_attribution->'first_touch')='object' THEN v_attribution->'first_touch' ELSE '{}'::jsonb END;
  v_last := CASE WHEN jsonb_typeof(v_attribution->'last_non_direct_touch')='object' THEN v_attribution->'last_non_direct_touch' ELSE '{}'::jsonb END;
  v_summary := left(concat_ws(E'\n',
    'Source: DEMAND TO DEAL website.',
    'Request type: '||v_type,
    'Industry: '||v_industry,
    'Priority: '||left(COALESCE(v_lead->>'priority',''),160),
    'Current CRM: '||left(COALESCE(v_lead->>'crm',''),100),
    'Qualified opportunities/month: '||left(COALESCE(v_lead->>'opportunity_volume',''),80),
    'Indicative investment band: '||left(COALESCE(v_lead->>'budget',''),80),
    'Context: '||left(COALESCE(v_lead->>'goal',''),1200),
    'First touch: '||left(COALESCE(v_first->>'utm_source',''),80)||' / '||left(COALESCE(v_first->>'utm_campaign',''),120),
    'Last non-direct touch: '||left(COALESCE(v_last->>'utm_source',''),80)||' / '||left(COALESCE(v_last->>'utm_campaign',''),120),
    'DTD Lead ID: '||v_id
  ),2200);

  INSERT INTO noetfield.corp_crm_deals
    (id,account_id,person_id,offer,stage,estimated_minor,currency,owner,
     next_action,source_channel,summary)
  VALUES (
    gen_random_uuid(),v_account.id,v_person.id,
    CASE WHEN v_type='diagnostic_request' THEN 'revenue_system_diagnostic'
         ELSE 'revenue_growth_consultation' END,
    'NEW',0,'cad','Noetfield Revenue',
    'Review fit, assign an accountable owner, and confirm the next step',
    'demand-to-deal',v_summary
  )
  RETURNING * INTO v_deal;

  INSERT INTO noetfield.corp_crm_activities
    (id,deal_id,kind,actor,note,evidence_url,source_status)
  VALUES (
    gen_random_uuid(),v_deal.id,'NOTE','DEMAND TO DEAL intake',
    'New inbound request received. Human qualification is required before advancing the opportunity.',
    '', 'SYSTEM_RECORDED'
  );

  INSERT INTO noetfield.corp_crm_dtd_events
    (event_id,source_system,lead_id,payload_sha256,account_id,person_id,deal_id,callback_url,current_dtd_stage)
  VALUES (v_id,'demand-to-deal',v_id,p_payload_sha256,v_account.id,v_person.id,v_deal.id,
          p_expected_callback_url,v_initial_stage);

  RETURN jsonb_build_object(
    'duplicate',false,'event_id',v_id,
    'account_id',v_account.id,'person_id',v_person.id,'deal_id',v_deal.id,
    'initial_stage','NEW','notification_status','not_configured'
  );
END
$$;

CREATE OR REPLACE FUNCTION public.demand_to_deal_summary(p_days integer DEFAULT 90)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path=pg_catalog,public,noetfield AS $$
DECLARE v_metrics jsonb; v_stages jsonb; v_offers jsonb;
        v_notifications jsonb; v_callbacks jsonb;
BEGIN
  IF p_days NOT IN (7,30,90,180,365) THEN
    RAISE EXCEPTION 'INVALID_REPORTING_WINDOW' USING ERRCODE='22023';
  END IF;

  SELECT jsonb_build_object(
    'inquiries',count(*)::integer,
    'accounts',count(DISTINCT account_id)::integer,
    'contacts',count(DISTINCT person_id)::integer,
    'deals',count(DISTINCT deal_id)::integer,
    'internal_notifications_provider_accepted',count(*) FILTER (WHERE notification_status='provider_accepted')::integer,
    'internal_notification_failures',count(*) FILTER (WHERE notification_status='failed')::integer,
    'stage_callbacks_delivered',count(*) FILTER (WHERE callback_status='delivered')::integer,
    'stage_callback_failures',count(*) FILTER (WHERE callback_status='failed')::integer
  ) INTO v_metrics
  FROM noetfield.corp_crm_dtd_events
  WHERE source_system='demand-to-deal' AND created_at>=now()-(p_days*interval '1 day');

  SELECT COALESCE(jsonb_agg(jsonb_build_object(
    'stage',q.stage,'deals',q.deals,'estimated_pipeline_minor',q.amount_minor,'currency',q.currency
  ) ORDER BY q.stage,q.currency),'[]'::jsonb) INTO v_stages
  FROM (
    SELECT d.stage,d.currency,count(*)::integer deals,
           coalesce(sum(d.estimated_minor),0)::bigint amount_minor
    FROM noetfield.corp_crm_dtd_events e
    JOIN noetfield.corp_crm_deals d ON d.id=e.deal_id
    WHERE e.source_system='demand-to-deal' AND e.created_at>=now()-(p_days*interval '1 day')
    GROUP BY d.stage,d.currency
  ) q;

  SELECT COALESCE(jsonb_agg(jsonb_build_object('offer',offer,'deals',deals) ORDER BY deals DESC),'[]'::jsonb)
    INTO v_offers
  FROM (
    SELECT d.offer,count(*)::integer deals
    FROM noetfield.corp_crm_dtd_events e
    JOIN noetfield.corp_crm_deals d ON d.id=e.deal_id
    WHERE e.source_system='demand-to-deal' AND e.created_at>=now()-(p_days*interval '1 day')
    GROUP BY d.offer
  ) q;

  SELECT COALESCE(jsonb_agg(jsonb_build_object('notification_status',notification_status,'events',events)
      ORDER BY notification_status),'[]'::jsonb)
    INTO v_notifications
  FROM (
    SELECT notification_status,count(*)::integer events
    FROM noetfield.corp_crm_dtd_events
    WHERE source_system='demand-to-deal' AND created_at>=now()-(p_days*interval '1 day')
    GROUP BY notification_status
  ) q;

  SELECT COALESCE(jsonb_agg(jsonb_build_object('callback_status',callback_status,'events',events)
      ORDER BY callback_status),'[]'::jsonb)
    INTO v_callbacks
  FROM (
    SELECT callback_status,count(*)::integer events
    FROM noetfield.corp_crm_dtd_events
    WHERE source_system='demand-to-deal' AND created_at>=now()-(p_days*interval '1 day')
    GROUP BY callback_status
  ) q;

  RETURN jsonb_build_object(
    'schema','noetfield.corporate-crm.demand-to-deal-summary.v1',
    'source_system','demand-to-deal','window_days',p_days,
    'generated_at',now(),'metrics',v_metrics,'by_stage',v_stages,'by_offer',v_offers,
    'notification_states',v_notifications,'callback_states',v_callbacks,
    'data_quality',jsonb_build_object(
      'revenue_claims','NOT_INFERRED_FROM_INQUIRY_OR_ESTIMATED_PIPELINE',
      'estimated_amounts','ZERO_UNTIL_A_HUMAN_UPDATES_THE_DEAL',
      'customer_pii_included',false,'source_of_truth','NOETFIELD_CORPORATE_CRM'
    )
  );
END
$$;

CREATE OR REPLACE FUNCTION public.demand_to_deal_deals(p_limit integer DEFAULT 100)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path=pg_catalog,public,noetfield AS $$
DECLARE v_result jsonb;
BEGIN
  IF p_limit < 1 OR p_limit > 200 THEN RAISE EXCEPTION 'INVALID_LIMIT' USING ERRCODE='22023'; END IF;
  SELECT COALESCE(jsonb_agg(row_data ORDER BY updated_at DESC),'[]'::jsonb) INTO v_result
  FROM (
    SELECT d.updated_at,
      jsonb_build_object(
        'id',d.id,'account_name',a.name,'offer',d.offer,'stage',d.stage,
        'estimated_minor',d.estimated_minor,'currency',d.currency,
        'owner',d.owner,'next_action',d.next_action,'next_date',d.next_date,
        'summary',d.summary,'accepted_scope_url',d.accepted_scope_url,
        'revision',d.revision,'created_at',d.created_at,'updated_at',d.updated_at,
        'lead_id',e.lead_id,'notification_status',e.notification_status,
        'callback_status',e.callback_status
      ) AS row_data
    FROM noetfield.corp_crm_dtd_events e
    JOIN noetfield.corp_crm_deals d ON d.id=e.deal_id
    JOIN noetfield.corp_crm_accounts a ON a.id=d.account_id
    WHERE e.source_system='demand-to-deal'
    ORDER BY d.updated_at DESC
    LIMIT p_limit
  ) q;
  RETURN v_result;
END
$$;

CREATE OR REPLACE FUNCTION public.demand_to_deal_stage_callback_for_deal(p_deal_id uuid)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path=pg_catalog,public,noetfield AS $
DECLARE v_row record; v_target text;
BEGIN
  SELECT e.lead_id,e.callback_url,e.current_dtd_stage,d.stage,d.offer,d.revision
    INTO v_row
    FROM noetfield.corp_crm_dtd_events e
    JOIN noetfield.corp_crm_deals d ON d.id=e.deal_id
    WHERE e.deal_id=p_deal_id AND e.source_system='demand-to-deal';
  IF NOT FOUND THEN RETURN NULL; END IF;
  v_target:=CASE v_row.stage
    WHEN 'NEW' THEN 'new_inquiry'
    WHEN 'QUALIFYING' THEN 'triage'
    WHEN 'SCOPE_SENT' THEN CASE WHEN v_row.offer IN ('revenue_engine_build','growth_operating_partnership')
        THEN 'build_proposed' ELSE 'diagnostic_proposed' END
    WHEN 'SIGNED' THEN CASE v_row.offer
        WHEN 'revenue_system_diagnostic' THEN 'diagnostic_won'
        WHEN 'revenue_engine_build' THEN 'build_won'
        WHEN 'growth_operating_partnership' THEN 'operating_partnership'
        ELSE NULL END
    WHEN 'RETAINED' THEN 'operating_partnership'
    WHEN 'LOST' THEN 'closed_lost'
    ELSE NULL END;
  IF v_target IS NULL OR v_target IS NOT DISTINCT FROM v_row.current_dtd_stage THEN
    RETURN NULL;
  END IF;
  RETURN jsonb_build_object(
    'lead_id',v_row.lead_id,'callback_url',v_row.callback_url,
    'previous_stage',v_row.current_dtd_stage,'stage',v_target,
    'revision',v_row.revision,'occurred_at',now()
  );
END
$;

CREATE OR REPLACE FUNCTION public.demand_to_deal_notification_details(p_lead_id text)
RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
SET search_path=pg_catalog,public,noetfield AS $$
  SELECT jsonb_build_object(
    'lead_id',e.lead_id,'event_id',e.event_id,'account_name',a.name,
    'contact_name',p.full_name,'contact_email',p.email,
    'offer',d.offer,'deal_id',d.id,'stage',d.stage,
    'notification_status',e.notification_status
  )
  FROM noetfield.corp_crm_dtd_events e
  JOIN noetfield.corp_crm_accounts a ON a.id=e.account_id
  LEFT JOIN noetfield.corp_crm_people p ON p.id=e.person_id
  JOIN noetfield.corp_crm_deals d ON d.id=e.deal_id
  WHERE e.lead_id=p_lead_id AND e.source_system='demand-to-deal';
$$;

CREATE OR REPLACE FUNCTION public.demand_to_deal_set_notification_status(
  p_lead_id text,p_status text,p_message_id text DEFAULT '',p_error text DEFAULT ''
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,public,noetfield AS $$
BEGIN
  IF p_status NOT IN ('not_configured','provider_accepted','failed') THEN
    RAISE EXCEPTION 'INVALID_NOTIFICATION_STATUS' USING ERRCODE='22023';
  END IF;
  UPDATE noetfield.corp_crm_dtd_events
    SET notification_status=p_status,notification_message_id=left(COALESCE(p_message_id,''),160),
        notification_error=left(COALESCE(p_error,''),120)
    WHERE lead_id=p_lead_id AND source_system='demand-to-deal';
  IF NOT FOUND THEN RAISE EXCEPTION 'DTD_EVENT_NOT_FOUND' USING ERRCODE='P0002'; END IF;
  RETURN jsonb_build_object('ok',true,'lead_id',p_lead_id,'status',p_status);
END
$$;

CREATE OR REPLACE FUNCTION public.demand_to_deal_set_callback_status(
  p_lead_id text,p_status text,p_http_status integer DEFAULT NULL,p_new_stage text DEFAULT NULL
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,public,noetfield AS $$
BEGIN
  IF p_status NOT IN ('delivered','failed','not_attempted','no_equivalent_stage') THEN
    RAISE EXCEPTION 'INVALID_CALLBACK_STATUS' USING ERRCODE='22023';
  END IF;
  UPDATE noetfield.corp_crm_dtd_events
    SET callback_status=p_status,callback_http_status=p_http_status,
        callback_attempted_at=now(),
        current_dtd_stage=CASE WHEN p_status='delivered' AND p_new_stage IS NOT NULL
          THEN p_new_stage ELSE current_dtd_stage END
    WHERE lead_id=p_lead_id AND source_system='demand-to-deal';
  IF NOT FOUND THEN RAISE EXCEPTION 'DTD_EVENT_NOT_FOUND' USING ERRCODE='P0002'; END IF;
  RETURN jsonb_build_object('ok',true,'lead_id',p_lead_id,'status',p_status);
END
$$;

CREATE OR REPLACE FUNCTION public.demand_to_deal_update_stage(
  p_deal_id uuid,p_expected_revision integer,p_stage text,p_owner text,
  p_next_action text,p_next_date date,p_estimated_minor bigint,p_summary text,
  p_accepted_scope_url text
) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,public,noetfield
AS $$
DECLARE
  v_deal noetfield.corp_crm_deals%ROWTYPE;
  v_event noetfield.corp_crm_dtd_events%ROWTYPE;
  v_callback_stage text;
  v_scope text:=COALESCE(p_accepted_scope_url,'');
BEGIN
  IF p_stage NOT IN ('NEW','QUALIFYING','DISCOVERY','SCOPE_SENT','NEGOTIATING',
      'SIGNED','IN_DELIVERY','DELIVERED','RETAINED','LOST')
     OR COALESCE(btrim(p_owner),'')='' OR length(p_owner)>120
     OR COALESCE(btrim(p_next_action),'')='' OR length(p_next_action)>400
     OR p_estimated_minor IS NULL OR p_estimated_minor<0 OR p_estimated_minor>1000000000000 THEN
    RAISE EXCEPTION 'INVALID_DEAL_UPDATE' USING ERRCODE='22023';
  END IF;
  IF p_stage IN ('SIGNED','IN_DELIVERY','DELIVERED','RETAINED')
     AND (v_scope !~ '^https://[^/@[:space:]]+(/[^[:space:]]*)?
    RAISE EXCEPTION 'SIGNED_SCOPE_EVIDENCE_REQUIRED' USING ERRCODE='22023';
  END IF;

  SELECT * INTO v_deal FROM noetfield.corp_crm_deals WHERE id=p_deal_id FOR UPDATE;
  IF NOT FOUND OR v_deal.source_channel<>'demand-to-deal' THEN
    RAISE EXCEPTION 'DTD_DEAL_NOT_FOUND' USING ERRCODE='P0002';
  END IF;
  IF v_deal.revision<>p_expected_revision THEN
    RAISE EXCEPTION 'DEAL_REVISION_CONFLICT' USING ERRCODE='40001';
  END IF;

  UPDATE noetfield.corp_crm_deals SET
    stage=p_stage,owner=btrim(p_owner),next_action=btrim(p_next_action),
    next_date=p_next_date,estimated_minor=p_estimated_minor,
    summary=left(COALESCE(p_summary,''),2200),accepted_scope_url=v_scope,
    revision=revision+1,updated_at=now()
    WHERE id=p_deal_id RETURNING * INTO v_deal;

  INSERT INTO noetfield.corp_crm_activities(id,deal_id,kind,actor,note,evidence_url,source_status)
  VALUES (gen_random_uuid(),v_deal.id,'NOTE','Noetfield Corporate CRM',
    'Deal updated to '||p_stage||'. Next action: '||btrim(p_next_action),
    v_scope,'OPERATOR_REPORTED');

  SELECT * INTO v_event FROM noetfield.corp_crm_dtd_events WHERE deal_id=p_deal_id FOR UPDATE;
  IF FOUND THEN
    v_callback_stage:=CASE p_stage
      WHEN 'NEW' THEN 'new_inquiry'
      WHEN 'QUALIFYING' THEN 'triage'
      WHEN 'SCOPE_SENT' THEN CASE WHEN v_deal.offer IN ('revenue_engine_build','growth_operating_partnership')
          THEN 'build_proposed' ELSE 'diagnostic_proposed' END
      WHEN 'SIGNED' THEN CASE v_deal.offer
          WHEN 'revenue_system_diagnostic' THEN 'diagnostic_won'
          WHEN 'revenue_engine_build' THEN 'build_won'
          WHEN 'growth_operating_partnership' THEN 'operating_partnership'
          ELSE NULL END
      WHEN 'RETAINED' THEN 'operating_partnership'
      WHEN 'LOST' THEN 'closed_lost'
      ELSE NULL END;
  END IF;

  RETURN jsonb_build_object(
    'deal',jsonb_build_object('id',v_deal.id,'stage',v_deal.stage,
      'revision',v_deal.revision,'offer',v_deal.offer),
    'callback',CASE WHEN FOUND AND v_callback_stage IS NOT NULL
        AND v_callback_stage IS DISTINCT FROM v_event.current_dtd_stage
      THEN jsonb_build_object(
        'lead_id',v_event.lead_id,'callback_url',v_event.callback_url,
        'previous_stage',v_event.current_dtd_stage,'stage',v_callback_stage,
        'occurred_at',now()
      ) ELSE NULL END
  );
END
$$;

REVOKE ALL ON FUNCTION public.demand_to_deal_health() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_ingest(jsonb,text,text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_summary(integer) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_deals(integer) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_stage_callback_for_deal(uuid) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_notification_details(text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_set_notification_status(text,text,text,text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_set_callback_status(text,text,integer,text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_update_stage(uuid,integer,text,text,text,date,bigint,text,text) FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION public.demand_to_deal_health() TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_ingest(jsonb,text,text) TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_summary(integer) TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_deals(integer) TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_stage_callback_for_deal(uuid) TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_notification_details(text) TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_set_notification_status(text,text,text,text) TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_set_callback_status(text,text,integer,text) TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_update_stage(uuid,integer,text,text,text,date,bigint,text,text) TO service_role;

NOTIFY pgrst, 'reload schema';
 OR v_scope ~ 'localhost|127[.]0[.]0[.]1|192[.]168[.]') THEN
    RAISE EXCEPTION 'SIGNED_SCOPE_EVIDENCE_REQUIRED' USING ERRCODE='22023';
  END IF;

  SELECT * INTO v_deal FROM noetfield.corp_crm_deals WHERE id=p_deal_id FOR UPDATE;
  IF NOT FOUND OR v_deal.source_channel<>'demand-to-deal' THEN
    RAISE EXCEPTION 'DTD_DEAL_NOT_FOUND' USING ERRCODE='P0002';
  END IF;
  IF v_deal.revision<>p_expected_revision THEN
    RAISE EXCEPTION 'DEAL_REVISION_CONFLICT' USING ERRCODE='40001';
  END IF;

  UPDATE noetfield.corp_crm_deals SET
    stage=p_stage,owner=btrim(p_owner),next_action=btrim(p_next_action),
    next_date=p_next_date,estimated_minor=p_estimated_minor,
    summary=left(COALESCE(p_summary,''),2200),accepted_scope_url=v_scope,
    revision=revision+1,updated_at=now()
    WHERE id=p_deal_id RETURNING * INTO v_deal;

  INSERT INTO noetfield.corp_crm_activities(id,deal_id,kind,actor,note,evidence_url,source_status)
  VALUES (gen_random_uuid(),v_deal.id,'NOTE','Noetfield Corporate CRM',
    'Deal updated to '||p_stage||'. Next action: '||btrim(p_next_action),
    v_scope,'OPERATOR_REPORTED');

  SELECT * INTO v_event FROM noetfield.corp_crm_dtd_events WHERE deal_id=p_deal_id FOR UPDATE;
  IF FOUND THEN
    v_callback_stage:=CASE p_stage
      WHEN 'NEW' THEN 'new_inquiry'
      WHEN 'QUALIFYING' THEN 'triage'
      WHEN 'SCOPE_SENT' THEN CASE WHEN v_deal.offer IN ('revenue_engine_build','growth_operating_partnership')
          THEN 'build_proposed' ELSE 'diagnostic_proposed' END
      WHEN 'SIGNED' THEN CASE v_deal.offer
          WHEN 'revenue_system_diagnostic' THEN 'diagnostic_won'
          WHEN 'revenue_engine_build' THEN 'build_won'
          WHEN 'growth_operating_partnership' THEN 'operating_partnership'
          ELSE NULL END
      WHEN 'RETAINED' THEN 'operating_partnership'
      WHEN 'LOST' THEN 'closed_lost'
      ELSE NULL END;
  END IF;

  RETURN jsonb_build_object(
    'deal',jsonb_build_object('id',v_deal.id,'stage',v_deal.stage,
      'revision',v_deal.revision,'offer',v_deal.offer),
    'callback',CASE WHEN FOUND AND v_callback_stage IS NOT NULL
        AND v_callback_stage IS DISTINCT FROM v_event.current_dtd_stage
      THEN jsonb_build_object(
        'lead_id',v_event.lead_id,'callback_url',v_event.callback_url,
        'previous_stage',v_event.current_dtd_stage,'stage',v_callback_stage,
        'occurred_at',now()
      ) ELSE NULL END
  );
END
$$;

REVOKE ALL ON FUNCTION public.demand_to_deal_health() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_ingest(jsonb,text,text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_summary(integer) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_deals(integer) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_stage_callback_for_deal(uuid) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_notification_details(text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_set_notification_status(text,text,text,text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_set_callback_status(text,text,integer,text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.demand_to_deal_update_stage(uuid,integer,text,text,text,date,bigint,text,text) FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION public.demand_to_deal_health() TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_ingest(jsonb,text,text) TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_summary(integer) TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_deals(integer) TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_stage_callback_for_deal(uuid) TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_notification_details(text) TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_set_notification_status(text,text,text,text) TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_set_callback_status(text,text,integer,text) TO service_role;
GRANT EXECUTE ON FUNCTION public.demand_to_deal_update_stage(uuid,integer,text,text,text,date,bigint,text,text) TO service_role;

NOTIFY pgrst, 'reload schema';
