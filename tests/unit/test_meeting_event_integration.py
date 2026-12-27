from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest

from noetfield_governance import corporate_crm
from noetfield_governance import meeting_event_integration as adapter


DEAL_ID="5a8a3e45-7a1d-4f5b-a5d8-22aa7aef4123"
EMAIL_SECRET="email-meeting-event-hmac-secret-32-bytes-minimum"
LINKEDIN_SECRET="linkedin-meeting-event-hmac-secret-32-bytes"
OUTBOUND_SECRET="outboundos-meeting-event-secret-32-bytes"
CALENDAR_SECRET="calendar-meeting-event-secret-32-bytes"
MEET_SECRET="meet-meeting-event-secret-32-bytes"
MANUAL_SECRET="manual-meeting-event-secret-32-bytes"


def meeting_event(kind, source, source_status, direction, source_event_id, *,
                  meeting_reference="meeting:e2e-001",
                  occurred_at="2026-12-27T15:00:00Z",
                  scheduled_for=None, purpose="", expected_outcome=""):
    return {
        "schema":"noetfield.meeting-event.v1",
        "meeting_reference":meeting_reference,
        "lifecycle_state":kind,
        "source_system":source,
        "source_event_id":source_event_id,
        "source_status":source_status,
        "direction":direction,
        "occurred_at":occurred_at,
        "scheduled_for":scheduled_for,
        "purpose":purpose,
        "expected_outcome":expected_outcome,
    }


def envelope(event, *, deal_id=DEAL_ID, kind=None, note="Source event received.",
             evidence_url=None, outcome=None):
    source_event=event["meeting_event"]
    return {
        "schema":"noetfield.meeting-event.ingest",
        "schema_version":"1.0.0",
        "event":"meeting.event",
        "event_id":source_event["source_system"]+":"+source_event["source_event_id"],
        "deal_id":deal_id,
        "kind":kind or source_event["lifecycle_state"],
        "note":note,
        "evidence_url":evidence_url or "https://evidence.noetfield.net/"+source_event["source_event_id"],
        "meeting_event":source_event,
        "meeting_outcome":outcome,
    }


def signed(payload, source_secret, *, timestamp=None, change_headers=None):
    raw=json.dumps(payload,separators=(",",":"),ensure_ascii=False).encode()
    stamp=str(int(time.time()) if timestamp is None else timestamp)
    signature=hmac.new(source_secret.encode(),stamp.encode()+b"."+raw,hashlib.sha256).hexdigest()
    event_id=payload["event_id"]
    headers={
        "x-noetfield-event":"meeting.event",
        "x-noetfield-version":"1.0.0",
        "x-noetfield-timestamp":stamp,
        "x-noetfield-signature":"sha256="+signature,
        "x-noetfield-event-id":event_id,
        "idempotency-key":event_id,
    }
    if change_headers:
        headers.update(change_headers)
    return raw,headers


def test_source_specific_hmac_envelope_rejects_spoofing_expiry_and_cross_source_reuse(monkeypatch):
    monkeypatch.setenv("MEETING_EVENT_WEBHOOK_SECRET_EMAIL",EMAIL_SECRET)
    monkeypatch.setenv("MEETING_EVENT_WEBHOOK_SECRET_LINKEDIN",LINKEDIN_SECRET)
    event=envelope({
        "meeting_event":meeting_event(
            "MEETING_PROPOSED","EMAIL","SOURCE_REPORTED","INBOUND",
            "gmail-message-source-001")
    })
    raw,headers=signed(event,EMAIL_SECRET)
    verified,payload_hash=adapter.verify_envelope(raw,headers)
    assert verified["event_id"]=="EMAIL:gmail-message-source-001"
    assert len(payload_hash)==64

    forged,forged_headers=signed(event,LINKEDIN_SECRET)
    with pytest.raises(adapter.MeetingEventIntegrationError,match="INVALID_MEETING_EVENT_SIGNATURE"):
        adapter.verify_envelope(forged,forged_headers)

    expired,expired_headers=signed(event,EMAIL_SECRET,timestamp=int(time.time())-600)
    with pytest.raises(adapter.MeetingEventIntegrationError,match="EXPIRED_MEETING_EVENT_SIGNATURE"):
        adapter.verify_envelope(expired,expired_headers)

    mismatched={**headers,"idempotency-key":"EMAIL:another-source-event-001"}
    with pytest.raises(adapter.MeetingEventIntegrationError,match="MEETING_EVENT_IDEMPOTENCY_MISMATCH"):
        adapter.verify_envelope(raw,mismatched)

    monkeypatch.delenv("MEETING_EVENT_WEBHOOK_SECRET_EMAIL")
    with pytest.raises(adapter.MeetingEventIntegrationError,match="MEETING_EVENT_SOURCE_NOT_CONFIGURED"):
        adapter.verify_envelope(raw,headers)


