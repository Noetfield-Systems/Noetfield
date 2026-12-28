from __future__ import annotations

import hashlib
import hmac
import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch


SECRET = "dtd-test-webhook-secret-that-is-long-enough-32-bytes"
ORIGIN = "https://demand-to-deal.pages.dev"


def event_payload(lead_type="diagnostic_request"):
    initial = "discovery_requested" if lead_type == "discovery_call" else "diagnostic_requested"
    return {
        "schema": "demand-to-deal.crm-event",
        "schema_version": "1.1.0",
        "id": "c4d5d4c8-4a28-42a2-9f90-5cf3e89f4f10",
        "event_id": "c4d5d4c8-4a28-42a2-9f90-5cf3e89f4f10",
        "idempotency_key": "c4d5d4c8-4a28-42a2-9f90-5cf3e89f4f10",
        "event": "lead.created",
        "event_type": "lead.created",
        "source_system": "demand-to-deal",
        "occurred_at": "2026-12-24T12:00:00Z",
        "lead": {
            "id": "c4d5d4c8-4a28-42a2-9f90-5cf3e89f4f10",
            "lead_type": lead_type,
            "name": "Alex Morgan",
            "email": "alex@example.org",
            "company": "Example Systems",
            "website": "https://example.org",
            "industry": "B2B technology / SaaS",
            "priority": "Improve pipeline",
            "crm": "HubSpot",
            "opportunity_volume": "10-25",
            "budget": "C$5,000–10,000",
            "goal": "Improve qualified pipeline and follow-up",
            "page": "/b2b-tech.html",
            "status": "new",
        },
        "pipeline": {
            "pipeline_key": "dtd_revenue_pipeline_v1",
            "initial_stage": initial,
        },
        "attribution": {
            "model": "session_first_last_non_direct_v1",
            "first_touch": {"utm_source": "partner", "utm_campaign": "founder-intro"},
            "last_non_direct_touch": {"utm_source": "linkedin", "utm_campaign": "q1-growth"},
        },
        "consent": {
            "granted": True,
            "purpose": "review_and_respond_to_business_inquiry",
            "marketing_opt_in": False,
            "consent_at": "2026-12-24T12:00:00Z",
            "privacy_version": "2026-12-24-v7",
        },
        "notification": {"action_required": True, "priority": "high"},
        "callbacks": {"stage_update_url": ORIGIN + "/api/crm/stage"},
    }


