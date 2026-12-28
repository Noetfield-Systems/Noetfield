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

async def evidence_counts(db):
    """Additive #401 evidence slice for the existing OIDC readback.

    Read-only aggregates only: no person names/emails, no recipient data,
    no send authority. Missing optional outreach tables report null with
    table_present=false instead of failing the whole readback (a zero is
    only reported when the native table exists and is actually empty).
    """
    async def grouped(sql):
        return {r["k"]: r["n"] for r in await db.fetch(sql)}
    research = {
        "by_lane": await grouped(
            "SELECT lane AS k,count(*) AS n FROM noetfield.corp_research_sources GROUP BY lane"),
        "by_review_status": await grouped(
            "SELECT review_status AS k,count(*) AS n FROM noetfield.corp_research_sources GROUP BY review_status"),
        "by_provider": await grouped(
            "SELECT provider AS k,count(*) AS n FROM noetfield.corp_research_sources GROUP BY provider"),
        "promoted": await db.fetchval(
            "SELECT count(*) FROM noetfield.corp_research_sources WHERE promoted_deal_id IS NOT NULL"),
    }
    dedupe = await db.fetchrow("""
        SELECT count(*) AS total,
               count(DISTINCT original_url) AS distinct_original_urls,
               count(DISTINCT split_part(regexp_replace(lower(website),'^https?://(www\\.)?',''),'/',1))
                   FILTER (WHERE website<>'') AS distinct_website_domains,
               count(*) FILTER (WHERE website='') AS missing_website
        FROM noetfield.corp_research_sources""")
    research["dedupe"] = dict(dedupe) if dedupe else {}
    fresh = await db.fetchrow("""
        SELECT max(last_sync_at)::text AS max_last_sync_at,
               min(last_sync_at)::text AS min_last_sync_at,
               max(imported_at)::text AS max_imported_at,
               max(reviewed_at) FILTER (WHERE reviewed_at<>'') AS max_reviewed_at
        FROM noetfield.corp_research_sources""")
    research["freshness"] = dict(fresh) if fresh else {}
    sample = []
    for lane in ("CORPORATE", "RWA"):
        rows = await db.fetch("""
            SELECT organization,lane,original_url,review_status,provider,
                   last_sync_at::text AS last_sync_at,reviewed_at
            FROM noetfield.corp_research_sources WHERE lane=$1
            ORDER BY last_sync_at DESC,organization LIMIT 5""", lane)
        sample.extend(dict(r) for r in rows)
    research["sample_official_urls"] = sample
    persons = await db.fetchrow("""
        SELECT count(*) AS total,
               count(*) FILTER (WHERE email<>'') AS with_email,
               count(*) FILTER (WHERE role<>'') AS with_role,
               count(*) FILTER (WHERE consent_marketing) AS consent_marketing,
               count(DISTINCT account_id) AS accounts_with_people
        FROM noetfield.corp_crm_people""")
    activities = {
        "by_kind": await grouped(
            "SELECT kind AS k,count(*) AS n FROM noetfield.corp_crm_activities GROUP BY kind"),
        "by_source_status": await grouped(
            "SELECT source_status AS k,count(*) AS n FROM noetfield.corp_crm_activities GROUP BY source_status"),
    }
    outreach = {"table_present": False, "sends_by_status": None,
                "provider_ack": None, "replies": None, "suppressions": None}
    present = await db.fetchval(
        "SELECT to_regclass('noetfield.corp_outreach_sends') IS NOT NULL")
    if present:
        outreach["table_present"] = True
        outreach["sends_by_status"] = await grouped(
            "SELECT status AS k,count(*) AS n FROM noetfield.corp_outreach_sends GROUP BY status")
        outreach["provider_ack"] = await db.fetchval(
            "SELECT count(*) FROM noetfield.corp_outreach_sends WHERE provider_ack_at IS NOT NULL")
        if await db.fetchval("SELECT to_regclass('noetfield.corp_outreach_replies') IS NOT NULL"):
            outreach["replies"] = await db.fetchval(
                "SELECT count(*) FROM noetfield.corp_outreach_replies")
        if await db.fetchval("SELECT to_regclass('noetfield.corp_outreach_suppression') IS NOT NULL"):
            outreach["suppressions"] = await db.fetchval(
                "SELECT count(*) FROM noetfield.corp_outreach_suppression")
    return {"generated_at": await db.fetchval("SELECT now()::text"),
            "research": research,
            "persons": dict(persons) if persons else {},
            "activities": activities,
            "outreach": outreach,
            "booked_reported": activities["by_kind"].get("MEETING_BOOKED_REPORTED", 0),
            "reply_reported": activities["by_kind"].get("REPLY_REPORTED", 0),
            "email_sent_reported": activities["by_kind"].get("EMAIL_SENT_REPORTED", 0)}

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
            counts["evidence"] = await evidence_counts(db)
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