def test_signed_event_ingress_traverses_source_adapters_into_native_crm_ledger(monkeypatch):
    class FakeDB:
        def __init__(self):
            self.rows=[]
            self.closed=False
            self.relationship_decision=None
        @asynccontextmanager
        async def transaction(self):
            yield self
        async def fetchval(self,query,*args):
            if "SELECT decision_data->>'decision'" in query:
                return self.relationship_decision
            if "corp_crm_deals" in query:
                return 1
            raise AssertionError(query)
        async def fetch(self,query,*args):
            if "corp_crm_activities" in query:
                deal_id=args[0]
                return [{"kind":row["kind"],"decision_data":row["decision_data"]}
                        for row in self.rows if row["deal_id"]==deal_id]
            raise AssertionError(query)
        async def fetchrow(self,query,*args):
            if "WHERE external_event_id=$1" in query:
                return next((row for row in self.rows
                             if row["external_event_id"]==args[0]),None)
            if "INSERT INTO noetfield.corp_crm_activities" in query:
                (activity_id,deal_id,kind,actor,note,evidence_url,source_status,
                 external_event_id,raw_json)=args
                row={
                    "id":activity_id,"deal_id":deal_id,"kind":kind,"actor":actor,
                    "note":note,"evidence_url":evidence_url,"source_status":source_status,
                    "external_event_id":external_event_id,"decision_data":json.loads(raw_json),
                    "created_at":datetime.now(timezone.utc),
                }
                self.rows.append(row)
                return row
            raise AssertionError(query)
        async def close(self):
            self.closed=True

    secrets={
        "EMAIL":EMAIL_SECRET,
        "LINKEDIN":LINKEDIN_SECRET,
        "OUTBOUNDOS":OUTBOUND_SECRET,
        "GOOGLE_CALENDAR":CALENDAR_SECRET,
        "GOOGLE_MEET":MEET_SECRET,
        "MANUAL":MANUAL_SECRET,
    }
    for source,secret in secrets.items():
        monkeypatch.setenv("MEETING_EVENT_WEBHOOK_SECRET_"+source,secret)

    db=FakeDB()
    async def connect(_url):
        return db

    proposal=meeting_event(
        "MEETING_PROPOSED","EMAIL","SOURCE_REPORTED","INBOUND",
        "gmail-thread-message-001",occurred_at="2026-12-27T15:00:00Z")
    clarification=meeting_event(
        "MEETING_CLARIFICATION_REQUIRED","LINKEDIN","SOURCE_REPORTED","INBOUND",
        "linkedin-message-clarify-001",occurred_at="2026-12-27T15:02:00Z")
    purpose="Resolve whether there is a material and mutual deployment opportunity."
    expected="Identify the accountable decision-maker and the next evidence required."
    invite=meeting_event(
        "MEETING_INVITE_SENT","EMAIL","SOURCE_REPORTED","OUTBOUND",
        "gmail-invite-sent-001",occurred_at="2026-12-27T15:05:00Z",
        scheduled_for="2026-12-28T10:00:00-08:00",purpose=purpose,expected_outcome=expected)
    reported=meeting_event(
        "MEETING_BOOKED_REPORTED","OUTBOUNDOS","OPERATOR_REPORTED","INTERNAL",
        "outboundos-meeting-000123",occurred_at="2026-12-27T15:07:00Z",
        scheduled_for="2026-12-28T10:00:00-08:00",purpose=purpose,expected_outcome=expected)
    confirmed=meeting_event(
        "MEETING_BOOKED_CONFIRMED","GOOGLE_CALENDAR","PROVIDER_CONFIRMED","PROVIDER",
        "gcal-event-confirmed-001",occurred_at="2026-12-27T15:08:00Z",
        scheduled_for="2026-12-28T10:00:00-08:00",purpose=purpose,expected_outcome=expected)
    held=meeting_event(
        "MEETING_HELD","GOOGLE_MEET","INDEPENDENTLY_VERIFIED","PROVIDER",
        "gmeet-attendance-receipt-001",occurred_at="2026-12-28T18:04:00Z")
    outcome_event=meeting_event(
        "MEETING_OUTCOME_CAPTURED","MANUAL","OPERATOR_REPORTED","INTERNAL",
        "founder-outcome-capture-001",occurred_at="2026-12-28T18:10:00Z")
    outcome={
        "schema":"noetfield.meeting-outcome.v1",
        "meeting_reference":"meeting:e2e-001",
        "attendance_status":"HELD",
        "stated_objective":"Resolve whether there is a material and mutual deployment opportunity.",
        "topics":["Deployment authority","Candidate environment"],
        "facts":[{
            "statement":"Counterparty stated that an authorized deployment environment may be available.",
            "evidence_class":"COUNTERPARTY_STATED",
            "evidence_refs":["notes:meeting:e2e:0001"],
        }],
        "evidence_refs":["https://evidence.noetfield.net/meeting-outcome-e2e-001"],
        "decisions":["Review evidence before opening a qualified opportunity."],
        "unresolved_issues":["The deployment approver is not yet independently verified."],
        "counterparty_commitments":[{
            "party":"COUNTERPARTY",
            "commitment":"Provide the environment owner and a written description.",
            "evidence_refs":["notes:meeting:e2e:0001"],
        }],
        "founder_decisions":["Do not classify as a qualified opportunity until the evidence is reviewed."],
        "owners":["Counterparty","Founder OS"],
        "next_actions":["Review the evidence when received."],
        "stop_conditions":["Stop if no authorized environment exists."],
        "commercial_outcome":"USEFUL_RESEARCH_INSIGHT",
    }
    source_events=[
        (proposal,EMAIL_SECRET),
        (clarification,LINKEDIN_SECRET),
        (invite,EMAIL_SECRET),
        (reported,OUTBOUND_SECRET),
        (confirmed,CALENDAR_SECRET),
        (held,MEET_SECRET),
        (outcome_event,MANUAL_SECRET),
    ]

    with patch.object(corporate_crm.asyncpg,"connect",side_effect=connect), \
         patch.object(corporate_crm,"_database_url",return_value="postgresql://isolated-meeting-e2e"), \
         patch.object(corporate_crm,"schema",new=AsyncMock()):
        for idx,(meeting,secret) in enumerate(source_events):
            event=envelope(
                {"meeting_event":meeting},
                kind=meeting["lifecycle_state"],
                note="Source-faithful meeting event "+str(idx),
                outcome=outcome if meeting["lifecycle_state"]=="MEETING_OUTCOME_CAPTURED" else None,
            )
            raw,headers=signed(event,secret)
            result=asyncio.run(adapter.ingest_event(object(),raw,headers))
            assert result["accepted"] is True
            assert result["idempotent_replay"] is False

        assert [row["kind"] for row in db.rows]==[
            "MEETING_PROPOSED","MEETING_CLARIFICATION_REQUIRED","MEETING_INVITE_SENT",
            "MEETING_BOOKED_REPORTED","MEETING_BOOKED_CONFIRMED","MEETING_HELD",
            "MEETING_OUTCOME_CAPTURED",
        ]
        assert db.rows[3]["source_status"]=="OPERATOR_REPORTED"
        assert db.rows[4]["source_status"]=="PROVIDER_CONFIRMED"
        assert db.rows[5]["source_status"]=="INDEPENDENTLY_VERIFIED"

        # Identical source retry is idempotent. A changed payload under the same
        # provider identity and cross-deal reuse are conflicts.
        replay_event=envelope(
            {"meeting_event":proposal},kind="MEETING_PROPOSED",
            note="Source-faithful meeting event 0")
        replay_raw,replay_headers=signed(replay_event,EMAIL_SECRET)
        replay=asyncio.run(adapter.ingest_event(object(),replay_raw,replay_headers))
        assert replay["idempotent_replay"] is True
        assert len(db.rows)==7

        changed_event={**replay_event,"note":"Mutated message under the same native ID"}
        changed_raw,changed_headers=signed(changed_event,EMAIL_SECRET)
        with pytest.raises(adapter.MeetingEventIntegrationError,match="MEETING_EVENT_REPLAY_CONFLICT"):
            asyncio.run(adapter.ingest_event(object(),changed_raw,changed_headers))

        other_deal={**replay_event,"deal_id":"7b8a3e45-7a1d-4f5b-a5d8-22aa7aef4123"}
        other_raw,other_headers=signed(other_deal,EMAIL_SECRET)
        with pytest.raises(adapter.MeetingEventIntegrationError,match="MEETING_EVENT_REPLAY_CONFLICT"):
            asyncio.run(adapter.ingest_event(object(),other_raw,other_headers))

        # Terminal relationship state permits inbound history but blocks outbound invitations.
        db.relationship_decision="DO_NOT_REENGAGE"
        terminal_inbound=meeting_event(
            "MEETING_PROPOSED","LINKEDIN","SOURCE_REPORTED","INBOUND",
            "linkedin-terminal-inbound-001",meeting_reference="meeting:terminal-e2e",
            occurred_at="2026-12-28T18:15:00Z")
        raw,headers=signed(envelope({"meeting_event":terminal_inbound}),LINKEDIN_SECRET)
        accepted=asyncio.run(adapter.ingest_event(object(),raw,headers))
        assert accepted["accepted"] is True

        terminal_outbound=meeting_event(
            "MEETING_INVITE_SENT","EMAIL","SOURCE_REPORTED","OUTBOUND",
            "gmail-terminal-outbound-001",meeting_reference="meeting:terminal-e2e",
            occurred_at="2026-12-28T18:16:00Z",
            scheduled_for="2026-12-29T10:00:00Z",
            purpose="Re-open a terminal relationship.",
            expected_outcome="Must be rejected.")
        raw,headers=signed(envelope({"meeting_event":terminal_outbound}),EMAIL_SECRET)
        with pytest.raises(adapter.MeetingEventIntegrationError,match="TERMINAL_RELATIONSHIP_BLOCKS_OUTBOUND_MEETING"):
            asyncio.run(adapter.ingest_event(object(),raw,headers))
    assert db.closed is True


