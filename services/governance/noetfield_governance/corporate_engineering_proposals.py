"""Persist source-specific engineering proposals in the existing corporate research CRM.
A researched account is not a confirmed buyer or contact permission. Prices and links
are derived from the canonical public catalog, never from a model-generated estimate.
No new CRM, external send, checkout, or buyer verification is implied.
"""
from __future__ import annotations
import hashlib
import json
import re
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit
import asyncpg
from noetfield_governance.commercial_pipeline import _database_url
from noetfield_governance.corporate_crm import CorporateCRMError, source_url

PAGE = "https://www.noetfield.com/work-with-us/engineering/"
_FIELDS = {"organization","website","evidence_url","evidence_summary","reviewed_at",
           "buyer_role","contact_route","offer_id","deliverable","value_hypothesis","subject","message",
           "signal_strength"}

def catalog():
    for parent in Path(__file__).resolve().parents:
        p=parent/"work-with-us/engineering/catalog.json"
        if p.is_file():
            return {item["id"]:item for item in json.loads(p.read_text(encoding="utf-8"))["offers"]}
    raise CorporateCRMError("ENGINEERING_CATALOG_NOT_AVAILABLE")

def prepare_proposal(item, offers=None):
    if not isinstance(item,dict) or set(item)!=_FIELDS:
        raise CorporateCRMError("INVALID_ENGINEERING_PROPOSAL_FIELDS")
    limits={"organization":180,"website":1000,"evidence_url":1000,"evidence_summary":1500,
            "reviewed_at":10,"buyer_role":180,"contact_route":500,"offer_id":80,
            "deliverable":600,"value_hypothesis":600,"subject":160,"message":2500,"signal_strength":40}
    data={}
    for key,limit in limits.items():
        v=item[key]
        if not isinstance(v,str) or (not v.strip() and key!="website") or len(v)>limit:
            raise CorporateCRMError("INVALID_ENGINEERING_PROPOSAL_"+key.upper())
        data[key]=v.strip()
    source_url(data["website"]);source_url(data["evidence_url"])
    try:
        date.fromisoformat(data["reviewed_at"])
    except ValueError as exc:
        raise CorporateCRMError("INVALID_ENGINEERING_SOURCE_DATE") from exc
    if data["signal_strength"] not in {"CONTRACT_SIGNAL","WORKFLOW_SIGNAL","RESEARCH_REQUIRED"}:
        raise CorporateCRMError("INVALID_SIGNAL_STRENGTH")
    if re.search(r"https?://|www\.|\$\s*[0-9]|\bUSD\s*[0-9]",data["message"],re.I):
        raise CorporateCRMError("USE_CATALOG_PRICE_AND_LINK")
    offers=catalog() if offers is None else offers
    offer=offers.get(data["offer_id"])
    if not offer:
        raise CorporateCRMError("UNKNOWN_ENGINEERING_OFFER")
    link=PAGE+"#"+offer["id"]
    price=int(offer["price"])
    data.update({"offer_name":offer["name"],"indicative_fee_usd":price,
        "duration":offer["duration"],"offer_url":link,"catalog_scope":offer["scope"],
        "catalog_acceptance":offer["acceptance"],"status":"RESEARCH_DRAFT_NOT_SENT",
        "need_confirmed":False,"budget_confirmed":False,"permission_to_send":False,
        "body":data["message"]+"\n\nStarting scope: US$"+format(price,",")+" · "+offer["duration"]+
            ". Final scope and fee by agreement.\n"+link+"\n\nNoetfield Engineering | Noetfield Systems Inc."})
    return data

async def import_proposals(settings, *, items):
    """Operator-authenticated caller only; transactional, source-bound research writes.
    Retain suppressed and already-promoted research; never overwrite buyer history.
    """
    from noetfield_governance.corporate_discovery import _schema, _canonical
    if not isinstance(items,list) or not 1<=len(items)<=100:
        raise CorporateCRMError("INVALID_ENGINEERING_BATCH_SIZE")
    offers=catalog()
    prepared=[prepare_proposal(item,offers) for item in items]
    db=await asyncpg.connect(_database_url(settings))
    try:
        await _schema(db)
        result=[]
        async with db.transaction():
            for proposal in prepared:
                url=_canonical(proposal["evidence_url"])
                website=proposal["website"]
                org=proposal["organization"]
                key="engineering:"+hashlib.sha256(url.encode()).hexdigest()[:40]
                # Serialize per canonical organization; reuse an existing research record.
                await db.execute("SELECT pg_advisory_xact_lock(hashtext($1))",org.casefold())
                matches=await db.fetch("""SELECT source_key,review_status,promoted_deal_id,website
                  FROM noetfield.corp_research_sources
                  WHERE original_url=$1 OR (lower(trim(organization))=lower(trim($2))
                   AND lane='CORPORATE')
                  ORDER BY (promoted_deal_id IS NOT NULL) DESC, imported_at ASC
                  FOR UPDATE""",url,org)
                if any(m["review_status"] in ("DO_NOT_CONTACT","DISQUALIFIED") for m in matches):
                    result.append({"organization":org,"state":"SUPPRESSED_NOT_CHANGED"});continue
                if len(matches)>1:
                    result.append({"organization":org,"state":"EXISTING_DUPLICATES_REVIEW",
                        "source_keys":[m["source_key"] for m in matches]});continue
                if matches and website and matches[0]["website"] and urlsplit(matches[0]["website"]).hostname!=urlsplit(website).hostname:
                    result.append({"organization":org,"state":"IDENTITY_MATCH_REVIEW"});continue
                body=json.dumps(proposal,ensure_ascii=False,sort_keys=True)
                if matches:
                    key=matches[0]["source_key"]
                    await db.execute("""UPDATE noetfield.corp_research_sources
                      SET engineering_proposal_json=$2::jsonb
                      WHERE source_key=$1 AND engineering_proposal_json IS DISTINCT FROM $2::jsonb""",key,body)
                    state="UPDATED_EXISTING_RESEARCH"
                else:
                    await db.execute("""INSERT INTO noetfield.corp_research_sources(
                      source_key,organization,lane,original_url,website,evidence_url,
                      review_status,score,provider,reviewed_at,engineering_proposal_json)
                      VALUES($1,$2,'CORPORATE',$3,$4,$5,'DISCOVERED_ACCOUNT',$6,
                      'ENGINEERING_SOURCE_RESEARCH',$7,$8::jsonb)
                      ON CONFLICT DO NOTHING""",key,org,url,website,proposal["evidence_url"],
                      {"CONTRACT_SIGNAL":80,"WORKFLOW_SIGNAL":60,"RESEARCH_REQUIRED":40}[proposal["signal_strength"]],
                      proposal["reviewed_at"],body)
                    state="INSERTED_OR_EXISTING_RESEARCH"
                read=await db.fetchval("""SELECT engineering_proposal_json=$2::jsonb
                  FROM noetfield.corp_research_sources WHERE source_key=$1""",key,body)
                result.append({"organization":org,"source_key":key,"state":state,"proposal_readback":read is True})
        return {"items":result,"persisted":sum(x.get("proposal_readback") is True for x in result),
                "messages_sent":0,"buyers_confirmed":0}
    finally:
        await db.close()