# Bounded native CRM mailbox reconciliation. Reuses the commissioning OIDC
# audience, corporate activities and original outreach ledger. No message send.
MAIL_MISSION = "AEGIS/#607"
MAIL_OWNER = "Corporate Revenue"
MAIL_SOURCE = "CORPORATE_MAILBOX_OBSERVATION"
M01_MAIL_MISSION = "M01/#628"
M01_MAIL_SOURCE = "CORPORATE_M01_MAILBOX_OBSERVATION"
MAIL_MISSIONS = frozenset({MAIL_MISSION, M01_MAIL_MISSION})

def mailbox_scope(item):
    return item.get("mission", MAIL_MISSION)

def mailbox_source(mission):
    return MAIL_SOURCE if mission == MAIL_MISSION else M01_MAIL_SOURCE

def validate_mailbox_item(item):
    from noetfield_governance.relationship_decision import RELATIONSHIPS
    fields={"message_id","direction","organization","contact_name","contact_email","source_url","relationship_kind","reason","next_action","decision","reason_codes","decision_source"}
    if not isinstance(item,dict) or not fields.issubset(item) or set(item)-fields-{"mission","expected_subject"}:
        raise CorporateCRMError("INVALID_MAILBOX_ITEM")
    x=dict(item)
    mission=mailbox_scope(x)
    if not isinstance(mission,str) or mission not in MAIL_MISSIONS:
        raise CorporateCRMError("INVALID_MAILBOX_MISSION")
    if mission==M01_MAIL_MISSION:
        if x["relationship_kind"] not in {"BUYER","CHANNEL","SUPPLIER","CONSORTIUM"}:
            raise CorporateCRMError("M01_COMMERCIAL_RELATIONSHIP_REQUIRED")
        x["expected_subject"]=required(x.get("expected_subject",""),160,"EXPECTED_SUBJECT")
    elif "expected_subject" in x:
        raise CorporateCRMError("INVALID_LEGACY_MAILBOX_FIELD")
    for key,limit in (("organization",200),("contact_name",140),("contact_email",254),("reason",1000),("next_action",350)):
        x[key]=required(x[key],limit,key.upper())
    x["contact_email"]=x["contact_email"].lower()
    local,sep,domain=x["contact_email"].partition("@")
    if (not sep or not local or "@" in domain or "." not in domain
            or any(not label for label in domain.split("."))
            or any(c.isspace() or ord(c)<32 for c in x["contact_email"])):
        raise CorporateCRMError("INVALID_CONTACT_EMAIL")
    if not re.fullmatch(r"[0-9a-f]{16}",x["message_id"]):
        raise CorporateCRMError("INVALID_GMAIL_MESSAGE_ID")
    if x["direction"] not in {"SENT","INBOUND"} or x["relationship_kind"] not in RELATIONSHIPS:
        raise CorporateCRMError("INVALID_MAILBOX_SCOPE")
    if not source_url(x["source_url"]):
        raise CorporateCRMError("MISSING_CONTACT_SOURCE")
    if x["decision"] not in {"QUALIFY","ARCHIVE","DO_NOT_REENGAGE","EXCLUDE_PROJECT"}:
        raise CorporateCRMError("INVALID_MAILBOX_DECISION")
    if x["direction"]=="SENT" and x["decision"]!="QUALIFY":
        raise CorporateCRMError("EXCLUSION_NEEDS_INBOUND_EVIDENCE")
    if x["decision"]=="ARCHIVE":
        expected="https://mail.google.com/mail/u/?authuser=operations%40noetfield.com#all/"+x["message_id"]
        if x["reason_codes"]!=["CAPACITY_UNAVAILABLE"] or x["decision_source"]!=expected:
            raise CorporateCRMError("CAPACITY_DISPOSITION_EVIDENCE_REQUIRED")
    elif x["decision"]!="QUALIFY":
        prefix="https://github.com/Noetfield-Systems/sina_founder_os/issues/"+("607" if mission==MAIL_MISSION else "628")+"#issuecomment-"
        decision_source=x["decision_source"]
        suffix=decision_source[len(prefix):] if isinstance(decision_source,str) and decision_source.startswith(prefix) else ""
        if not (1<=len(suffix)<=24 and suffix.isascii() and suffix.isdigit()):
            raise CorporateCRMError("FOUNDER_DECISION_SOURCE_REQUIRED")
        if x["reason_codes"] not in (["FOUNDER_DIRECTION"],["COMPETING_EXCLUSIVITY"]):
            raise CorporateCRMError("INVALID_EXCLUSION_REASON")
    elif x["reason_codes"]!=["EVIDENCE_NEEDED"] or x["decision_source"]!="":
        raise CorporateCRMError("INVALID_INITIAL_DECISION")
    return x