def test_meeting_event_http_endpoint_rejects_oversized_body_before_ingress():
    from httpx import ASGITransport, AsyncClient
    from noetfield_governance.api import app
    from noetfield_governance import meeting_event_integration as ingress

    async def run():
        with patch.object(ingress,"ingest_event",new=AsyncMock()) as ingest:
            async with AsyncClient(transport=ASGITransport(app=app),base_url="http://test") as client:
                response=await client.post(
                    "/api/corporate-crm/integrations/meeting-events/webhook",
                    content=b"x"*(ingress.MAX_BODY+1))
            assert response.status_code==413
            assert response.json()["detail"]=="INVALID_MEETING_EVENT_BODY_SIZE"
            ingest.assert_not_awaited()
    asyncio.run(run())


def test_meeting_event_http_endpoint_requires_hmac_and_uses_same_ingress(monkeypatch):
    from httpx import ASGITransport, AsyncClient
    from noetfield_governance.api import app

    monkeypatch.setenv("MEETING_EVENT_WEBHOOK_SECRET_EMAIL",EMAIL_SECRET)
    meeting=meeting_event(
        "MEETING_PROPOSED","EMAIL","SOURCE_REPORTED","INBOUND",
        "gmail-endpoint-message-0001")
    event=envelope({"meeting_event":meeting})
    raw,headers=signed(event,EMAIL_SECRET)

    async def run():
        from noetfield_governance import meeting_event_integration as ingress
        with patch.object(ingress,"ingest_event",new=AsyncMock(return_value={
            "schema":"noetfield.meeting-event.ingest-response.v1",
            "accepted":True,"event_id":event["event_id"],"idempotent_replay":False,
        })) as ingest:
            async with AsyncClient(transport=ASGITransport(app=app),base_url="http://test") as client:
                response=await client.post(
                    "/api/corporate-crm/integrations/meeting-events/webhook",
                    content=raw,headers=headers)
            assert response.status_code==200
            assert response.json()["accepted"] is True
            ingest.assert_awaited_once()
    asyncio.run(run())

