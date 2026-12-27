"""Noetfield-only corporate CRM: privacy, dedupe, evidence and real API contracts."""
from __future__ import annotations

import asyncio
from datetime import timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from noetfield_governance.api import app
from noetfield_governance.corporate_crm import (
    CorporateCRMError, KIND, OFFER, STAGE, ACTIVITY, EVIDENCE_ACTIVITY,
    normalize_account, validate_intake, source_url, date_only, uuid_text,
    validate_meeting_event, validate_meeting_outcome, validate_meeting_transition,
)


def test_corporate_segments_do_not_contain_web3_fieldwork_projects():
    assert "asset_originator" in KIND and "buyer" in KIND
    assert "rwa_technical_sprint" in OFFER and "ai_sales_os_pilot" in OFFER
    assert "SIGNED" in STAGE and "RETAINED" in STAGE
    assert "ARQANT" not in OFFER and "BuildRelay" not in OFFER



def _meeting_event_fixture(kind, *, source="EMAIL", source_status=None, direction=None,
                            meeting_reference="gcal:event:meeting-123",
                            source_event_id="fixture-event-0001",
                            occurred_at="2026-12-27T15:00:00Z",
                            scheduled_for="2026-12-27T16:00:00Z",
                            purpose="", expected_outcome=""):
    defaults={"EMAIL":"SOURCE_REPORTED","LINKEDIN":"SOURCE_REPORTED",
              "OUTBOUNDOS":"OPERATOR_REPORTED","MANUAL":"OPERATOR_REPORTED",
              "GOOGLE_CALENDAR":"PROVIDER_CONFIRMED",
              "GOOGLE_MEET":"INDEPENDENTLY_VERIFIED"}
    return {
        "schema":"noetfield.meeting-event.v1",
        "meeting_reference":meeting_reference,
        "lifecycle_state":kind,
        "source_system":source,
        "source_event_id":source_event_id,
        "source_status":source_status or defaults[source],
        "direction":direction or (
            "PROVIDER" if source in {"GOOGLE_CALENDAR","OUTLOOK_CALENDAR","CALENDLY","GOOGLE_MEET","ZOOM","TEAMS"}
            else "INTERNAL" if source in {"OUTBOUNDOS","MANUAL"}
            else "OUTBOUND" if kind=="MEETING_INVITE_SENT"
            else "INBOUND"
        ),
        "occurred_at":occurred_at,
        "scheduled_for":scheduled_for if kind in {
            "MEETING_INVITE_SENT","MEETING_BOOKED_REPORTED",
            "MEETING_BOOKED_CONFIRMED","MEETING_HELD"
        } else None,
        "purpose":purpose,
        "expected_outcome":expected_outcome,
    }


def _meeting_outcome_fixture():
    return {
        "schema":"noetfield.meeting-outcome.v1",
        "meeting_reference":"gcal:event:meeting-123",
        "attendance_status":"HELD",
        "stated_objective":"Determine whether a defined deployment pilot is worth investigating.",
        "topics":["Deployment environment","Counterparty contribution"],
        "facts":[
            {"statement":"Counterparty stated that two organizations may be available for discovery.",
             "evidence_class":"COUNTERPARTY_STATED",
             "evidence_refs":["notes:meeting:2026-12-27"]}
        ],
        "evidence_refs":["https://docs.noetfield.com/meeting-notes/meeting-123"],
        "decisions":["Investigate the proposed deployment environment before scheduling another call."],
        "unresolved_issues":["Actual decision-maker and deployment authority remain unknown."],
        "counterparty_commitments":[
            {"party":"COUNTERPARTY","commitment":"Send a description of the two candidate organizations.",
             "evidence_refs":["notes:meeting:2026-12-27"]}
        ],
        "founder_decisions":["Do not create a qualified opportunity until the deployment evidence is reviewed."],
        "owners":["Counterparty — provide organization details","Founder OS — assess deployment fit"],
        "next_actions":["Review the provided organization details if received."],
        "stop_conditions":["Stop if no authorized deployment environment exists."],
        "commercial_outcome":"USEFUL_RESEARCH_INSIGHT",
    }


def test_meeting_lifecycle_events_are_distinct_and_evidence_linked():
    expected={
        "MEETING_PROPOSED","MEETING_CLARIFICATION_REQUIRED","MEETING_INVITE_SENT",
        "MEETING_BOOKED_REPORTED","MEETING_BOOKED_CONFIRMED","MEETING_HELD",
        "MEETING_CANCELLED","MEETING_NO_SHOW","MEETING_OUTCOME_CAPTURED",
    }
    assert expected <= ACTIVITY
    assert expected <= EVIDENCE_ACTIVITY
    # Booking/holding are activity states, not CRM deal stages or conversion proof.
    assert "MEETING_BOOKED_REPORTED" not in STAGE
    assert "MEETING_HELD" not in STAGE


def test_structured_meeting_outcome_requires_held_attendance_and_provenance():
    from noetfield_governance.api import CorporateActivityRequest
    outcome=_meeting_outcome_fixture()
    clean=validate_meeting_outcome(outcome)
    assert clean["attendance_status"]=="HELD"
    assert clean["commercial_outcome"]=="USEFUL_RESEARCH_INSIGHT"
    assert clean["facts"][0]["evidence_class"]=="COUNTERPARTY_STATED"
    assert clean["counterparty_commitments"][0]["party"]=="COUNTERPARTY"

    request=CorporateActivityRequest(
        kind="MEETING_OUTCOME_CAPTURED",actor="Founder",
        note="Source-linked meeting outcome assessed.",
        evidence_url="https://docs.noetfield.com/meeting-notes/meeting-123",
        meeting_event=_meeting_event_fixture(
            "MEETING_OUTCOME_CAPTURED",source="MANUAL",
            source_event_id="manual-outcome-event-123",
            occurred_at="2026-12-27T15:40:00Z"),
        meeting_outcome=outcome,
    )
    assert request.kind=="MEETING_OUTCOME_CAPTURED"

    no_show={**outcome,"attendance_status":"NO_SHOW"}
    with pytest.raises(CorporateCRMError,match="MEETING_OUTCOME_REQUIRES_HELD_ATTENDANCE"):
        validate_meeting_outcome(no_show)
    unsupported={**outcome,"commercial_outcome":"PARTNERSHIP_AGREED"}
    with pytest.raises(CorporateCRMError,match="INVALID_MEETING_COMMERCIAL_OUTCOME"):
        validate_meeting_outcome(unsupported)
    no_evidence={**outcome,"evidence_refs":[]}
    with pytest.raises(CorporateCRMError,match="INVALID_MEETING_EVIDENCE_REFS"):
        validate_meeting_outcome(no_evidence)



def test_meeting_source_events_complete_a_verified_lifecycle_without_promoting_reported_activity():
    history=[]

    def append(kind,event):
        clean=validate_meeting_event(event,kind)
        validate_meeting_transition(history,kind,clean)
        history.append({"kind":kind,"meeting_event":clean})
        return clean

    proposed=append("MEETING_PROPOSED",_meeting_event_fixture(
        "MEETING_PROPOSED",source="EMAIL",source_event_id="gmail-thread-001",
        occurred_at="2026-12-27T15:00:00Z"))
    assert proposed["source_status"]=="SOURCE_REPORTED"

    clarification=append("MEETING_CLARIFICATION_REQUIRED",_meeting_event_fixture(
        "MEETING_CLARIFICATION_REQUIRED",source="LINKEDIN",
        source_event_id="linkedin-message-001",
        occurred_at="2026-12-27T15:02:00Z"))
    assert clarification["source_system"]=="LINKEDIN"

    invite=append("MEETING_INVITE_SENT",_meeting_event_fixture(
        "MEETING_INVITE_SENT",source="EMAIL",source_event_id="gmail-message-002",
        occurred_at="2026-12-27T15:05:00Z",
        purpose="Establish whether the partner has a real deployment opportunity.",
        expected_outcome="Resolve deployment authority and identify the next evidence needed."))
    assert invite["purpose"] and invite["expected_outcome"]

    reported=append("MEETING_BOOKED_REPORTED",_meeting_event_fixture(
        "MEETING_BOOKED_REPORTED",source="OUTBOUNDOS",source_event_id="outboundos-meeting-001",
        occurred_at="2026-12-27T15:07:00Z",
        purpose=invite["purpose"],expected_outcome=invite["expected_outcome"]))
    assert reported["source_status"]=="OPERATOR_REPORTED"

    confirmed=append("MEETING_BOOKED_CONFIRMED",_meeting_event_fixture(
        "MEETING_BOOKED_CONFIRMED",source="GOOGLE_CALENDAR",
        source_event_id="calendar-event-001",occurred_at="2026-12-27T15:08:00Z",
        purpose=invite["purpose"],expected_outcome=invite["expected_outcome"]))
    assert confirmed["source_status"]=="PROVIDER_CONFIRMED"

    held=append("MEETING_HELD",_meeting_event_fixture(
        "MEETING_HELD",source="GOOGLE_MEET",source_event_id="meet-attendance-001",
        occurred_at="2026-12-27T15:30:00Z"))
    assert held["source_status"]=="INDEPENDENTLY_VERIFIED"

    outcome_event=validate_meeting_event(_meeting_event_fixture(
        "MEETING_OUTCOME_CAPTURED",source="MANUAL",source_event_id="manual-outcome-001",
        occurred_at="2026-12-27T15:35:00Z"),"MEETING_OUTCOME_CAPTURED")
    validate_meeting_transition(history,"MEETING_OUTCOME_CAPTURED",outcome_event)
    outcome=validate_meeting_outcome(_meeting_outcome_fixture())
    assert outcome["meeting_reference"]==outcome_event["meeting_reference"]
    history.append({"kind":"MEETING_OUTCOME_CAPTURED","meeting_event":outcome_event})

    assert [x["kind"] for x in history]==[
        "MEETING_PROPOSED","MEETING_CLARIFICATION_REQUIRED","MEETING_INVITE_SENT",
        "MEETING_BOOKED_REPORTED","MEETING_BOOKED_CONFIRMED","MEETING_HELD",
        "MEETING_OUTCOME_CAPTURED",
    ]
    assert history[3]["meeting_event"]["source_status"]=="OPERATOR_REPORTED"
    assert history[4]["meeting_event"]["source_status"]=="PROVIDER_CONFIRMED"
    assert history[5]["meeting_event"]["source_status"]=="INDEPENDENTLY_VERIFIED"


