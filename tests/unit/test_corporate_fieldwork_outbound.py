"""P0 source-only discovery + real provider acknowledgment contracts."""
from __future__ import annotations
import asyncio
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from httpx import ASGITransport,AsyncClient
from noetfield_governance.api import app
from noetfield_governance.corporate_discovery import _valid_source,_fieldwork_config
from noetfield_governance.corporate_outbound import send_sourced_outreach, _digest
from noetfield_governance.corporate_crm import CorporateCRMError


@pytest.fixture(autouse=True)
def controlled_editorial_provider_fixture(monkeypatch):
    """Unit fixtures only; a real reviewer invocation is separate live acceptance."""
    from noetfield_governance import corporate_outbound as outbound
    async def fixture(candidate,evidence,role_context):
        digest=outbound.external_experience.digest(candidate)
        return {"schema":"sina.communication.editorial-review.v1",
            "candidate_sha256":digest,"state":"PASS","provider":"cloudflare",
            "reviewer_id":"resident-fabric-editorial:cloudflare:fixture",
            "invocation_id":"email-review-"+"a"*48,"review_sha256":"b"*64,
            "checks":{x:"PASS" for x in outbound._EDITORIAL_IDS},
            "send_authorized":False,"independent_outcome_verified":False,
            "cost_basis":"ESTIMATED_FROM_REPORTED_TOKENS_AND_DATED_RATES",
            "estimated_cost_usd":0.0001}
    monkeypatch.setattr(outbound,"_independent_editorial_review",fixture)


def research(lane="CORPORATE",**kwargs):
    item={
      "original_source_id":"github:organization:examplecorp",
      "organization":"Example Corporate", "research_lane":lane,
      "official_source_url":"https://github.com/examplecorp",
      "company_website":"https://examplecorp.org",
      "evidence_url":"https://github.com/examplecorp",
      "source_provider":"ORIGINAL_GITHUB",
      "review_status":"PROFILE_REVIEWED",
      "identity_status":"SOURCE_ACCOUNT_NOT_VERIFIED_CUSTOMER",
      "person_contact_exported":False,
      "message_sent":False,
      "original_public_research_score":73}
    item.update(kwargs)
    return item


def test_fieldwork_bridged_records_remain_unverified_public_organizations_only():
    assert _valid_source(research())["lane"]=="CORPORATE"
    assert _valid_source(research("RWA"))["lane"]=="RWA"
    assert _valid_source(research(review_status="DO_NOT_CONTACT")) is None
    assert _valid_source(research(person_contact_exported=True)) is None
    assert _valid_source(research(message_sent=True)) is None
    assert _valid_source(research(identity_status="VERIFIED_BUYER")) is None
    assert _valid_source(research(official_source_url="http://unsafe")) is None


def test_fieldwork_scoped_provider_refuses_unconfigured_or_unapproved_origin(monkeypatch):
    monkeypatch.setenv("FIELDWORK_NOETFIELD_BRIDGE_KEY","short")
    monkeypatch.setenv("FIELDWORK_NOETFIELD_BRIDGE_URL",
                       "https://fieldwork-outreach-arqant.up.railway.app")
    with pytest.raises(CorporateCRMError,match="UNCONFIGURED"):
        _fieldwork_config()
    monkeypatch.setenv("FIELDWORK_NOETFIELD_BRIDGE_KEY","X"*48)
    monkeypatch.setenv("FIELDWORK_NOETFIELD_BRIDGE_URL","https://attacker.example.org")
    with pytest.raises(CorporateCRMError):
        _fieldwork_config()


