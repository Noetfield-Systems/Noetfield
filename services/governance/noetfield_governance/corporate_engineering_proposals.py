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
ENGINEERING_URL = "https://www.noetfield.com/work-with-us/engineering/"
FIELDS = {
    "organization", "website", "evidence_url", "evidence_observation",
    "related_source_url", "buyer_role", "contact_path", "observed_on",
    "source_status", "evidence_grade", "offer_id", "proposal_scope",
    "business_value", "proposed_price_usd", "subject", "email_body",
}
SOURCE_STATES = {"RECHECKED_PRIMARY", "PRIOR_RESEARCH_NOT_RECHECKED",
                 "PRIMARY_CURRENTLY_INACCESSIBLE"}

def validate_proposal(item):
    if not isinstance(item, dict) or set(item) != FIELDS:
        raise CorporateCRMError("INVALID_ENGINEERING_PROPOSAL_FIELDS")
    out = dict(item)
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
                "SELECT source_key,organization,original_url,website,lane,review_status FROM noetfield.corp_research_sources")]
            for item in clean:
                matches=matching_sources(existing,item)
                if len(matches)>1 or (matches and matches[0]["lane"]!="CORPORATE"):
                    outcomes.append({"organization":item["organization"],"state":"RECONCILE_EXISTING_SOURCE","source_keys":[x["source_key"] for x in matches]})
                    continue
                if matches and matches[0]["review_status"] in {"DO_NOT_CONTACT","DISQUALIFIED"}:
                    outcomes.append({"organization":item["organization"],"state":"PRESERVE_SUPPRESSION"})
                    continue
                raw=json.dumps(item,ensure_ascii=False,sort_keys=True)
                if matches:
                    key=matches[0]["source_key"]
                    await db.execute("""UPDATE noetfield.corp_research_sources
                        SET engineering_proposal_json=$2::jsonb
                        WHERE source_key=$1 AND review_status NOT IN ('DO_NOT_CONTACT','DISQUALIFIED')""",key,raw)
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
                        "lane":"CORPORATE","review_status":"DISCOVERED_ACCOUNT"})
                    state="CREATED_RESEARCH_SOURCE"
                outcomes.append({"organization":item["organization"],"state":state,"source_key":key})
        return {"schema":"noetfield.engineering-research-import.v1","items":outcomes,
                "recorded":sum(x["state"] in {"ATTACHED_TO_EXISTING_SOURCE","CREATED_RESEARCH_SOURCE"} for x in outcomes),
                "verified_buyers":0,"emails_sent":0,"deals_created":0}
    finally:
        await db.close()