def test_outboundos_reported_meeting_can_be_ingested_without_fabricating_invitation():
    event=validate_meeting_event(_meeting_event_fixture(
        "MEETING_BOOKED_REPORTED",source="OUTBOUNDOS",
        meeting_reference="outboundos:meeting-123456",
        source_event_id="outboundos:meeting-123456:MEETING_BOOKED_REPORTED",
        purpose="Resolve a material deployment question.",
        expected_outcome="Decide whether further investigation is justified."),
        "MEETING_BOOKED_REPORTED")
    validate_meeting_transition([],"MEETING_BOOKED_REPORTED",event)
    assert event["direction"]=="INTERNAL"
    assert event["source_status"]=="OPERATOR_REPORTED"
    assert event["lifecycle_state"]=="MEETING_BOOKED_REPORTED"


def test_meeting_lifecycle_rejects_out_of_order_unverified_and_conflicting_events():
    proposed=validate_meeting_event(_meeting_event_fixture(
        "MEETING_PROPOSED",source_event_id="order-proposal-001"),"MEETING_PROPOSED")
    with pytest.raises(CorporateCRMError,match="INVALID_MEETING_TRANSITION"):
        validate_meeting_transition([],"MEETING_HELD",validate_meeting_event(
            _meeting_event_fixture("MEETING_HELD",source="MANUAL",
                                   source_event_id="order-held-001"),"MEETING_HELD"))

    history=[{"kind":"MEETING_PROPOSED","meeting_event":proposed}]
    invite=validate_meeting_event(_meeting_event_fixture(
        "MEETING_INVITE_SENT",source_event_id="order-invite-001",
        occurred_at="2026-12-27T15:05:00Z",
        purpose="Resolve one material question.",
        expected_outcome="Decide whether further research is justified."),
        "MEETING_INVITE_SENT")
    validate_meeting_transition(history,"MEETING_INVITE_SENT",invite)
    earlier=validate_meeting_event(_meeting_event_fixture(
        "MEETING_BOOKED_REPORTED",source="OUTBOUNDOS",source_event_id="order-booking-001",
        occurred_at="2026-12-27T15:04:00Z",purpose=invite["purpose"],
        expected_outcome=invite["expected_outcome"]),"MEETING_BOOKED_REPORTED")
    with pytest.raises(CorporateCRMError,match="MEETING_EVENT_TIME_REGRESSION"):
        validate_meeting_transition(history+[{"kind":"MEETING_INVITE_SENT","meeting_event":invite}],
                                    "MEETING_BOOKED_REPORTED",earlier)

    bad_calendar=_meeting_event_fixture("MEETING_BOOKED_CONFIRMED",source="GOOGLE_CALENDAR",
        source_status="OPERATOR_REPORTED",source_event_id="unverified-calendar-001",
        occurred_at="2026-12-27T15:06:00Z",
        purpose="Resolve one material question.",
        expected_outcome="Decide whether further research is justified.")
    with pytest.raises(CorporateCRMError,match="MEETING_CALENDAR_PROVIDER_RECEIPT_REQUIRED"):
        validate_meeting_event(bad_calendar,"MEETING_BOOKED_CONFIRMED")

    no_purpose=_meeting_event_fixture("MEETING_INVITE_SENT",source_event_id="no-purpose-001",
        purpose="",expected_outcome="")
    with pytest.raises(CorporateCRMError,match="MEETING_PURPOSE_AND_EXPECTED_OUTCOME_REQUIRED"):
        validate_meeting_event(no_purpose,"MEETING_INVITE_SENT")

    naive_time=_meeting_event_fixture("MEETING_PROPOSED",source_event_id="naive-time-001",
        occurred_at="2026-12-27T15:00:00")
    with pytest.raises(CorporateCRMError,match="MEETING_OCCURRED_AT_MUST_BE_TIMEZONE_AWARE"):
        validate_meeting_event(naive_time,"MEETING_PROPOSED")



def test_conflicting_email_and_calendar_times_require_clarification_before_booking():
    from datetime import datetime, timezone
    history=[]
    proposed=validate_meeting_event(_meeting_event_fixture(
        "MEETING_PROPOSED",source="EMAIL",source_event_id="conflict-email-001",
        occurred_at="2026-12-27T15:00:00Z"),"MEETING_PROPOSED")
    validate_meeting_transition(history,"MEETING_PROPOSED",proposed)
    history.append({"kind":"MEETING_PROPOSED","meeting_event":proposed})

    invite=validate_meeting_event(_meeting_event_fixture(
        "MEETING_INVITE_SENT",source="EMAIL",source_event_id="conflict-invite-001",
        occurred_at="2026-12-27T15:02:00Z",scheduled_for="2026-12-28T17:00:00-08:00",
        purpose="Resolve whether a deployment pilot is viable.",
        expected_outcome="Confirm the decision-maker and actual deployment environment."),
        "MEETING_INVITE_SENT")
    validate_meeting_transition(history,"MEETING_INVITE_SENT",invite)
    history.append({"kind":"MEETING_INVITE_SENT","meeting_event":invite})

    calendar_booking=validate_meeting_event(_meeting_event_fixture(
        "MEETING_BOOKED_CONFIRMED",source="GOOGLE_CALENDAR",
        source_event_id="conflict-calendar-001",
        occurred_at="2026-12-27T15:03:00Z",scheduled_for="2026-12-28T18:00:00-08:00",
        purpose=invite["purpose"],expected_outcome=invite["expected_outcome"]),
        "MEETING_BOOKED_CONFIRMED")
    with pytest.raises(CorporateCRMError,match="MEETING_SCHEDULE_CONFLICT"):
        validate_meeting_transition(history,"MEETING_BOOKED_CONFIRMED",calendar_booking)

    clarification=validate_meeting_event(_meeting_event_fixture(
        "MEETING_CLARIFICATION_REQUIRED",source="EMAIL",
        source_event_id="conflict-clarification-001",
        occurred_at="2026-12-27T15:04:00Z"),"MEETING_CLARIFICATION_REQUIRED")
    validate_meeting_transition(history,"MEETING_CLARIFICATION_REQUIRED",clarification)
    history.append({"kind":"MEETING_CLARIFICATION_REQUIRED","meeting_event":clarification})

    corrected_invite=validate_meeting_event(_meeting_event_fixture(
        "MEETING_INVITE_SENT",source="EMAIL",source_event_id="conflict-invite-corrected-001",
        occurred_at="2026-12-27T15:05:00Z",scheduled_for="2026-12-28T18:00:00-08:00",
        purpose=invite["purpose"],expected_outcome=invite["expected_outcome"]),
        "MEETING_INVITE_SENT")
    validate_meeting_transition(history,"MEETING_INVITE_SENT",corrected_invite)
    history.append({"kind":"MEETING_INVITE_SENT","meeting_event":corrected_invite})

    confirmed=validate_meeting_event(_meeting_event_fixture(
        "MEETING_BOOKED_CONFIRMED",source="GOOGLE_CALENDAR",
        source_event_id="conflict-calendar-corrected-001",
        occurred_at="2026-12-27T15:06:00Z",scheduled_for="2026-12-29T02:00:00Z",
        purpose=invite["purpose"],expected_outcome=invite["expected_outcome"]),
        "MEETING_BOOKED_CONFIRMED")
    validate_meeting_transition(history,"MEETING_BOOKED_CONFIRMED",confirmed)
    assert datetime.fromisoformat(confirmed["scheduled_for"]).astimezone(timezone.utc).isoformat()=="2026-12-29T02:00:00+00:00"





