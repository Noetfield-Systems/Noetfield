"""Native CRM commissioning receipts; no parallel data store or send authority."""
from __future__ import annotations
import hashlib
import json
import os
import re
import uuid
import asyncpg
from noetfield_governance.commercial_pipeline import _database_url
from noetfield_governance.corporate_crm import (
    CorporateCRMError, account_create, person_create, deal_create,
    schema, as_row, source_url, detail, deal_update, required,
)
from noetfield_governance.corporate_problem_observations import authenticate, OPERATOR_AUDIENCE

AUDIENCE = "noetfield-corporate-crm-commissioning"
NAMESPACE = uuid.UUID("aa4f8e65-6703-4d32-8ce3-1b660c3ff726")
GMAIL_ID = re.compile(r"[0-9a-f]{12,64}")
OBS_ID = re.compile(r"[0-9a-f]{64}")

async def authorize(bearer):
    return await authenticate(bearer, audience=AUDIENCE)

async def readback(settings, observation_ids):
    if len(observation_ids) > 20 or any(not OBS_ID.fullmatch(x) for x in observation_ids):
        raise CorporateCRMError("INVALID_OBSERVATION_IDS")
    db = await asyncpg.connect(_database_url(settings), timeout=15)
    try:
        async with db.transaction(isolation="repeatable_read", readonly=True):
            counts = {}
            for name, table in (("accounts","corp_crm_accounts"),
                                ("contacts","corp_crm_people"),
                                ("research_candidates","corp_research_sources"),
                                ("research_captures","corp_contract_captures")):
                counts[name] = await db.fetchval("SELECT count(*) FROM noetfield." + table)
            stages = {r["stage"]: r["n"] for r in await db.fetch(
                "SELECT stage,count(*) AS n FROM noetfield.corp_crm_deals GROUP BY stage")}
            counts["opportunities_by_stage"] = stages
            counts["qualified_stage_records"] = sum(stages.get(s,0) for s in
                ("DISCOVERY","SCOPE_SENT","NEGOTIATING","SIGNED","IN_DELIVERY","DELIVERED","RETAINED"))
            counts["active_proposal_stage_records"] = stages.get("SCOPE_SENT",0)
            counts["negotiation_stage_records"] = stages.get("NEGOTIATING",0)
            counts["contract_stage_records_not_independently_verified"] = sum(stages.get(s,0) for s in
                ("SIGNED","IN_DELIVERY","DELIVERED","RETAINED"))
            counts["settled_payments"] = None
            rows = await db.fetch("""SELECT o.observation_id,o.source_key,s.lane
                FROM noetfield.corp_problem_observations o
                JOIN noetfield.corp_research_sources s ON s.source_key=o.source_key
                WHERE o.observation_id=ANY($1::text[])""", observation_ids)
            return {"schema":"noetfield.corporate-crm.readback.v1",
                    "scope":"NOETFIELD_CORPORATE_ONLY","counts":counts,
                    "observations":[dict(r) for r in rows],
                    "all_observations_verified":set(observation_ids)=={r["observation_id"] for r in rows}}
    finally:
        await db.close()

async def record_eligibility_inquiry(settings, item):
    """Record a real, operator-sourced procurement inquiry, NOT a qualified buyer.
    Stable deal/activity identifiers make retries safe. No send or billing action.
    The Gmail receipt is supplied by the authorized workflow, not verified by Gmail here.
    """
    message_id = item["message_id"]
    if not GMAIL_ID.fullmatch(message_id):
        raise CorporateCRMError("INVALID_GMAIL_MESSAGE_ID")
    source = source_url(item["source_url"])
    if not source or not item["organization"].strip() or not item["contact_email"].strip():
        raise CorporateCRMError("MISSING_SOURCE_OR_CONTACT")
    deal_id = uuid.uuid5(NAMESPACE, "eligibility-inquiry:" + message_id)
    event_id = uuid.uuid5(NAMESPACE, "gmail:" + message_id)
    receipt_url = "https://mail.google.com/mail/u/0/#sent/" + message_id
    fingerprint = hashlib.sha256(json.dumps(item,sort_keys=True).encode()).hexdigest()
    note = "Eligibility inquiry reported sent; no buyer acceptance or qualification. Source: " + source + " | receipt_sha256:" + fingerprint
    db = await asyncpg.connect(_database_url(settings), timeout=15)
    try:
        await schema(db)
        async with db.transaction():
            await db.execute("SELECT pg_advisory_xact_lock(hashtext($1))", "corp-crm-inquiry:"+message_id)
            prior = await db.fetchrow("SELECT * FROM noetfield.corp_crm_activities WHERE id=$1",event_id)
            if prior:
                if prior["deal_id"] != deal_id or prior["note"] != note or prior["evidence_url"] != receipt_url:
                    raise CorporateCRMError("RECEIPT_IDEMPOTENCY_CONFLICT")
            else:
                account = await account_create(settings,name=item["organization"],kind="buyer",sector="other",
                    owner="Corporate Revenue",website=item["website"],country=item["country"],notes="Unqualified procurement research; eligibility unknown.",_db=db)
                person = await person_create(settings,account_id=str(account["id"]),full_name=item["contact_name"],
                    email=item["contact_email"],role=item["contact_role"],source_ref=source,consent_marketing=False,_db=db)
                await db.execute("""INSERT INTO noetfield.corp_crm_deals
                  (id,account_id,person_id,offer,stage,estimated_minor,currency,owner,next_action,source_channel,summary)
                  VALUES($1,$2,$3,'other','NEW',0,'usd','Corporate Revenue',$4,'CORPORATE_PROCUREMENT_INQUIRY',$5)""",
                  deal_id,uuid.UUID(str(account["id"])),uuid.UUID(str(person["id"])),
                  "Check eligibility response; no proposal until requirements confirmed.", "Unqualified procurement inquiry: "+source)
                await db.execute("""INSERT INTO noetfield.corp_crm_activities
                  (id,deal_id,kind,actor,note,evidence_url,source_status)
                  VALUES($1,$2,'EMAIL_SENT_REPORTED','operations@noetfield.com',$3,$4,'OPERATOR_REPORTED')""",
                  event_id,deal_id,note,receipt_url)
        # Separate committed readback: do not infer success from the INSERT result.
        row = await db.fetchrow("""SELECT d.id AS deal_id,d.account_id,d.person_id,d.stage,a.id AS activity_id,a.evidence_url
            FROM noetfield.corp_crm_deals d JOIN noetfield.corp_crm_activities a ON a.deal_id=d.id
            WHERE d.id=$1 AND a.id=$2""",deal_id,event_id)
        if not row or row["evidence_url"] != receipt_url:
            raise CorporateCRMError("NATIVE_INQUIRY_READBACK_MISMATCH")
        return {"schema":"noetfield.corporate-crm.inquiry-receipt.v1","record":as_row(row),
                "readback_verified":True,"deduped":prior is not None,
                "provider_verification":"OPERATOR_SUPPLIED_GMAIL_RECEIPT","qualified_buyer":False,
                "new_email_sent":False,"payment_created":False}
    finally:
        await db.close()


