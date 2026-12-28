import asyncio
import hashlib
from datetime import date,datetime,timezone,timedelta
import os
import json
from unittest.mock import patch
from uuid import uuid4
import asyncpg
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from noetfield_governance import corporate_problem_observations as m
from noetfield_governance.corporate_crm import CorporateCRMError

def record():
    uid=uuid4().hex
    excerpt="The migration has not started."
    return {"organization":"Fixture "+uid,"website":"https://"+uid+".example.org",
            "source_url":"https://"+uid+".example.org/source","source_id":"named:fixture",
            "signal":"explicit_pending_migration","excerpt":excerpt,"text_sha256":hashlib.sha256(excerpt.encode()).hexdigest(),
            "event_date":None,"observed_on":date.today().isoformat(),"deadline":(date.today()+timedelta(days=90)).isoformat(),"source_run":"123-1"}
def test_source_validation():
    r=record()
    assert m.validate(r)==r
    assert m.validate({**r,"signal":"explicit_open_procurement"})["signal"]=="explicit_open_procurement"
    with pytest.raises(CorporateCRMError):m.validate({**r,"excerpt":"tampered"})
    with pytest.raises(CorporateCRMError):m.validate({**r,"signal":"counterevidence_checkout_moved"})
    with pytest.raises(CorporateCRMError):m.validate({**r,"website":"https://different.example.org"})
    with pytest.raises(CorporateCRMError):m.validate({**r,"qualified_buyer":True})

def test_signed_oidc_and_wrong_scope():
    key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    jwk=json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    jwk.update(kid="test",alg="RS256",use="sig")
    now=int(datetime.now(timezone.utc).timestamp())
    claims={"iss":m.ISSUER,"aud":m.AUDIENCE,"sub":"repo:"+m.REPO+":ref:refs/heads/main",
            "repository":m.REPO,"repository_id":m.REPO_ID,"repository_owner":"Noetfield-Systems",
            "repository_owner_id":m.OWNER_ID,"ref":"refs/heads/main","workflow_ref":m.WORKFLOW,"event_name":"push","run_id":"123","iat":now,"exp":now+300}
    def token(c):return "Bearer "+jwt.encode(c,key,algorithm="RS256",headers={"kid":"test"})
    assert asyncio.run(m.authenticate(token(claims),jwks={"keys":[jwk]}))=="123"
    for bad in ({"repository_id":"999"},{"workflow_ref":"other"},{"ref":"refs/heads/test"},{"aud":"other"},{"event_name":"pull_request"}):
        with pytest.raises(CorporateCRMError):asyncio.run(m.authenticate(token({**claims,**bad}),jwks={"keys":[jwk]}))

@pytest.mark.skipif(not os.getenv("CONNECT_TEST_POSTGRES_URL"),reason="CI disposable PostgreSQL required")
def test_native_readback_replay_suppression():
    async def scenario():
        url=os.environ["CONNECT_TEST_POSTGRES_URL"]
        r=record()
        with patch.object(m,"_database_url",return_value=url):
            one=await m.ingest(object(),[r],"123")
            assert one["verified"]==1 and one["deals_created"]==0
            two=await m.ingest(object(),[r],"124")
            assert two["items"][0]["observation_id"]==one["items"][0]["observation_id"]
            db=await asyncpg.connect(url)
            try:
                k=one["items"][0]["source_key"]
                assert await db.fetchval("SELECT count(*) FROM noetfield.corp_problem_observations WHERE source_key=$1",k)==1
                assert await db.fetchval("SELECT promoted_deal_id FROM noetfield.corp_research_sources WHERE source_key=$1",k) is None
                await db.execute("UPDATE noetfield.corp_research_sources SET review_status='DO_NOT_CONTACT' WHERE source_key=$1",k)
            finally:await db.close()
            three=await m.ingest(object(),[r],"125")
            assert three["items"][0]["state"]=="PRESERVE_SUPPRESSION"
    asyncio.run(scenario())

def third_party_record(r):
    return {**r,"source_url":"https://community.example.net/topic/123",
            "signal":"third_party_workflow_observation",
            "identity_binding_url":r["website"]+"/about",
            "identity_binding_note":"Public business identity corroborates the reported organization."}