def test_conflicting_email_and_calendar_times_require_clarification_before_booking():
    from datetime import datetime, timezone
    history=[]
    proposed=validate_meeting_event(_meeting_event_fixture(
        "MEETING_PROPOSED",source="EMAIL",source_event_id="conflict-email-001",
        occurred_at="2026-12-27T15:00:00Z"),"MEETING_PROPOSED")
    validate_meeting_transition(history,"MEETING_PROPOSED",proposed)
    history.append({"kind":"MEETING_PROPOSED","meeting_event":proposed})

    invite=validate_meeting_event(_meeting_event_fixture(
        "MEETING_INVITE_SENT",source="EMAIL",source_event_id="conflict-invite-001",
        occurred_at="2026-12-27T15:02:00Z",scheduled_for="2026-12-28T17:00:00-08:00",
        purpose="Resolve whether a deployment pilot is viable.",
        expected_outcome="Confirm the decision-maker and actual deployment environment."),
        "MEETING_INVITE_SENT")
    validate_meeting_transition(history,"MEETING_INVITE_SENT",invite)
    history.append({"kind":"MEETING_INVITE_SENT","meeting_event":invite})

    conflicting_calendar=validate_meeting_event(_meeting_event_fixture(
        "MEETING_BOOKED_CONFIRMED",source="GOOGLE_CALENDAR",
        source_event_id="conflict-calendar-001",
        occurred_at="2026-12-27T15:03:00Z",scheduled_for="2026-12-28T18:00:00-08:00",
        purpose=invite["purpose"],expected_outcome=invite["expected_outcome"]),
        "MEETING_BOOKED_CONFIRMED")
    with pytest.raises(CorporateCRMError,match="MEETING_SCHEDULE_CONFLICT"):
        validate_meeting_transition(history,"MEETING_BOOKED_CONFIRMED",conflicting_calendar)

    clarification=validate_meeting_event(_meeting_event_fixture(
        "MEETING_CLARIFICATION_REQUIRED",source="EMAIL",
        source_event_id="conflict-clarification-001",
        occurred_at="2026-12-27T15:04:00Z"),"MEETING_CLARIFICATION_REQUIRED")
    validate_meeting_transition(history,"MEETING_CLARIFICATION_REQUIRED",clarification)
    history.append({"kind":"MEETING_CLARIFICATION_REQUIRED","meeting_event":clarification})

    corrected_invite=validate_meeting_event(_meeting_event_fixture(
        "MEETING_INVITE_SENT",source="EMAIL",source_event_id="conflict-invite-corrected-001",
        occurred_at="2026-12-27T15:05:00Z",scheduled_for="2026-12-28T18:00:00-08:00",
        purpose=invite["purpose"],expected_outcome=invite["expected_outcome"]),
        "MEETING_INVITE_SENT")
    validate_meeting_transition(history,"MEETING_INVITE_SENT",corrected_invite)
    history.append({"kind":"MEETING_INVITE_SENT","meeting_event":corrected_invite})

    confirmed=validate_meeting_event(_meeting_event_fixture(
        "MEETING_BOOKED_CONFIRMED",source="GOOGLE_CALENDAR",
        source_event_id="conflict-calendar-corrected-001",
        occurred_at="2026-12-27T15:06:00Z",scheduled_for="2026-12-29T02:00:00Z",
        purpose=invite["purpose"],expected_outcome=invite["expected_outcome"]),
        "MEETING_BOOKED_CONFIRMED")
    validate_meeting_transition(history,"MEETING_BOOKED_CONFIRMED",confirmed)
    assert datetime.fromisoformat(confirmed["scheduled_for"]).astimezone(timezone.utc).isoformat()=="2026-12-29T02:00:00+00:00"



def test_operator_activity_cannot_self_assert_calendar_or_attendance_verification():
    from noetfield_governance.corporate_crm import activity_create
    calendar_event=_meeting_event_fixture(
        "MEETING_BOOKED_CONFIRMED",source="GOOGLE_CALENDAR",
        source_event_id="operator-faked-calendar-001",
        occurred_at="2026-12-27T15:00:00Z",
        purpose="Confirm a material deployment question.",
        expected_outcome="Identify the authorized deployment decision-maker.")
    with pytest.raises(CorporateCRMError,match="MEETING_PROVIDER_RECEIPT_NOT_VERIFIED_BY_TRUSTED_ADAPTER"):
        asyncio.run(activity_create(
            object(),deal_id="5a8a3e45-7a1d-4f5b-a5d8-22aa7aef4123",
            kind="MEETING_BOOKED_CONFIRMED",actor="Operator",
            note="Caller supplied provider claim without verified receipt.",
            evidence_url="https://evidence.noetfield.net/operator-faked-calendar-001",
            meeting_event=calendar_event))

    from noetfield_governance.api import CorporateActivityRequest
    with pytest.raises(Exception):
        CorporateActivityRequest(
            kind="MEETING_BOOKED_CONFIRMED",actor="Operator",
            note="Cannot supply internal verification flag.",
            evidence_url="https://evidence.noetfield.net/operator-faked-calendar-001",
            meeting_event=calendar_event,provider_receipt_validated=True)

def test_meeting_source_adapters_write_idempotent_crm_lifecycle_and_gate_outcome():
    from contextlib import asynccontextmanager
    from datetime import datetime, timezone
    from noetfield_governance import corporate_crm as crm

    class FakeDB:
        def __init__(self):
            self.rows=[]
            self.closed=False
        @asynccontextmanager
        async def transaction(self):
            yield self
        async def fetchval(self,query,*args):
            if "SELECT decision_data->>'decision'" in query:
                return getattr(self,"relationship_decision",None)
            if "corp_crm_deals" in query:
                return 1
            raise AssertionError(query)
        async def fetch(self,query,*args):
            if "corp_crm_activities" in query:
                deal_id=args[0]
                return [{"kind":r["kind"],"decision_data":r["decision_data"]}
                        for r in self.rows if r["deal_id"]==deal_id]
            raise AssertionError(query)
        async def fetchrow(self,query,*args):
            if "WHERE external_event_id=$1" in query:
                return next((r for r in self.rows if r["external_event_id"]==args[0]),None)
            if "INSERT INTO noetfield.corp_crm_activities" in query:
                (activity_id,deal_id,kind,actor,note,evidence_url,source_status,
                 external_event_id,raw_json)=args
                row={"id":activity_id,"deal_id":deal_id,"kind":kind,"actor":actor,
                     "note":note,"evidence_url":evidence_url,"source_status":source_status,
                     "external_event_id":external_event_id,"decision_data":json.loads(raw_json),
                     "created_at":datetime.now(timezone.utc)}
                self.rows.append(row)
                return row
            raise AssertionError(query)
        async def close(self): self.closed=True

    db=FakeDB()
    async def connect(_url): return db
    deal_id="5a8a3e45-7a1d-4f5b-a5d8-22aa7aef4123"

    async def record(kind,event,*,note="Source event ingested.",outcome=None,target_deal=deal_id):
        return await crm.activity_create(
            object(),deal_id=target_deal,kind=kind,actor="E2E test adapter",
            note=note,evidence_url="https://evidence.noetfield.net/"+event["source_event_id"],
            meeting_event=event,meeting_outcome=outcome,
            provider_receipt_validated=event["source_system"] in {
                "GOOGLE_CALENDAR","OUTLOOK_CALENDAR","CALENDLY","GOOGLE_MEET","ZOOM","TEAMS"
            })

    timeline=[
        ("MEETING_PROPOSED",_meeting_event_fixture(
            "MEETING_PROPOSED",source="EMAIL",source_event_id="gmail-source-msg-0001",
            occurred_at="2026-12-27T15:00:00Z")),
        ("MEETING_CLARIFICATION_REQUIRED",_meeting_event_fixture(
            "MEETING_CLARIFICATION_REQUIRED",source="LINKEDIN",
            source_event_id="linkedin-source-msg-0001",
            occurred_at="2026-12-27T15:02:00Z")),
        ("MEETING_INVITE_SENT",_meeting_event_fixture(
            "MEETING_INVITE_SENT",source="EMAIL",source_event_id="gmail-source-msg-0002",
            occurred_at="2026-12-27T15:05:00Z",
            purpose="Establish whether a deployment opportunity exists.",
            expected_outcome="Resolve deployment authority and next evidence needed.")),
        ("MEETING_BOOKED_REPORTED",_meeting_event_fixture(
            "MEETING_BOOKED_REPORTED",source="OUTBOUNDOS",
            source_event_id="outboundos-meeting-0001",occurred_at="2026-12-27T15:07:00Z",
            purpose="Establish whether a deployment opportunity exists.",
            expected_outcome="Resolve deployment authority and next evidence needed.")),
        ("MEETING_BOOKED_CONFIRMED",_meeting_event_fixture(
            "MEETING_BOOKED_CONFIRMED",source="GOOGLE_CALENDAR",
            source_event_id="calendar-event-confirmed-001",occurred_at="2026-12-27T15:08:00Z",
            purpose="Establish whether a deployment opportunity exists.",
            expected_outcome="Resolve deployment authority and next evidence needed.")),
        ("MEETING_HELD",_meeting_event_fixture(
            "MEETING_HELD",source="GOOGLE_MEET",
            source_event_id="meet-attendance-receipt-001",
            occurred_at="2026-12-27T15:30:00Z")),
    ]

    with patch.object(crm.asyncpg,"connect",side_effect=connect), \
         patch.object(crm,"_database_url",return_value="postgresql://isolated-test"), \
         patch.object(crm,"schema",new=AsyncMock()):
        for kind,event in timeline:
            result=asyncio.run(record(kind,event))
            assert result["idempotent_replay"] is False

        # Exact provider replay is harmless; changed payload with the same native event id conflicts.
        replay=asyncio.run(record(timeline[2][0],timeline[2][1]))
        assert replay["idempotent_replay"] is True
        assert len(db.rows)==len(timeline)
        with pytest.raises(CorporateCRMError,match="MEETING_EVENT_REPLAY_CONFLICT"):
            asyncio.run(record(timeline[2][0],timeline[2][1],note="Altered replay"))
        assert len(db.rows)==len(timeline)
        with pytest.raises(CorporateCRMError,match="MEETING_EVENT_REPLAY_CONFLICT"):
            asyncio.run(record(timeline[2][0],timeline[2][1],
                target_deal="7b8a3e45-7a1d-4f5b-a5d8-22aa7aef4123"))
        assert len(db.rows)==len(timeline)

        db.relationship_decision="DO_NOT_REENGAGE"
        inbound_after_terminal=_meeting_event_fixture(
            "MEETING_PROPOSED",source="LINKEDIN",
            source_event_id="terminal-inbound-observed-001",
            occurred_at="2026-12-27T15:32:00Z")
        recorded_inbound=asyncio.run(record("MEETING_PROPOSED",inbound_after_terminal))
        assert recorded_inbound["idempotent_replay"] is False
        blocked_outbound=_meeting_event_fixture(
            "MEETING_INVITE_SENT",source="EMAIL",
            source_event_id="terminal-outbound-invite-001",
            occurred_at="2026-12-27T15:33:00Z",
            purpose="Attempt to re-open a closed relationship.",
            expected_outcome="This event must be blocked.")
        with pytest.raises(CorporateCRMError,match="TERMINAL_RELATIONSHIP_BLOCKS_OUTBOUND_MEETING"):
            asyncio.run(record("MEETING_INVITE_SENT",blocked_outbound))
        db.relationship_decision=None

        outcome_event=_meeting_event_fixture(
            "MEETING_OUTCOME_CAPTURED",source="MANUAL",
            source_event_id="founder-outcome-record-001",
            occurred_at="2026-12-27T15:35:00Z")
        outcome=asyncio.run(record(
            "MEETING_OUTCOME_CAPTURED",outcome_event,outcome=_meeting_outcome_fixture()))
        assert outcome["idempotent_replay"] is False
        assert outcome["source_status"]=="OPERATOR_REPORTED"
        outcome_replay=asyncio.run(record(
            "MEETING_OUTCOME_CAPTURED",outcome_event,outcome=_meeting_outcome_fixture()))
        assert outcome_replay["idempotent_replay"] is True
        assert len(db.rows)==len(timeline)+1

        # No matching MEETING_HELD event exists for a second meeting reference.
        premature={**outcome_event,"meeting_reference":"gcal:event:another-meeting-456",
                    "source_event_id":"founder-premature-outcome-001"}
        with pytest.raises(CorporateCRMError,match="INVALID_MEETING_TRANSITION"):
            crm.validate_meeting_transition([], "MEETING_OUTCOME_CAPTURED",
                crm.validate_meeting_event(premature,"MEETING_OUTCOME_CAPTURED"))
    assert db.closed is True


