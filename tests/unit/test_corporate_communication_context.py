"""Regression for original CRM context; synthetic records only."""
import asyncio
import json
from datetime import datetime,timezone
from uuid import uuid4
from unittest.mock import AsyncMock,MagicMock,patch
import pytest
from httpx import ASGITransport,AsyncClient
from noetfield_governance.api import app
from noetfield_governance.corporate_agent_readback import relationship_context
from noetfield_governance.corporate_crm import CorporateCRMError


def test_readback_preserves_reason_evidence_and_superseded_history():
    async def run():
        key,old,new=uuid4(),uuid4(),uuid4()
        now=datetime.now(timezone.utc)
        def decision(identifier,state,reason):
            return {"id":identifier,"decision_data":json.dumps({
                "schema":"noetfield.crm.relationship-decision.v1","mission":"AEGIS/#607",
                "relationship_kind":"PROJECT_TEAM","decision":state,"reason_codes":["FOUNDER_DIRECTION"],
                "reason":reason,"counterevidence":"Prior conditional willingness is historical only",
                "next_action":"History only" if state=="DO_NOT_REENGAGE" else "Consider scope",
                "criteria":{"fee_mentioned":"YES"},"criterion_details":{"fee_mentioned":{"reason":"Fee offered","evidence_url":"https://example.org/mail"}},
                "supersedes":str(old) if identifier==new else None}),
                "created_at":now,"actor":"Founder OS","evidence_url":"https://example.org/decision"}
        db=AsyncMock()
        db.transaction=MagicMock(return_value=AsyncMock())
        db.fetchrow.return_value={"id":key,"stage":"NEW","revision":1,"owner":"Revenue","next_action":"Historical action",
                "account_name":"Fixture","contact_name":"Fixture","contact_email":"fixture@example.org"}
        db.fetch.side_effect=[[decision(new,"DO_NOT_REENGAGE","Founder closed team recruitment"),decision(old,"QUALIFY","Old positive response")],
            [{"id":uuid4(),"kind":"REPLY_REPORTED","note":"Previous message","actor":"operator","evidence_url":"https://example.org/mail","source_status":"GMAIL_MAILBOX_OBSERVED","created_at":now}]]
        with patch("noetfield_governance.corporate_agent_readback._database_url",return_value="postgresql://unused"),patch(
            "noetfield_governance.corporate_agent_readback.asyncpg.connect",new_callable=AsyncMock,return_value=db):
            result=await relationship_context(object(),deal_id=str(key),mission="AEGIS/#607")
        assert result["routing_state"]=="CLOSED_HISTORY_ONLY"
        assert not result["active_candidate"] and not result["send_authorized"]
        assert result["relationship_decision"]["reason"]=="Founder closed team recruitment"
        assert result["relationship_decision"]["supersedes"]==str(old)
        assert result["relationship_decision"]["criterion_details"]["fee_mentioned"]["evidence_url"]=="https://example.org/mail"
        assert result["decision_history"][1]["decision"]=="QUALIFY"
        assert result["communication_history"][0]["note"]=="Previous message"
        db.transaction.assert_called_once_with(isolation="repeatable_read",readonly=True)
    asyncio.run(run())


def test_mission_scope_not_broadened_and_guest_denied():
    async def run():
        key=uuid4();db=AsyncMock();db.transaction=MagicMock(return_value=AsyncMock())
        db.fetchrow.return_value={"id":key}
        db.fetch.return_value=[{"id":uuid4(),"decision_data":json.dumps({"mission":"another-mission","decision":"QUALIFY"}),
                               "created_at":datetime.now(timezone.utc),"actor":"operator","evidence_url":"https://example.org"}]
        with patch("noetfield_governance.corporate_agent_readback._database_url",return_value="postgresql://unused"),patch(
            "noetfield_governance.corporate_agent_readback.asyncpg.connect",new_callable=AsyncMock,return_value=db):
            with pytest.raises(CorporateCRMError,match="RELATIONSHIP_CONTEXT_NOT_FOUND"):
                await relationship_context(object(),deal_id=str(key),mission="AEGIS/#607")
        async with AsyncClient(transport=ASGITransport(app=app),base_url="http://test") as c:
            assert (await c.get("/api/corporate-crm/agent/relationship-context/"+str(key))).status_code==401
            assert (await c.get("/api/corporate-crm/relationships/"+str(key)+"/communication-context")).status_code in (403,503)
    asyncio.run(run())