def test_smtp_outreach_is_never_called_without_documented_contact_permission():
    async def run():
        key=str(uuid4())
        fake=AsyncMock()
        fake.fetchrow.return_value=None
        with patch("noetfield_governance.corporate_outbound._sender_footer",
                   return_value="\n\nNoetfield Systems Inc. Verified Address"),\
             patch("noetfield_governance.corporate_outbound._mailbox",
                   return_value=("operations@noetfield.com","private_app_password")),\
             patch("noetfield_governance.corporate_outbound.asyncpg.connect",
                   new_callable=AsyncMock,return_value=fake),\
             patch("noetfield_governance.corporate_outbound._schema",
                   new_callable=AsyncMock),\
             patch("noetfield_governance.corporate_outbound._send_provider") as sent:
            with pytest.raises(CorporateCRMError,match="VERIFIED_CONTACT_PERMISSION"):
                await send_sourced_outreach(object(),deal_id=key,
                  subject="RWA discovery",body="Could we discuss your technical readiness for RWA?",
                  actor="Noetfield Revenue")
            sent.assert_not_called()
    with patch("noetfield_governance.corporate_outbound._database_url",
               return_value="postgresql://unused"):
        asyncio.run(run())


def test_smtp_provider_ack_is_not_claimed_as_inbox_delivery_or_reply():
    async def run():
        key=str(uuid4())
        fake=AsyncMock()
        row={"email":"buyer@example.org","contact_basis":"OPTED_IN",
             "contact_evidence":"https://example.org/consent",
             "review_status":"CONTACT_CHANNEL_VERIFIED","stage":"QUALIFYING","offer":"business_automation","engineering_offer":"",
             "owner":"Revenue","next_action":"Review response","next_date":None}
        fake.fetchrow.side_effect=[row,{"id":uuid4()}]
        with patch("noetfield_governance.corporate_outbound._sender_footer",
                   return_value="\n\nNoetfield Systems Inc. Verified Address"),\
             patch("noetfield_governance.corporate_outbound._mailbox",
                   return_value=("operations@noetfield.com","private_app_password")),\
             patch("noetfield_governance.corporate_outbound.asyncpg.connect",
                   new_callable=AsyncMock,return_value=fake),\
             patch("noetfield_governance.corporate_outbound._schema",
                   new_callable=AsyncMock),\
             patch("noetfield_governance.corporate_outbound.observe_showcase",new_callable=AsyncMock,return_value={"state":"SIGNED_OUT_HTTP_CONTENT_OBSERVED","sha256":"a"*64}),\
             patch("noetfield_governance.corporate_outbound._send_provider",
                   return_value=True) as provider:
            outcome=await send_sourced_outreach(object(),deal_id=key,
                   subject="Operations pilot discovery",
                   body="Would a brief conversation about your operations priorities be helpful?\n\nhttps://www.noetfield.com/solutions/",
                   actor="Noetfield Revenue")
            assert outcome["state"]=="PROVIDER_ACCEPTED"
            assert outcome["new_provider_send"] is True
            assert outcome["delivered_to_inbox"] is False
            assert outcome["reply_verified"] is False
            assert provider.call_count==1
            assert provider.call_args.args[2]=="buyer@example.org"
    with patch("noetfield_governance.corporate_outbound._database_url",
               return_value="postgresql://unused"):
        asyncio.run(run())


def test_outreach_hash_never_exposes_email():
    assert _digest("buyer@example.org")!= "buyer@example.org"


def test_operator_research_and_provider_send_denied_to_guest():
    async def run():
        async with AsyncClient(transport=ASGITransport(app=app),base_url="http://test") as c:
            assert (await c.get("/api/corporate-crm/research")).status_code in (403,503)
            assert (await c.get("/api/corporate-crm/outreach/metrics")).status_code in (403,503)
            assert (await c.post("/api/corporate-crm/outreach/send",json={
                "deal_id":str(uuid4()),"subject":"RWA meeting",
                "body":"Would a brief conversation about your readiness be relevant?",
                "actor":"Noetfield Revenue"})).status_code in (403,503)
    asyncio.run(run())


def test_operator_ui_distinguishes_public_research_and_verified_send():
    from pathlib import Path
    p=Path(__file__).resolve().parents[2]/"services/governance/noetfield_governance/private_corporate_crm.html"
    html=p.read_text()
    assert "Corporate discovery · original sources" in html
    assert "Verified contact full name" in html
    assert "/api/corporate-crm/research/sync" in html
    assert "Send through verified provider" in html
    assert "Not proof of recipient delivery" in html
    assert "verified inbound replies" in html