def test_meeting_purpose_scenarios_generic_linkedin_exploratory_obligation_and_outcomes():
    def apply(history,kind,event):
        clean=validate_meeting_event(event,kind)
        validate_meeting_transition(history,kind,clean)
        history.append({"kind":kind,"meeting_event":clean})
        return clean

    # A — A generic invitation requires clarification before an invitation is sent.
    history_a=[]
    proposed_a=apply(history_a,"MEETING_PROPOSED",_meeting_event_fixture(
        "MEETING_PROPOSED",source="EMAIL",meeting_reference="meeting:scenario-a",
        source_event_id="scenario-a-generic-001"))
    apply(history_a,"MEETING_CLARIFICATION_REQUIRED",_meeting_event_fixture(
        "MEETING_CLARIFICATION_REQUIRED",source="EMAIL",meeting_reference="meeting:scenario-a",
        source_event_id="scenario-a-clarify-001",occurred_at="2026-12-27T15:02:00Z"))
    purposeless_invite=_meeting_event_fixture(
        "MEETING_INVITE_SENT",source="EMAIL",direction="OUTBOUND",
        meeting_reference="meeting:scenario-a",source_event_id="scenario-a-premature-001",
        occurred_at="2026-12-27T15:03:00Z",purpose="",expected_outcome="")
    with pytest.raises(CorporateCRMError,match="MEETING_PURPOSE_AND_EXPECTED_OUTCOME_REQUIRED"):
        validate_meeting_event(purposeless_invite,"MEETING_INVITE_SENT")

    # B — Siroos/SiroOS remains LinkedIn-originated; no Gmail substitution.
    linkedin=validate_meeting_event(_meeting_event_fixture(
        "MEETING_PROPOSED",source="LINKEDIN",meeting_reference="meeting:siroos-linkedin",
        source_event_id="linkedin-siroos-message-001",
        occurred_at="2026-12-27T15:04:00Z"),"MEETING_PROPOSED")
    assert linkedin["source_system"]=="LINKEDIN"
    assert linkedin["source_status"]=="SOURCE_REPORTED"
    assert linkedin["source_event_id"]=="linkedin-siroos-message-001"

    # C — A material exploratory conversation is allowed without a signed-deal prerequisite.
    history_c=[]
    proposed_c=apply(history_c,"MEETING_PROPOSED",_meeting_event_fixture(
        "MEETING_PROPOSED",source="EMAIL",meeting_reference="meeting:scenario-c",
        source_event_id="scenario-c-proposal-001"))
    exploratory=apply(history_c,"MEETING_INVITE_SENT",_meeting_event_fixture(
        "MEETING_INVITE_SENT",source="EMAIL",meeting_reference="meeting:scenario-c",
        source_event_id="scenario-c-invite-001",occurred_at="2026-12-27T15:05:00Z",
        purpose="Resolve whether the parties share a material deployment opportunity.",
        expected_outcome="Identify one concrete unknown and decide whether further work is justified."))
    assert exploratory["purpose"] and exploratory["expected_outcome"]
    assert "signed_deal" not in exploratory

    # D — A calendar provider confirms booking; independently verified attendance establishes held.
    booked=apply(history_c,"MEETING_BOOKED_CONFIRMED",_meeting_event_fixture(
        "MEETING_BOOKED_CONFIRMED",source="GOOGLE_CALENDAR",meeting_reference="meeting:scenario-c",
        source_event_id="scenario-c-calendar-001",occurred_at="2026-12-27T15:07:00Z",
        purpose=exploratory["purpose"],expected_outcome=exploratory["expected_outcome"]))
    assert booked["source_status"]=="PROVIDER_CONFIRMED"
    held=apply(history_c,"MEETING_HELD",_meeting_event_fixture(
        "MEETING_HELD",source="GOOGLE_MEET",meeting_reference="meeting:scenario-c",
        source_event_id="scenario-c-attendance-001",occurred_at="2026-12-27T15:30:00Z"))
    assert held["source_status"]=="INDEPENDENTLY_VERIFIED"

    # E — Mandatory contractual/operational meetings remain permitted without a commercial qualification.
    history_e=[]
    apply(history_e,"MEETING_PROPOSED",_meeting_event_fixture(
        "MEETING_PROPOSED",source="EMAIL",meeting_reference="meeting:scenario-e",
        source_event_id="scenario-e-proposal-001"))
    obligation=apply(history_e,"MEETING_INVITE_SENT",_meeting_event_fixture(
        "MEETING_INVITE_SENT",source="EMAIL",meeting_reference="meeting:scenario-e",
        source_event_id="scenario-e-invite-001",occurred_at="2026-12-27T15:06:00Z",
        purpose="Complete the existing contractual service review.",
        expected_outcome="Resolve the contractual delivery checklist and outstanding risks."))
    assert "contractual" in obligation["purpose"].lower()

    # G — A booked meeting without attendance evidence cannot produce a meeting outcome.
    booked_only=history_c[:-1]
    early=validate_meeting_event(_meeting_event_fixture(
        "MEETING_OUTCOME_CAPTURED",source="MANUAL",meeting_reference="meeting:scenario-c",
        source_event_id="scenario-g-early-outcome-001",
        occurred_at="2026-12-27T15:20:00Z"),"MEETING_OUTCOME_CAPTURED")
    with pytest.raises(CorporateCRMError,match="INVALID_MEETING_TRANSITION"):
        validate_meeting_transition(booked_only,"MEETING_OUTCOME_CAPTURED",early)

    # H — No meaningful result is a valid source-linked outcome; no follow-up is forced.
    no_result={
        **_meeting_outcome_fixture(),
        "commercial_outcome":"NO_MEANINGFUL_OUTCOME",
        "decisions":[],
        "counterparty_commitments":[],
        "founder_decisions":["Do not spend more time without new evidence."],
        "owners":[],
        "next_actions":[],
        "stop_conditions":["Reopen only on a new material counterparty event."],
    }
    assert validate_meeting_outcome(no_result)["commercial_outcome"]=="NO_MEANINGFUL_OUTCOME"

    # I — A useful research insight is not automatically a qualified opportunity or revenue.
    useful=validate_meeting_outcome(_meeting_outcome_fixture())
    assert useful["commercial_outcome"]=="USEFUL_RESEARCH_INSIGHT"
    assert useful["commercial_outcome"] not in {
        "QUALIFIED_BUSINESS_OPPORTUNITY","COMMERCIAL_PROPOSAL_REQUESTED"
    }

