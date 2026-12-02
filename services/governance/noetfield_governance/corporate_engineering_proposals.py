"""Engineering offer proposals on the existing corporate research record.

A proposal is authored commercial research, not a buyer confirmation or consent.
Keep personal intelligence in the private CRM, never in the public source tree.
"""
from __future__ import annotations
import hashlib
import json
import re
from datetime import date
from urllib.parse import urlsplit

import asyncpg

from noetfield_governance.commercial_pipeline import _database_url
from noetfield_governance.corporate_crm import CorporateCRMError, source_url

# Snapshot of the public catalogue, tested against the canonical JSON.
OFFER_STARTING_USD = {"white-label-sprint":4900,"agent-ready-api":2490,"agent-reliability":3500,"locale-ready":750,"language-benchmark":1200,"locops-connect":2750,"global-ai-pilot":3500,"applied-ai-build":3100,"agent-workflow":2750,"inference-tune":1400}
ENGINEERING_URL = "https://www.noetfield.com/engineering/"
LEGACY_ENGINEERING_URL = "https://www.noetfield.com/work-with-us/engineering/"
FIELDS = {
    "organization", "website", "evidence_url", "evidence_observation",
    "related_source_url", "buyer_role", "contact_path", "observed_on",
    "source_status", "evidence_grade", "offer_id", "proposal_scope",
    "business_value", "proposed_price_usd", "subject", "email_body",
}
SOURCE_STATES = {"RECHECKED_PRIMARY", "PRIOR_RESEARCH_NOT_RECHECKED",
                 "PRIMARY_CURRENTLY_INACCESSIBLE"}

CONTRACT_STREAMS = {
    "CS-01": "Enterprise AI Transformation",
    "CS-02": "Government & Institutional Subcontracting",
    "CS-03": "Legacy Modernization & Project Rescue",
    "CS-04": "Managed AI & Engineering Delivery",
    "CS-05": "AI Assurance & Decision Intelligence",
    "CS-06": "OEM, White-label & Technology Licensing",
    "CS-07": "Consortium & Strategic Co-delivery",
    "CS-08": "Business Acquisition & Revenue Sharing",
    "CS-09": "Enterprise Data & Integration Infrastructure",
    "CS-10": "Financial Infrastructure & FinTech Engineering",
}
CONTRACT_FIELDS = {"capture_id", "stream", "customer", "award_id", "award_date",
                   "parent_award_usd", "amount_kind", "obligated_usd",
                   "target_min_usd", "target_max_usd", "counterevidence", "next_action"}

def validate_contract_capture(value):
    """Research metadata only; never promotes a lead or creates booked revenue."""
    if not isinstance(value, dict) or set(value) != CONTRACT_FIELDS:
        raise CorporateCRMError("INVALID_CONTRACT_CAPTURE_FIELDS")
    out = dict(value)
    for key, limit in {"capture_id":100, "customer":200, "award_id":200,
                       "counterevidence":1600, "next_action":1200}.items():
        v = out[key]
        if not isinstance(v, str) or not v.strip() or len(v) > limit:
            raise CorporateCRMError("INVALID_CAPTURE_" + key.upper())
        out[key] = v.strip()
    if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,100}", out["capture_id"]):
        raise CorporateCRMError("INVALID_CAPTURE_ID")
    if not isinstance(out["stream"], str) or out["stream"] not in CONTRACT_STREAMS:
        raise CorporateCRMError("INVALID_CAPTURE_STREAM")
    if out["amount_kind"] not in ("ANNOUNCED_VALUE", "CEILING", "POTENTIAL_VALUE", "REPORTED_AWARD", "UNKNOWN"):
        raise CorporateCRMError("INVALID_PARENT_AMOUNT_KIND")
    try:
        if not isinstance(out["award_date"], str):
            raise ValueError()
        date.fromisoformat(out["award_date"])
    except (ValueError, TypeError) as exc:
        raise CorporateCRMError("INVALID_AWARD_DATE") from exc
    for key in ("parent_award_usd", "obligated_usd", "target_min_usd", "target_max_usd"):
        v = out[key]
        if v is not None and (type(v) is not int or not 0 <= v <= 10**13):
            raise CorporateCRMError("INVALID_CAPTURE_AMOUNT")
    lo, hi = out["target_min_usd"], out["target_max_usd"]
    if (lo is None) != (hi is None) or (lo is not None and (lo < 1 or hi < lo)):
        raise CorporateCRMError("INVALID_CAPTURE_RANGE")
    return out

