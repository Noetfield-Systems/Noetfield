"""Scope-limited source ingestion into the original Corporate CRM, not a buyer or deal."""
from __future__ import annotations
import hashlib
import json
import re
from datetime import date, datetime, timezone
from urllib.parse import urlsplit
import asyncpg
import httpx
import jwt
from noetfield_governance.commercial_pipeline import _database_url
from noetfield_governance.corporate_crm import (
    CorporateCRMError, _ensure_index, _ensure_table, source_url,
)
from noetfield_governance.corporate_engineering_proposals import matching_sources, _host

ISSUER="https://token.actions.githubusercontent.com"
AUDIENCE="noetfield-problem-evidence-ingest"
OPERATOR_AUDIENCE="noetfield-corporate-external-operator-v1"
REPO="Noetfield-Systems/sina_founder_os"
REPO_ID="1449180560"
OWNER_ID="299319023"
WORKFLOW=REPO+"/.github/workflows/noetfield-commercial-discovery.yml@refs/heads/main"
OPERATOR_WORKFLOW=REPO+"/.github/workflows/founder-coding-oidc-relay.yml@refs/heads/main"
SIGNALS={"explicit_pending_migration","declared_dependency","explicit_open_procurement","third_party_workflow_observation"}
THIRD_PARTY_FIELDS={"identity_binding_url","identity_binding_note"}
FIELDS={"organization","website","source_url","source_id","signal","excerpt","text_sha256","event_date","observed_on","deadline","source_run"}

def verify_claims(claims, *, audience=AUDIENCE):
    workflow=OPERATOR_WORKFLOW if audience==OPERATOR_AUDIENCE else WORKFLOW
    subjects={f"repo:{REPO}:ref:refs/heads/main",f"repo:Noetfield-Systems@{OWNER_ID}/sina_founder_os@{REPO_ID}:ref:refs/heads/main"}
    if not (claims.get("sub") in subjects and claims.get("repository")==REPO and str(claims.get("repository_id"))==REPO_ID
        and claims.get("repository_owner")=="Noetfield-Systems" and str(claims.get("repository_owner_id"))==OWNER_ID
        and claims.get("ref")=="refs/heads/main" and claims.get("workflow_ref")==workflow
        and claims.get("event_name") in {"push","schedule","workflow_dispatch"}
        and re.fullmatch(r"[0-9]{1,20}",str(claims.get("run_id","")))):
        raise CorporateCRMError("SOURCE_WORKFLOW_IDENTITY_INVALID")
    now=datetime.now(timezone.utc).timestamp()
    if type(claims.get("iat")) is not int or not now-900<=claims["iat"]<=now+60:
        raise CorporateCRMError("SOURCE_WORKFLOW_TOKEN_AGE")
    return str(claims["run_id"])

async def authenticate(bearer, *, jwks=None, audience=AUDIENCE):
    """Use trusted issuer JWKS, never a token-controlled URL."""
    if not isinstance(bearer,str) or not bearer.startswith("Bearer ") or not 100<=len(bearer)<=14000:
        raise CorporateCRMError("SOURCE_WORKFLOW_AUTH_REQUIRED")
    token=bearer[7:]
    try:
        header=jwt.get_unverified_header(token)
        kid=header.get("kid","")
        if header.get("alg")!="RS256" or not isinstance(kid,str) or not re.fullmatch(r"[A-Za-z0-9_=-]{1,250}",kid):
            raise ValueError("invalid header")
        if jwks is None:
            async with httpx.AsyncClient(timeout=8,follow_redirects=False) as client:
                resp=await client.get(ISSUER+"/.well-known/jwks",headers={"Accept":"application/json"})
                resp.raise_for_status()
                if len(resp.content)>1000000:raise ValueError("keys too large")
                jwks=resp.json()
        keys=jwks.get("keys",[])
        if not isinstance(keys,list) or len(keys)>50:raise ValueError("keys")
        matches=[x for x in keys if x.get("kid")==kid and x.get("kty")=="RSA" and x.get("alg","RS256")=="RS256" and x.get("use","sig")=="sig"]
        if len(matches)!=1:raise ValueError("key mismatch")
        key=jwt.PyJWK.from_dict(matches[0],algorithm="RS256").key
        claims=jwt.decode(token,key,algorithms=["RS256"],audience=audience,issuer=ISSUER,
                          options={"require":["exp","iat","iss","aud","sub"]},leeway=30)
        return verify_claims(claims,audience=audience)
    except CorporateCRMError:raise
    except (jwt.PyJWTError,ValueError,TypeError,KeyError,AttributeError,httpx.HTTPError) as exc:
        raise CorporateCRMError("SOURCE_WORKFLOW_AUTH_INVALID") from exc