def test_deduplicate_organization_case_and_whitespace():
    assert normalize_account("  Acme   Capital  ") == "acme capital"
    assert normalize_account("ACME Capital") == "acme capital"
    with pytest.raises(CorporateCRMError,match="INVALID_ACCOUNT_NAME"):
        normalize_account("  ")


def test_validates_https_source_and_next_action_dates():
    assert source_url("https://acme.example.org/about")=="https://acme.example.org/about"
    assert date_only("2026-12-01").isoformat()=="2026-12-01"
    assert uuid_text(str(uuid4()),"ACCOUNT_ID")
    for bad in ("http://acme.example.org","javascript:alert(1)","https://admin:pass@acme.example.org"):
        with pytest.raises(CorporateCRMError):
            source_url(bad)
    with pytest.raises(CorporateCRMError,match="INVALID_NEXT_DATE"):
        date_only("tomorrow")


def fake_intake(*,initiative="",kind="lead",vector="onchain-project",
                email="buyer@company.org",rid="RID-BUYER-12345"):
    return {"request_id":rid,"contact_email":email,"vector":vector,
            "metadata":{"initiative":initiative,"intake_kind":kind}}


def test_rejects_foreign_venture_and_synthetic_customer_imports():
    for initiative in ("signalforge","buildrelay","trustfield","portfolio"):
        with pytest.raises(CorporateCRMError,match="CROSS_VENTURE_IMPORT"):
            validate_intake(fake_intake(initiative=initiative))
    for record in (fake_intake(kind="test"), fake_intake(email="e2e@noetfield.com"),
                   fake_intake(rid="RID-E2E-123456")):
        with pytest.raises(CorporateCRMError,match="SYNTHETIC"):
            validate_intake(record)
    with pytest.raises(CorporateCRMError,match="NON_CORPORATE_SOURCE"):
        validate_intake(fake_intake(vector="fieldwork-outreach"))
    with pytest.raises(CorporateCRMError,match="SOURCE_INTAKE_NOT_FOUND"):
        validate_intake(None)
    validate_intake(fake_intake())
    validate_intake(fake_intake(initiative="noetfield",vector="external-opportunities"))


def test_api_does_not_expose_private_account_people_or_deals_unauthenticated():
    async def run():
        async with AsyncClient(transport=ASGITransport(app=app),base_url="http://test") as client:
            board=await client.get("/api/corporate-crm/board")
            assert board.status_code in (403,503)
            account=await client.post("/api/corporate-crm/accounts",json={
                "name":"Sensitive Commercial Buyer","owner":"Sales owner",
                "kind":"buyer","sector":"financial_services",
            })
            assert account.status_code in (403,503)
            new=await client.post("/api/corporate-crm/import-intake",json={
                "intake_id":"INT-ABCDEF123456","offer":"rwa_technical_sprint",
                "owner":"Revenue owner","next_action":"Qualify mandate",
            })
            assert new.status_code in (403,503)
    asyncio.run(run())


def test_authenticated_board_and_source_import_are_real_operations_not_fixtures():
    async def run():
        fixture={"schema":"noetfield.corporate-crm.v1",
                 "scope":"NOETFIELD_CORPORATE_ONLY",
                 "accounts":[],"people":[],"deals":[],"total_deals":0,
                 "metrics":{"open":0,"due":0,"paid_verified_by_currency_minor":{}},
                 "fieldwork_contact_data_included":False}
        imported={"imported_from":"INT-ABCDEF123456",
                  "account":{"id":str(uuid4()),"name":"Acme Capital"},
                  "deal":{"id":str(uuid4()),"stage":"NEW"},"outreach_sent":False}
        with patch("noetfield_governance.api._require_connect_desk_operator",return_value=None),patch(
            "noetfield_governance.corporate_crm.dashboard",new_callable=AsyncMock,return_value=fixture
        ) as board_call,patch(
            "noetfield_governance.corporate_crm.import_intake",
            new_callable=AsyncMock,return_value=imported
        ) as import_call:
            async with AsyncClient(transport=ASGITransport(app=app),base_url="http://test") as client:
                board=await client.get("/api/corporate-crm/board")
                lead=await client.post("/api/corporate-crm/import-intake",json={
                    "intake_id":"INT-ABCDEF123456","offer":"rwa_technical_sprint",
                    "owner":"Revenue owner","next_action":"Review asset mandate",
                    "currency":"usd",
                })
        assert board.status_code==200 and board.json()["fieldwork_contact_data_included"] is False
        assert lead.status_code==200 and lead.json()["outreach_sent"] is False
        assert board_call.await_count==1
        assert import_call.await_args.kwargs["intake_id"]=="INT-ABCDEF123456"
    asyncio.run(run())


def test_corporate_workspace_is_private_noindex_shell_only():
    async def run():
        async with AsyncClient(transport=ASGITransport(app=app),base_url="http://test") as client:
            response=await client.get("/api/corporate-crm/app")
        assert response.status_code==200
        assert "noindex" in response.headers["x-robots-tag"]
        assert "no-store" in response.headers["cache-control"]
        body=response.text
        assert "Corporate CRM" in body
        assert "api/opportunities/desk/session" in body
        assert "api/corporate-crm/board" in body
        assert "Fieldwork's Web3 network" in body
        assert "SYNTHETIC LEAD" not in body
        assert "PRIVATE_CONTACTS" not in body
    asyncio.run(run())


def test_auto_import_only_noetfield_inbound_not_portfolio_web3():
    from noetfield_governance.corporate_crm import inbound_offer
    def record(vector,meta,**kwargs):
        return SimpleNamespace(vector=vector,metadata=meta,
                    request_id=kwargs.get("rid","RID-CUSTOMER-123456"),
                    contact_email=kwargs.get("email","real@buyer.example.org"))
    rwa=record("onchain-project",{"form_id":"nfCapitalIntake"})
    assert inbound_offer(rwa)==("rwa_technical_sprint","usd",95000)
    token=record("onchain-project",{"form_id":"nfTokenLaunchIntake","page":"/token-launch/","initiative":"noetfield"})
    assert inbound_offer(token)==("token_launch_engineering","usd",0)

    crm=record("external-opportunities",{"form_id":"nfConnectWizard",
                          "initiative":"noetfield","category":"business"})
    assert inbound_offer(crm)==("business_automation","cad",0)
    partner=record("external-opportunities",{"form_id":"nfConnectWizard",
                          "initiative":"noetfield","category":"partnership"})
    assert inbound_offer(partner)==("strategic_partnership","cad",0)
    for invalid in (
        record("external-opportunities",{"form_id":"nfConnectWizard",
                       "initiative":"buildrelay","category":"business"}),
        record("external-opportunities",{"form_id":"nfConnectWizard",
                       "initiative":"portfolio","category":"business"}),
        record("onchain-project",{"form_id":"nfCapitalIntake","intake_kind":"test"}),
        record("web-intake",{"form_id":"nfCapitalIntake"}),
        record("onchain-project",{"form_id":"nfTokenLaunchIntake","page":"/fake-token/"}),
        record("onchain-project",{"form_id":"nfTokenLaunchIntake","page":"/token-launch/","initiative":"buildrelay"}),
        record("onchain-project",{"form_id":"nfTokenLaunchIntake","page":"/token-launch/","intake_kind":"test"}),

        record("external-opportunities",{"form_id":"nfConnectWizard",
                       "initiative":"noetfield","category":"people"}),
        record("onchain-project",{"form_id":"nfCapitalIntake"},email="e2e@noetfield.com"),
    ):
        assert inbound_offer(invalid) is None


def test_token_clinic_is_qualified_as_noetfield_commercial_intake_without_fictitious_price():
    from noetfield_governance.corporate_crm import inbound_offer
    from types import SimpleNamespace
    accepted=SimpleNamespace(vector="onchain-project",
        metadata={"form_id":"nfTokenLaunchIntake","page":"/token-launch/","initiative":"noetfield",
                  "topic":"business-tokenization","target_context":"chain=undecided"},
        request_id="RID-REAL-CLINIC123",contact_email="hello@legit-company.org")
    assert inbound_offer(accepted)==("token_launch_engineering","usd",0)
    assert "token_launch_engineering" in OFFER
    for blocked in (
        SimpleNamespace(vector="web-intake",metadata=accepted.metadata,
            request_id=accepted.request_id,contact_email=accepted.contact_email),
        SimpleNamespace(vector="onchain-project",metadata={**accepted.metadata,"initiative":"cairn"},
            request_id=accepted.request_id,contact_email=accepted.contact_email),
        SimpleNamespace(vector="onchain-project",metadata={**accepted.metadata,"intake_kind":"test"},
            request_id=accepted.request_id,contact_email=accepted.contact_email),
    ):
        assert inbound_offer(blocked) is None


def test_auto_import_uses_canonical_intake_and_produces_no_outreach():
    from noetfield_governance.corporate_crm import auto_import_inbound
    record=SimpleNamespace(intake_id="INT-ABCDEF123456",vector="onchain-project",
            metadata={"form_id":"nfCapitalIntake"},request_id="RID-REAL-123456",
            contact_email="buyer@realcompany.org")
    imported={"imported_from":"INT-ABCDEF123456","deal":{"id":str(uuid4())}}
    async def run():
        with patch("noetfield_governance.corporate_crm.import_intake",
                   new_callable=AsyncMock,return_value=imported) as worker:
            result=await auto_import_inbound(object(),record)
            assert result["imported"] and result["outreach_sent"] is False
            assert result["payment_verified"] is False
            assert worker.await_args.kwargs["intake_id"]=="INT-ABCDEF123456"
            assert worker.await_args.kwargs["offer"]=="rwa_technical_sprint"
    asyncio.run(run())


