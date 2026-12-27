"""Signed, idempotent meeting-event ingestion into the native Corporate CRM activity ledger.

No new CRM, meeting database, calendar, queue, or permission layer is created.
Source-specific HMAC credentials bind events to their originating adapters.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import time
from typing import Any

from noetfield_governance.corporate_crm import (
    CorporateCRMError,
    activity_create,
)

EVENT_SCHEMA = "noetfield.meeting-event.ingest"
EVENT_VERSION = "1.0.0"
EVENT_NAME = "meeting.event"
MAX_BODY = 32_768
SIGNATURE_WINDOW_SECONDS = 300

SOURCE_SYSTEMS = frozenset({
    "EMAIL", "LINKEDIN", "OUTBOUNDOS", "MANUAL",
    "GOOGLE_CALENDAR", "OUTLOOK_CALENDAR", "CALENDLY",
    "GOOGLE_MEET", "ZOOM", "TEAMS",
})
PROVIDER_SOURCES = frozenset({
    "GOOGLE_CALENDAR", "OUTLOOK_CALENDAR", "CALENDLY",
    "GOOGLE_MEET", "ZOOM", "TEAMS",
})
SOURCE_ACTORS = {
    "EMAIL": "EMAIL source adapter",
    "LINKEDIN": "LinkedIn source adapter",
    "OUTBOUNDOS": "OutboundOS source adapter",
    "MANUAL": "Corporate CRM operator",
    "GOOGLE_CALENDAR": "Google Calendar trusted adapter",
    "OUTLOOK_CALENDAR": "Outlook Calendar trusted adapter",
    "CALENDLY": "Calendly trusted adapter",
    "GOOGLE_MEET": "Google Meet trusted adapter",
    "ZOOM": "Zoom trusted adapter",
    "TEAMS": "Microsoft Teams trusted adapter",
}


class MeetingEventIntegrationError(ValueError):
    def __init__(self, code: str, status_code: int = 422):
        super().__init__(code)
        self.status_code = status_code


async def read_limited_body(request: Any) -> bytes:
    """Bound request memory use before JSON parsing or HMAC verification."""
    content_length = _header(request.headers, "content-length")
    if content_length:
        if not content_length.isdecimal():
            raise MeetingEventIntegrationError("INVALID_MEETING_EVENT_CONTENT_LENGTH", 400)
        if int(content_length) > MAX_BODY:
            raise MeetingEventIntegrationError("INVALID_MEETING_EVENT_BODY_SIZE", 413)
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > MAX_BODY:
            raise MeetingEventIntegrationError("INVALID_MEETING_EVENT_BODY_SIZE", 413)
        chunks.append(chunk)
    return b"".join(chunks)


def _header(headers: Any, name: str) -> str:
    try:
        return str(headers.get(name, "")).strip()
    except Exception:
        return ""


def _constant_equal(left: str, right: str) -> bool:
    return len(left) == len(right) and hmac.compare_digest(left, right)


def verify_envelope(raw: bytes, headers: Any, *, now: int | None = None) -> tuple[dict[str, Any], str]:
    if not raw or len(raw) > MAX_BODY:
        raise MeetingEventIntegrationError("INVALID_MEETING_EVENT_BODY_SIZE", 413)

    try:
        event = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        raise MeetingEventIntegrationError("INVALID_MEETING_EVENT_JSON", 400) from None
    if not isinstance(event, dict):
        raise MeetingEventIntegrationError("INVALID_MEETING_EVENT_ENVELOPE", 422)

    required = {
        "schema", "schema_version", "event", "event_id", "deal_id",
        "kind", "note", "evidence_url", "meeting_event", "meeting_outcome",
    }
    if set(event) != required:
        raise MeetingEventIntegrationError("INVALID_MEETING_EVENT_SHAPE", 422)
    if event.get("schema") != EVENT_SCHEMA or event.get("schema_version") != EVENT_VERSION:
        raise MeetingEventIntegrationError("UNSUPPORTED_MEETING_EVENT_SCHEMA", 422)
    if event.get("event") != EVENT_NAME:
        raise MeetingEventIntegrationError("UNSUPPORTED_MEETING_EVENT_TYPE", 422)

    meeting = event.get("meeting_event")
    if not isinstance(meeting, dict):
        raise MeetingEventIntegrationError("MISSING_MEETING_EVENT", 422)
    source = meeting.get("source_system")
    if source not in SOURCE_SYSTEMS:
        raise MeetingEventIntegrationError("UNSUPPORTED_MEETING_EVENT_SOURCE", 422)
    source_event_id = meeting.get("source_event_id")
    if not isinstance(source_event_id, str) or not re.fullmatch(r"[A-Za-z0-9_.:/#-]{8,240}", source_event_id):
        raise MeetingEventIntegrationError("INVALID_MEETING_SOURCE_EVENT_ID", 422)

    canonical_event_id = source + ":" + source_event_id
    event_id = event.get("event_id")
    if event_id != canonical_event_id:
        raise MeetingEventIntegrationError("MEETING_EVENT_ID_MISMATCH", 422)
    if _header(headers, "x-noetfield-event-id") != canonical_event_id:
        raise MeetingEventIntegrationError("MEETING_EVENT_HEADER_ID_MISMATCH", 422)
    if _header(headers, "idempotency-key") != canonical_event_id:
        raise MeetingEventIntegrationError("MEETING_EVENT_IDEMPOTENCY_MISMATCH", 422)
    if _header(headers, "x-noetfield-event") != EVENT_NAME:
        raise MeetingEventIntegrationError("UNSUPPORTED_MEETING_EVENT_HEADER", 422)
    if _header(headers, "x-noetfield-version") != EVENT_VERSION:
        raise MeetingEventIntegrationError("UNSUPPORTED_MEETING_EVENT_HEADER", 422)

    timestamp = _header(headers, "x-noetfield-timestamp")
    signature = _header(headers, "x-noetfield-signature").lower()
    if not re.fullmatch(r"\d{10}", timestamp) or not re.fullmatch(r"sha256=[a-f0-9]{64}", signature):
        raise MeetingEventIntegrationError("INVALID_MEETING_EVENT_SIGNATURE_ENVELOPE", 401)
    current = int(time.time()) if now is None else int(now)
    if abs(current - int(timestamp)) > SIGNATURE_WINDOW_SECONDS:
        raise MeetingEventIntegrationError("EXPIRED_MEETING_EVENT_SIGNATURE", 401)

    env_name = "MEETING_EVENT_WEBHOOK_SECRET_" + source
    secret = os.getenv(env_name, "")
    if len(secret) < 32:
        raise MeetingEventIntegrationError("MEETING_EVENT_SOURCE_NOT_CONFIGURED", 503)
    expected = "sha256=" + hmac.new(
        secret.encode("utf-8"),
        timestamp.encode("ascii") + b"." + raw,
        hashlib.sha256,
    ).hexdigest()
    if not _constant_equal(signature, expected):
        raise MeetingEventIntegrationError("INVALID_MEETING_EVENT_SIGNATURE", 401)

    deal_id = event.get("deal_id")
    if not isinstance(deal_id, str) or not re.fullmatch(
        r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", deal_id
    ):
        raise MeetingEventIntegrationError("INVALID_MEETING_EVENT_DEAL_ID", 422)
    if not isinstance(event.get("kind"), str) or not isinstance(event.get("note"), str):
        raise MeetingEventIntegrationError("INVALID_MEETING_EVENT_ACTIVITY", 422)
    if not 1 <= len(event["note"].strip()) <= 2000:
        raise MeetingEventIntegrationError("INVALID_MEETING_EVENT_NOTE", 422)
    if not isinstance(event.get("evidence_url"), str):
        raise MeetingEventIntegrationError("INVALID_MEETING_EVENT_EVIDENCE_URL", 422)
    outcome = event.get("meeting_outcome")
    if outcome is not None and not isinstance(outcome, dict):
        raise MeetingEventIntegrationError("INVALID_MEETING_EVENT_OUTCOME", 422)

    return event, hashlib.sha256(raw).hexdigest()


async def ingest_event(settings: Any, raw: bytes, headers: Any) -> dict[str, Any]:
    event, payload_hash = verify_envelope(raw, headers)
    meeting = event["meeting_event"]
    source = meeting["source_system"]
    try:
        result = await activity_create(
            settings,
            deal_id=event["deal_id"],
            kind=event["kind"],
            actor=SOURCE_ACTORS[source],
            note=event["note"],
            evidence_url=event["evidence_url"],
            meeting_event=meeting,
            meeting_outcome=event["meeting_outcome"],
            # Only source-specific trusted adapter credentials can reach this
            # branch. Provider adapters must verify the original provider
            # receipt before signing the event sent to this endpoint.
            provider_receipt_validated=source in PROVIDER_SOURCES,
            trusted_source_signature_validated=True,
        )
    except CorporateCRMError as exc:
        raise MeetingEventIntegrationError(str(exc), 422) from exc

    return {
        "schema": "noetfield.meeting-event.ingest-response.v1",
        "accepted": True,
        "event_id": source + ":" + meeting["source_event_id"],
        "payload_sha256": payload_hash,
        "deal_id": event["deal_id"],
        "activity_id": str(result.get("id", "")),
        "kind": result.get("kind", event["kind"]),
        "idempotent_replay": bool(result.get("idempotent_replay", False)),
        "source_system": source,
        "source_status": meeting.get("source_status"),
        "authority": "NATIVE_CORPORATE_CRM_ACTIVITY_LEDGER",
        "provider_receipt_validation": (
            "TRUSTED_SOURCE_ADAPTER" if source in PROVIDER_SOURCES else "SOURCE_OR_OPERATOR_REPORTED"
        ),
    }
