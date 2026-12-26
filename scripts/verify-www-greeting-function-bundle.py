#!/usr/bin/env python3
"""Verify the built Cloudflare Pages chat Function embeds the canonical www greeting."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SSOT = ROOT / "data" / "chatbot" / "public-chat-greeting.json"
SOURCE = ROOT / "api" / "public" / "chat" / "index.js"
BUNDLE = ROOT / "functions" / "api" / "public" / "chat.js"
INTAKE_SOURCE = ROOT / "api" / "intake.js"
INTAKE_BUNDLE = ROOT / "functions" / "api" / "intake.js"


def fail(message: str) -> int:
    print(f"verify-www-greeting-function-bundle: FAIL {message}", file=sys.stderr)
    return 1


def main() -> int:
    if not SSOT.is_file():
        return fail(f"missing greeting SSOT: {SSOT.relative_to(ROOT)}")
    if not SOURCE.is_file():
        return fail(f"missing chat source: {SOURCE.relative_to(ROOT)}")
    if not BUNDLE.is_file():
        return fail(
            f"missing built Pages Function: {BUNDLE.relative_to(ROOT)}; "
            "run scripts/build-www-pages-dist.sh first"
        )

    data = json.loads(SSOT.read_text(encoding="utf-8"))
    canonical = json.dumps(
        {
            "greeting": str(data.get("greeting") or "").strip(),
            "citations": [str(item).strip() for item in data.get("citations") or []],
        },
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    )
    expected = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    source = SOURCE.read_text(encoding="utf-8")
    if 'require("../../_lib/greeting-ssot.json")' not in source:
        return fail("chat source does not load the generated API greeting SSOT")
    if 'require("../_lib/greeting-ssot.json")' in source:
        return fail("chat source still contains the obsolete relative JSON path")

    bundle = BUNDLE.read_text(encoding="utf-8")
    if expected not in bundle:
        return fail(
            f"built Pages Function does not embed the canonical SSOT hash "
            f"{expected[:12]}"
        )
    if "www-disk-ssot" not in bundle:
        return fail("built Pages Function is missing the www-owned greeting mode")
    if "__require(\"../_lib/greeting-ssot.json\")" in bundle:
        return fail("built Pages Function still contains an unresolved obsolete JSON require")
    if "__require(\"../../_lib/greeting-ssot.json\")" in bundle:
        return fail("built Pages Function still contains an unresolved relative JSON require")

    if not INTAKE_SOURCE.is_file():
        return fail(f"missing intake source: {INTAKE_SOURCE.relative_to(ROOT)}")
    if not INTAKE_BUNDLE.is_file():
        return fail(
            f"missing built intake Function: {INTAKE_BUNDLE.relative_to(ROOT)}; "
            "run scripts/build-www-pages-dist.sh first"
        )

    intake_source = INTAKE_SOURCE.read_text(encoding="utf-8")
    intake_bundle = INTAKE_BUNDLE.read_text(encoding="utf-8")
    required_intake_markers = (
        "platformPersisted",
        "NOTIFIED_NOT_PERSISTED",
        "intake_persisted",
        "platform_http_status",
        "platform_response_intake_id_present",
        "platform_response_keys",
    )
    for marker in required_intake_markers:
        if marker not in intake_source:
            return fail(f"intake source is missing persistence contract marker {marker}")
        if marker not in intake_bundle:
            return fail(
                f"built intake Function is missing current persistence contract marker {marker}"
            )

    print(
        f"verify-www-greeting-function-bundle: PASS "
        f"greeting_sha256={expected[:12]} intake_persistence=PASS"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