def test_commercial_step_private_and_cookie_session_guarded():
    async def run():
        deal_id=str(uuid4())
        payload={"action":"scope","expected_revision":1,
                 "scope_ref":"SOW-RWA-2026-001",
                 "acceptance_evidence":"https://docs.noetfield.com/signed/sow-001"}
        async with AsyncClient(transport=ASGITransport(app=app),base_url="http://test") as client:
            denied=await client.post("/api/corporate-crm/deals/"+deal_id+"/commercial",json=payload)
        assert denied.status_code in (403,503)
        with patch("noetfield_governance.api._require_connect_desk_operator",return_value=None),patch(
            "noetfield_governance.corporate_crm.commercial_step",
            new_callable=AsyncMock,return_value={
                "intake_id":"INT-ABCDEF123456","stage":"SCOPE_ACCEPTED",
                "revision":2,"approved_checkout_url":"https://buy.stripe.com/approved",
            }
        ) as operation:
            async with AsyncClient(transport=ASGITransport(app=app),base_url="http://test") as client:
                authorized=await client.post("/api/corporate-crm/deals/"+deal_id+"/commercial",json=payload)
            assert authorized.status_code==200
            assert authorized.json()["stage"]=="SCOPE_ACCEPTED"
            assert operation.await_args.kwargs["deal_id"]==deal_id
            assert operation.await_args.kwargs["expected_revision"]==1
    asyncio.run(run())


def test_crm_source_guard_rejects_placeholder_website_and_has_identity_validation():
    for address in ("https://localhost/admin","https://127.0.0.1/internal","https://example.com/stub"):
        with pytest.raises(CorporateCRMError):
            source_url(address)
    from inspect import getsource
    from noetfield_governance.corporate_crm import deal_create
    source=getsource(deal_create)
    assert "SOURCE_ACCOUNT_MISMATCH" in source
    assert "SOURCE_CONTACT_MISMATCH" in source


def test_corporate_crm_console_has_source_based_paid_flow_not_fake_cash():
    from pathlib import Path
    path=Path(__file__).resolve().parents[2]/"services/governance/noetfield_governance/private_corporate_crm.html"
    html=path.read_text(encoding="utf-8")
    assert 'id="commercial-step"' in html
    assert "/api/corporate-crm/deals/" in html
    assert "Record verified commercial step" in html
    assert "Approved-scope Stripe payment link" in html
    assert "No automatic outreach or billing" in html
    assert 'id="remember" checked>' in html
    assert 'id="operator" name="password" type="password" autocomplete="current-password"' in html
    assert 'autocomplete="off"' not in html
    assert 'id="password-manager-hint"' in html
    assert 'id="google-signin"' in html


def test_corporate_readiness_is_operator_only_and_never_claims_fake_data():
    async def run():
        async with AsyncClient(transport=ASGITransport(app=app),base_url="http://test") as client:
            denied=await client.get("/api/corporate-crm/health")
        assert denied.status_code in (403,503)
        with patch("noetfield_governance.api._require_connect_desk_operator",return_value=None):
            async with AsyncClient(transport=ASGITransport(app=app),base_url="http://test") as client:
                response=await client.get("/api/corporate-crm/health")
        assert response.status_code==200
        assert response.json()["workspace"]=="NOETFIELD_CORPORATE_ONLY"
        assert response.json()["fieldwork_data_shared"] is False
        assert isinstance(response.json()["database_ready"],bool)
        assert "accounts" not in response.text and "email" not in response.text
    asyncio.run(run())


def test_corporate_bootstrap_disabled_in_tests_never_connects_to_database(monkeypatch):
    from noetfield_governance.api import _bootstrap_corporate_crm
    monkeypatch.delenv("NOETFIELD_CORPORATE_CRM_BOOTSTRAP_ENABLED",raising=False)
    with patch("asyncpg.connect",new_callable=AsyncMock) as connection:
        asyncio.run(_bootstrap_corporate_crm())
        assert not connection.await_count
        assert app.state.corporate_crm_ready is False


def test_clinic_inbound_is_corporate_and_unpriced():
    from noetfield_governance.corporate_crm import inbound_offer
    from types import SimpleNamespace
    import json
    meta={"form_id":"nfClinicIntake","page":"/clinic/contact/","topic":"cybersecurity"}
    def record(metadata, vector="contact", email="buyer@realcompany.org"):
        return SimpleNamespace(metadata=metadata,vector=vector,request_id="RID-CUSTOMER-CLINIC",contact_email=email)
    assert inbound_offer(record(meta)) == ("clinic_technology_assessment","cad",0)
    assert inbound_offer(record(json.dumps(meta))) == ("clinic_technology_assessment","cad",0)
    assert "clinic_technology_assessment" in OFFER
    for blocked in (record({**meta,"initiative":"cairn"}),record({**meta,"page":"/contact/"}),
                    record({**meta,"intake_kind":"test"}),record(meta,"onchain-project"),
                    record(meta,email="e2e@noetfield.com"),record("invalid")):
        assert inbound_offer(blocked) is None


def test_engineering_inbound_and_attribution_preserve_native_offer_identity():
    from noetfield_governance.corporate_crm import inbound_offer, engineering_attribution
    from types import SimpleNamespace
    base = {"form_id": "engineering-form", "page": "/engineering/", "category": "commercial-client"}
    def record(meta, vector="web-intake", email="buyer@realcompany.org"):
        return SimpleNamespace(metadata=meta, vector=vector, request_id="RID-CUSTOMER-ENGINEERING", contact_email=email)
    agent = {**base, "engineering_offer":"agent-ready-api", "engineering_practice":"agent-enablement"}
    cyber = {**base, "engineering_offer":"custom", "engineering_practice":"security-engineering"}
    assert inbound_offer(record(agent)) == ("engineering_services", "usd", 0)
    assert inbound_offer(record(cyber)) == ("engineering_services", "usd", 0)
    assert engineering_attribution("web-intake", agent) == ("agent-enablement","agent-enablement","agent-ready-api")
    assert engineering_attribution("web-intake", cyber) == ("cybersecurity","security-engineering","custom")
    assert engineering_attribution("web-intake", {**base, "engineering_offer":"custom", "engineering_practice":"project-rescue"}) == ("project-rescue","project-rescue","custom")
    assert engineering_attribution("web-intake", {**base, "engineering_offer":"custom", "engineering_practice":"migration-modernization"}) == ("migration-modernization","migration-modernization","custom")
    assert engineering_attribution("web-intake", {**base, "engineering_offer":"white-label-sprint", "engineering_practice":"white-label-delivery"}) == ("white-label-delivery","white-label-delivery","white-label-sprint")
    assert engineering_attribution("web-intake", {**base, "engineering_offer":"inference-tune", "engineering_practice":"infrastructure-cost"}) == ("infrastructure-cost","infrastructure-cost","inference-tune")
    assert engineering_attribution("web-intake",{**agent,"engineering_stream":"cybersecurity"})[0] == "agent-enablement"
    assert engineering_attribution("web-intake",{**base,"engineering_offer":"injected","engineering_stream":"cybersecurity"}) == ("","","")
    assert engineering_attribution("contact",{"page":"/clinic/contact/","form_id":"nfClinicIntake","topic":"mcp-security-sprint"}) == ("cybersecurity","security-engineering","mcp-security-sprint")
    for blocked in (record({**agent,"initiative":"buildrelay"}),record({**agent,"intake_kind":"test"}),record(agent,"onchain-project"),record(agent,email="e2e@noetfield.com"),record({**agent,"page":"/wrong/"})):
        assert inbound_offer(blocked) is None


def test_engineering_deal_write_binds_attribution_to_canonical_intake():
    from noetfield_governance.corporate_crm import deal_create
    from unittest.mock import AsyncMock
    from uuid import uuid4
    account = uuid4()
    db = AsyncMock()
    source = {"request_id":"RID-CUSTOMER-ENGINEERING","contact_email":"buyer@realcompany.org",
              "organization":"Acme Engineering","vector":"web-intake",
              "metadata":{"form_id":"engineering-form","page":"/engineering/","engineering_offer":"agent-ready-api","engineering_practice":"agent-enablement"}}
    deal = {"id":uuid4(),"engineering_stream":"agent-enablement","engineering_practice":"agent-enablement","engineering_offer":"agent-ready-api"}
    db.fetchrow.side_effect = [{"id":account,"normalized_name":"acme engineering"},source,deal]
    result = asyncio.run(deal_create(object(),account_id=str(account),offer="engineering_services",
        owner="Noetfield Revenue",next_action="Qualify scope",currency="usd",source_intake_id="INT-ABCDEF123456",_db=db))
    insert = db.fetchrow.await_args.args
    assert "engineering_stream,engineering_practice,engineering_offer" in insert[0]
    assert insert[-3:] == ("agent-enablement","agent-enablement","agent-ready-api")
    assert result["engineering_offer"] == "agent-ready-api"
    assert result["engineering_stream"] == "agent-enablement"