def validate(item):
    if not isinstance(item,dict) or set(item) not in (FIELDS,FIELDS|THIRD_PARTY_FIELDS):raise CorporateCRMError("INVALID_PROBLEM_OBSERVATION_FIELDS")
    x=dict(item)
    limits={"organization":180,"website":1000,"source_url":1000,"source_id":100,"signal":100,"excerpt":600,"text_sha256":64,"observed_on":10,"deadline":10,"source_run":32}
    for k,n in limits.items():
        if not isinstance(x[k],str) or not x[k].strip() or len(x[k])>n:raise CorporateCRMError("INVALID_PROBLEM_"+k.upper())
    for k in ("website","source_url"):
        source_url(x[k])
        u=urlsplit(x[k])
        if u.port not in (None,443) or u.fragment:raise CorporateCRMError("INVALID_PROBLEM_PUBLIC_URL")
    third_party=x["signal"]=="third_party_workflow_observation"
    different_host=_host(x["website"])!=_host(x["source_url"])
    if different_host:
        if not third_party or set(x)!=FIELDS|THIRD_PARTY_FIELDS:
            raise CorporateCRMError("PROBLEM_SOURCE_HOST_MISMATCH")
        binding=x["identity_binding_url"]
        note=x["identity_binding_note"]
        if not isinstance(binding,str) or not binding or len(binding)>1000 or not isinstance(note,str) or not 20<=len(note.strip())<=1200:
            raise CorporateCRMError("INVALID_PROBLEM_IDENTITY_BINDING")
        source_url(binding)
        u=urlsplit(binding)
        if u.scheme!="https" or u.port not in (None,443) or u.fragment or _host(binding)!=_host(x["website"]):
            raise CorporateCRMError("INVALID_PROBLEM_IDENTITY_BINDING")
    elif third_party or set(x)!=FIELDS:
        raise CorporateCRMError("INVALID_PROBLEM_SOURCE_CLASS")

    if x["signal"] not in SIGNALS or not re.fullmatch(r"named:[a-z0-9-]{1,80}",x["source_id"]) or not re.fullmatch(r"[0-9]+-[0-9]+",x["source_run"]):
        raise CorporateCRMError("INVALID_PROBLEM_SIGNAL")
    if hashlib.sha256(x["excerpt"].encode()).hexdigest()!=x["text_sha256"]:raise CorporateCRMError("PROBLEM_EXCERPT_HASH_MISMATCH")
    try:
        observed=date.fromisoformat(x["observed_on"]); deadline=date.fromisoformat(x["deadline"])
        if observed>date.today() or deadline<observed:raise ValueError("dates")
        if x["event_date"] is not None:
            if not isinstance(x["event_date"],str) or date.fromisoformat(x["event_date"])>observed:raise ValueError("event")
    except (ValueError,TypeError) as exc:raise CorporateCRMError("INVALID_PROBLEM_DATES") from exc
    return x

async def prepare(db):
    await _ensure_table(db, "corp_problem_observations", """CREATE TABLE IF NOT EXISTS noetfield.corp_problem_observations(
      observation_id text PRIMARY KEY,source_key text NOT NULL REFERENCES noetfield.corp_research_sources(source_key),
      observation_json jsonb NOT NULL, workflow_run text NOT NULL,
      recorded_at timestamptz NOT NULL DEFAULT now())""")
    await _ensure_index(db, "corp_problem_observation_source_idx",
        "CREATE INDEX IF NOT EXISTS corp_problem_observation_source_idx ON noetfield.corp_problem_observations(source_key)")

