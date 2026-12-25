"""Signed, idempotent intake from the DEMAND TO DEAL website into the native Noetfield Corporate CRM.

This adapter does not create a parallel CRM, send customer marketing, create contracts,
or record payments. Corporate CRM remains the system of record.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from noetfield_governance.corporate_crm import (
    account_create, person_create, deal_create, schema as crm_schema,
)

SOURCE = "demand-to-deal"
EVENT_SCHEMA = "demand-to-deal.crm-event"
EVENT_VERSION = "1.1.0"
MAX_BODY = 32_768
SIGNATURE_WINDOW_SECONDS = 300
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
STAGE_MAP = {
    "NEW": "new_inquiry",
    "QUALIFYING": "triage",
    "SCOPE_SENT": "diagnostic_proposed",
    "SIGNED": "diagnostic_won",
    "RETAINED": "operating_partnership",
    "LOST": "closed_lost",
}


class DemandToDealIntegrationError(ValueError):
    def __init__(self, code: str, status_code: int = 422):
        super().__init__(code)
        self.status_code = status_code


def _clean(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return "".join(ch for ch in value.strip() if ch >= " " and ch != "\x7f")[:limit]


def _constant_equal(left: str, right: str) -> bool:
    return len(left) == len(right) and hmac.compare_digest(left, right)


def _origin() -> str:
    raw = os.getenv("DEMAND_TO_DEAL_PUBLIC_ORIGIN", "https://demand-to-deal.pages.dev").strip().rstrip("/")
    parsed = urllib.parse.urlsplit(raw)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
            or parsed.path or parsed.query or parsed.fragment):
        raise DemandToDealIntegrationError("INVALID_DTD_PUBLIC_ORIGIN", 503)
    return raw


def _validate_callback(value: Any) -> str:
    expected = _origin() + "/api/crm/stage"
    if not isinstance(value, str) or value != expected:
        raise DemandToDealIntegrationError("INVALID_DTD_STAGE_CALLBACK")
    return expected


def _safe_website(value: Any) -> str:
    candidate = _clean(value, 300)
    if not candidate:
        return ""
    try:
        parsed = urllib.parse.urlsplit(candidate)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
                or any(ch.isspace() for ch in candidate)):
            return ""
        hostname = parsed.hostname.rstrip(".").lower()
        if hostname in {"localhost", "example.com"} or hostname.endswith((".localhost", ".local", ".internal")):
            return ""
        try:
            address = ipaddress.ip_address(hostname)
            if not address.is_global:
                return ""
        except ValueError:
            pass
        # Drop tracking query strings before storing a website on a corporate account.
        return urllib.parse.urlunsplit(("https", parsed.netloc, parsed.path, "", ""))
    except ValueError:
        return ""


def verify_envelope(raw: bytes, headers: Any) -> tuple[dict[str, Any], str]:
    if not raw or len(raw) > MAX_BODY:
        raise DemandToDealIntegrationError("INVALID_BODY_SIZE", 413)
    secret = os.getenv("DEMAND_TO_DEAL_WEBHOOK_SECRET", "")
    if len(secret) < 32:
        raise DemandToDealIntegrationError("DTD_WEBHOOK_NOT_CONFIGURED", 503)
    timestamp = str(headers.get("x-dtd-timestamp", "")).strip()
    signature = str(headers.get("x-dtd-signature", "")).strip().lower()
    event_id = str(headers.get("x-dtd-event-id", "")).strip()
    idempotency = str(headers.get("idempotency-key", "")).strip()
    header_event = str(headers.get("x-dtd-event", "")).strip()
    header_version = str(headers.get("x-dtd-version", "")).strip()
    if header_event != "lead.created" or header_version != EVENT_VERSION:
        raise DemandToDealIntegrationError("UNSUPPORTED_WEBHOOK_HEADERS", 422)
    if not re.fullmatch(r"\d{10}", timestamp) or not re.fullmatch(r"sha256=[a-f0-9]{64}", signature):
        raise DemandToDealIntegrationError("INVALID_SIGNATURE_ENVELOPE", 401)
    if abs(int(time.time()) - int(timestamp)) > SIGNATURE_WINDOW_SECONDS:
        raise DemandToDealIntegrationError("EXPIRED_SIGNATURE", 401)
    expected = "sha256=" + hmac.new(
        secret.encode("utf-8"), timestamp.encode("ascii") + b"." + raw, hashlib.sha256
    ).hexdigest()
    if not _constant_equal(signature, expected):
        raise DemandToDealIntegrationError("INVALID_SIGNATURE", 401)
    try:
        event = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        raise DemandToDealIntegrationError("INVALID_JSON", 400) from None
    if not isinstance(event, dict):
        raise DemandToDealIntegrationError("INVALID_EVENT", 422)
    if event.get("schema") != EVENT_SCHEMA or event.get("schema_version") != EVENT_VERSION:
        raise DemandToDealIntegrationError("UNSUPPORTED_EVENT_SCHEMA", 422)
    if event.get("event_type") != "lead.created" or event.get("event") != "lead.created":
        raise DemandToDealIntegrationError("UNSUPPORTED_EVENT_TYPE", 422)
    lead = event.get("lead")
    if not isinstance(lead, dict):
        raise DemandToDealIntegrationError("MISSING_LEAD")
    lead_id = _clean(event.get("id"), 80)
    if not lead_id or event_id != lead_id or idempotency != lead_id or _clean(lead.get("id"), 80) != lead_id:
        raise DemandToDealIntegrationError("EVENT_IDEMPOTENCY_MISMATCH", 422)
    if lead.get("lead_type") not in {"discovery_call", "diagnostic_request"}:
        raise DemandToDealIntegrationError("UNSUPPORTED_LEAD_TYPE", 422)
    for key, maximum in (("name", 100), ("email", 254), ("company", 140), ("industry", 100)):
        if not _clean(lead.get(key), maximum):
            raise DemandToDealIntegrationError("MISSING_" + key.upper(), 422)
    if not EMAIL_RE.fullmatch(_clean(lead.get("email"), 254)):
        raise DemandToDealIntegrationError("INVALID_EMAIL", 422)
    consent = event.get("consent")
    if not isinstance(consent, dict) or consent.get("granted") is not True or consent.get("marketing_opt_in") is not False:
        raise DemandToDealIntegrationError("INVALID_INQUIRY_CONSENT", 422)
    callback_url = _validate_callback((event.get("callbacks") or {}).get("stage_update_url") if isinstance(event.get("callbacks"), dict) else None)
    if not isinstance(event.get("attribution"), dict):
        raise DemandToDealIntegrationError("MISSING_ATTRIBUTION", 422)
    pipeline = event.get("pipeline")
    initial_stage = pipeline.get("initial_stage") if isinstance(pipeline, dict) else None
    expected_stage = "discovery_requested" if lead.get("lead_type") == "discovery_call" else "diagnostic_requested"
    if initial_stage != expected_stage:
        raise DemandToDealIntegrationError("INVALID_INITIAL_PIPELINE_STAGE", 422)
    return event, hashlib.sha256(raw).hexdigest()


def _sector(industry: str) -> str:
    value = industry.casefold()
    if any(term in value for term in ("technology", "saas", "software", "b2b tech")):
        return "technology"
    if any(term in value for term in ("professional", "consult", "services", "agency")):
        return "professional_services"
    return "other"


def _offer(lead_type: str) -> str:
    return "revenue_system_diagnostic" if lead_type == "diagnostic_request" else "revenue_growth_consultation"


def _summary(event: dict[str, Any]) -> str:
    lead = event["lead"]
    attr = event.get("attribution") or {}
    first = attr.get("first_touch") if isinstance(attr.get("first_touch"), dict) else {}
    last = attr.get("last_non_direct_touch") if isinstance(attr.get("last_non_direct_touch"), dict) else {}
    bits = [
        "Source: DEMAND TO DEAL website.",
        "Request type: " + str(lead.get("lead_type")),
        "Industry: " + _clean(lead.get("industry"), 100),
        "Priority: " + _clean(lead.get("priority"), 160),
        "Current CRM: " + _clean(lead.get("crm"), 100),
        "Qualified opportunities/month: " + _clean(lead.get("opportunity_volume"), 80),
        "Indicative investment band: " + _clean(lead.get("budget"), 80),
        "Context: " + _clean(lead.get("goal"), 1200),
        "First-touch source/campaign: " + _clean(first.get("utm_source"), 80) + " / " + _clean(first.get("utm_campaign"), 120),
        "Last non-direct source/campaign: " + _clean(last.get("utm_source"), 80) + " / " + _clean(last.get("utm_campaign"), 120),
        "DTD Lead ID: " + _clean(event.get("id"), 80),
    ]
    return "\n".join(bits)[:2100]


def _send_ops_notification(settings: Any, event: dict[str, Any], account: dict[str, Any], deal: dict[str, Any]) -> tuple[str, str]:
    from noetfield_governance.intake_notify import _secret
    from noetfield_config import CANONICAL_INTAKE_EMAIL

    if not bool(getattr(settings, "intake_email_notify_enabled", False)):
        return "not_configured", ""
    api_key = _secret(getattr(settings, "resend_api_key", None))
    sender = _clean(getattr(settings, "intake_email_from", ""), 254)
    recipient = _clean(getattr(settings, "intake_email_to", "") or CANONICAL_INTAKE_EMAIL, 254)
    if not api_key or not sender or not recipient:
        return "not_configured", ""
    lead = event["lead"]
    subject = "[DEMAND TO DEAL] " + ("Diagnostic inquiry" if lead["lead_type"] == "diagnostic_request" else "Growth call request") + " — " + _clean(lead["company"], 120)
    body = "\n".join([
        "New inbound request recorded in the native Noetfield Corporate CRM.",
        "",
        "Company: " + _clean(account.get("name"), 200),
        "Contact: " + _clean(lead.get("name"), 100) + " <" + _clean(lead.get("email"), 254) + ">",
        "Request: " + _clean(lead.get("lead_type"), 40),
        "Industry: " + _clean(lead.get("industry"), 100),
        "Native CRM deal ID: " + str(deal.get("id", "")),
        "Native CRM initial stage: NEW",
        "DTD event ID: " + _clean(event.get("id"), 80),
        "",
        "Next action: review fit, assign an owner, and confirm a next step.",
        "This is an internal operational notification. No customer email was sent.",
    ])
    payload = json.dumps({
        "from": sender, "to": [recipient], "subject": subject, "text": body,
    }).encode("utf-8")
    request = urllib.request.Request(
        "https://api.resend.com/emails", method="POST", data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + api_key,
            "Idempotency-Key": "demand-to-deal-lead-" + _clean(event.get("id"), 80),
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            result = json.loads(response.read(4096))
            message_id = _clean(result.get("id"), 120) if isinstance(result, dict) else ""
            return ("provider_accepted", message_id) if 200 <= response.status < 300 and message_id else ("failed", "")
    except (urllib.error.URLError, TimeoutError, ValueError):
        return "failed", ""


async def ingest_event(settings: Any, raw: bytes, headers: Any) -> dict[str, Any]:
    event, payload_hash = verify_envelope(raw, headers)
    lead = event["lead"]
    lead_id = str(event["id"])
    callback_url = _validate_callback(event.get("callbacks", {}).get("stage_update_url"))
    from noetfield_governance.corporate_crm import CorporateCRMError, _database_url

    db = await __import__("asyncpg").connect(_database_url(settings))
    account = person = deal = None
    notification_status = "not_configured"
    notification_message_id = ""
    duplicate = False
    try:
        await crm_schema(db)
        await db.execute("""CREATE TABLE IF NOT EXISTS noetfield.corp_crm_dtd_events (
            event_id text PRIMARY KEY,
            source_system text NOT NULL,
            lead_id text NOT NULL UNIQUE,
            payload_sha256 text NOT NULL,
            account_id uuid NOT NULL REFERENCES noetfield.corp_crm_accounts(id),
            person_id uuid REFERENCES noetfield.corp_crm_people(id),
            deal_id uuid NOT NULL REFERENCES noetfield.corp_crm_deals(id),
            callback_url text NOT NULL,
            current_dtd_stage text NOT NULL DEFAULT 'new_inquiry',
            notification_status text NOT NULL DEFAULT 'not_configured',
            notification_message_id text NOT NULL DEFAULT '',
            notification_error text NOT NULL DEFAULT '',
            callback_status text NOT NULL DEFAULT 'not_attempted',
            callback_http_status integer,
            callback_attempted_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now()
        )""")
        async with db.transaction():
            await db.execute("SELECT pg_advisory_xact_lock(hashtext($1))", lead_id)
            existing = await db.fetchrow(
                "SELECT * FROM noetfield.corp_crm_dtd_events WHERE source_system=$1 AND lead_id=$2 FOR UPDATE",
                SOURCE, lead_id,
            )
            if existing:
                if existing["event_id"] != lead_id or existing["payload_sha256"] != payload_hash:
                    raise DemandToDealIntegrationError("LEAD_ID_PAYLOAD_CONFLICT", 409)
                account = {"id": str(existing["account_id"]), "name": _clean(lead.get("company"), 200)}
                person = {"id": str(existing["person_id"])} if existing["person_id"] else None
                deal = {"id": str(existing["deal_id"]), "stage": "NEW"}
                notification_status = str(existing["notification_status"])
                notification_message_id = str(existing["notification_message_id"] or "")
                duplicate = True
            else:
                source_url = _origin() + "/"
                crm_owner = _clean(os.getenv("DEMAND_TO_DEAL_CRM_OWNER", ""), 160) or "Noetfield Revenue"
                account = await account_create(
                    settings, name=_clean(lead["company"], 200), kind="buyer",
                    sector=_sector(_clean(lead["industry"], 100)), owner=crm_owner,
                    website=_safe_website(lead.get("website")),
                    notes="Inbound request from DEMAND TO DEAL; canonical event ID " + lead_id,
                    _db=db,
                )
                person = await person_create(
                    settings, account_id=account["id"], full_name=_clean(lead["name"], 140),
                    email=_clean(lead["email"], 254).lower(), role="Inbound business contact",
                    source_ref=source_url, consent_marketing=False, _db=db,
                )
                deal = await deal_create(
                    settings, account_id=account["id"], person_id=person["id"],
                    offer=_offer(lead["lead_type"]), owner=crm_owner,
                    next_action="Review fit, assign an accountable owner, and confirm the next step",
                    currency="cad", estimated_minor=0, source_channel=SOURCE,
                    summary=_summary(event), _db=db,
                )
                await db.execute("""INSERT INTO noetfield.corp_crm_dtd_events
                    (event_id,source_system,lead_id,payload_sha256,account_id,person_id,deal_id,callback_url,current_dtd_stage)
                    VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9)""",
                    lead_id, SOURCE, lead_id, payload_hash, account["id"], person["id"], deal["id"],
                    callback_url, str(event["pipeline"]["initial_stage"]))
    finally:
        await db.close()

    # Notification happens only after durable CRM transaction commit.
    if not duplicate or notification_status != "provider_accepted":
        notification_status, notification_message_id = await asyncio.to_thread(
            _send_ops_notification, settings, event, account, deal
        )
        update_db = await __import__("asyncpg").connect(_database_url(settings))
        try:
            await update_db.execute("""UPDATE noetfield.corp_crm_dtd_events
                SET notification_status=$2, notification_message_id=$3,
                    notification_error=$4
                WHERE event_id=$1""", lead_id, notification_status, notification_message_id,
                "" if notification_status == "provider_accepted" else notification_status)
        finally:
            await update_db.close()

    return {
        "schema": "noetfield.corporate-crm.demand-to-deal-ingest.v1",
        "source_system": SOURCE,
        "event_id": lead_id,
        "duplicate": duplicate,
        "account_id": account["id"],
        "person_id": person["id"] if person else None,
        "deal_id": deal["id"],
        "initial_stage": "NEW",
        "notification_status": notification_status,
        "notification_message_id": notification_message_id or None,
        "customer_message_sent": False,
        "payment_created": False,
        "marketing_consent": False,
    }


def _stage_for_crm(stage: str, offer: str) -> str | None:
    if stage in STAGE_MAP:
        mapped = STAGE_MAP[stage]
        if stage == "SCOPE_SENT":
            return "build_proposed" if offer in {"revenue_engine_build", "growth_operating_partnership"} else "diagnostic_proposed"
        if stage == "SIGNED":
            if offer == "revenue_system_diagnostic":
                return "diagnostic_won"
            if offer == "revenue_engine_build":
                return "build_won"
            if offer == "growth_operating_partnership":
                return "operating_partnership"
            return None
        return mapped
    if stage in {"DISCOVERY", "NEGOTIATING", "IN_DELIVERY", "DELIVERED"}:
        return None
    return None


def _post_stage_callback(url: str, secret: str, event: dict[str, Any]) -> tuple[str, int | None]:
    body = json.dumps(event, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    timestamp = str(int(time.time()))
    signature = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None
    opener = urllib.request.build_opener(NoRedirect())
    request = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json",
        "Accept": "application/json",
        "x-dtd-timestamp": timestamp,
        "x-dtd-signature": "sha256=" + signature,
        "x-dtd-event-id": event["event_id"],
    })
    try:
        with opener.open(request, timeout=10) as response:
            return ("delivered" if 200 <= response.status < 300 else "failed", response.status)
    except urllib.error.HTTPError as exc:
        return "failed", exc.code
    except (urllib.error.URLError, TimeoutError):
        return "failed", None


async def emit_stage_update(settings: Any, deal: dict[str, Any]) -> dict[str, Any]:
    secret = os.getenv("DEMAND_TO_DEAL_STAGE_WEBHOOK_SECRET", "")
    if len(secret) < 32:
        return {"status": "not_configured"}
    from noetfield_governance.corporate_crm import _database_url
    deal_id = str(deal.get("id", ""))
    db = await __import__("asyncpg").connect(_database_url(settings))
    try:
        row = await db.fetchrow("""SELECT e.event_id,e.lead_id,e.callback_url,e.current_dtd_stage,
                d.stage,d.revision,d.offer
            FROM noetfield.corp_crm_dtd_events e
            JOIN noetfield.corp_crm_deals d ON d.id=e.deal_id
            WHERE e.deal_id=$1""", deal_id)
    finally:
        await db.close()
    if not row:
        return {"status": "not_linked"}
    target = _stage_for_crm(str(row["stage"]), str(row["offer"]))
    if not target or target == row["current_dtd_stage"]:
        return {"status": "no_equivalent_stage"}
    event_id = str(uuid5(NAMESPACE_URL, f"demand-to-deal-stage:{row['lead_id']}:{row['revision']}"))
    event = {
        "event_id": event_id, "lead_id": str(row["lead_id"]),
        "previous_stage": str(row["current_dtd_stage"]), "stage": target,
        "occurred_at": datetime.now(UTC).isoformat(),
        "actor": "Noetfield Corporate CRM", "source": "noetfield_corporate_crm",
    }
    status, http_status = await asyncio.to_thread(_post_stage_callback, str(row["callback_url"]), secret, event)
    update = await __import__("asyncpg").connect(_database_url(settings))
    try:
        await update.execute("""UPDATE noetfield.corp_crm_dtd_events
            SET callback_status=$2,callback_http_status=$3,callback_attempted_at=now(),
                current_dtd_stage=CASE WHEN $2='delivered' THEN $4 ELSE current_dtd_stage END
            WHERE lead_id=$1""", str(row["lead_id"]), status, http_status, target)
    finally:
        await update.close()
    return {"status": status, "http_status": http_status, "stage": target}