def test_native_communication_endpoint_rejects_unscoped_and_agent_asserted_routing(monkeypatch):
    monkeypatch.setenv("NOETFIELD_NATIVE_COMMUNICATION_KEY","x"*40)
    async def run():
        payload={"deal_id":str(uuid4()),"purpose":"commercial","subject":"Operations pilot",
                 "body":"A focused and relevant commercial discussion."}
        async with AsyncClient(transport=ASGITransport(app=app),base_url="http://test") as client:
            assert (await client.post("/api/communication/execute",json=payload)).status_code==403
            headers={"Authorization":"Bearer "+"x"*40}
            with patch("noetfield_governance.corporate_outbound.send_sourced_outreach",new_callable=AsyncMock,
                       return_value={"state":"PROVIDER_ACCEPTED","delivered_to_inbox":False}) as send:
                assert (await client.post("/api/communication/execute",headers=headers,
                            json={**payload,"verified":True})).status_code==422
                send.assert_not_awaited()
                response=await client.post("/api/communication/execute",headers=headers,json=payload)
                assert response.status_code==200
                assert send.await_args.kwargs["deal_id"]==payload["deal_id"]
                assert send.await_args.kwargs["actor"]=="Native corporate communication adapter"
    asyncio.run(run())


def test_same_action_replay_does_not_resend_or_accept_changed_content():
    async def run():
        key=str(uuid4())
        recipient="buyer@example.org"
        subject="Operations pilot"
        body="A focused and relevant commercial discussion.\n\nhttps://www.noetfield.com/solutions/"
        action="mission-send-00001"
        entry={"email":recipient,"contact_basis":"OPTED_IN","contact_evidence":"native:consent",
               "review_status":"CONTACT_CHANNEL_VERIFIED","stage":"QUALIFYING","offer":"business_automation","engineering_offer":"",
               "owner":"Revenue","next_action":"Review response","next_date":None}
        previous={"id":uuid4(),"status":"FAILED_UNCONFIRMED","provider_message_id":"<old@noetfield.com>",
                  "fingerprint":_digest("|".join([key,recipient,subject,body])),"action_id":action}
        db=AsyncMock()
        db.fetchval.return_value=None
        db.fetchrow.side_effect=[entry,None,previous,entry,None,previous]
        with patch("noetfield_governance.corporate_outbound._sender_footer",return_value="\n\nVerified corporate footer"),\
             patch("noetfield_governance.corporate_outbound._mailbox",return_value=("operations@noetfield.com","test-password")),\
             patch("noetfield_governance.corporate_outbound._database_url",return_value="postgresql://unused"),\
             patch("noetfield_governance.corporate_outbound.asyncpg.connect",new_callable=AsyncMock,return_value=db),\
             patch("noetfield_governance.corporate_outbound._schema",new_callable=AsyncMock),\
             patch("noetfield_governance.corporate_outbound.observe_showcase",new_callable=AsyncMock,return_value={"state":"SIGNED_OUT_HTTP_CONTENT_OBSERVED","sha256":"a"*64}),\
             patch("noetfield_governance.corporate_outbound._send_provider") as provider:
            replay=await send_sourced_outreach(object(),deal_id=key,subject=subject,body=body,actor="Revenue",action_id=action)
            assert replay["idempotent"] and not replay["new_provider_send"]
            with pytest.raises(CorporateCRMError,match="COMMUNICATION_ACTION_REPLAY_CONFLICT"):
                await send_sourced_outreach(object(),deal_id=key,subject=subject,body=body+" Changed.",actor="Revenue",action_id=action)
            provider.assert_not_called()
    asyncio.run(run())