def validate_proposal(item):
    if not isinstance(item, dict) or not FIELDS <= set(item) or set(item) - FIELDS - {"contract_capture"}:
        raise CorporateCRMError("INVALID_ENGINEERING_PROPOSAL_FIELDS")
    out = dict(item)
    if "contract_capture" in out:
        out["contract_capture"] = validate_contract_capture(out["contract_capture"])
    for key,maximum in {
        "organization":180,"website":1000,"evidence_url":1000,
        "evidence_observation":1600,"related_source_url":1000,
        "buyer_role":240,"contact_path":500,"observed_on":10,
        "source_status":50,"evidence_grade":1,"offer_id":60,
        "proposal_scope":1600,"business_value":1200,
        "subject":160,"email_body":5000,
    }.items():
        val=out[key]
        if not isinstance(val,str) or len(val)>maximum or (key not in {"related_source_url","website"} and not val.strip()):
            raise CorporateCRMError("INVALID_ENGINEERING_PROPOSAL_"+key.upper())
        out[key]=val.strip()
    for field in ("website","evidence_url","related_source_url"):
        if out[field]:
            out[field]=source_url(out[field])
            if not out[field] or urlsplit(out[field]).scheme!="https":
                raise CorporateCRMError("ENGINEERING_PUBLIC_HTTPS_SOURCE_REQUIRED")
    try:
        date.fromisoformat(out["observed_on"])
    except ValueError as exc:
        raise CorporateCRMError("INVALID_ENGINEERING_OBSERVATION_DATE") from exc
    if out["source_status"] not in SOURCE_STATES or out["evidence_grade"] not in {"A","B","C"}:
        raise CorporateCRMError("INVALID_ENGINEERING_EVIDENCE_STATE")
    price=out["proposed_price_usd"]
    minimum=OFFER_STARTING_USD.get(out["offer_id"])
    if type(price) is not int or minimum is None or not minimum<=price<=1000000:
        raise CorporateCRMError("INVALID_ENGINEERING_INDICATIVE_QUOTE")
    capture=out.get("contract_capture")
    if capture and capture["target_min_usd"] is not None and not capture["target_min_usd"]<=price<=capture["target_max_usd"]:
        raise CorporateCRMError("QUOTE_OUTSIDE_CAPTURE_RANGE")
    # Normalize only the unsent proposal link. Preserve sent receipts and evidence.
    out["email_body"]=out["email_body"].replace(LEGACY_ENGINEERING_URL+"#",ENGINEERING_URL+"#")
    link=ENGINEERING_URL+"#"+out["offer_id"]
    if link not in out["email_body"] or len(out["email_body"].split())>115:
        raise CorporateCRMError("ENGINEERING_DRAFT_REQUIRES_OFFER_LINK_AND_CONCISE_COPY")
    return out

def _identity_name(value):
    return re.sub(r"[^a-z0-9]","",str(value or "").casefold())

def _host(value):
    return (urlsplit(str(value or "")).hostname or "").removeprefix("www.").lower()

def matching_sources(existing,item):
    # Conservative dedup: no auto merge when several canonical records match.
    return [r for r in existing if
        r["original_url"]==item["evidence_url"] or
        _identity_name(r["organization"])==_identity_name(item["organization"]) or
        (_host(r["website"]) and _host(r["website"])==_host(item["website"]))]

def proposal_from_row(row):
    raw=row.get("engineering_proposal_json")
    try:
        value=json.loads(raw) if isinstance(raw,str) else raw
        return validate_proposal(value) if value else None
    except (ValueError,TypeError,KeyError):
        return None

def proposal_draft(proposal, channel=""):
    return {
        "subject":proposal["subject"],"body":proposal["email_body"],
        "to_public_business_channel":channel,
        "status":"DRAFT_ONLY_NOT_SENT","delivery_provider_ack":False,
        "send_permission_verified":False,"company_need_verified":False,
        "offer_url":ENGINEERING_URL+"#"+proposal["offer_id"],
        "indicative_price_usd":proposal["proposed_price_usd"],
    }

