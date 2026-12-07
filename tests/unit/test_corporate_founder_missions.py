"""Founder CRM live mission controller and paid-only E2E bridge acceptance."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import uuid
from unittest.mock import AsyncMock,patch

import pytest
from httpx import ASGITransport,AsyncClient

from noetfield_governance.api import app
from noetfield_governance.corporate_founder_ai import _source_signature
from noetfield_governance.corporate_founder_missions import (
    _plain,compose_review_draft,materialize_missions,founder_mission_board,
)
from noetfield_governance.corporate_workpacket import (
    auto_dispatch_paid_ready_work,WorkPacketError,
)


MODEL={"fit_label":"POSSIBLE_FIT",
    "evidence_phrase":"business automation",
    "reason":"The official description mentions business automation, which could justify a scoped sales-workflow conversation.",
    "buyer_role":"Operations Lead",
    "next_move":"Verify the published partnerships contact and role relevance."}


def source_row(**changes):
    row={"source_key":"fieldwork:source:business-001",
        "organization":"Example Business Systems","lane":"CORPORATE",
        "score":89,"original_url":"https://example.org/our-work",
        "website":"https://example.org","page_url":"https://example.org/",
        "site_title":"Example Business Systems",
        "site_description":"Technology and business automation consulting.",
        "scan_state":"PUBLISHED_GENERAL_BUSINESS_EMAIL",
        "published_general_channel":"partnerships@example.org",
        "channel_evidence_url":"https://example.org/contact",
        "contact_page_url":"https://example.org/contact",
        "team_page_url":"https://example.org/team",
        "scanned_at":"2026-11-17T12:00:00Z",
        "review_status":"DISCOVERED_ACCOUNT",
        "promoted_deal_id":None,"deal_stage":None,"workpacket_state":None,
        "analysis_json":json.dumps(MODEL),
        "model_route":"AGENT_FABRIC_CLOUDFLARE_GLM",
        "artifact_sha256":"a"*64}
    row.update(changes)
    row.setdefault("ai_source_signature",_source_signature(row))
    return row


def test_generic_fit_and_contact_do_not_become_a_customer_pitch():
    out=_plain(source_row())
    assert out["state"]=="AGENT_RESEARCH_PENDING"
    assert out["fit_hypothesis"]=="POSSIBLE_FIT"
    assert out["draft"] is None
    assert "residual problem" in out["next_action"]
    assert out["permission_to_send_inferred"] is False
    assert out["email_sent_by_mission"] is False
    assert out["paid_checkout_inferred"] is False
    assert out["source_verified_as_buyer"] is False


def test_wrong_model_source_hash_and_fake_evidence_never_create_outreach_draft():
    old=_plain(source_row(ai_source_signature="0"*64))
    assert old["state"]=="AGENT_RESEARCH_PENDING"
    assert old["draft"] is None
    fake={**MODEL,"evidence_phrase":"we require a $500,000 contract today"}
    forged=_plain(source_row(analysis_json=json.dumps(fake)))
    assert forged["state"]=="AGENT_RESEARCH_PENDING"
    assert forged["draft"] is None


def test_suppression_and_verified_delivery_are_separate_canonical_states():
    suppressed=_plain(source_row(review_status="DO_NOT_CONTACT"))
    assert suppressed["state"]=="SUPPRESSED" and not suppressed["draft"]
    paid=_plain(source_row(promoted_deal_id=uuid.uuid4(),
                   workpacket_state="ACKNOWLEDGED"))
    assert paid["state"]=="DELIVERY_IN_PROGRESS"
    assert paid["customer_acceptance_inferred"] is False
    blocked=_plain(source_row(promoted_deal_id=uuid.uuid4(),
                   workpacket_state="DISPATCH_UNCONFIRMED",
                   dispatch_attempts=3,delivery_error_code="UPSTREAM_ACK_UNCONFIRMED"))
    assert blocked["state"]=="DELIVERY_DISPATCH_ATTENTION"
    assert blocked["delivery_error_code"]=="UPSTREAM_ACK_UNCONFIRMED"
    assert blocked["dispatch_attempts"]==3
    delivered=_plain(source_row(promoted_deal_id=uuid.uuid4(),
                   workpacket_state="VERIFIED"))
    assert delivered["state"]=="VERIFIED_DELIVERY"
    assert delivered["customer_acceptance_inferred"] is False


def test_real_smtp_and_imap_receipts_drive_next_mission_without_fake_meetings():
    person=uuid.uuid4()
    accepted=_plain(source_row(promoted_deal_id=person,
                       send_status="PROVIDER_ACCEPTED",has_verified_reply=False,
                       provider_message_id="<real-smtp-msg@noetfield.com>"))
    assert accepted["state"]=="SMTP_PROVIDER_ACCEPTED"
    assert accepted["outreach_smtp_accepted"] is True
    assert accepted["outreach_verified_reply"] is False
    assert accepted["email_sent_by_mission"] is False
    assert accepted["paid_checkout_inferred"] is False
    replied=_plain(source_row(promoted_deal_id=person,
                      send_status="PROVIDER_ACCEPTED",has_verified_reply=True))
    assert replied["state"]=="VERIFIED_CUSTOMER_REPLY"
    assert "Review the actual buyer reply" in replied["next_action"]
    assert replied["customer_acceptance_inferred"] is False
    unknown=_plain(source_row(promoted_deal_id=person,
                      send_status="FAILED_UNCONFIRMED",has_verified_reply=False))
    assert unknown["state"]=="OUTREACH_PROVIDER_UNCONFIRMED"
    assert "Do not send a duplicate" in unknown["next_action"]
    paid=_plain(source_row(promoted_deal_id=person,
                   send_status="PROVIDER_ACCEPTED",has_verified_reply=True,
                   workpacket_state="ACKNOWLEDGED"))
    assert paid["state"]=="DELIVERY_IN_PROGRESS"
    suppressed=_plain(source_row(promoted_deal_id=person,
                   review_status="DO_NOT_CONTACT",has_verified_reply=True,
                   send_status="PROVIDER_ACCEPTED"))
    assert suppressed["state"]=="SUPPRESSED"


def test_research_without_contact_or_model_explains_specific_next_move():
    row=source_row(analysis_json="",published_general_channel="",
                   contact_page_url="",team_page_url="")
    assert _plain(row)["state"]=="AGENT_RESEARCH_PENDING"
    site=source_row(analysis_json="",scanned_at=None)
    assert _plain(site)["state"]=="SOURCE_RESEARCH_PENDING"
    no_site=source_row(scan_state="NO_USABLE_WEBSITE",analysis_json="")
    assert _plain(no_site)["state"]=="OFFICIAL_SOURCE_NEEDED"
    assert compose_review_draft(row,{"evidence_phrase":""}) is None


def test_paid_auto_dispatch_fails_closed_without_live_source_bound_payment():
    async def run():
        db=AsyncMock()
        db.fetch.return_value=[]
        with patch("noetfield_governance.corporate_workpacket.asyncpg.connect",
                   new_callable=AsyncMock,return_value=db),patch(
             "noetfield_governance.corporate_workpacket.prepare_workpackets",
             new_callable=AsyncMock),patch(
             "noetfield_governance.corporate_workpacket._database_url",
             return_value="postgresql://test"),patch(
             "noetfield_governance.corporate_workpacket.dispatch_paid_workpacket",
             new_callable=AsyncMock) as dispatch:
            result=await auto_dispatch_paid_ready_work(object(),limit=3)
        assert result["eligible_paid_cases"]==0
        assert result["dispatch_acknowledged"]==0
        assert result["unpaid_work_dispatched"]==0
        dispatch.assert_not_awaited()
        query=db.fetch.await_args.args[0]
        assert "e.livemode IS TRUE" in query
        assert "e.reversed IS FALSE" in query
        assert "e.bound_at IS NOT NULL" in query
        assert "acceptance_evidence" in query
        assert "payment_event_id" in query
        assert "dispatch_attempts < 3" in query
    asyncio.run(run())
    with pytest.raises(WorkPacketError):
        asyncio.run(auto_dispatch_paid_ready_work(object(),limit=99))


def test_real_paid_eligible_jobs_use_canonical_idempotent_dispatcher_only():
    ids=[str(uuid.uuid4()),str(uuid.uuid4())]
    async def run():
        db=AsyncMock()
        db.fetch.return_value=[{"deal_id":uuid.UUID(x)} for x in ids]
        async def fake(settings,*,deal_id):
            return {"state":"ACKNOWLEDGED","provider_acknowledged":True} if deal_id==ids[0] else {
                "state":"READY","dispatch_state":"PROVIDER_CONTRACT_NOT_CONFIGURED",
                "provider_acknowledged":False}
        with patch("noetfield_governance.corporate_workpacket.asyncpg.connect",
                   new_callable=AsyncMock,return_value=db),patch(
             "noetfield_governance.corporate_workpacket.prepare_workpackets",
             new_callable=AsyncMock),patch(
             "noetfield_governance.corporate_workpacket._database_url",
             return_value="postgresql://test"),patch(
             "noetfield_governance.corporate_workpacket.dispatch_paid_workpacket",
             new_callable=AsyncMock,side_effect=fake) as dispatch:
            result=await auto_dispatch_paid_ready_work(object(),limit=2)
        assert dispatch.await_count==2
        assert result["eligible_paid_cases"]==2
        assert result["dispatch_acknowledged"]==1
        assert result["blocked_or_unconfirmed"]==1
        assert result["state"]=="PARTIAL_OR_BLOCKED"
        assert result["delivery_verified"]==0
        assert result["customer_acceptance_inferred"]==0
    asyncio.run(run())


def test_private_founder_missions_endpoint_and_refresh_are_protected():
    async def run():
        async with AsyncClient(transport=ASGITransport(app=app),
                               base_url="http://test") as c:
            assert (await c.get("/api/corporate-crm/founder/missions")).status_code in (403,503)
            assert (await c.post("/api/corporate-crm/founder/missions/refresh")).status_code in (403,503)
        report={"schema":"noetfield.founder-mission-board.v1","missions":[],
                "states":{"INTRO_REVIEW_READY":0}}
        refreshed={"state":"COMPLETE","scanned":2,"created_or_changed":1}
        with patch("noetfield_governance.api._require_connect_desk_operator",
                   return_value=None),patch(
             "noetfield_governance.corporate_founder_missions.founder_mission_board",
             new_callable=AsyncMock,return_value=report),patch(
             "noetfield_governance.corporate_founder_missions.materialize_missions",
             new_callable=AsyncMock,return_value=refreshed):
            async with AsyncClient(transport=ASGITransport(app=app),
                                  base_url="http://test") as c:
                assert (await c.get("/api/corporate-crm/founder/missions")).json()==report
                assert (await c.post("/api/corporate-crm/founder/missions/refresh")).json()==refreshed
    asyncio.run(run())


@pytest.mark.skipif(not os.getenv("CONNECT_TEST_POSTGRES_URL"),reason="Disposable PostgreSQL required")
def test_real_postgres_one_evidence_one_idempotent_mission_and_no_fake_deal(monkeypatch):
    import asyncpg
    from noetfield_governance.corporate_founder_missions import prepare_missions
    async def run():
        url=os.environ["CONNECT_TEST_POSTGRES_URL"]
        key="founder:mission:test:"+uuid.uuid4().hex
        db=await asyncpg.connect(url)
        try:
            await db.execute("CREATE SCHEMA IF NOT EXISTS noetfield")
            await prepare_missions(db)
            official="https://example.org/case/"+uuid.uuid4().hex
            row=source_row(source_key=key,score=100,original_url=official)
            signature=_source_signature(row)
            await db.execute("""INSERT INTO noetfield.corp_research_sources(
              source_key,organization,lane,original_url,website,evidence_url,
              review_status,score)
              VALUES($1,'Example Business Systems','CORPORATE',$2,
               'https://example.org',$2,'PROFILE_REVIEWED',100)""",
               key,official)
            await db.execute("""INSERT INTO noetfield.corp_founder_scout(
              source_key,page_url,site_title,site_description,
              published_general_channel,channel_evidence_url,
              contact_page_url,scan_state)
              VALUES($1,$2,$3,$4,$5,$6,$6,'PUBLISHED_GENERAL_BUSINESS_EMAIL')""",
              key,row["page_url"],row["site_title"],row["site_description"],
              row["published_general_channel"],row["channel_evidence_url"])
            await db.execute("""INSERT INTO noetfield.corp_founder_ai(
              source_key,source_signature,analysis_json,model,generation_id,
              model_route,artifact_sha256)
              VALUES($1,$2,$3,'glm-test','gen-test','AGENT_FABRIC_CLOUDFLARE_GLM',$4)""",
              key,signature,json.dumps(MODEL),"a"*64)
        finally:
            await db.close()
        with patch("noetfield_governance.corporate_founder_missions._database_url",
                   return_value=url):
            first=await materialize_missions(object(),limit=150)
            again=await materialize_missions(object(),limit=150)
            board=await founder_mission_board(object(),limit=40)
        assert first["state"]=="COMPLETE"
        assert again["created_or_changed"]==0
        assert any(m["source_key"]==key and m["state"]=="AGENT_RESEARCH_PENDING"
                   for m in board["missions"])
        db=await asyncpg.connect(url)
        try:
            assert await db.fetchval("""SELECT count(*)::int
               FROM noetfield.corp_founder_mission_events
               WHERE source_key=$1""",key)==1
            assert await db.fetchval("""SELECT count(*)::int FROM
               noetfield.corp_crm_deals WHERE summary LIKE $1""","%"+key+"%")==0
        finally:await db.close()
    asyncio.run(run())


def test_founder_cockpit_responsive_text_without_manual_primary_work():
    from pathlib import Path
    html=(Path(__file__).resolve().parents[2]/
        "services/governance/noetfield_governance/private_corporate_crm.html").read_text()
    assert 'id="founder-missions-list"' in html
    assert 'id="founder-missions-status"' in html
    assert "SMTP_PROVIDER_ACCEPTED" in html
    assert "VERIFIED_CUSTOMER_REPLY" in html
    assert "OUTREACH_PROVIDER_UNCONFIRMED" in html
    assert "What your AI team is doing next" in html
    assert "Copy prepared introduction" in html
    assert "No message sent." in html
    assert ".founder-mission-list{display:grid;grid-template-columns:repeat(2" in html
    assert "@media(max-width:750px){.founder-mission-list{grid-template-columns:minmax(0,1fr)}" in html
    assert "/api/corporate-crm/founder/missions?limit=12" in html


def test_fit_hypothesis_does_not_select_a_generic_offer_by_lane():
    for lane in ("RWA","CORPORATE"):
        assert compose_review_draft(source_row(lane=lane),MODEL) is None

def test_specific_owner_offer_preserved_and_no_new_permission():
    from noetfield_governance.corporate_engineering_proposals import ENGINEERING_URL
    from datetime import date
    proposal={"organization":"Example Business Systems","website":"https://example.org",
      "evidence_url":"https://example.org/our-work","evidence_observation":"Named workflow migration announced",
      "related_source_url":"","buyer_role":"Operations Lead","contact_path":"Official business channel",
      "observed_on":date.today().isoformat(),"source_status":"RECHECKED_PRIMARY","evidence_grade":"A",
      "offer_id":"agent-ready-api","proposal_scope":"Deliver scoped integration and acceptance tests",
      "business_value":"Reduce manual migration steps","proposed_price_usd":2490,
      "subject":"Proposed migration integration","email_body":"We propose a scoped migration integration with acceptance tests. "+ENGINEERING_URL+"#agent-ready-api"}
    row=source_row(engineering_proposal_json=json.dumps(proposal))
    draft=compose_review_draft(row,MODEL)
    assert draft["subject"]==proposal["subject"]
    assert draft["body"]==proposal["email_body"]
    assert _plain(row)["draft"]==draft
    assert not draft["send_permission_verified"]
    assert not _plain({**row,"review_status":"DO_NOT_CONTACT"})["draft"]


def test_outcome_projection_keeps_asset_observation_separate_from_buyer_reply():
    data={"state":"SIGNED_OUT_HTTP_CONTENT_OBSERVED","subject_body_sha256":"a"*64}
    row=source_row(promoted_deal_id=uuid.uuid4(),send_status="PROVIDER_ACCEPTED",
                   has_verified_reply=False,quality_observation_json=json.dumps(data))
    out=_plain(row)
    assert out["outreach_quality_state"]=="SOURCE_RECEIPT_RECORDED"
    assert out["outreach_quality_subject_body_sha256"]=="a"*64
    assert not out["outreach_quality_browser_verified"]
    assert not out["outreach_verified_reply"]
    assert not out["paid_checkout_inferred"]
    assert _plain(source_row(quality_observation_json="invalid"))["outreach_quality_state"]=="NOT_OBSERVED"


def test_transaction_priority_does_not_convert_raw_score_into_buyer():
    from noetfield_governance.corporate_founder_missions import transaction_priority
    out=_plain(source_row(score=100))
    assert out["transaction_priority"]["tier"]==0
    assert not out["transaction_priority"]["purchase_intent_verified"]
    assert transaction_priority({"score":100},"SUPPRESSED",None)["tier"]==0

def test_transaction_priority_existing_reply_and_relationship():
    from noetfield_governance.corporate_founder_missions import transaction_priority
    row={"contact_basis":"OPTED_IN","contact_evidence":"recorded permission"}
    assert transaction_priority(row,"VERIFIED_CUSTOMER_REPLY",None)["tier"]==4
    assert transaction_priority(row,"QUALIFIED_CRM_RECORD",None)["tier"]==3
    assert transaction_priority({"contact_basis":"PUBLIC_BUSINESS_PARTNERSHIP_CHANNEL","contact_evidence":"address"},"QUALIFIED_CRM_RECORD",None)["tier"]==0

def test_transaction_priority_current_problem_and_expired_deadline():
    from datetime import date
    from noetfield_governance.corporate_founder_missions import transaction_priority
    excerpt="A migration is pending."
    item={"organization":"Example","website":"https://example.org","source_url":"https://example.org/update",
          "source_id":"named:example","signal":"explicit_pending_migration","excerpt":excerpt,
          "text_sha256":hashlib.sha256(excerpt.encode()).hexdigest(),"event_date":None,
          "observed_on":"2026-12-01","deadline":"2026-12-08","source_run":"123-1"}
    row={"problem_observation_json":json.dumps(item)}
    # Use a fixture clock for ranking; validator also checks real observation time.
    with patch("noetfield_governance.corporate_founder_missions.validate_problem",return_value=item):
        active=transaction_priority(row,"AGENT_RESEARCH_PENDING",None,today=date(2026,12,4))
        expired=transaction_priority(row,"AGENT_RESEARCH_PENDING",None,today=date(2026,12,9))
    assert active["tier"]==2 and active["evidence"]["deadline"]=="2026-12-08"
    assert not active["budget_verified"] and not active["send_authority_added"]
    assert expired["tier"]==0

def test_transaction_priority_historical_award_is_not_purchase_signal():
    from datetime import date
    from noetfield_governance.corporate_founder_missions import transaction_priority
    p={"source_status":"RECHECKED_PRIMARY","evidence_grade":"A","observed_on":"2026-12-04",
       "contract_capture":{"award_id":"historical"}}
    assert transaction_priority({},"AGENT_RESEARCH_PENDING",p,today=date(2026,12,4))["tier"]==0


def test_documented_dependency_creates_research_not_buyer_or_send():
    from datetime import date
    from noetfield_governance.corporate_founder_missions import transaction_priority
    item={"signal":"declared_dependency","observed_on":"2026-12-04","deadline":"2027-03-31","source_url":"https://example.com/privacy"}
    with patch("noetfield_governance.corporate_founder_missions.validate_problem",return_value=item):
        active=transaction_priority({"problem_observation_json":item},"CONTACT_RESEARCH_PENDING",None,today=date(2026,12,4))
        expired=transaction_priority({"problem_observation_json":item},"CONTACT_RESEARCH_PENDING",None,today=date(2027,4,1))
    assert active["tier"]==1 and active["reason"]=="DOCUMENTED_DEPENDENCY_VERIFY_RESIDUAL_NEED"
    assert not active["purchase_intent_verified"] and not active["send_authority_added"]
    assert expired["tier"]==0


def test_open_procurement_is_active_research_not_send_permission():
    from datetime import date
    from noetfield_governance.corporate_founder_missions import transaction_priority
    item={"signal":"explicit_open_procurement","observed_on":"2026-12-04","deadline":"2026-12-08","source_url":"https://example.org/rfp"}
    with patch("noetfield_governance.corporate_founder_missions.validate_problem",return_value=item):
        result=transaction_priority({"problem_observation_json":item},"CONTACT_RESEARCH_PENDING",None,today=date(2026,12,4))
        expired=transaction_priority({"problem_observation_json":item},"CONTACT_RESEARCH_PENDING",None,today=date(2026,12,9))
    assert result["tier"]==2 and result["reason"]=="OPEN_PROCUREMENT_VERIFY_ELIGIBILITY_AND_ROUTE"
    assert not result["send_authority_added"] and not result["purchase_intent_verified"]
    assert expired["tier"]==0
