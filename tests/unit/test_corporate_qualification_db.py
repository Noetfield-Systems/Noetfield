"""Real PostgreSQL acceptance of Fieldwork research -> Corporate CRM qualification.

Uses the disposable CI PostgreSQL service; never touches production or sends mail.
"""
from __future__ import annotations

import asyncio
import os
from uuid import uuid4
from unittest.mock import patch

import asyncpg
import pytest

from noetfield_governance.corporate_crm import CorporateCRMError
from noetfield_governance.corporate_discovery import promote_corporate_source


@pytest.mark.skipif(not os.getenv("CONNECT_TEST_POSTGRES_URL"),reason="CI disposable PostgreSQL required")
def test_real_qualification_persists_account_person_deal_and_is_idempotent():
    async def scenario():
        url=os.environ["CONNECT_TEST_POSTGRES_URL"]
        uid=uuid4().hex
        key="original:corporate:"+uid
        org="Qualification E2E Test "+uid[:12]
        email="contact"+uid[:12]+"@example.org"
        source="https://example.org/research/"+uid
        async with asyncpg.create_pool(url,min_size=1,max_size=2) as pool:
            async with pool.acquire() as db:
                await db.execute("CREATE SCHEMA IF NOT EXISTS noetfield")
                from noetfield_governance.corporate_discovery import _schema
                await _schema(db)
                await db.execute("""INSERT INTO noetfield.corp_research_sources
                   (source_key,organization,lane,original_url,website,evidence_url,review_status,score)
                   VALUES($1,$2,'CORPORATE',$3,'https://example.org',$3,'PROFILE_REVIEWED',85)""",
                   key,org,source)
            kwargs=dict(source_key=key,contact_name="Jane Example",contact_email=email,
                contact_basis="PUBLIC_BUSINESS_PARTNERSHIP_CHANNEL",
                contact_evidence=source,owner="Noetfield Revenue",
                next_action="Schedule discovery with actual contact",
                role_relevance="Published company partnerships contact; AI sales workflow services are relevant.",
                publication_no_solicitation=True)
            with patch("noetfield_governance.corporate_discovery._database_url",return_value=url),\
                 patch("noetfield_governance.corporate_crm._database_url",return_value=url):
                with pytest.raises(CorporateCRMError,match="PUBLICATION_NO_SOLICITATION"):
                    await promote_corporate_source(object(),**{**kwargs,"publication_no_solicitation":False})
                # Failure after account/contact creation must leave no partial CRM record.
                with patch("noetfield_governance.corporate_discovery.deal_create",side_effect=RuntimeError("injected fixture failure")):
                    with pytest.raises(RuntimeError,match="injected fixture failure"):
                        await promote_corporate_source(object(),**kwargs)
                async with pool.acquire() as db:
                    assert await db.fetchval("SELECT count(*) FROM noetfield.corp_crm_accounts WHERE name=$1",org)==0
                    assert await db.fetchval("SELECT count(*) FROM noetfield.corp_crm_people WHERE email=$1",email)==0
                    assert await db.fetchval("SELECT promoted_deal_id FROM noetfield.corp_research_sources WHERE source_key=$1",key) is None
                result=await promote_corporate_source(object(),**kwargs)
                assert result["promoted"] is True and result["outreach_sent"] is False
                assert result["payment_verified"] is False and result["deal_id"]
                retry=await promote_corporate_source(object(),**kwargs)
                assert retry["promoted"] is False and retry["idempotent"] is True
                assert retry["deal_id"]==result["deal_id"]
                assert retry["account_id"]==result["account_id"]
                assert retry["person_id"]==result["person_id"]
            async with pool.acquire() as db:
                record=await db.fetchrow("""SELECT s.promoted_deal_id,s.contact_evidence,
                  s.contact_basis,s.publication_no_solicitation_confirmed,
                  a.name,p.full_name,p.email,d.offer,d.source_channel,d.stage,d.estimated_minor
                  FROM noetfield.corp_research_sources s
                  JOIN noetfield.corp_crm_deals d ON d.id=s.promoted_deal_id
                  JOIN noetfield.corp_crm_accounts a ON a.id=d.account_id
                  JOIN noetfield.corp_crm_people p ON p.id=d.person_id
                  WHERE s.source_key=$1""",key)
                assert record is not None
                assert str(record["promoted_deal_id"])==result["deal_id"]
                assert record["name"]==org and record["full_name"]=="Jane Example"
                assert record["email"]==email
                assert record["contact_basis"]=="PUBLIC_BUSINESS_PARTNERSHIP_CHANNEL"
                assert record["publication_no_solicitation_confirmed"] is True
                assert record["contact_evidence"]==source
                assert record["source_channel"]=="CORPORATE_RESEARCH_QUALIFIED"
                assert record["stage"]=="NEW" and record["estimated_minor"]==0
                assert record["offer"]=="ai_sales_os_pilot"
                assert await db.fetchval(
                    "SELECT count(*)::int FROM noetfield.corp_crm_deals WHERE id=$1",
                    record["promoted_deal_id"])==1
    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv("CONNECT_TEST_POSTGRES_URL"),reason="CI disposable PostgreSQL required")