def observe_mailbox_item(mailbox, password, item):
    """Exact Gmail provider ID and actual envelope, not caller-reported delivery."""
    import imaplib
    from email.parser import BytesParser
    from email.policy import default
    from email.utils import getaddresses
    number=str(int(item["message_id"],16))
    folder='"[Gmail]/Sent Mail"' if item["direction"]=="SENT" else '"[Gmail]/All Mail"'
    with imaplib.IMAP4_SSL("imap.gmail.com",993,timeout=12) as imap:
        imap.login(mailbox,password)
        status,_=imap.select(folder,readonly=True)
        if status!="OK":
            raise CorporateCRMError("MAILBOX_FOLDER_UNAVAILABLE")
        status,ids=imap.uid("SEARCH",None,"X-GM-MSGID",number)
        if status!="OK" or not ids or len((ids[0] or b"").split())!=1:
            raise CorporateCRMError("EXACT_GMAIL_MESSAGE_NOT_FOUND")
        status,parts=imap.uid("FETCH",ids[0].strip(),"(X-GM-MSGID INTERNALDATE BODY.PEEK[])")
        raw=next((part for part in (parts or []) if isinstance(part,tuple) and isinstance(part[1],bytes)),None)
        tokens=raw[0].replace(b"(",b" ").replace(b")",b" ").split() if raw else []
        if status!="OK" or not raw or not any(left==b"X-GM-MSGID" and right==number.encode()
                for left,right in zip(tokens,tokens[1:])):
            raise CorporateCRMError("GMAIL_ID_READBACK_MISMATCH")
    # Provider INTERNALDATE is an observed Sent Mail timestamp, not a caller
    # supplied date or a claim that a recipient received the message.
    observed_day=None
    if item["direction"]=="SENT":
        from datetime import datetime
        from zoneinfo import ZoneInfo
        date_match=re.search(rb'INTERNALDATE "([^"]{1,40})"',raw[0])
        if date_match:
            try:
                stamp=datetime.strptime(date_match.group(1).decode("ascii").strip(),"%d-%b-%Y %H:%M:%S %z")
                observed_day=stamp.astimezone(ZoneInfo("America/Vancouver")).date().isoformat()
            except (ValueError,UnicodeError):
                pass
    msg=BytesParser(policy=default).parsebytes(raw[1])
    sender=[addr.lower() for _,addr in getaddresses(msg.get_all("From",[]))]
    to=[addr.lower() for _,addr in getaddresses(msg.get_all("To",[]))]
    expected=item["contact_email"]
    if item["direction"]=="SENT":
        if sender!=[mailbox] or to!=[expected] or msg.get_all("Cc") or msg.get_all("Bcc"):
            raise CorporateCRMError("GMAIL_SENT_ENVELOPE_MISMATCH")
        body=msg.get_body(preferencelist=("plain","html"))
        content=body.get_content() if body else ""
        if mailbox_scope(item)==MAIL_MISSION:
            if "https://aegis.noetfield.com/" not in content:
                raise CorporateCRMError("AEGIS_PRODUCT_SCOPE_MISMATCH")
        elif "Noetfield Systems Inc." not in content or not re.search(r"https://(?:www\.)?noetfield\.com(?:/|(?=\s|$))",content):
            raise CorporateCRMError("M01_CORPORATE_SCOPE_MISMATCH")
    elif sender!=[expected] or mailbox not in to:
        raise CorporateCRMError("GMAIL_INBOUND_ENVELOPE_MISMATCH")
    subject=str(msg.get("Subject") or "")
    if mailbox_scope(item)==M01_MAIL_MISSION and subject!=item["expected_subject"]:
        raise CorporateCRMError("M01_EXACT_SUBJECT_MISMATCH")
    automatic=str(msg.get("Auto-Submitted") or "").lower().strip() not in {"","no"}
    from noetfield_governance.corporate_outbound import _reply_references
    references=_reply_references(msg)
    if item["decision"]=="ARCHIVE" and not references:
        raise CorporateCRMError("ARCHIVE_REQUIRES_LINKED_REPLY")
    if mailbox_scope(item)==MAIL_MISSION and item["direction"]=="INBOUND" and item["decision"]!="ARCHIVE" and not ("aegis" in subject.casefold() or "EN578-24ISC4/100" in subject):
        raise CorporateCRMError("AEGIS_INBOUND_SCOPE_MISMATCH")
    if mailbox_scope(item)==M01_MAIL_MISSION and item["direction"]=="INBOUND" and not references:
        raise CorporateCRMError("M01_INBOUND_REQUIRES_LINKED_REPLY")
    if item["decision"]!="QUALIFY" and automatic:
        raise CorporateCRMError("AUTOMATIC_REPLY_NOT_EXCLUSION_EVIDENCE")
    mid=str(msg.get("Message-ID") or "").strip()
    if not (3<=len(mid)<=250 and mid.startswith("<") and mid.endswith(">")
            and all(c not in "<>" and not c.isspace() for c in mid[1:-1])):
        raise CorporateCRMError("GMAIL_RFC_MESSAGE_ID_REQUIRED")
    return {"message_id":mid,"mime_sha256":hashlib.sha256(raw[1]).hexdigest(),
            "automatic":automatic,"subject":subject[:160],"references":references,
            "sent_mailbox_observed_day_vancouver":observed_day}