async def import_engineering_proposals(settings, items):
    """Authenticated CRM research intake, not contact promotion or dispatch."""
    if not isinstance(items,list) or not 1<=len(items)<=100:
        raise CorporateCRMError("INVALID_ENGINEERING_BATCH_SIZE")
    clean=[validate_proposal(item) for item in items]
    from noetfield_governance.corporate_discovery import _schema
    db=await asyncpg.connect(_database_url(settings))
    try:
        await _schema(db)
        outcomes=[]
        async with db.transaction():
            await db.execute("SELECT pg_advisory_xact_lock(hashtext('corporate-engineering-research-import'))")
            existing=[dict(x) for x in await db.fetch(
                "SELECT source_key,organization,original_url,website,lane,review_status,engineering_proposal_json FROM noetfield.corp_research_sources")]
            for item in clean:
                matches=matching_sources(existing,item)
                if len(matches)>1 or (matches and matches[0]["lane"]!="CORPORATE"):
                    outcomes.append({"organization":item["organization"],"state":"RECONCILE_EXISTING_SOURCE","source_keys":[x["source_key"] for x in matches]})
                    continue
                if matches and matches[0]["review_status"] in {"DO_NOT_CONTACT","DISQUALIFIED"}:
                    outcomes.append({"organization":item["organization"],"state":"PRESERVE_SUPPRESSION"})
                    continue
                capture=item.get("contract_capture")
                if capture:
                    # One organization source, independent research per award. No
                    # change to legacy proposal, contact, promotion, or cash state.
                    raw=json.dumps(item,ensure_ascii=False,sort_keys=True)
                    if matches:
                        key=matches[0]["source_key"]
                        status=await db.fetchval("SELECT review_status FROM noetfield.corp_research_sources WHERE source_key=$1 FOR UPDATE",key)
                        if status in {"DO_NOT_CONTACT","DISQUALIFIED"}:
                            outcomes.append({"organization":item["organization"],"state":"PRESERVE_SUPPRESSION","capture_id":capture["capture_id"]})
                            continue
                    else:
                        key="engineering:"+hashlib.sha256((_host(item["website"]) or _identity_name(item["organization"])).encode()).hexdigest()[:32]
                        inserted=await db.fetchrow("""INSERT INTO noetfield.corp_research_sources
                           (source_key,organization,lane,original_url,website,evidence_url,review_status,score,provider,reviewed_at)
                           VALUES($1,$2,'CORPORATE',$3,$4,$3,'DISCOVERED_ACCOUNT',0,'FOUNDER_ENGINEERING_RESEARCH',$5)
                           ON CONFLICT DO NOTHING RETURNING source_key""",
                           key,item["organization"],item["evidence_url"],item["website"],item["observed_on"])
                        if not inserted:
                            outcomes.append({"organization":item["organization"],"state":"RECONCILE_EXISTING_SOURCE","capture_id":capture["capture_id"]})
                            continue
                        existing.append({"source_key":key,"organization":item["organization"],"original_url":item["evidence_url"],"website":item["website"],"lane":"CORPORATE","review_status":"DISCOVERED_ACCOUNT","engineering_proposal_json":None})
                    row=await db.fetchrow("""INSERT INTO noetfield.corp_contract_captures
                        (capture_id,source_key,award_id,proposal_json)
                        VALUES($1,$2,$3,$4::jsonb)
                        ON CONFLICT(capture_id) DO UPDATE SET proposal_json=EXCLUDED.proposal_json,
                        updated_at=now() WHERE corp_contract_captures.source_key=EXCLUDED.source_key
                        AND corp_contract_captures.award_id=EXCLUDED.award_id
                        RETURNING capture_id""",capture["capture_id"],key,capture["award_id"],raw) if not await db.fetchval(
                        "SELECT EXISTS(SELECT 1 FROM noetfield.corp_contract_captures WHERE source_key=$1 AND award_id=$2 AND capture_id<>$3)",key,capture["award_id"],capture["capture_id"]) else None
                    outcomes.append({"organization":item["organization"],"state":"RECORDED_CONTRACT_CAPTURE" if row else "RECONCILE_CONTRACT_IDENTITY","source_key":key,"capture_id":capture["capture_id"]})
                    continue
                # Never silently replace distinct contract proposals.
                if matches and matches[0].get("engineering_proposal_json"):
                    prior = proposal_from_row(matches[0])
                    old_capture = (prior or {}).get("contract_capture")
                    new_capture = item.get("contract_capture")
                    if (old_capture or new_capture) and prior != item:
                        if not (old_capture and new_capture and old_capture["capture_id"] == new_capture["capture_id"]):
                            outcomes.append({"organization":item["organization"],"state":"RECONCILE_EXISTING_PROPOSAL","source_key":matches[0]["source_key"]})
                            continue
                raw=json.dumps(item,ensure_ascii=False,sort_keys=True)
                if matches:
                    key=matches[0]["source_key"]
                    await db.execute("""UPDATE noetfield.corp_research_sources
                        SET engineering_proposal_json=$2::jsonb
                        WHERE source_key=$1 AND review_status NOT IN ('DO_NOT_CONTACT','DISQUALIFIED')""",key,raw)
                    matches[0]["engineering_proposal_json"]=raw
                    state="ATTACHED_TO_EXISTING_SOURCE"
                else:
                    key="engineering:"+hashlib.sha256((_host(item["website"]) or _identity_name(item["organization"])).encode()).hexdigest()[:32]
                    inserted=await db.fetchrow("""INSERT INTO noetfield.corp_research_sources
                        (source_key,organization,lane,original_url,website,evidence_url,
                        review_status,score,provider,reviewed_at,engineering_proposal_json)
                        VALUES($1,$2,'CORPORATE',$3,$4,$3,'DISCOVERED_ACCOUNT',0,
                        'FOUNDER_ENGINEERING_RESEARCH',$5,$6::jsonb)
                        ON CONFLICT DO NOTHING RETURNING source_key""",
                        key,item["organization"],item["evidence_url"],item["website"],item["observed_on"],raw)
                    if not inserted:
                        outcomes.append({"organization":item["organization"],"state":"RECONCILE_EXISTING_SOURCE"})
                        continue
                    existing.append({"source_key":key,"organization":item["organization"],
                        "original_url":item["evidence_url"],"website":item["website"],
                        "lane":"CORPORATE","review_status":"DISCOVERED_ACCOUNT","engineering_proposal_json":raw})
                    state="CREATED_RESEARCH_SOURCE"
                outcomes.append({"organization":item["organization"],"state":state,"source_key":key})
        return {"schema":"noetfield.engineering-research-import.v1","items":outcomes,
                "recorded":sum(x["state"] in {"ATTACHED_TO_EXISTING_SOURCE","CREATED_RESEARCH_SOURCE","RECORDED_CONTRACT_CAPTURE"} for x in outcomes),
                "verified_buyers":0,"emails_sent":0,"deals_created":0}
    finally:
        await db.close()