async def ingest(settings,items,workflow_run):
    if not isinstance(items,list) or not 1<=len(items)<=20:raise CorporateCRMError("INVALID_PROBLEM_BATCH")
    clean=[validate(x) for x in items]
    from noetfield_governance.corporate_discovery import _schema
    db=await asyncpg.connect(_database_url(settings),timeout=15)
    try:
        await _schema(db)
        await prepare(db)
        results=[]
        async with db.transaction():
            await db.execute("SELECT pg_advisory_xact_lock(hashtext('corporate-problem-source-import'))")
            existing=[dict(x) for x in await db.fetch("SELECT source_key,organization,original_url,website,lane,review_status FROM noetfield.corp_research_sources")]
            for x in clean:
                candidate={"organization":x["organization"],"website":x["website"],"evidence_url":x["source_url"]}
                third_party=x["signal"]=="third_party_workflow_observation"
                # A shared forum URL must never merge distinct organizations.
                # Bind reported third-party observations to an existing account
                # research identity; they are not independently verified buyer need.
                if third_party:
                    matches=[r for r in existing if _host(r["website"])==_host(x["website"])
                             and r["organization"].strip().casefold()==x["organization"].strip().casefold()]
                    if not matches:
                        results.append({"organization":x["organization"],"state":"RECONCILE_EXISTING_SOURCE"});continue
                else:
                    matches=matching_sources(existing,candidate)
                if len(matches)>1 or (matches and matches[0]["lane"]!="CORPORATE"):
                    results.append({"organization":x["organization"],"state":"RECONCILE_EXISTING_SOURCE"});continue
                if matches:
                    key=matches[0]["source_key"]
                    state=await db.fetchval("SELECT review_status FROM noetfield.corp_research_sources WHERE source_key=$1 FOR UPDATE",key)
                    if state in {"DO_NOT_CONTACT","DISQUALIFIED"}:
                        results.append({"organization":x["organization"],"state":"PRESERVE_SUPPRESSION"});continue
                else:
                    key="problem:"+hashlib.sha256(_host(x["website"]).encode()).hexdigest()[:32]
                    added=await db.fetchval("""INSERT INTO noetfield.corp_research_sources(source_key,organization,lane,original_url,website,evidence_url,review_status,score,provider,reviewed_at)
                      VALUES($1,$2,'CORPORATE',$3,$4,$3,'DISCOVERED_ACCOUNT',0,'FOUNDER_PROBLEM_SOURCE',$5)
                      ON CONFLICT DO NOTHING RETURNING source_key""",key,x["organization"],x["source_url"],x["website"],x["observed_on"])
                    if not added:
                        results.append({"organization":x["organization"],"state":"RECONCILE_EXISTING_SOURCE"});continue
                    existing.append({"source_key":key,"organization":x["organization"],"original_url":x["source_url"],"website":x["website"],"lane":"CORPORATE","review_status":"DISCOVERED_ACCOUNT"})
                oid_input=x["source_url"]+"\n"+x["text_sha256"]+"\n"+x["signal"]
                if third_party:
                    oid_input=key+"\n"+oid_input
                oid=hashlib.sha256(oid_input.encode()).hexdigest()
                raw=json.dumps(x,sort_keys=True)
                await db.execute("""INSERT INTO noetfield.corp_problem_observations(observation_id,source_key,observation_json,workflow_run)
                    VALUES($1,$2,$3::jsonb,$4) ON CONFLICT DO NOTHING""",oid,key,raw,workflow_run)
                read=await db.fetchrow("SELECT source_key,observation_json FROM noetfield.corp_problem_observations WHERE observation_id=$1",oid)
                v=json.loads(read["observation_json"]) if isinstance(read["observation_json"],str) else read["observation_json"]
                verified=read["source_key"]==key and v["text_sha256"]==x["text_sha256"] and v["signal"]==x["signal"] and v["source_url"]==x["source_url"]
                if third_party:
                    verified=verified and v["identity_binding_url"]==x["identity_binding_url"] and v["identity_binding_note"]==x["identity_binding_note"]
                if not verified:raise CorporateCRMError("PROBLEM_READBACK_MISMATCH")
                results.append({"organization":x["organization"],"state":"RESEARCH_OBSERVED","source_key":key,"observation_id":oid})
        return {"schema":"noetfield.problem-observation-ingest.v1","workflow_run":workflow_run,"items":results,
                "verified":sum(x["state"]=="RESEARCH_OBSERVED" for x in results),"qualified_buyers":0,"deals_created":0,"emails_sent":0,"actual_cash":None}
    finally:await db.close()
