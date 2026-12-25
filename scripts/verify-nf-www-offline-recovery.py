#!/usr/bin/env python3
"""Permit narrowly scoped exact-SHA recovery when every protected live page returns HTTP 500."""

from __future__ import annotations

import argparse
import json
import re
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONTRACT = ROOT / "config" / "noetfield-www-protected-surfaces.v2.json"
DEFAULT_WRANGLER = ROOT / "infra" / "cf-www-proxy" / "wrangler.toml"
FULL_SHA = re.compile(r"^[0-9a-f]{40}$")
HTTP_500 = re.compile(r"^HTTP Error 500:")


def _read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"receipt must be a JSON object: {path}")
    return value


def _require_exact_sha(receipt: dict[str, Any], expected_sha: str, label: str) -> None:
    for field in ("candidate_sha", "authorized_sha", "actual_sha"):
        if receipt.get(field) != expected_sha:
            raise ValueError(f"{label} {field} does not match the authorized release SHA")


def _validate_surfaces(
    receipt: dict[str, Any],
    surface_ids: set[str],
    *,
    label: str,
    require_live_500: bool,
) -> None:
    surfaces = receipt.get("surfaces")
    if not isinstance(surfaces, dict) or set(surfaces) != surface_ids:
        raise ValueError(f"{label} receipt does not cover the complete protected-surface set")
    for surface_id in sorted(surface_ids):
        surface = surfaces[surface_id]
        candidate = surface.get("candidate") if isinstance(surface, dict) else None
        if not isinstance(candidate, dict) or candidate.get("ok") is not True:
            raise ValueError(f"{label} candidate contract failed for {surface_id}")
        if surface.get("live_regressions"):
            raise ValueError(
                f"live regression detected for {surface_id}; offline recovery is forbidden"
            )
        if require_live_500:
            if "live" in surface:
                raise ValueError(
                    f"{surface_id} returned a live document; "
                    "all protected pages must be unavailable"
                )
            error = surface.get("live_error")
            if not isinstance(error, str) or not HTTP_500.match(error):
                raise ValueError(
                    f"{surface_id} did not fail with the required HTTP 500 outage signature"
                )
        elif "live" in surface or "live_error" in surface:
            raise ValueError("offline candidate receipt unexpectedly contains live-surface data")


def build_recovery_receipt(
    live: dict[str, Any],
    offline: dict[str, Any],
    *,
    expected_sha: str,
    contract: dict[str, Any],
    wrangler_config: dict[str, Any],
) -> dict[str, Any]:
    if not FULL_SHA.fullmatch(expected_sha):
        raise ValueError("expected SHA must be a full lowercase 40-character Git SHA")
    if contract.get("schema") != "noetfield-www-protected-surfaces-v2":
        raise ValueError("unexpected protected-surface contract schema")
    surfaces = contract.get("surfaces")
    if not isinstance(surfaces, dict) or not surfaces:
        raise ValueError("protected-surface contract is empty")
    surface_ids = set(surfaces)
    if "cache_option_enabled" not in wrangler_config.get("compatibility_flags", []):
        raise ValueError("Worker cache_option_enabled compatibility flag is missing")

    for label, receipt in (("live", live), ("offline", offline)):
        if receipt.get("schema") != "noetfield-www-anti-stale-receipt-v2":
            raise ValueError(f"unexpected {label} anti-stale receipt schema")
        _require_exact_sha(receipt, expected_sha, label)
    if (
        live.get("ok") is not False
        or live.get("verdict") != "BLOCKED_PRODUCTION_IDENTITY_UNAVAILABLE"
    ):
        raise ValueError(
            "live guard did not fail exclusively because production identity is unavailable"
        )
    if offline.get("ok") is not True or offline.get("verdict") != "PASS_SCOPED_CHANGE":
        raise ValueError("offline candidate-only anti-stale guard did not pass")
    if live.get("live_is_constraint_not_ssot") is not True:
        raise ValueError("live guard receipt does not preserve the constraint-not-SSOT policy")

    _validate_surfaces(live, surface_ids, label="live", require_live_500=True)
    _validate_surfaces(offline, surface_ids, label="offline", require_live_500=False)

    result = dict(offline)
    result["predeploy_live_guard"] = {
        "ok": False,
        "verdict": live["verdict"],
        "surface_errors": {
            surface_id: live["surfaces"][surface_id]["live_error"]
            for surface_id in sorted(surface_ids)
        },
    }
    result["recovery"] = {
        "mode": "candidate-only-after-all-protected-live-surfaces-return-http-500",
        "authorized_sha": expected_sha,
        "candidate_contract": "PASS",
        "live_failure_signature": (
            "HTTP 500 on every protected surface; no live regressions observed"
        ),
        "required_worker_compatibility_flag": "cache_option_enabled",
        "post_deploy_live_verification_required": True,
    }
    result["generated_at"] = datetime.now(UTC).isoformat()
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-receipt", required=True)
    parser.add_argument("--offline-receipt", required=True)
    parser.add_argument("--expected-sha", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--contract", default=str(DEFAULT_CONTRACT))
    parser.add_argument("--wrangler-config", default=str(DEFAULT_WRANGLER))
    args = parser.parse_args(argv)
    try:
        result = build_recovery_receipt(
            _read_json(Path(args.live_receipt)),
            _read_json(Path(args.offline_receipt)),
            expected_sha=args.expected_sha,
            contract=_read_json(Path(args.contract)),
            wrangler_config=tomllib.loads(Path(args.wrangler_config).read_text(encoding="utf-8")),
        )
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        temporary = output.with_name(f".{output.name}.tmp")
        temporary.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        temporary.replace(output)
        print(
            f"nf_www_offline_recovery: PASS sha={args.expected_sha[:12]} "
            f"surfaces={len(result['surfaces'])}"
        )
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"nf_www_offline_recovery: BLOCKED: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