def test_native_sender_never_sends_if_decision_changes_during_editorial():
    from noetfield_governance.corporate_outbound import send_sourced_outreach
    async def run():
        db=AsyncMock()
        db.fetchrow.return_value={"email":"fixture@example.org","contact_basis":"OPTED_IN","contact_evidence":"https://example.org/consent",
            "review_status":"CONTACT_CHANNEL_VERIFIED","stage":"QUALIFYING","offer":"business_automation",
            "owner":"Revenue","next_action":"Review response","next_date":None,"relationship_decision":"QUALIFY",
            "relationship_decision_id":str(uuid4()),"communication_history":"[]"}
        db.fetchval.side_effect=[None,1]
        with patch("noetfield_governance.corporate_outbound._database_url",return_value="postgresql://unused"),patch(
            "noetfield_governance.corporate_outbound.asyncpg.connect",new_callable=AsyncMock,return_value=db),patch(
            "noetfield_governance.corporate_outbound._schema",new_callable=AsyncMock),patch(
            "noetfield_governance.corporate_outbound._mailbox",return_value=("operations@noetfield.com","fixture")),patch(
            "noetfield_governance.corporate_outbound._sender_footer",return_value="footer"),patch(
            "noetfield_governance.corporate_outbound._qualify_corporate_copy",new_callable=AsyncMock,return_value=("Fixture proposal","Fixture body for an existing recipient","{}")),patch(
            "noetfield_governance.corporate_outbound._send_provider") as provider:
            with pytest.raises(CorporateCRMError,match="RELATIONSHIP_CONTEXT_CHANGED_RELOAD"):
                await send_sourced_outreach(object(),deal_id=str(uuid4()),subject="Fixture proposal",body="Fixture body for an existing recipient",actor="Revenue")
            provider.assert_not_called()
            assert db.fetchrow.await_count==1
    asyncio.run(run())


def test_native_context_uses_same_private_communication_identity(monkeypatch):
    monkeypatch.setenv("NOETFIELD_NATIVE_COMMUNICATION_KEY","x"*40)
    async def run():
        key=str(uuid4())
        async with AsyncClient(transport=ASGITransport(app=app),base_url="http://test") as c:
            url="/api/communication/context/"+key
            assert (await c.get(url)).status_code==403
            with patch("noetfield_governance.corporate_agent_readback.relationship_context",
                new_callable=AsyncMock,return_value={"deal_id":key,"routing_state":"CLOSED_HISTORY_ONLY","active_candidate":False,"send_authorized":False}) as lookup:
                result=await c.get(url,headers={"Authorization":"Bearer "+"x"*40})
                assert result.status_code==200 and result.json()["routing_state"]=="CLOSED_HISTORY_ONLY"
                lookup.assert_awaited_once()
                assert lookup.await_args.kwargs["deal_id"]==key
    asyncio.run(run())


def test_stale_expected_decision_never_reaches_copy_or_provider():
    from noetfield_governance.corporate_outbound import send_sourced_outreach
    async def run():
        db=AsyncMock()
        db.fetchrow.return_value={"email":"fixture@example.org","contact_basis":"OPTED_IN","contact_evidence":"https://example.org/consent",
            "review_status":"CONTACT_CHANNEL_VERIFIED","stage":"QUALIFYING","relationship_decision":"QUALIFY",
            "relationship_decision_id":str(uuid4())}
        with patch("noetfield_governance.corporate_outbound._database_url",return_value="postgresql://unused"),patch(
            "noetfield_governance.corporate_outbound.asyncpg.connect",new_callable=AsyncMock,return_value=db),patch(
            "noetfield_governance.corporate_outbound._schema",new_callable=AsyncMock),patch(
            "noetfield_governance.corporate_outbound._mailbox",return_value=("operations@noetfield.com","fixture")),patch(
            "noetfield_governance.corporate_outbound._sender_footer",return_value="footer"),patch(
            "noetfield_governance.corporate_outbound._qualify_corporate_copy",new_callable=AsyncMock) as draft,patch(
            "noetfield_governance.corporate_outbound._send_provider") as provider:
            with pytest.raises(CorporateCRMError,match="RELATIONSHIP_CONTEXT_CHANGED_RELOAD"):
                await send_sourced_outreach(object(),deal_id=str(uuid4()),subject="Fixture proposal",
                    body="Fixture body for an existing recipient",actor="Revenue",expected_relationship_decision_id=str(uuid4()))
            draft.assert_not_called()
            provider.assert_not_called()
    asyncio.run(run())