def test_relationship_decision_evidence_and_founder_alignment():
    from noetfield_governance.relationship_decision import validate_decision
    base={"relationship_kind":"PROJECT_TEAM","mission":"ISC","decision":"QUALIFY",
          "reason_codes":["CONDITIONAL_WILLINGNESS"],"reason":"Post-award availability",
          "next_action":"Review scope","expected_decision_id":None}
    result=validate_decision(base)
    assert result["criteria"]["credentials"]=="UNKNOWN"
    assert result["decision"]=="QUALIFY"
    with pytest.raises(ValueError,match="FOUNDER_ALIGNMENT_EXCLUSION_REQUIRED"):
        validate_decision({**base,"reason_codes":["PREAWARD_PAID_OFFER"]})
    exclusion=validate_decision({**base,"decision":"DO_NOT_REENGAGE","reason_codes":["PREAWARD_PAID_OFFER"]})
    assert exclusion["decision"]=="DO_NOT_REENGAGE"
    with pytest.raises(ValueError,match="FOUNDER_REVERSAL"):
        validate_decision({**base,"expected_decision_id":"old"}, {**exclusion,"id":"old"})
    with pytest.raises(ValueError,match="STALE"):
        validate_decision(base,{**exclusion,"id":"old"})
    assert validate_decision({**base,"relationship_kind":"SUPPLIER","reason_codes":["RETAINER_REQUEST"]})["decision"]=="QUALIFY"
    with pytest.raises(ValueError,match="INVALID_REASON"):
        validate_decision({**base,"reason":""})
    with pytest.raises(ValueError,match="INVALID_DECISION_CRITERIA"):
        validate_decision({**base,"criteria":{"credentials":True}})


def test_observed_criterion_requires_individual_reason_and_evidence():
    from noetfield_governance.relationship_decision import validate_decision
    base={"relationship_kind":"PROJECT_TEAM","mission":"ISC","decision":"QUALIFY",
          "reason_codes":["CONDITIONAL_WILLINGNESS"],"reason":"Post-award availability",
          "next_action":"Review scope","criteria":{"award_contingent":"YES"}}
    with pytest.raises(ValueError,match="OBSERVED_CRITERION"):
        validate_decision(base)
    data={**base,"criterion_details":{"award_contingent":{"reason":"Conditional written statement","evidence_url":"https://example.org/evidence"}}}
    assert validate_decision(data)["criterion_details"]["award_contingent"]["reason"]=="Conditional written statement"
    with pytest.raises(ValueError,match="INVALID_CRITERION_EVIDENCE_URL"):
        validate_decision({**base,"criterion_details":{"award_contingent":{"reason":"Statement","evidence_url":"javascript:alert(1)"}}})


def test_relationship_decisions_do_not_requeue_closed_outreach():
    from noetfield_governance.corporate_revenue_ops import build_revenue_plan
    board={"deals":[{"id":"closed","stage":"NEW","currency":"usd","estimated_minor":2000,
        "relationship_decision":{"decision":"DO_NOT_REENGAGE"}},
        {"id":"active","stage":"NEW","currency":"usd","estimated_minor":3000}]}
    result=build_revenue_plan(board,as_of="2026-12-04")
    assert [x["deal_id"] for x in result["actions"]]==["active"]
    assert result["forecast_estimated_minor_sample"]["USD"]==3000


def test_single_fee_mention_is_scoped_founder_signal():
    from noetfield_governance.relationship_decision import validate_decision
    base={"relationship_kind":"STRATEGIC_PARTNER","mission":"Founder recruitment",
          "decision":"QUALIFY","reason_codes":["FEE_MENTION"],
          "reason":"One mention of a fee, without a demand or condition",
          "next_action":"Review disposition","expected_decision_id":None,
          "criteria":{"fee_mentioned":"YES"},
          "criterion_details":{"fee_mentioned":{"reason":"One fee mention","evidence_url":"https://example.org/evidence"}}}
    with pytest.raises(ValueError,match="FOUNDER_ALIGNMENT_EXCLUSION_REQUIRED"):
        validate_decision(base)
    with pytest.raises(ValueError,match="FOUNDER_ALIGNMENT_EXCLUSION_REQUIRED"):
        validate_decision({**base,"reason_codes":["OTHER"]})
    assert validate_decision({**base,"decision":"DO_NOT_REENGAGE"})["criteria"]["fee_mentioned"]=="YES"
    assert validate_decision({**base,"relationship_kind":"SUPPLIER"})["decision"]=="QUALIFY"


def test_relationship_economics_classification_needs_evidence_and_never_implies_cash():
    from noetfield_governance.relationship_decision import validate_decision
    base={"relationship_kind":"BUYER","mission":"AEGIS","decision":"CONTINUE",
          "reason_codes":["STRATEGIC_FIT"],"reason":"Relevant customer",
          "next_action":"Qualify scope"}
    assert validate_decision(base)["economics"]["kind"]=="UNKNOWN"
    with pytest.raises(ValueError,match="ECONOMIC_CLASSIFICATION_NEEDS_EVIDENCE"):
        validate_decision({**base,"economics":{"kind":"INCOMING_REVENUE"}})
    terms={"kind":"INCOMING_REVENUE","amount_basis":"QUOTE","reason":"Proposed paid pilot",
           "evidence_url":"https://example.org/offer"}
    assert validate_decision({**base,"economics":terms})["economics"]==terms
    with pytest.raises(ValueError,match="INVALID_ECONOMIC_EVIDENCE_URL"):
        validate_decision({**base,"economics":{**terms,"evidence_url":"javascript:alert(1)"}})


def test_revenue_queue_separates_cost_award_capital_and_internal_reversal():
    from noetfield_governance.corporate_revenue_ops import build_revenue_plan
    def row(id,kind,amount,rel,decision="CONTINUE",paid=None):
        return {"id":id,"stage":"NEW","currency":"usd","estimated_minor":amount,
                "next_action":"Old action","payment":{"status":paid},
                "relationship_decision":{"decision":decision,"relationship_kind":rel,
                    "next_action":"Latest decision action","reason":"Observed scope",
                    "economics":{"kind":kind}}}
    board={"deals":[row("buyer","INCOMING_REVENUE",350000,"BUYER"),
        row("award","INCOMING_AWARD",154200000,"CONSORTIUM"),
        row("cost","OUTGOING_COST",8000000,"PROJECT_TEAM"),
        row("capital","INCOMING_CAPITAL",2000000,"INVESTOR"),
        row("closed","INCOMING_REVENUE",90000,"BUYER","DO_NOT_REENGAGE","REVERSED")]}
    result=build_revenue_plan(board,as_of="2026-12-04")
    assert result["forecast_estimated_minor_sample"]["USD"]==350000
    assert result["economic_estimate_breakdown_minor_sample"]["OUTGOING_COST"]["USD"]==8000000
    assert result["economic_estimate_breakdown_minor_sample"]["INCOMING_AWARD"]["USD"]==154200000
    assert result["matched_paid_checkouts_minor_all"]["USD"]==0
    tasks={item["deal_id"]:item for item in result["actions"]}
    assert tasks["buyer"]["next_action"]=="Latest decision action"
    assert tasks["cost"]["draft"] is None
    assert tasks["closed"]["draft"] is None and tasks["closed"]["priority"]=="CRITICAL"


def test_mailbox_import_requires_exact_scope_and_founder_evidence():
    from noetfield_governance.corporate_agent_readback import validate_mailbox_item
    base={"message_id":"1a243c297da29c8d","direction":"SENT","organization":"Synthetic Lab",
        "contact_name":"Lab Team","contact_email":"lab@research.example.org",
        "source_url":"https://research.example.org/contact","relationship_kind":"PROJECT_TEAM",
        "reason":"Source-backed possible scope","next_action":"Review response","decision":"QUALIFY",
        "reason_codes":["EVIDENCE_NEEDED"],"decision_source":""}
    assert validate_mailbox_item(base)["contact_email"]=="lab@research.example.org"
    with pytest.raises(ValueError,match="EXCLUSION_NEEDS_INBOUND"):
        validate_mailbox_item({**base,"decision":"DO_NOT_REENGAGE"})
    with pytest.raises(ValueError,match="FOUNDER_DECISION_SOURCE"):
        validate_mailbox_item({**base,"direction":"INBOUND","decision":"DO_NOT_REENGAGE"})
    assert validate_mailbox_item({**base,"direction":"INBOUND","decision":"DO_NOT_REENGAGE",
        "reason_codes":["FOUNDER_DIRECTION"],"decision_source":"https://github.com/Noetfield-Systems/sina_founder_os/issues/607#issuecomment-123"})["decision"]=="DO_NOT_REENGAGE"
    with pytest.raises(ValueError,match="INVALID_GMAIL_MESSAGE_ID"):
        validate_mailbox_item({**base,"message_id":"invented"})