def mailbox_decision_append(previous,decision):
    if previous is None:return True
    if decision=="QUALIFY":return False
    terminal={"ARCHIVE","DO_NOT_REENGAGE","EXCLUDE_PROJECT","STOP_ADDRESS"}
    if decision=="ARCHIVE" and previous["decision"] in terminal:return False
    # Preserve prior stronger exclusions; an explicitly authorized stronger
    # Founder exclusion may still supersede a simple archive.
    return previous["decision"] not in {"DO_NOT_REENGAGE","EXCLUDE_PROJECT","STOP_ADDRESS"}

async def reconcile_mailbox_item(settings,db,item,proof):
    """One exact message, one scoped relationship, one append-only decision."""
    from noetfield_governance.corporate_crm import normalize_account,decision_projection
    from noetfield_governance.relationship_decision import validate_decision
    mission=mailbox_scope(item)
    scoped_source=mailbox_source(mission)
    event_id=uuid.uuid5(NAMESPACE,"mailbox-observation:"+item["message_id"])
    receipt_url="https://mail.google.com/mail/u/?authuser=operations%40noetfield.com#all/"+item["message_id"]
    decision_id=uuid.uuid5(NAMESPACE,"mailbox-decision:"+item["message_id"])
    async with db.transaction():
        await db.execute("SELECT pg_advisory_xact_lock(hashtext($1))","corp-mailbox-message:"+item["message_id"])
        await db.execute("SELECT pg_advisory_xact_lock(hashtext($1))","corp-mailbox:"+item["contact_email"])
        prior=await db.fetchrow("SELECT * FROM noetfield.corp_crm_activities WHERE id=$1",event_id)
        if prior:
            if prior["evidence_url"]!=receipt_url or proof["mime_sha256"] not in prior["note"]:
                raise CorporateCRMError("MAILBOX_RECEIPT_CONFLICT")
            deal_id=prior["deal_id"]
            prior_mission=await db.fetchval("""SELECT decision_data->>'mission' FROM noetfield.corp_crm_activities WHERE deal_id=$1 AND kind='RELATIONSHIP_DECISION' ORDER BY created_at DESC,id DESC LIMIT 1""",deal_id)
            if prior_mission!=mission:
                raise CorporateCRMError("MAILBOX_RECEIPT_SCOPE_CONFLICT")
        else:
            people=await db.fetch("""SELECT p.id,p.account_id,a.normalized_name FROM noetfield.corp_crm_people p
                JOIN noetfield.corp_crm_accounts a ON a.id=p.account_id WHERE lower(p.email)=$1""",item["contact_email"])
            if len(people)>1 or (people and people[0]["normalized_name"]!=normalize_account(item["organization"])):
                raise CorporateCRMError("AMBIGUOUS_EXISTING_CONTACT")
            if people:
                person_id=people[0]["id"]
                account_id=people[0]["account_id"]
            else:
                account=await account_create(settings,name=item["organization"],kind="other",sector="other",
                    owner=MAIL_OWNER,notes="Mailbox evidence; no qualification inferred.",_db=db)
                account_id=uuid.UUID(account["id"])
                person=await person_create(settings,account_id=str(account_id),full_name=item["contact_name"],
                    email=item["contact_email"],source_ref=item["source_url"],consent_marketing=False,_db=db)
                person_id=uuid.UUID(person["id"])
            if mission==M01_MAIL_MISSION:
                await db.execute("SELECT pg_advisory_xact_lock(hashtext($1))","corp-mailbox-account:"+str(account_id))
            matches=await db.fetch("""SELECT d.id,d.source_channel,
                (SELECT a.decision_data->>'mission' FROM noetfield.corp_crm_activities a
                 WHERE a.deal_id=d.id AND a.kind='RELATIONSHIP_DECISION' ORDER BY a.created_at DESC,a.id DESC LIMIT 1) AS mission
                FROM noetfield.corp_crm_deals d WHERE d.person_id=$1""",person_id)
            scoped=[r for r in matches if r["mission"]==mission or (not r["mission"] and r["source_channel"]==scoped_source)]
            if mission==M01_MAIL_MISSION and item["direction"]=="INBOUND" and len(scoped)!=1:
                raise CorporateCRMError("M01_INBOUND_REQUIRES_EXISTING_SCOPED_RELATIONSHIP")
            if item["decision"]=="ARCHIVE" and len(scoped)!=1:
                raise CorporateCRMError("ARCHIVE_REQUIRES_EXISTING_SCOPED_RELATIONSHIP")
            if len(scoped)>1 or (matches and not scoped):
                raise CorporateCRMError("EXISTING_RELATIONSHIP_SCOPE_NEEDS_RECONCILIATION")
            if scoped:
                deal_id=scoped[0]["id"]
            else:
                if mission==M01_MAIL_MISSION:
                    suppressed=await db.fetchval("SELECT 1 FROM noetfield.corp_outreach_suppression WHERE recipient_hash=$1",hashlib.sha256(item["contact_email"].encode()).hexdigest())
                    if suppressed:
                        raise CorporateCRMError("EXISTING_SUPPRESSION_REQUIRES_OWNER_RECONCILIATION")
                    # Do not create a second relationship on a previously owned account.
                    other=await db.fetchval("SELECT 1 FROM noetfield.corp_crm_deals WHERE account_id=$1 LIMIT 1",account_id)
                    if other:
                        raise CorporateCRMError("EXISTING_ACCOUNT_RELATIONSHIP_NEEDS_RECONCILIATION")
                deal_id=uuid.uuid5(NAMESPACE,("aegis-607:" if mission==MAIL_MISSION else "m01-628:")+str(person_id))
                await db.execute("""INSERT INTO noetfield.corp_crm_deals
                    (id,account_id,person_id,offer,stage,estimated_minor,currency,owner,next_action,source_channel,summary)
                    VALUES($1,$2,$3,'other','NEW',0,'usd',$4,$5,$6,$7)""",
                    deal_id,account_id,person_id,MAIL_OWNER,item["next_action"],scoped_source,mission+": "+item["reason"])
            await db.fetchval("SELECT 1 FROM noetfield.corp_crm_deals WHERE id=$1 FOR UPDATE",deal_id)
            previous=decision_projection(await db.fetchrow("""SELECT id,decision_data,evidence_url,actor,created_at
                FROM noetfield.corp_crm_activities WHERE deal_id=$1 AND kind='RELATIONSHIP_DECISION'
                ORDER BY created_at DESC,id DESC LIMIT 1""",deal_id))
            if item["decision"]=="ARCHIVE" or (mission==M01_MAIL_MISSION and item["direction"]=="INBOUND"):
                linked=await db.fetchval("""SELECT 1 FROM noetfield.corp_outreach_sends
                    WHERE deal_id=$1 AND lower(provider_message_id)=ANY($2::text[])
                    AND recipient_hash=$3 LIMIT 1""",deal_id,proof["references"],
                    hashlib.sha256(item["contact_email"].encode()).hexdigest())
                if not linked:
                    raise CorporateCRMError("ARCHIVE_REPLY_PARENT_NOT_VERIFIED" if item["decision"]=="ARCHIVE" else "MAILBOX_REPLY_PARENT_NOT_VERIFIED")
            if item["decision"]=="ARCHIVE":
                safe=await db.fetchval("""SELECT 1 FROM noetfield.corp_crm_deals
                    WHERE id=$1 AND stage IN ('NEW','QUALIFYING','DISCOVERY')
                    AND accepted_scope_url='' AND source_intake_id IS NULL""",deal_id)
                if not safe or not previous:
                    # A verified withdrawal on a previously closed relationship
                    # is historical correspondence, not a new stage transition.
                    closed=await db.fetchval("""SELECT 1 FROM noetfield.corp_crm_deals
                        WHERE id=$1 AND stage='LOST' AND accepted_scope_url='' AND source_intake_id IS NULL""",deal_id)
                    if not closed or not previous or previous["decision"] not in {"ARCHIVE","DO_NOT_REENGAGE","EXCLUDE_PROJECT","STOP_ADDRESS"}:
                        raise CorporateCRMError("ARCHIVE_REQUIRES_OPEN_UNCOMMITTED_RELATIONSHIP")
            # Existing terminal disposition is immutable here. The linked email
            # is still appended as an independently observed historical event.
            if mailbox_decision_append(previous,item["decision"]):
                data={"relationship_kind":item["relationship_kind"],"mission":mission,
                    "decision":item["decision"],"reason_codes":item["reason_codes"],"reason":item["reason"],
                    "next_action":item["next_action"],"expected_decision_id":previous["id"] if previous else None,
                    "counterevidence":"Mailbox observation alone does not establish consent, acceptance, funding or independent review.",
                    "criteria":{"receipt_verified":"YES","contact_verified":"YES"},
                    "criterion_details":{"receipt_verified":{"reason":"Exact Gmail ID and envelope read from provider","evidence_url":receipt_url},
                        "contact_verified":{"reason":"Actual message envelope matched; role and authority not inferred","evidence_url":receipt_url}}}
                if item["decision"]=="ARCHIVE":
                    data["criteria"]["availability"]="NO"
                    data["criterion_details"]["availability"]={"reason":item["reason"][:500],"evidence_url":receipt_url}
                if item["direction"]=="SENT":
                    data["criteria"]["sender_correct"]="YES"
                    data["criterion_details"]["sender_correct"]={"reason":"Canonical operations sender observed","evidence_url":receipt_url}
                try:
                    decision=validate_decision(data,previous)
                except ValueError as exc:
                    raise CorporateCRMError(str(exc)) from exc
                await db.execute("""INSERT INTO noetfield.corp_crm_activities
                    (id,deal_id,kind,actor,note,evidence_url,decision_data,source_status)
                    VALUES($1,$2,'RELATIONSHIP_DECISION','Founder OS', $3,$4,$5::jsonb,'OPERATOR_REPORTED')""",
                    decision_id,deal_id,item["reason"],item["decision_source"] or receipt_url,json.dumps(decision))
            event="EMAIL_SENT_REPORTED" if item["direction"]=="SENT" else "REPLY_REPORTED"
            note=("Exact Gmail mailbox observation; "+("automatic response; " if proof["automatic"] else "")+
                  "not delivery, acceptance or payment. Subject: "+proof["subject"]+" | MIME sha256:"+proof["mime_sha256"])
            await db.execute("""INSERT INTO noetfield.corp_crm_activities
                (id,deal_id,kind,actor,note,evidence_url,source_status)
                VALUES($1,$2,$3,'operations@noetfield.com',$4,$5,'GMAIL_MAILBOX_OBSERVED')""",
                event_id,deal_id,event,note,receipt_url)
            if item["direction"]=="SENT":
                existing=await db.fetch("""SELECT id,deal_id FROM noetfield.corp_outreach_sends
                    WHERE lower(provider_message_id)=lower($1)""",proof["message_id"])
                if len(existing)>1 or (existing and existing[0]["deal_id"]!=deal_id):
                    raise CorporateCRMError("EXISTING_SEND_SCOPE_CONFLICT")
                if not existing:
                    await db.execute("""INSERT INTO noetfield.corp_outreach_sends
                        (id,deal_id,recipient_hash,fingerprint,provider_message_id,status,send_provider,actor,
                         intended_sender,actual_sender,recipient_address,quality_observation_json)
                        VALUES($1,$2,$3,$4,$5,'MAILBOX_SENT_OBSERVED','GMAIL_MAILBOX_OBSERVED',
                         'operations@noetfield.com','operations@noetfield.com','operations@noetfield.com',$6,$7::jsonb)""",
                        event_id,deal_id,hashlib.sha256(item["contact_email"].encode()).hexdigest(),
                        hashlib.sha256(("gmail:"+item["message_id"]).encode()).hexdigest(),proof["message_id"],
                        item["contact_email"],json.dumps({"sent_mailbox_state":"EXTERNAL_MAILBOX_CONTENT_OBSERVED",
                        "mime_sha256":proof["mime_sha256"],"gmail_message_id":item["message_id"],"independent_review":"NOT_VERIFIED",
                        "sent_mailbox_observed_day_vancouver":proof.get("sent_mailbox_observed_day_vancouver")}))
    row=await db.fetchrow("""SELECT a.id,a.deal_id,a.evidence_url,a.source_status,
        (SELECT x.decision_data->>'decision' FROM noetfield.corp_crm_activities x WHERE x.deal_id=a.deal_id AND x.kind='RELATIONSHIP_DECISION'
        ORDER BY x.created_at DESC,x.id DESC LIMIT 1) AS decision,
        (SELECT x.decision_data->>'mission' FROM noetfield.corp_crm_activities x WHERE x.deal_id=a.deal_id AND x.kind='RELATIONSHIP_DECISION'
        ORDER BY x.created_at DESC,x.id DESC LIMIT 1) AS mission
        FROM noetfield.corp_crm_activities a WHERE a.id=$1""",event_id)
    if not row or row["evidence_url"]!=receipt_url or row["source_status"]!="GMAIL_MAILBOX_OBSERVED" or row["mission"]!=mission:
        raise CorporateCRMError("MAILBOX_NATIVE_READBACK_MISMATCH")
    return {"message_id":item["message_id"],"record":as_row(row),"state":"NATIVE_READBACK_VERIFIED","deduped":prior is not None}

