"""Noetfield Founder commercial mission controller on canonical CRM evidence.

MISSION CONTRACT v1:
  SOURCE -> FIRST_PARTY_RESEARCH -> ACTUAL_MODEL_TRACE -> SOURCE-BOUND NEXT ACTION
  -> VERIFIED PERSON/PERMISSION -> PROVIDER SEND/REPLY -> ACCEPTED SOW
  -> LIVE PAID CHECKOUT -> COMPANY OS/RWA JOB -> INDEPENDENT VERIFIED DELIVERY
  -> REAL CUSTOMER ACCEPTANCE -> RETENTION.

This is a materialized work view of the EXISTING source/AI/deal/WorkPacket
tables, never a second CRM or permission to create a contact, send an email or
claim customer revenue. Discovery, inference, provider communications, payment
and delivery remain owned by their source systems.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import date, timedelta
from typing import Any

import asyncpg

from noetfield_governance.commercial_pipeline import _database_url
from noetfield_governance.corporate_founder_ai import (
    _source_signature,_validate_model_analysis,prepare_ai,
)
from noetfield_governance.corporate_engineering_proposals import proposal_from_row,proposal_draft
from noetfield_governance.corporate_workpacket import prepare_workpackets
from noetfield_governance.corporate_outbound import _schema as prepare_outreach
from noetfield_governance.corporate_showcase import showcase
from noetfield_governance.corporate_problem_observations import prepare as prepare_problems, validate as validate_problem

SCHEMA="noetfield.founder-commercial-mission.v1"
_MAX_WRITE=150
_TRANSACTION_RESEARCH_TARGET=100
_TERMINAL={"SUPPRESSED","OUT_OF_SCOPE","VERIFIED_DELIVERY"}


def compose_review_draft(row:dict[str,Any],analysis:dict[str,Any]) -> dict[str,str]|None:
    """Internal draft only, with actual first-party public phrase as context."""
    email=str(row.get("published_general_channel") or "").strip().lower()
    quote=str(analysis.get("evidence_phrase") or "").strip()
    if not email or not quote:
        return None
    lane=row.get("lane")
    name=str(row.get("organization") or "your team").strip()[:100]
    if lane=="RWA":
        offer_url,_=showcase("rwa_technical_sprint")
        subject="RWA technical feasibility — potential collaboration"
        offer=("Noetfield works on scoped RWA technical-readiness reviews, "
               "including the supporting technology and controls.")
        question="Would that type of technical feasibility discussion be relevant to your team?"
    else:
        offer_url,_=showcase("ai_sales_os_pilot")
        subject="Sales workflow and AI operations — potential collaboration"
        offer=("Noetfield helps businesses evaluate sales follow-up "
               "and qualification workflows through a scoped AI Sales OS pilot.")
        question="Would an initial discussion be useful for your organization?"
    # Quote is already strictly validated against the source by the model
    # adapter; it is not presented as a known need, budget or purchase intent.
    text=("Hello "+name+" team,\n\n"
          "I found your public description mentioning “"+quote[:110]+"”. "
          +offer+"\n\nRelated offering: "+offer_url+"\n\n"+question+"\n\n"
          "Regards,\nNoetfield Systems")
    return {"to_public_business_channel":email,"subject":subject,
        "body":text,"status":"DRAFT_ONLY_NOT_SENT","offer_url":offer_url,
        "showcase_readback_verified":False,
        "send_permission_verified":False,"company_need_verified":False}


def transaction_priority(row, state, engineering, *, today=None):
    """Research triage only. A need, published contact or award is not a purchase commitment."""
    today=today or date.today()
    def result(tier, reason, evidence=None, next_action=None):
        return {"tier":tier,"reason":reason,"evidence":evidence,
                "next_action":next_action,"budget_verified":False,
                "decision_authority_verified":False,"purchase_intent_verified":False,
                "send_authority_added":False}
    if state in {"SUPPRESSED","OUT_OF_SCOPE","VERIFIED_DELIVERY"}:
        return result(0,"EXCLUDE_FROM_ACQUISITION_PRESERVE_HISTORY")
    if state in {"DELIVERY_IN_PROGRESS","DELIVERY_DISPATCH_ATTENTION","OUTREACH_PROVIDER_UNCONFIRMED"}:
        return result(0,"CONTINUE_EXISTING_DELIVERY_OR_RECOVERY_SEPARATELY")
    if state=="VERIFIED_CUSTOMER_REPLY":
        return result(4,"ACTUAL_REPLY_REQUIRES_QUALIFICATION",next_action="Read reply and determine buyer intent, decision owner, timing and next commercial action.")
    basis=row.get("contact_basis")
    allowed=basis in {"OPTED_IN","EXISTING_RELATIONSHIP","INTRODUCED_BY_MUTUAL_CONTACT","PUBLIC_BUSINESS_PARTNERSHIP_CHANNEL"}
    if basis=="PUBLIC_BUSINESS_PARTNERSHIP_CHANNEL":
        allowed=(row.get("publication_no_solicitation_confirmed") is True
                 and len(str(row.get("outreach_role_relevance") or "").strip())>=20)
    if state=="QUALIFIED_CRM_RECORD" and allowed and row.get("contact_evidence"):
        return result(3,"EXISTING_QUALIFIED_RELATIONSHIP_RECHECK_DEMAND",next_action="Verify acute need, buying authority and near-term budget; advance original deal if supported.")
    raw=row.get("problem_observation_json")
    problem=None
    try:
        problem=validate_problem(json.loads(raw) if isinstance(raw,str) else raw) if raw else None
        if problem and problem["signal"] in {"explicit_pending_migration","explicit_open_procurement"}:
            observed=date.fromisoformat(problem["observed_on"])
            deadline=date.fromisoformat(problem["deadline"])
            if today-timedelta(days=30)<=observed<=today<=deadline:
                return result(2,"OPEN_PROCUREMENT_VERIFY_ELIGIBILITY_AND_ROUTE" if problem["signal"]=="explicit_open_procurement" else "CURRENT_EXPLICIT_PROBLEM_NOT_VERIFIED_BUYER",
                    {"source_url":problem["source_url"],"observed_on":problem["observed_on"],
                     "deadline":problem["deadline"],"signal":problem["signal"]},
                    "Recheck unresolved need at original source; identify decision owner, authorized contact and immediately deliverable scope.")
    except (ValueError,TypeError,KeyError):
        problem=None
    # A documented dependency plus a real platform deadline is a research task,
    # not proof the buyer has not migrated or wants a contractor.
    if problem and problem["signal"]=="declared_dependency":
        observed=date.fromisoformat(problem["observed_on"])
        deadline=date.fromisoformat(problem["deadline"])
        if today-timedelta(days=30)<=observed<=today<=deadline:
            return result(1,"DOCUMENTED_DEPENDENCY_VERIFY_RESIDUAL_NEED",
                {"source_url":problem["source_url"],"observed_on":problem["observed_on"],
                 "deadline":problem["deadline"],"signal":problem["signal"]},
                "Find current migration status, counterevidence, relevant owner and published commercial contact; pursue a narrow offer only if residual need remains.")
    if engineering and engineering.get("source_status")=="RECHECKED_PRIMARY" and engineering.get("evidence_grade")=="A":
        try:
            observed=date.fromisoformat(engineering["observed_on"])
            # Past award alone is not current procurement demand.
            if today-timedelta(days=14)<=observed<=today and not engineering.get("contract_capture"):
                return result(1,"RECENT_PRIMARY_OFFER_RESEARCH_NOT_VERIFIED_BUYER",
                    {"source_url":engineering["evidence_url"],"observed_on":engineering["observed_on"],"offer_id":engineering["offer_id"]},
                    "Verify actual buying trigger and present budget/authority before prioritizing a proposal.")
        except (ValueError,TypeError,KeyError):
            pass
    return result(0,"INSUFFICIENT_CURRENT_TRANSACTION_EVIDENCE_RETAIN_FOR_RESEARCH")


def _plain(row:dict[str,Any])->dict[str,Any]:
    """Evidence-first next move; never promote a hypothetical buyer."""
    raw=row.get("analysis_json")
    analysis:dict[str,Any]={}
    if isinstance(raw,str) and raw:
        try:
            candidate=json.loads(raw)
            if isinstance(candidate,dict):
                analysis=candidate
        except ValueError:
            analysis={}
    evidence_current=bool(analysis and row.get("ai_source_signature") and
        str(row.get("ai_source_signature"))==_source_signature(row))
    if evidence_current:
        try:
            analysis=_validate_model_analysis(analysis,{
                "published_site_title":str(row.get("site_title") or ""),
                "published_site_description":str(row.get("site_description") or "")})
        except (ValueError,TypeError):
            analysis={}
    else:
        analysis={}
    contact=str(row.get("published_general_channel") or "")
    page=str(row.get("contact_page_url") or "")
    team=str(row.get("team_page_url") or "")
    scan=str(row.get("scan_state") or "NOT_RESEARCHED")
    review=str(row.get("review_status") or "")
    promoted=row.get("promoted_deal_id") is not None
    workpacket_state=str(row.get("workpacket_state") or "")
    if review in ("DO_NOT_CONTACT","DISQUALIFIED") or str(row.get("deal_stage") or "")=="LOST":
        state="SUPPRESSED"
        action="No commercial contact. Keep source in suppressed history."
    elif workpacket_state=="VERIFIED":
        state="VERIFIED_DELIVERY"
        action="Obtain the customer's authenticated acceptance and track retention."
    elif workpacket_state in ("ACKNOWLEDGED","RUNNING"):
        state="DELIVERY_IN_PROGRESS"
        action="Monitor the provider-admitted paid job and independent verifier receipt."
    elif workpacket_state in ("READY","DISPATCH_UNCONFIRMED","DISPATCHING","FAILED"):
        state="DELIVERY_DISPATCH_ATTENTION"
        action=("A paid WorkPacket exists but its provider admission or final proof "
                "is not confirmed. Inspect the original WorkPacket receipt and "
                "restore its original provider route; do not create a duplicate.")
    elif promoted and bool(row.get("has_verified_reply")):
        state="VERIFIED_CUSTOMER_REPLY"
        action="Review the actual buyer reply in the existing CRM and qualify next steps; no meeting is inferred."
    elif promoted and row.get("send_status")=="PROVIDER_ACCEPTED":
        state="SMTP_PROVIDER_ACCEPTED"
        action="The Noetfield mail provider accepted the introduction. Await a verified reply; inbox delivery is not proven."
    elif promoted and row.get("send_status"):
        state="OUTREACH_PROVIDER_UNCONFIRMED"
        action="Review this exact attempted message receipt before any retry. Do not send a duplicate."
    elif promoted:
        state="QUALIFIED_CRM_RECORD"
        action="Use the existing CRM deal next action; confirm SOW and payment before dispatch."
    elif analysis.get("fit_label")=="OUT_OF_SCOPE":
        state="OUT_OF_SCOPE"
        action="Do not use paid outreach on this source; revisit only if evidence changes."
    elif scan in ("SOURCE_UNAVAILABLE","NO_USABLE_WEBSITE"):
        state="OFFICIAL_SOURCE_NEEDED"
        action="Find an original official company website from a public source."
    elif not row.get("scanned_at"):
        state="SOURCE_RESEARCH_PENDING"
        action="Visit the company website and record public source evidence."
    elif not analysis:
        state="AGENT_RESEARCH_PENDING"
        action="Run the evidence-grounded sales specialist on the company source."
    elif contact and analysis.get("fit_label") in ("POSSIBLE_FIT","STRONG_FIT"):
        state="INTRO_REVIEW_READY"
        action=("Confirm the published channel's relevance and absence of a no-solicitation "
                "notice before using the existing outreach workflow.")
    elif page or team:
        state="PEOPLE_RESEARCH_PENDING"
        action="Review the actual company contact/team page for a relevant decision-maker."
    else:
        state="CONTACT_RESEARCH_PENDING"
        action="Find a documented business contact path, not an inferred personal email."
    engineering=proposal_from_row(row)
    if engineering and state not in _TERMINAL and state in {"SOURCE_RESEARCH_PENDING","AGENT_RESEARCH_PENDING","CONTACT_RESEARCH_PENDING","PEOPLE_RESEARCH_PENDING","INTRO_REVIEW_READY","QUALIFIED_CRM_RECORD","OFFICIAL_SOURCE_NEEDED"}:
        draft=proposal_draft(engineering,contact)
        if not promoted:
            action="Verify the named buyer role, published contact basis and proposal relevance; use the attached engineering proposal, not generic outreach."
    else:
        draft=(compose_review_draft(row,analysis) if state=="INTRO_REVIEW_READY" else None)
    # Use the existing native send ledger, not a new learning database.
    # A quality receipt is an observed asset, not evidence of recipient approval.
    quality=row.get("quality_observation_json")
    if isinstance(quality,str):
        try:
            quality=json.loads(quality)
        except ValueError:
            quality=None
    if not isinstance(quality,dict):
        quality={}
    observed=(quality.get("state")=="SIGNED_OUT_HTTP_CONTENT_OBSERVED"
        and isinstance(quality.get("subject_body_sha256"),str)
        and len(quality["subject_body_sha256"])==64)
    score=max(0,min(100,int(row.get("score") or 0)))
    priority=min(100,round(score*.55)+
        (20 if scan not in ("NOT_RESEARCHED","NO_USABLE_WEBSITE","SOURCE_UNAVAILABLE") else 0)+
        (15 if contact else 0)+
        (10 if analysis.get("fit_label") in ("STRONG_FIT","POSSIBLE_FIT") else 0))
    return {"source_key":str(row.get("source_key") or ""),
        "organization":str(row.get("organization") or ""),
        "lane":row.get("lane"),"offer":(
            "strategic_partnership" if engineering else "rwa_technical_sprint" if row.get("lane")=="RWA" else "ai_sales_os_pilot"),
        "engineering_proposal":engineering,
        "transaction_priority":transaction_priority(row,state,engineering),
        "state":state,"priority":priority,
        "next_action":action,"source_url":str(row.get("original_url") or ""),
        "contact_evidence_url":str(row.get("channel_evidence_url") or ""),
        "contact_page_url":page,"team_page_url":team,
        "published_business_channel":contact,
        "buyer_role_to_research":str(analysis.get("buyer_role") or ""),
        "fit_hypothesis":str(analysis.get("fit_label") or "NOT_ANALYZED"),
        "fit_reason":str(analysis.get("reason") or ""),
        "model_route":str(row.get("model_route") or "") if analysis else "",
        "model_artifact_sha256":row.get("artifact_sha256") if analysis else None,
        "draft":draft,
        "deal_id":str(row["promoted_deal_id"]) if promoted else None,
        "external_dispatch_state":workpacket_state or None,
        "outreach_provider_status":str(row.get("send_status") or ""),
        "outreach_smtp_accepted":str(row.get("send_status") or "")=="PROVIDER_ACCEPTED",
        "outreach_verified_reply":bool(row.get("has_verified_reply")),
        "outreach_quality_state":"SOURCE_RECEIPT_RECORDED" if observed else "NOT_OBSERVED",
        "outreach_quality_subject_body_sha256":quality["subject_body_sha256"] if observed else None,
        "outreach_quality_browser_verified":False,
        "outreach_message_id":str(row.get("provider_message_id") or "")[:250],
        "dispatch_attempts":int(row.get("dispatch_attempts") or 0),
        "delivery_error_code":str(row.get("delivery_error_code") or "")[:90],
        "provider_receipt_url":str(row.get("provider_receipt_url") or ""),
        "verifier_receipt_url":str(row.get("verifier_receipt_url") or ""),
        "source_verified_as_buyer":False,
        "permission_to_send_inferred":False,
        "email_sent_by_mission":False,
        "paid_checkout_inferred":False,
        "customer_acceptance_inferred":False}


async def prepare_missions(db:asyncpg.Connection)->None:
    await prepare_ai(db)
    await prepare_workpackets(db)
    await prepare_outreach(db)
    await prepare_problems(db)
    await db.execute("""CREATE TABLE IF NOT EXISTS noetfield.corp_founder_missions (
      source_key text PRIMARY KEY REFERENCES noetfield.corp_research_sources(source_key),
      state text NOT NULL,
      fingerprint text NOT NULL,
      mission_json text NOT NULL,
      updated_at timestamptz NOT NULL DEFAULT now()
    )""")
    await db.execute("""CREATE TABLE IF NOT EXISTS noetfield.corp_founder_mission_events (
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      source_key text NOT NULL REFERENCES noetfield.corp_research_sources(source_key),
      previous_state text NOT NULL DEFAULT '',
      new_state text NOT NULL,
      fingerprint text NOT NULL,
      happened_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE(source_key,fingerprint)
    )""")
    await db.execute("""CREATE INDEX IF NOT EXISTS founder_mission_state_priority
      ON noetfield.corp_founder_missions(state,updated_at DESC)""")


async def materialize_missions(settings:object,*,limit:int=100)->dict[str,Any]:
    """Refresh source-bound tasks with idempotent transitions and exact evidence."""
    if type(limit) is not int or not 1<=limit<=_MAX_WRITE:
        raise ValueError("INVALID_FOUNDER_MISSION_LIMIT")
    db=await asyncpg.connect(_database_url(settings))
    try:
        await prepare_missions(db)
        rows=await db.fetch("""SELECT
          r.source_key,r.organization,r.lane,r.score,r.original_url,
          r.review_status,r.promoted_deal_id,r.website,r.engineering_proposal_json,
          r.contact_basis,r.contact_evidence,r.outreach_role_relevance,r.publication_no_solicitation_confirmed,
          problem.observation_json AS problem_observation_json,
          s.page_url,s.site_title,s.site_description,s.scan_state,s.scanned_at,
          s.published_general_channel,s.channel_evidence_url,
          s.contact_page_url,s.team_page_url,
          a.analysis_json,a.source_signature AS ai_source_signature,
          a.model_route,a.artifact_sha256,
          d.stage AS deal_stage,w.state AS workpacket_state,
          w.dispatch_attempts,w.last_error_code AS delivery_error_code,
          w.provider_receipt_url,w.verifier_receipt_url,
          msg.status AS send_status,msg.provider_message_id,
          msg.has_verified_reply,msg.quality_observation_json
          FROM noetfield.corp_research_sources r
          LEFT JOIN noetfield.corp_founder_scout s ON s.source_key=r.source_key
          LEFT JOIN noetfield.corp_founder_ai a ON a.source_key=r.source_key
          LEFT JOIN LATERAL (
            SELECT p.observation_json FROM noetfield.corp_problem_observations p
            WHERE p.source_key=r.source_key
            ORDER BY ((p.observation_json->>'deadline') >= CURRENT_DATE::text) DESC, (p.observation_json->>'signal' IN ('explicit_pending_migration','explicit_open_procurement')) DESC,p.recorded_at DESC LIMIT 1
          ) problem ON TRUE
          LEFT JOIN noetfield.corp_crm_deals d ON d.id=r.promoted_deal_id
          LEFT JOIN noetfield.corp_workpackets w ON w.deal_id=d.id
          LEFT JOIN LATERAL (
            SELECT t.status,t.provider_message_id,t.quality_observation_json,
             EXISTS(SELECT 1 FROM noetfield.corp_outreach_replies reply
                    WHERE reply.send_id=t.id) AS has_verified_reply
            FROM noetfield.corp_outreach_sends t WHERE t.deal_id=d.id
            ORDER BY t.created_at DESC LIMIT 1
          ) msg ON TRUE
          ORDER BY (r.promoted_deal_id IS NOT NULL) DESC,(r.engineering_proposal_json IS NOT NULL) DESC,r.score DESC,r.imported_at ASC LIMIT $1""",limit)
        updated=0
        states=Counter()
        tiers=Counter()
        for row in rows:
            mission=_plain(dict(row))
            states[mission["state"]]+=1
            tiers[str(mission["transaction_priority"]["tier"])]+=1
            body=json.dumps(mission,ensure_ascii=False,sort_keys=True,separators=(",",":"))
            fingerprint=hashlib.sha256(body.encode("utf-8")).hexdigest()
            async with db.transaction():
                previous=await db.fetchval("""SELECT state FROM noetfield.corp_founder_missions
                   WHERE source_key=$1 FOR UPDATE""",mission["source_key"])
                changed=await db.fetchrow("""INSERT INTO noetfield.corp_founder_missions(
                    source_key,state,fingerprint,mission_json)
                  VALUES($1,$2,$3,$4)
                  ON CONFLICT(source_key) DO UPDATE
                    SET state=excluded.state,fingerprint=excluded.fingerprint,
                        mission_json=excluded.mission_json,updated_at=now()
                  WHERE noetfield.corp_founder_missions.fingerprint <> excluded.fingerprint
                  RETURNING source_key""",mission["source_key"],mission["state"],fingerprint,body)
                if changed:
                    updated+=1
                    await db.execute("""INSERT INTO noetfield.corp_founder_mission_events(
                       source_key,previous_state,new_state,fingerprint)
                       VALUES($1,$2,$3,$4) ON CONFLICT DO NOTHING""",
                       mission["source_key"],previous or "",mission["state"],fingerprint)
        ready=sum(n for k,n in tiers.items() if k in {"2","3","4"})
        return {"schema":"noetfield.founder-mission-cycle.v1",
            "state":"COMPLETE","scanned":len(rows),"created_or_changed":updated,
            "sample_state_counts":dict(states),
            "transaction_tier_counts":dict(tiers),
            "shortlist_count":min(_TRANSACTION_RESEARCH_TARGET,sum(n for k,n in tiers.items() if k!="0")),
            "stronger_research_signal_count":ready,
            "research_target":_TRANSACTION_RESEARCH_TARGET,
            "research_target_gap":max(0,_TRANSACTION_RESEARCH_TARGET-ready),
            "next_discovery_action":"EXPAND_DISTINCT_PRIMARY_SOURCE_COHORT_AND_REPAIR_MISSING_EVIDENCE" if ready<_TRANSACTION_RESEARCH_TARGET else "RECHECK_CONTACT_AND_ADVANCE_ORIGINAL_DEALS",
            "emails_sent":0,"contacts_auto_qualified":0,
            "deals_auto_created":0,"payments_inferred":0,
            "read_only_projection_of_existing_canonical_evidence":True}
    finally:
        await db.close()


async def founder_mission_board(settings:object,*,limit:int=12)->dict[str,Any]:
    """Only Founder-approved private CRM session can read this board."""
    if type(limit) is not int or not 1<=limit<=40:
        raise ValueError("INVALID_FOUNDER_MISSION_LIMIT")
    db=await asyncpg.connect(_database_url(settings))
    try:
        await prepare_missions(db)
        rows=await db.fetch("""SELECT mission_json FROM noetfield.corp_founder_missions
          WHERE state NOT IN ('SUPPRESSED','OUT_OF_SCOPE')
          ORDER BY
          CASE state WHEN 'VERIFIED_CUSTOMER_REPLY' THEN 1
           WHEN 'OUTREACH_PROVIDER_UNCONFIRMED' THEN 1
           WHEN 'INTRO_REVIEW_READY' THEN 2
           WHEN 'SMTP_PROVIDER_ACCEPTED' THEN 3
           WHEN 'QUALIFIED_CRM_RECORD' THEN 2
           WHEN 'DELIVERY_DISPATCH_ATTENTION' THEN 1
           WHEN 'DELIVERY_IN_PROGRESS' THEN 3
           WHEN 'AGENT_RESEARCH_PENDING' THEN 4
           WHEN 'PEOPLE_RESEARCH_PENDING' THEN 5
           WHEN 'SOURCE_RESEARCH_PENDING' THEN 6 ELSE 7 END,
          (mission_json::jsonb->>'priority')::integer DESC
          LIMIT $1""",limit)
        stats=await db.fetch("""SELECT state,count(*)::int AS n
          FROM noetfield.corp_founder_missions GROUP BY state ORDER BY state""")
        shortlist=await db.fetch("""SELECT mission_json FROM noetfield.corp_founder_missions
          WHERE state NOT IN ('SUPPRESSED','OUT_OF_SCOPE','VERIFIED_DELIVERY')
            AND COALESCE((mission_json::jsonb->'transaction_priority'->>'tier')::integer,0)>0
          ORDER BY (mission_json::jsonb->'transaction_priority'->>'tier')::integer DESC,
            (mission_json::jsonb->>'priority')::integer DESC,source_key LIMIT 100""")
        return {"schema":"noetfield.founder-mission-board.v1",
            "transaction_shortlist":[json.loads(row["mission_json"]) for row in shortlist],
            "transaction_shortlist_is_research_priority_not_confirmed_buyers":True,
            "objective":"REAL_CUSTOMERS_VERIFIED_REVENUE_AND_RETAINED_RELATIONSHIPS",
            "missions":[json.loads(row["mission_json"]) for row in rows],
            "states":{str(x["state"]):int(x["n"]) for x in stats},
            "plan_is_an_executable_work_queue_not_sales_claim":True,
            "external_actions_inferred":0}
    finally:
        await db.close()