def test_native_final_copy_structural_and_public_reference():
    from noetfield_governance.corporate_outbound import _qualify_corporate_copy
    async def run():
        entry={"offer":"engineering_services","engineering_offer":""}
        with patch("noetfield_governance.corporate_outbound._sender_footer",return_value="\n\nNoetfield Systems Inc."),patch(
            "noetfield_governance.corporate_outbound.observe_showcase",new_callable=AsyncMock,
            return_value={"state":"SIGNED_OUT_HTTP_CONTENT_OBSERVED","sha256":"a"*64}) as observe:
            args=(entry,"operations@noetfield.com","buyer@example.org","operations@noetfield.com")
            subject,body,receipt=await _qualify_corporate_copy("Delivery — discussion","Would a short engineering discussion be useful?",*args)
            assert subject=="Delivery: discussion"
            assert "https://www.noetfield.com/engineering/" in body
            assert '"final_candidate_sha256"' in receipt
            observe.assert_awaited_once_with("https://www.noetfield.com/engineering/")
            with pytest.raises(CorporateCRMError,match="COPY_REPAIR_REQUIRED"):
                await _qualify_corporate_copy("Delivery","Unlock the power of AI — ask us today.",*args)
            import json
            _,multi,proof=await _qualify_corporate_copy("Engineering delivery","Could we discuss engineering using AEGIS and MCP Foundry as technical references?",*args)
            receipt=json.loads(proof)
            assert receipt["primary_offer"]=="engineering_services"
            assert receipt["relationship_scope"]=="NOETFIELD_CORPORATE"
            assert "https://aegis.noetfield.com/" in multi and "https://mcp.noetfield.com/" in multi
            assert len(receipt["supporting_product_evidence"])==2
            assert observe.await_count==4
            with pytest.raises(CorporateCRMError,match="SUPPORTING_PRODUCT_REFERENCE_MISMATCH"):
                await _qualify_corporate_copy("Delivery","Review AEGIS at https://aegis.noetfield.com/wrong",*args)
            with pytest.raises(CorporateCRMError,match="PRODUCT_OWNER_REFERENCE_UNRESOLVED"):
                await _qualify_corporate_copy("Product partnership","Could we discuss an AEGIS product partnership?",{**entry,"offer":"aegis"},"operations@noetfield.com","buyer@example.org","operations@noetfield.com")
            assert observe.await_count==4
    asyncio.run(run())


def test_independent_editorial_failure_does_not_reserve_or_send():
    from noetfield_governance.corporate_outbound import _qualify_corporate_copy
    async def run():
        with patch("noetfield_governance.corporate_outbound._sender_footer",return_value="\n\nNoetfield Systems Inc."),patch(
            "noetfield_governance.corporate_outbound.observe_showcase",new_callable=AsyncMock,
            return_value={"state":"SIGNED_OUT_HTTP_CONTENT_OBSERVED","sha256":"a"*64}),patch(
            "noetfield_governance.corporate_outbound._independent_editorial_review",
            new_callable=AsyncMock,return_value={"state":"REPAIR_REQUIRED"}) as reviewer:
            with pytest.raises(CorporateCRMError,match="FINAL_EDITORIAL_COPY_REPAIR_REQUIRED"):
                await _qualify_corporate_copy("Delivery discussion","Could we discuss the engineering opportunity?",
                    {"offer":"engineering_services"},"operations@noetfield.com","buyer@example.org","operations@noetfield.com")
            reviewer.assert_awaited_once()
    asyncio.run(run())


def test_editorial_relationship_context_uses_current_not_stale_decision():
    from noetfield_governance.corporate_outbound import _relationship_review_context
    import json
    entry={"relationship_decision_id":"new","communication_history":json.dumps([
        {"id":"old","kind":"RELATIONSHIP_DECISION","decision_data":{"decision":"QUALIFY","reason":"old recommendation"}},
        {"id":"new","kind":"RELATIONSHIP_DECISION","decision_data":{"decision":"CONTINUE","reason":"current buyer-funded project","next_action":"Respond to accepted scope"}},
        {"id":"reply","kind":"REPLY_REPORTED","note":"private body not passed to reviewer"}])}
    result=_relationship_review_context(entry,"Buyer role")
    assert "current buyer-funded project" in result and "Respond to accepted scope" in result
    assert "REPLY_REPORTED" in result
    assert "old recommendation" not in result and "private body not passed" not in result
    assert len(result)<=500
    assert _relationship_review_context({},"New buyer")=="New buyer"
