"""Unit tests for nf_intake_e2e helpers (Telegram + DB PASS v2)."""

from __future__ import annotations

import re
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from nf_intake_e2e import (  # noqa: E402
    SCHEMA_VERSION,
    build_receipt,
    e2e_intake_body,
    make_request_id,
    probe_telegram_ok,
    run_e2e,
)


def test_make_request_id_format() -> None:
    rid = make_request_id()
    assert rid.startswith("RID-E2E-")
    assert re.fullmatch(r"RID-E2E-\d+", rid)


def test_e2e_intake_body_has_request_id() -> None:
    body = e2e_intake_body("RID-E2E-99")
    assert body["request_id"] == "RID-E2E-99"
    assert body["metadata"]["form_id"] == "nf_intake_e2e"
    assert body["metadata"]["intake_kind"] == "test"
    assert "Ignore" not in body["message"]


def receipt_payload(request_id: str = "RID-E2E-1234567890") -> dict:
    return {
        "request_id": request_id, "intake_id": "INT-ABC123456789",
        "intake_persisted": True, "submission_state": "PERSISTED",
        "intake_kind": "test", "record_provenance": "cloudflare-d1-crm",
        "receipt_scope": "synthetic-fixture", "fixture_contract": "isolated-v1",
        "telegram_skipped_probe": True, "telegram_mode": "receipt_only",
        "telegram_delivered": False, "discord_delivered": False, "email_delivered": False,
    }


def test_probe_telegram_ok_skipped_probe() -> None:
    assert probe_telegram_ok(receipt_payload())
    assert not probe_telegram_ok({**receipt_payload(), "receipt_scope": None})
    assert not probe_telegram_ok({**receipt_payload(), "discord_delivered": True})



def test_build_receipt_pass() -> None:
    receipt = build_receipt(
        ok=True,
        status="pass",
        request_id="RID-E2E-1",
        intake_url="https://www.noetfield.com/api/intake",
        platform_base="https://platform.noetfield.com",
        reason=None,
        submit={
            "intake_id": "INT-ABC",
            "http_status": 200,
            "telegram_skipped_probe": True,
            "intake_persisted": True,
            "intake_kind": "test",
        },
        dedupe={"dedupe_ok": True, "dedupe_intake_id": "INT-ABC"},
    )
    assert receipt["ok"] is True
    assert receipt["status"] == "pass"
    assert receipt["intake_id"] == "INT-ABC"
    assert receipt["telegram_skipped_probe"] is True
    assert receipt["intake_persisted"] is True
    assert receipt["dedupe_checked"] is True
    assert receipt["pass_definition"] == "isolated_synthetic_fixture_durable_replay_conflict_and_readback"
    assert receipt["schema_version"] == SCHEMA_VERSION
    assert receipt["receipt_path"] == "reports/agent-auto/events/nf-intake-e2e-v1.json"

def test_force_cannot_bypass_missing_isolated_fixture_contract(monkeypatch) -> None:
    import nf_intake_e2e as module
    calls=[]
    def fetch(url, **kwargs):
        calls.append((url,kwargs))
        return 200, {"database": "cloudflare-d1"}
    monkeypatch.setattr(module, "fetch_json", fetch)
    monkeypatch.setattr(module, "write_receipt", lambda _: None)
    receipt=run_e2e(intake_url="https://www.noetfield.com/api/intake",
                    platform_base="https://crm-ingest.noetfield.com", force=True)
    assert receipt["status"] == "fail"
    assert receipt["reason"] == "isolated_fixture_contract_unavailable"
    assert len(calls) == 1 and calls[0][1] == {}


def test_isolated_e2e_requires_independent_readback_and_conflict_without_notifications(monkeypatch) -> None:
    import nf_intake_e2e as module
    rid="RID-E2E-1234567890"
    calls=[]
    posts=0
    def fetch(url, **kwargs):
        nonlocal posts
        calls.append((url, kwargs.get("method", "GET")))
        if url.endswith("/health"):
            return 200, {"database": "cloudflare-d1", "www_fixture_receipt_contract": "isolated-v1"}
        if "/status?" in url:
            return 200, {**receipt_payload(rid), "found": True}
        posts += 1
        if "changed replay" in kwargs["body"]["message"]:
            return 409, {"intake_persisted": False, "error": "INTAKE_REQUEST_CONFLICT"}
        return 200, {**receipt_payload(rid), "deduped": posts > 1}
    monkeypatch.setattr(module, "make_request_id", lambda: rid)
    monkeypatch.setattr(module, "fetch_json", fetch)
    monkeypatch.setattr(module, "write_receipt", lambda _: None)
    receipt=run_e2e(intake_url="https://www.noetfield.com/api/intake",
                    platform_base="https://crm-ingest.noetfield.com", force=True)
    assert receipt["status"] == "pass" and receipt["readback"]["readback_ok"]
    assert receipt["conflict"]["conflict_ok"] and receipt["conflict"]["original_replay_ok"]
    assert any("/status?" in url and method=="GET" for url,method in calls)