async def reconcile_mailbox_batch(settings,items):
    import asyncio
    import imaplib
    from noetfield_governance.corporate_outbound import _mailbox,_schema
    if not isinstance(items,list) or not 1<=len(items)<=20:
        raise CorporateCRMError("INVALID_MAILBOX_BATCH")
    clean=[validate_mailbox_item(x) for x in items]
    scopes={mailbox_scope(x) for x in clean}
    if len(scopes)!=1:
        raise CorporateCRMError("MIXED_MAILBOX_MISSIONS")
    mission=next(iter(scopes))
    if len({x["message_id"] for x in clean})!=len(clean):
        raise CorporateCRMError("DUPLICATE_MAILBOX_ID")
    mailbox,password=_mailbox()
    if mailbox!="operations@noetfield.com":
        raise CorporateCRMError("CORPORATE_MAILBOX_SCOPE_MISMATCH")
    db=await asyncpg.connect(_database_url(settings),timeout=15)
    try:
        await schema(db)
        await _schema(db)
        results=[]
        for item in clean:
            try:
                proof=await asyncio.to_thread(observe_mailbox_item,mailbox,password,item)
                results.append(await reconcile_mailbox_item(settings,db,item,proof))
            except CorporateCRMError as exc:
                results.append({"message_id":item["message_id"],"state":"UNRESOLVED","reason":str(exc)})
            except (OSError,imaplib.IMAP4.error,ValueError):
                results.append({"message_id":item["message_id"],"state":"UNRESOLVED","reason":"MAILBOX_OBSERVATION_FAILED"})
        return {"schema":"noetfield.corporate-crm.mailbox-reconcile.v1","scope":mission,
            "items":results,"verified":sum(x["state"]=="NATIVE_READBACK_VERIFIED" for x in results),
            "emails_sent":0,"payments_created":0}
    finally:
        await db.close()