def test_native_inquiry_receipt_atomic_retry_and_independent_counts():
    from noetfield_governance import corporate_agent_readback as ops
    from noetfield_governance.corporate_discovery import _schema
    from noetfield_governance.corporate_problem_observations import prepare
    async def scenario():
        url=os.environ["CONNECT_TEST_POSTGRES_URL"]
        uid=uuid4().hex
        item={"message_id":uid,"organization":"Inquiry Test "+uid,
              "website":"https://example.org","country":"US","contact_name":"Example Contact",
              "contact_email":uid+"@example.org","contact_role":"Procurement",
              "source_url":"https://example.org/rfp/"+uid}
        db=await asyncpg.connect(url)
        try:
            await db.execute("CREATE SCHEMA IF NOT EXISTS noetfield")
            await _schema(db)
            await prepare(db)
            with patch.object(ops,"_database_url",return_value=url):
                with patch.object(ops,"person_create",side_effect=RuntimeError("injected fixture failure")):
                    with pytest.raises(RuntimeError):
                        await ops.record_eligibility_inquiry(object(),item)
                assert await db.fetchval("SELECT count(*) FROM noetfield.corp_crm_accounts WHERE name=$1",item["organization"])==0
                first=await ops.record_eligibility_inquiry(object(),item)
                again=await ops.record_eligibility_inquiry(object(),item)
                assert first["record"]==again["record"] and again["deduped"] is True
                assert first["record"]["stage"]=="NEW" and first["qualified_buyer"] is False
                assert first["readback_verified"] is True and first["new_email_sent"] is False
                with pytest.raises(CorporateCRMError,match="RECEIPT_IDEMPOTENCY_CONFLICT"):
                    await ops.record_eligibility_inquiry(object(),{**item,"country":"CA"})
                summary=await ops.readback(object(),[])
                assert summary["counts"]["accounts"]>=1 and summary["counts"]["settled_payments"] is None
                assert summary["all_observations_verified"] is True
                from noetfield_governance import corporate_crm as crm
                deal_id=first["record"]["deal_id"]
                with patch.object(crm,"_database_url",return_value=url):
                    original=await ops.operator_detail(object(),deal_id)
                    assert any(x["id"]==deal_id for x in (await ops.operator_list(object()))["items"])
                    changed=await ops.operator_next_action(object(),deal_id=deal_id,
                        expected_revision=original["revision"],next_action="Verify current procurement requirements.")
                    assert changed["changed"] and changed["readback_verified"]
                    assert changed["record"]["revision"]==original["revision"]+1
                    with pytest.raises(CorporateCRMError,match="REVISION_CONFLICT"):
                        await ops.operator_next_action(object(),deal_id=deal_id,
                            expected_revision=original["revision"],next_action="Stale write")
                    restored=await ops.operator_next_action(object(),deal_id=deal_id,
                        expected_revision=changed["record"]["revision"],next_action=original["next_action"])
                    assert restored["record"]["next_action"]==original["next_action"]
                    assert restored["record"]["stage"]==original["stage"]
                    await db.execute("UPDATE noetfield.corp_crm_deals SET stage='DISCOVERY' WHERE id=$1",deal_id)
                    with pytest.raises(CorporateCRMError,match="OPERATOR_DEAL_SCOPE_DENIED"):
                        await ops.operator_detail(object(),deal_id)

        finally:
            await db.close()
    asyncio.run(scenario())