async def import_configured_capture_batch(settings, raw):
    """Opt-in deployment operator batch, digest-ledger idempotency.
    Caller supplies private environment data. Never print payload or credentials.
    No sends or deal promotion. Retrying a failed batch is safe.
    """
    if not raw:
        return None
    if len(raw.encode("utf-8"))>1000000:
        raise CorporateCRMError("CAPTURE_BATCH_TOO_LARGE")
    batch=json.loads(raw)
    if not isinstance(batch,dict) or set(batch)!={"items"} or not isinstance(batch["items"],list):
        raise CorporateCRMError("INVALID_CAPTURE_BATCH")
    items=[validate_proposal(x) for x in batch["items"]]
    if not 1<=len(items)<=100 or any("contract_capture" not in x for x in items):
        raise CorporateCRMError("INVALID_CAPTURE_BATCH")
    ids=[x["contract_capture"]["capture_id"] for x in items]
    if len(ids)!=len(set(ids)):
        raise CorporateCRMError("DUPLICATE_CAPTURE_ID")
    digest=hashlib.sha256(json.dumps(items,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    from noetfield_governance.corporate_discovery import _schema
    db=await asyncpg.connect(_database_url(settings),timeout=15)
    try:
        await _schema(db)
        await db.execute("""CREATE TABLE IF NOT EXISTS noetfield.corp_capture_import_receipts (
          digest text PRIMARY KEY, receipt jsonb NOT NULL, recorded_at timestamptz NOT NULL DEFAULT now())""")
        await db.execute("SELECT pg_advisory_lock(hashtext($1))","capture-import:"+digest)
        try:
            cached=await db.fetchval("SELECT receipt FROM noetfield.corp_capture_import_receipts WHERE digest=$1",digest)
            if cached is None:
                result=await import_engineering_proposals(settings,items)
            else:
                result=json.loads(cached) if isinstance(cached,str) else cached
            rows=await db.fetch("""SELECT c.capture_id,c.proposal_json FROM noetfield.corp_contract_captures c
                  JOIN noetfield.corp_research_sources s USING(source_key)
                  WHERE c.capture_id=ANY($1::text[]) AND s.review_status NOT IN ('DO_NOT_CONTACT','DISQUALIFIED')""",ids)
            expected={x["contract_capture"]["capture_id"]:x for x in items}
            verified=[]
            for row in rows:
                value=row["proposal_json"]
                value=json.loads(value) if isinstance(value,str) else value
                if value==expected[row["capture_id"]]:
                    verified.append(row["capture_id"])
            receipt={"digest":digest,"expected":len(ids),"verified":len(verified),"verified_ids":sorted(verified),
                     "unverified_ids":sorted(set(ids)-set(verified)),"recorded":result["recorded"],
                     "states":[{"capture_id":x.get("capture_id"),"state":x["state"]} for x in result["items"]] if "items" in result else result["states"],
                     "emails_sent":0,"deals_created":0}
            if len(verified)==len(ids):
                await db.execute("INSERT INTO noetfield.corp_capture_import_receipts(digest,receipt) VALUES($1,$2::jsonb) ON CONFLICT DO NOTHING",digest,json.dumps(receipt))
            return receipt
        finally:
            await db.execute("SELECT pg_advisory_unlock(hashtext($1))","capture-import:"+digest)
    finally:
        await db.close()