def test_mailbox_observation_checks_exact_provider_id_and_envelope():
    from noetfield_governance.corporate_agent_readback import observe_mailbox_item
    from email.message import EmailMessage
    from unittest.mock import MagicMock, patch
    mid="1a243c297da29c8d"
    item={"message_id":mid,"direction":"SENT","contact_email":"lab@research.example.org","decision":"QUALIFY"}
    message=EmailMessage()
    message["From"]="operations@noetfield.com"
    message["To"]="lab@research.example.org"
    message["Subject"]="Research collaboration"
    message["Message-ID"]="<synthetic@noetfield.com>"
    message.set_content("https://aegis.noetfield.com/")
    mailbox=MagicMock()
    mailbox.__enter__.return_value=mailbox
    mailbox.select.return_value=("OK",[])
    number=str(int(mid,16)).encode()
    mailbox.uid.side_effect=[("OK",[b"7"]),("OK",[(b"7 (X-GM-MSGID "+number+b" BODY[] {100}",message.as_bytes())])]
    with patch("imaplib.IMAP4_SSL",return_value=mailbox):
        proof=observe_mailbox_item("operations@noetfield.com","fixture-password",item)
    assert proof["message_id"]=="<synthetic@noetfield.com>"
    assert proof["sent_mailbox_observed_day_vancouver"] is None
    assert len(proof["mime_sha256"])==64
    mailbox.uid.side_effect=[("OK",[b"7"]),("OK",[(b'7 (X-GM-MSGID '+number+b' INTERNALDATE "05-Dec-2026 01:10:00 +0000" BODY[] {100}',message.as_bytes())])]
    with patch("imaplib.IMAP4_SSL",return_value=mailbox):
        dated=observe_mailbox_item("operations@noetfield.com","fixture-password",item)
    assert dated["sent_mailbox_observed_day_vancouver"]=="2026-12-04"
    assert mailbox.select.call_args.kwargs["readonly"] is True
    mailbox.uid.side_effect=[("OK",[b"7"]),("OK",[(b"7 (X-GM-MSGID 1 BODY[] {100}",message.as_bytes())])]
    with patch("imaplib.IMAP4_SSL",return_value=mailbox),pytest.raises(ValueError,match="GMAIL_ID_READBACK_MISMATCH"):
        observe_mailbox_item("operations@noetfield.com","fixture-password",item)
    message.replace_header("To","someone@research.example.org")
    mailbox.uid.side_effect=[("OK",[b"7"]),("OK",[(b"7 (X-GM-MSGID "+number+b" BODY[] {100}",message.as_bytes())])]
    with patch("imaplib.IMAP4_SSL",return_value=mailbox),pytest.raises(ValueError,match="GMAIL_SENT_ENVELOPE_MISMATCH"):
        observe_mailbox_item("operations@noetfield.com","fixture-password",item)


def test_channel_and_consortium_commercial_economics_do_not_trigger_recruitment_exclusion():
    from noetfield_governance.relationship_decision import validate_decision
    base={"relationship_kind":"CHANNEL","mission":"Client funded delivery","decision":"CONTINUE",
        "reason_codes":["FEE_MENTION"],"reason":"Commercial revenue share proposal","next_action":"Verify payer"}
    for role in ("CHANNEL","CONSORTIUM","BUYER","SUPPLIER"):
        assert validate_decision({**base,"relationship_kind":role})["decision"]=="CONTINUE"
    for role in ("CHANNEL","CONSORTIUM"):
        data={**base,"relationship_kind":role,"criteria":{"strategic_recruitment":"YES"},
            "criterion_details":{"strategic_recruitment":{"reason":"Actual team recruitment","evidence_url":"https://example.org/evidence"}}}
        with pytest.raises(ValueError,match="FOUNDER_ALIGNMENT_EXCLUSION_REQUIRED"):
            validate_decision(data)
        assert validate_decision({**data,"decision":"DO_NOT_REENGAGE"})["decision"]=="DO_NOT_REENGAGE"


def test_capacity_archive_is_distinct_from_founder_exclusion():
    from noetfield_governance.corporate_agent_readback import validate_mailbox_item
    mid="1a243c297da29c8d"
    receipt="https://mail.google.com/mail/u/?authuser=operations%40noetfield.com#all/"+mid
    base={"message_id":mid,"direction":"INBOUND","organization":"Synthetic Lab",
        "contact_name":"Lab Team","contact_email":"lab@research.example.org",
        "source_url":receipt,"relationship_kind":"PROJECT_TEAM",
        "reason":"Declined because of capacity","next_action":"No active followup",
        "decision":"ARCHIVE","reason_codes":["CAPACITY_UNAVAILABLE"],"decision_source":receipt}
    assert validate_mailbox_item(base)["decision"]=="ARCHIVE"
    with pytest.raises(ValueError,match="CAPACITY_DISPOSITION_EVIDENCE"):
        validate_mailbox_item({**base,"decision_source":""})
    with pytest.raises(ValueError,match="EXCLUSION_NEEDS_INBOUND"):
        validate_mailbox_item({**base,"direction":"SENT"})


@pytest.mark.parametrize("prior",["ARCHIVE","EXCLUDE_PROJECT","DO_NOT_REENGAGE","STOP_ADDRESS"])
def test_terminal_relationship_cannot_be_reopened_by_stale_agent(prior):
    from noetfield_governance.relationship_decision import validate_decision
    previous={"id":"decision-1","decision":prior}
    data={"relationship_kind":"PROJECT_TEAM","mission":"original scoped recruitment",
          "decision":"QUALIFY","reason_codes":["EVIDENCE_NEEDED"],"reason":"Stale candidate recommendation",
          "next_action":"Contact again","expected_decision_id":"decision-1"}
    with pytest.raises(ValueError,match="FOUNDER_REVERSAL_REQUIRES_SEPARATE_AUTHORITY"):
        validate_decision(data,previous)
    assert validate_decision({**data,"decision":prior},previous)["decision"]==prior


def test_terminal_disposition_installer_is_idempotent():
    import asyncio
    from unittest.mock import AsyncMock, MagicMock
    from noetfield_governance.crm_terminal_disposition import ensure_terminal_disposition, INSTALL_SQL
    db=MagicMock()
    db.fetchval=AsyncMock(side_effect=[0,0,2])
    db.execute=AsyncMock()
    transaction=AsyncMock()
    db.transaction.return_value=transaction
    asyncio.run(ensure_terminal_disposition(db))
    asyncio.run(ensure_terminal_disposition(db))
    assert db.transaction.call_count==1
    assert db.execute.await_count==2
    assert db.execute.await_args_list[-1].args[0]==INSTALL_SQL


def test_linked_historical_archive_preserves_prior_terminal_decision():
    from noetfield_governance.corporate_agent_readback import mailbox_decision_append
    for prior in ("ARCHIVE","DO_NOT_REENGAGE","EXCLUDE_PROJECT","STOP_ADDRESS"):
        assert not mailbox_decision_append({"decision":prior},"ARCHIVE")
        assert not mailbox_decision_append({"decision":prior},"QUALIFY")
    assert mailbox_decision_append({"decision":"QUALIFY"},"ARCHIVE")
    assert mailbox_decision_append({"decision":"ARCHIVE"},"DO_NOT_REENGAGE")
    assert not mailbox_decision_append({"decision":"STOP_ADDRESS"},"EXCLUDE_PROJECT")


def test_m01_mailbox_scope_validation_and_exact_subject():
    from noetfield_governance.corporate_agent_readback import validate_mailbox_item, observe_mailbox_item
    from email.message import EmailMessage
    from unittest.mock import MagicMock, patch
    base={"message_id":"1a2542df18a01e29","direction":"SENT","organization":"Synthetic Buyer",
        "contact_name":"Delivery team","contact_email":"buyer@example.org","source_url":"https://example.org/contact",
        "relationship_kind":"BUYER","reason":"Qualification inquiry only","next_action":"Review reply",
        "decision":"QUALIFY","reason_codes":["EVIDENCE_NEEDED"],"decision_source":"",
        "mission":"M01/#628","expected_subject":"Corporate engineering package"}
    assert validate_mailbox_item(base)["mission"]=="M01/#628"
    with pytest.raises(ValueError,match="INVALID_MAILBOX_MISSION"):
        validate_mailbox_item({**base,"mission":"Unrelated venture"})
    with pytest.raises(ValueError,match="M01_COMMERCIAL_RELATIONSHIP_REQUIRED"):
        validate_mailbox_item({**base,"relationship_kind":"PROJECT_TEAM"})
    message=EmailMessage()
    message["From"]="operations@noetfield.com"
    message["To"]=base["contact_email"]
    message["Subject"]=base["expected_subject"]
    message["Message-ID"]="<m01-fixture@noetfield.com>"
    message.set_content("Noetfield Systems Inc.\nhttps://noetfield.com/engineering/")
    mailbox=MagicMock()
    mailbox.__enter__.return_value=mailbox
    mailbox.select.return_value=("OK",[])
    number=str(int(base["message_id"],16)).encode()
    def observe(item):
        mailbox.uid.side_effect=[("OK",[b"7"]),("OK",[(b"7 (X-GM-MSGID "+number+b" BODY[] {100}",message.as_bytes())])]
        with patch("imaplib.IMAP4_SSL",return_value=mailbox):
            return observe_mailbox_item("operations@noetfield.com","fixture-password",item)
    assert observe(base)["subject"]==base["expected_subject"]
    with pytest.raises(ValueError,match="M01_EXACT_SUBJECT_MISMATCH"):
        observe({**base,"expected_subject":"Different message"})
    message.set_content("https://aegis.noetfield.com/")
    with pytest.raises(ValueError,match="M01_CORPORATE_SCOPE_MISMATCH"):
        observe(base)
