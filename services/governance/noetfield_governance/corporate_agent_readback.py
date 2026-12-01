"""Native CRM commissioning receipts; no parallel data store or send authority."""
from __future__ import annotations
import hashlib
import json
import re
import uuid
import asyncpg
from noetfield_governance.commercial_pipeline import _database_url
from noetfield_governance.corporate_crm import (
    CorporateCRMError, account_create, person_create, deal_create,
    schema, as_row, source_url,
)
from noetfield_governance.corporate_problem_observations import authenticate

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