# The existing source-owned inquiry lane is intentionally narrower than the
# Corporate CRM browser/admin session. The GitHub workload cannot change
# commercial stage, payment, contacts, owner, or forecast.
OPERATOR_SOURCE = "CORPORATE_PROCUREMENT_INQUIRY"
OPERATOR_OWNER = "Corporate Revenue"
OPERATOR_STAGES = frozenset({"NEW", "QUALIFYING"})

async def authorize_operator(bearer):
    if os.getenv("NOETFIELD_CORPORATE_OPERATOR_SOURCE") != OPERATOR_SOURCE:
        raise CorporateCRMError("CORPORATE_OPERATOR_NOT_ENABLED")
    return await authenticate(bearer, audience=OPERATOR_AUDIENCE)

def _operator_record(deal):
    if (deal.get("source_channel") != OPERATOR_SOURCE or
            deal.get("owner") != OPERATOR_OWNER or
            deal.get("stage") not in OPERATOR_STAGES or
            deal.get("offer") != "other" or
            deal.get("source_intake_id") or deal.get("accepted_scope_url") or
            deal.get("estimated_minor") != 0):
        raise CorporateCRMError("OPERATOR_DEAL_SCOPE_DENIED")
    return {k: deal[k] for k in ("id","stage","revision","next_action","owner","updated_at")}

async def operator_list(settings):
    db=await asyncpg.connect(_database_url(settings),timeout=15)
    try:
        rows=await db.fetch("""SELECT id,stage,revision,updated_at
          FROM noetfield.corp_crm_deals
          WHERE source_channel=$1 AND owner=$2 AND stage=ANY($3::text[])
            AND offer='other' AND source_intake_id IS NULL AND estimated_minor=0
            AND accepted_scope_url=''
          ORDER BY updated_at DESC,id LIMIT 20""",
          OPERATOR_SOURCE,OPERATOR_OWNER,sorted(OPERATOR_STAGES))
        return {"scope":"NOETFIELD_CORPORATE_PROCUREMENT_INQUIRY",
                "items":[as_row(row) for row in rows]}
    finally:
        await db.close()

async def operator_detail(settings, deal_id):
    current=await detail(settings,deal_id=deal_id)
    return _operator_record(current["deal"])

async def operator_next_action(settings, *, deal_id, expected_revision, next_action):
    # Preserve every non-authorized field through the original revision-checked
    # handler; a competing edit fails instead of overwriting its state.
    next_action=required(next_action,400,"NEXT_ACTION")
    current=(await detail(settings,deal_id=deal_id))["deal"]
    original=_operator_record(current)
    if type(expected_revision) is not int or original["revision"]!=expected_revision:
        raise CorporateCRMError("DEAL_NOT_FOUND_OR_REVISION_CONFLICT")
    preserved=("stage","owner","next_date","estimated_minor","summary","accepted_scope_url")
    if current["owner"].strip()!=current["owner"] or current["summary"].strip()!=current["summary"]:
        raise CorporateCRMError("OPERATOR_NONCANONICAL_RECORD")
    if original["next_action"]==next_action:
        return {"record":original,"changed":False,"readback_verified":True}
    await deal_update(settings,deal_id=deal_id,expected_revision=expected_revision,
        stage=current["stage"],owner=current["owner"],next_action=next_action,
        next_date=current["next_date"] or "",estimated_minor=current["estimated_minor"],
        summary=current["summary"],accepted_scope_url=current["accepted_scope_url"])
    committed=(await detail(settings,deal_id=deal_id))["deal"]
    result=_operator_record(committed)
    if (result["revision"]!=expected_revision+1 or result["next_action"]!=next_action or
            any(committed.get(k)!=current.get(k) for k in preserved)):
        raise CorporateCRMError("OPERATOR_COMMITTED_READBACK_MISMATCH")
    return {"record":result,"changed":True,"readback_verified":True,
            "external_message_sent":False,"payment_created":False}