async def relationship_context(settings, *, deal_id, mission=None):
    """Read the original decision matrix and exact history; never grant send authority.
    The commissioning identity is restricted to MAIL_MISSION by its API route.
    """
    from noetfield_governance.corporate_crm import decision_projection
    try:
        key=uuid.UUID(deal_id)
    except (ValueError,TypeError,AttributeError) as exc:
        raise CorporateCRMError("INVALID_DEAL_ID") from exc
    db=await asyncpg.connect(_database_url(settings),timeout=15)
    try:
        async with db.transaction(isolation="repeatable_read",readonly=True):
            row=await db.fetchrow("""SELECT d.id,d.stage,d.revision,d.owner,d.next_action,
                a.name AS account_name,p.full_name AS contact_name,p.email AS contact_email
                FROM noetfield.corp_crm_deals d
                JOIN noetfield.corp_crm_accounts a ON a.id=d.account_id
                LEFT JOIN noetfield.corp_crm_people p ON p.id=d.person_id
                WHERE d.id=$1""",key)
            if not row:
                raise CorporateCRMError("RELATIONSHIP_CONTEXT_NOT_FOUND")
            decisions=await db.fetch("""SELECT id,decision_data,evidence_url,actor,created_at
                FROM noetfield.corp_crm_activities
                WHERE deal_id=$1 AND kind='RELATIONSHIP_DECISION'
                ORDER BY created_at DESC,id DESC""",key)
            history=[decision_projection(x) for x in decisions]
            current=history[0] if history else None
            if mission is not None and (not current or current.get("mission")!=mission):
                raise CorporateCRMError("RELATIONSHIP_CONTEXT_NOT_FOUND")
            events=await db.fetch("""SELECT id,kind,actor,note,evidence_url,source_status,created_at
                FROM noetfield.corp_crm_activities WHERE deal_id=$1
                AND kind<>'RELATIONSHIP_DECISION'
                ORDER BY created_at DESC,id DESC LIMIT 100""",key)
            closed=bool(current and current.get("decision") in {"ARCHIVE","EXCLUDE_PROJECT","DO_NOT_REENGAGE","STOP_ADDRESS"}) or row["stage"]=="LOST"
            state="CLOSED_HISTORY_ONLY" if closed else "CURRENT_DECISION_AVAILABLE" if current else "CURRENT_DECISION_MISSING"
            return {"schema":"noetfield.crm.communication-context.v1","deal_id":str(key),
                "relationship":as_row(row),"relationship_decision":current,
                "decision_history":history,"communication_history":[as_row(x) for x in events],
                "communication_history_limit":100,"routing_state":state,
                "active_candidate":state=="CURRENT_DECISION_AVAILABLE",
                "send_authorized":False,"source":"ORIGINAL_CORPORATE_CRM","readback_verified":True}
    finally:
        await db.close()