def signed_request(event, timestamp=None, secret=SECRET):
    raw = json.dumps(event, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    stamp = str(timestamp if timestamp is not None else int(time.time()))
    signature = hmac.new(secret.encode(), stamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
    headers = {
        "x-dtd-event": "lead.created",
        "x-dtd-version": "1.1.0",
        "x-dtd-timestamp": stamp,
        "x-dtd-signature": "sha256=" + signature,
        "x-dtd-event-id": event["event_id"],
        "idempotency-key": event["idempotency_key"],
    }
    return raw, headers


def test_signed_event_is_verified_and_lead_identity_is_pinned(monkeypatch):
    from noetfield_governance.demand_to_deal_integration import verify_envelope
    monkeypatch.setenv("DEMAND_TO_DEAL_WEBHOOK_SECRET", SECRET)
    event = event_payload()
    raw, headers = signed_request(event)
    verified, payload_hash = verify_envelope(raw, headers)
    assert verified["id"] == event["id"]
    assert verified["lead"]["email"] == "alex@example.org"
    assert len(payload_hash) == 64


def test_invalid_signature_expired_timestamp_and_marketing_consent_are_rejected(monkeypatch):
    import pytest
    from noetfield_governance.demand_to_deal_integration import (
        verify_envelope, DemandToDealIntegrationError,
    )
    monkeypatch.setenv("DEMAND_TO_DEAL_WEBHOOK_SECRET", SECRET)
    event = event_payload()
    raw, headers = signed_request(event)
    with pytest.raises(DemandToDealIntegrationError, match="INVALID_SIGNATURE"):
        verify_envelope(raw, {**headers, "x-dtd-signature": "sha256=" + "0" * 64})
    expired_raw, expired_headers = signed_request(event, timestamp=int(time.time()) - 600)
    with pytest.raises(DemandToDealIntegrationError, match="EXPIRED_SIGNATURE"):
        verify_envelope(expired_raw, expired_headers)
    event["consent"]["marketing_opt_in"] = True
    changed_raw, changed_headers = signed_request(event)
    with pytest.raises(DemandToDealIntegrationError, match="INVALID_INQUIRY_CONSENT"):
        verify_envelope(changed_raw, changed_headers)


def test_callback_url_must_match_configured_dtd_origin(monkeypatch):
    import pytest
    from noetfield_governance.demand_to_deal_integration import (
        verify_envelope, DemandToDealIntegrationError,
    )
    monkeypatch.setenv("DEMAND_TO_DEAL_WEBHOOK_SECRET", SECRET)
    event = event_payload()
    event["callbacks"]["stage_update_url"] = "https://attacker.example/collect"
    raw, headers = signed_request(event)
    with pytest.raises(DemandToDealIntegrationError, match="INVALID_DTD_STAGE_CALLBACK"):
        verify_envelope(raw, headers)


class Transaction:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class FakeDB:
    def __init__(self, existing=None):
        self.existing = existing
        self.executed = []
        self.closed = False

    def transaction(self):
        return Transaction()

    async def execute(self, sql, *args):
        self.executed.append((sql, args))
        return "OK"

    async def fetchrow(self, sql, *args):
        return self.existing

    async def fetchval(self, sql, *args):
        # Existence checks for DDL: report missing so creation is exercised.
        return False

    async def close(self):
        self.closed = True


def test_ingest_writes_native_account_person_deal_once_and_notifies_internal_owner(monkeypatch):
    import asyncio
    from noetfield_governance import demand_to_deal_integration as adapter

    monkeypatch.setenv("DEMAND_TO_DEAL_WEBHOOK_SECRET", SECRET)
    monkeypatch.setenv("DEMAND_TO_DEAL_CRM_OWNER", "Named DTD Revenue Owner")
    db = FakeDB()
    update_db = FakeDB()
    settings = SimpleNamespace(intake_email_notify_enabled=False)
    event = event_payload("discovery_call")
    raw, headers = signed_request(event)
    account = {"id": "00000000-0000-0000-0000-000000000001", "name": "Example Systems"}
    person = {"id": "00000000-0000-0000-0000-000000000002"}
    deal = {"id": "00000000-0000-0000-0000-000000000003", "stage": "NEW"}

    async def run():
        with (
            patch("noetfield_governance.corporate_crm._database_url", return_value="postgres://test"),
            patch.object(adapter, "crm_schema", new=AsyncMock()),
            patch.object(adapter, "account_create", new=AsyncMock(return_value=account)) as create_account,
            patch.object(adapter, "person_create", new=AsyncMock(return_value=person)) as create_person,
            patch.object(adapter, "deal_create", new=AsyncMock(return_value=deal)) as create_deal,
            patch.object(adapter, "_send_ops_notification", return_value=("not_configured", "")) as send_notice,
            patch("asyncpg.connect", new=AsyncMock(side_effect=[db, update_db])),
        ):
            result = await adapter.ingest_event(settings, raw, headers)
            assert result["duplicate"] is False
            assert result["initial_stage"] == "NEW"
            assert result["notification_status"] == "not_configured"
            assert result["customer_message_sent"] is False
            assert result["payment_created"] is False
            assert create_account.await_args.kwargs["_db"] is db
            assert create_account.await_args.kwargs["owner"] == "Named DTD Revenue Owner"
            assert create_person.await_args.kwargs["consent_marketing"] is False
            assert create_deal.await_args.kwargs["owner"] == "Named DTD Revenue Owner"
            assert create_deal.await_args.kwargs["estimated_minor"] == 0
            assert create_deal.await_args.kwargs["source_channel"] == "demand-to-deal"
            assert send_notice.call_count == 1
            assert db.closed and update_db.closed
    asyncio.run(run())


def test_duplicate_event_returns_existing_native_records_without_creating_a_second_deal(monkeypatch):
    import asyncio
    from noetfield_governance import demand_to_deal_integration as adapter

    monkeypatch.setenv("DEMAND_TO_DEAL_WEBHOOK_SECRET", SECRET)
    event = event_payload()
    raw, headers = signed_request(event)
    payload_hash = hashlib.sha256(raw).hexdigest()
    existing = {
        "event_id": event["id"], "payload_sha256": payload_hash,
        "account_id": "00000000-0000-0000-0000-000000000001",
        "person_id": "00000000-0000-0000-0000-000000000002",
        "deal_id": "00000000-0000-0000-0000-000000000003",
        "notification_status": "provider_accepted", "notification_message_id": "email_123",
    }
    db = FakeDB(existing=existing)
    settings = SimpleNamespace(intake_email_notify_enabled=False)

    async def run():
        with (
            patch("noetfield_governance.corporate_crm._database_url", return_value="postgres://test"),
            patch.object(adapter, "crm_schema", new=AsyncMock()),
            patch.object(adapter, "account_create", new=AsyncMock()) as create_account,
            patch.object(adapter, "person_create", new=AsyncMock()) as create_person,
            patch.object(adapter, "deal_create", new=AsyncMock()) as create_deal,
            patch.object(adapter, "_send_ops_notification") as send_notice,
            patch("asyncpg.connect", new=AsyncMock(return_value=db)),
        ):
            result = await adapter.ingest_event(settings, raw, headers)
            assert result["duplicate"] is True
            assert result["deal_id"] == existing["deal_id"]
            assert result["notification_status"] == "provider_accepted"
            create_account.assert_not_awaited()
            create_person.assert_not_awaited()
            create_deal.assert_not_awaited()
            send_notice.assert_not_called()
    asyncio.run(run())



def test_demand_to_deal_summary_is_operator_only_aggregate_and_never_exposes_contact_pii():
    import asyncio
    from httpx import AsyncClient, ASGITransport
    from noetfield_governance.api import app
    async def run():
        fixture={
            "schema":"noetfield.corporate-crm.demand-to-deal-summary.v1",
            "source_system":"demand-to-deal",
            "window_days":90,
            "metrics":{"inquiries":3,"accounts":2,"contacts":3,"deals":3,
                       "internal_notifications_provider_accepted":2,
                       "internal_notification_failures":1,
                       "stage_callbacks_delivered":1,"stage_callback_failures":0},
            "by_stage":[{"stage":"NEW","deals":3,"estimated_pipeline_minor":0,"currency":"cad"}],
            "by_offer":[{"offer":"revenue_system_diagnostic","deals":2}],
            "notification_states":[{"notification_status":"provider_accepted","events":2}],
            "callback_states":[{"callback_status":"delivered","events":1}],
            "data_quality":{"revenue_claims":"NOT_INFERRED_FROM_INQUIRY_OR_ESTIMATED_PIPELINE",
                            "estimated_amounts":"ZERO_UNTIL_A_HUMAN_UPDATES_THE_DEAL",
                            "customer_pii_included":False,
                            "source_of_truth":"NOETFIELD_CORPORATE_CRM"},
        }
        with patch("noetfield_governance.api._require_connect_desk_operator",return_value=None),patch(
            "noetfield_governance.corporate_crm.demand_to_deal_summary",
            new_callable=AsyncMock,return_value=fixture
        ) as summary_call:
            async with AsyncClient(transport=ASGITransport(app=app),base_url="http://test") as client:
                response=await client.get("/api/corporate-crm/integrations/demand-to-deal/summary?days=90")
            assert response.status_code==200
            result=response.json()
            assert result["metrics"]["inquiries"]==3
            assert result["by_stage"][0]["stage"]=="NEW"
            assert result["data_quality"]["customer_pii_included"] is False
            assert "email" not in str(result).lower()
            summary_call.assert_awaited_once()
            assert summary_call.await_args.kwargs["days"]==90
    asyncio.run(run())


def test_native_crm_dtd_summary_rejects_unsupported_reporting_windows():
    import asyncio
    import pytest
    from noetfield_governance.corporate_crm import CorporateCRMError, demand_to_deal_summary
    async def run():
        with pytest.raises(CorporateCRMError,match="INVALID_REPORTING_WINDOW"):
            await demand_to_deal_summary(SimpleNamespace(),days=13)
    asyncio.run(run())


def test_demand_to_deal_summary_route_requires_the_private_operator_session():
    import asyncio
    from httpx import AsyncClient, ASGITransport
    from noetfield_governance.api import app
    async def run():
        async with AsyncClient(transport=ASGITransport(app=app),base_url="http://test") as client:
            response=await client.get("/api/corporate-crm/integrations/demand-to-deal/summary?days=90")
            assert response.status_code in (401,403,503)
    asyncio.run(run())


def test_webhook_requires_expected_signed_event_headers(monkeypatch):
    import pytest
    from noetfield_governance.demand_to_deal_integration import verify_envelope, DemandToDealIntegrationError
    monkeypatch.setenv("DEMAND_TO_DEAL_WEBHOOK_SECRET", SECRET)
    event=event_payload()
    raw,headers=signed_request(event)
    with pytest.raises(DemandToDealIntegrationError,match="UNSUPPORTED_WEBHOOK_HEADERS"):
        verify_envelope(raw,{**headers,"x-dtd-version":"9.9.9"})


def test_unsafe_website_urls_are_not_persisted_on_the_native_account():
    from noetfield_governance.demand_to_deal_integration import _safe_website
    assert _safe_website("http://example.org") == ""
    assert _safe_website("https://user:password@example.org") == ""
    assert _safe_website("javascript:alert(1)") == ""
    assert _safe_website("https://example.org/about?utm_source=private#team") == "https://example.org/about"


def test_private_or_local_website_addresses_are_dropped_not_allowed_as_account_links():
    from noetfield_governance.demand_to_deal_integration import _safe_website
    assert _safe_website("https://127.0.0.1/admin") == ""
    assert _safe_website("https://192.168.1.5") == ""
    assert _safe_website("https://localhost") == ""
    assert _safe_website("https://service.internal") == ""
