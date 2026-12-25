"""Fail-closed tests for exact-SHA recovery from a completely unavailable WWW edge."""

from __future__ import annotations

import importlib.util
import json
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SHA = "bdeb35264bf10f3ab24f30d281e7ebcc2d193c78"
SCRIPT = ROOT / "scripts" / "verify-nf-www-offline-recovery.py"
SPEC = importlib.util.spec_from_file_location("nf_www_offline_recovery", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
CONTRACT = json.loads(
    (ROOT / "config" / "noetfield-www-protected-surfaces.v2.json").read_text(
        encoding="utf-8"
    )
)
WRANGLER = tomllib.loads(
    (ROOT / "infra" / "cf-www-proxy" / "wrangler.toml").read_text(
        encoding="utf-8"
    )
)


def _receipt(*, offline: bool) -> dict[str, object]:
    surfaces: dict[str, object] = {}
    for surface_id in CONTRACT["surfaces"]:
        surface: dict[str, object] = {"candidate": {"ok": True}}
        if not offline:
            surface["live_error"] = "HTTP Error 500: Internal Server Error"
        surfaces[surface_id] = surface
    return {
        "schema": "noetfield-www-anti-stale-receipt-v2",
        "ok": offline,
        "verdict": "PASS_SCOPED_CHANGE" if offline else "BLOCKED_PRODUCTION_IDENTITY_UNAVAILABLE",
        "candidate_sha": SHA,
        "authorized_sha": SHA,
        "actual_sha": SHA,
        "live_is_constraint_not_ssot": True,
        "surfaces": surfaces,
    }


def _build(live: dict[str, object] | None = None, offline: dict[str, object] | None = None):
    return MODULE.build_recovery_receipt(
        live or _receipt(offline=False),
        offline or _receipt(offline=True),
        expected_sha=SHA,
        contract=CONTRACT,
        wrangler_config=WRANGLER,
    )


def test_recovery_is_allowed_only_after_all_five_live_surfaces_return_http_500() -> None:
    result = _build()
    assert result["ok"] is True
    assert result["verdict"] == "PASS_SCOPED_CHANGE"
    assert (
        result["recovery"]["mode"]
        == "candidate-only-after-all-protected-live-surfaces-return-http-500"
    )
    assert result["predeploy_live_guard"]["ok"] is False
    assert set(result["predeploy_live_guard"]["surface_errors"]) == set(CONTRACT["surfaces"])
    assert result["recovery"]["post_deploy_live_verification_required"] is True


def test_recovery_rejects_a_mixed_or_non_500_live_failure() -> None:
    live = _receipt(offline=False)
    live["surfaces"]["about"]["live_error"] = "HTTP Error 503: Service Unavailable"
    with pytest.raises(ValueError, match="required HTTP 500 outage signature"):
        _build(live=live)


def test_recovery_rejects_any_observed_live_regression() -> None:
    live = _receipt(offline=False)
    live["surfaces"]["proof"]["live_regressions"] = ["candidate lost a live protection"]
    with pytest.raises(ValueError, match="live regression detected"):
        _build(live=live)


def test_recovery_rejects_a_candidate_surface_that_failed_contract() -> None:
    offline = _receipt(offline=True)
    offline["surfaces"]["system"]["candidate"]["ok"] = False
    with pytest.raises(ValueError, match="offline candidate contract failed for system"):
        _build(offline=offline)


def test_recovery_rejects_incomplete_live_surface_coverage() -> None:
    live = _receipt(offline=False)
    del live["surfaces"]["motors"]
    with pytest.raises(ValueError, match="complete protected-surface set"):
        _build(live=live)


def test_recovery_rejects_wrong_sha_even_when_candidate_passes() -> None:
    live = _receipt(offline=False)
    offline = _receipt(offline=True)
    offline["authorized_sha"] = "0" * 40
    with pytest.raises(ValueError, match="authorized_sha does not match"):
        _build(live=live, offline=offline)


def test_recovery_requires_the_worker_cache_compatibility_flag() -> None:
    config = dict(WRANGLER)
    config["compatibility_flags"] = []
    with pytest.raises(ValueError, match="cache_option_enabled compatibility flag is missing"):
        MODULE.build_recovery_receipt(
            _receipt(offline=False),
            _receipt(offline=True),
            expected_sha=SHA,
            contract=CONTRACT,
            wrangler_config=config,
        )


def test_production_deploy_wires_offline_recovery_through_the_receipt_verifier() -> None:
    deploy = (ROOT / "scripts" / "deploy-www-cloudflare.sh").read_text(encoding="utf-8")
    workflow = (ROOT / ".github" / "workflows" / "noetfield-www-production.yml").read_text(
        encoding="utf-8"
    )
    assert "NF_WWW_ALLOW_OFFLINE_RECOVERY" in deploy
    assert "verify-nf-www-offline-recovery.py" in deploy
    assert "NF_WWW_ALLOW_OFFLINE_RECOVERY: \"1\"" in workflow
    assert 'confirm_proxy_pin "$EXPECTED_SHA"' in deploy
    assert 'compare_release_content "$IMMUTABLE_URL" "$CANONICAL" "$EXPECTED_SHA"' in deploy