def test_third_party_validation_requires_explicit_provenance():
    r=record()
    x=third_party_record(r)
    assert m.validate(x)==x
    for bad in ({**x,"identity_binding_url":"https://unrelated.example.org/about"},
                {**x,"signal":"explicit_pending_migration"},
                {**x,"identity_binding_note":"unknown"},
                {**x,"source_url":r["source_url"]}):
        with pytest.raises(CorporateCRMError):m.validate(bad)

@pytest.mark.skipif(not os.getenv("CONNECT_TEST_POSTGRES_URL"),reason="CI disposable PostgreSQL required")
def test_third_party_shared_source_preserves_distinct_identity_and_suppression():
    async def scenario():
        url=os.environ["CONNECT_TEST_POSTGRES_URL"]
        a,b=record(),record()
        with patch.object(m,"_database_url",return_value=url):
            absent=await m.ingest(object(),[third_party_record(a)],"123")
            assert absent["verified"]==0
            assert absent["items"][0]["state"]=="RECONCILE_EXISTING_SOURCE"
            await m.ingest(object(),[a,b],"123")
            one=await m.ingest(object(),[third_party_record(a),third_party_record(b)],"124")
            assert one["verified"]==2 and one["deals_created"]==0
            assert one["items"][0]["source_key"]!=one["items"][1]["source_key"]
            assert one["items"][0]["observation_id"]!=one["items"][1]["observation_id"]
            replay=await m.ingest(object(),[third_party_record(a)],"125")
            assert replay["items"][0]["observation_id"]==one["items"][0]["observation_id"]
            db=await asyncpg.connect(url)
            try:
                await db.execute("UPDATE noetfield.corp_research_sources SET review_status='DO_NOT_CONTACT' WHERE source_key=$1",one["items"][0]["source_key"])
            finally:await db.close()
            suppressed=await m.ingest(object(),[third_party_record(a)],"126")
            assert suppressed["items"][0]["state"]=="PRESERVE_SUPPRESSION"
    asyncio.run(scenario())

@pytest.mark.skipif(not os.getenv("CONNECT_TEST_POSTGRES_URL"),reason="CI disposable PostgreSQL required")
def test_ingest_works_with_dml_only_role_and_no_dtd_table():
    """Regression #401: shared schema() must not run DDL for existing objects
    nor create the unrelated DEMAND TO DEAL table. CREATE TABLE IF NOT EXISTS
    requires CREATE privilege even when the table exists, so per-request DDL
    turned ingest into an opaque HTTP 500 for a DML-only application role."""
    async def scenario():
        url=os.environ["CONNECT_TEST_POSTGRES_URL"]
        r=record()
        db=await asyncpg.connect(url)
        try:
            await db.execute("CREATE SCHEMA IF NOT EXISTS noetfield")
            from noetfield_governance.corporate_discovery import _schema
            await _schema(db)
            await m.prepare(db)
            await db.execute("DROP TABLE IF EXISTS noetfield.corp_crm_dtd_events")
            role="nf_ingest_dml_"+uuid4().hex[:12]
            await db.execute(f"CREATE ROLE {role} LOGIN PASSWORD 'x'")
            await db.execute(f"GRANT USAGE ON SCHEMA noetfield TO {role}")
            await db.execute(f"GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA noetfield TO {role}")
        finally:
            await db.close()
        from urllib.parse import urlsplit,urlunsplit
        u=urlsplit(url)
        app_url=urlunsplit((u.scheme,f"{role}:x@{u.hostname}"+(f":{u.port}" if u.port else ""),u.path,u.query,""))
        if "host=" in url:  # unix-socket test URLs carry host in the query
            app_url=urlunsplit((u.scheme,f"{role}:x@",u.path,u.query,""))
        with patch.object(m,"_database_url",return_value=app_url):
            result=await m.ingest(object(),[r],"401")
            assert result["verified"]==1 and result["deals_created"]==0
        db=await asyncpg.connect(url)
        try:
            # Ingest must not have created the unrelated DTD table.
            assert await db.fetchval(
                "SELECT to_regclass('noetfield.corp_crm_dtd_events') IS NULL")
            await db.execute(f"DROP OWNED BY {role}")
            await db.execute(f"DROP ROLE {role}")
        finally:
            await db.close()
    asyncio.run(scenario())
