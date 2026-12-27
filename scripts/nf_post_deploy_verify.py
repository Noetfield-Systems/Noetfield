#!/usr/bin/env python3
"""Post-deploy live verify — confirm production matches expected git SHA; alert founder on Telegram."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VAULT = Path.home() / ".sina" / "secrets.env"
PLATFORM_BASE = "https://platform.noetfield.com"
CRM_BASE = "https://crm-ingest.noetfield.com"
WWW_BASE = "https://www.noetfield.com"
USER_AGENT = "noetfield-post-deploy-verify/1.0"
PIN_FILE = ROOT / "data" / "nf-platform-deploy-pin-v1.json"
FULL_SHA = re.compile(r"^[0-9a-f]{40}$")


def read_vault(key: str) -> str:
    if not VAULT.is_file():
        return ""
    for line in VAULT.read_text(encoding="utf-8").splitlines():
        if line.startswith(f"{key}="):
            return line.split("=", 1)[1].strip().strip('"')
    return ""


def fetch_json_response(url: str) -> tuple[dict[str, object], dict[str, str]]:
    req = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": USER_AGENT},
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        body = json.loads(resp.read().decode("utf-8"))
        headers = {key.lower(): value for key, value in resp.headers.items()}
        return body, headers


def fetch_json(url: str) -> dict[str, object]:
    body, _headers = fetch_json_response(url)
    return body


def platform_expected_sha() -> str:
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "read_nf_platform_expected_sha.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode == 0:
        return result.stdout.strip()
    if PIN_FILE.is_file():
        try:
            doc = json.loads(PIN_FILE.read_text(encoding="utf-8"))
            sha = str(doc.get("git_sha") or "").strip()
            if sha:
                return sha
        except json.JSONDecodeError:
            pass
    return ""


def expected_sha(value: str | None, *, surface: str) -> str:
    if value and value.strip():
        return value.strip()
    if surface in ("platform", "both"):
        pinned = platform_expected_sha()
        if pinned:
            return pinned
    return subprocess.check_output(
        ["git", "-C", str(ROOT), "rev-parse", "HEAD"],
        text=True,
    ).strip()


def verify_platform(sha: str) -> list[str]:
    failures: list[str] = []
    try:
        body = fetch_json(f"{PLATFORM_BASE}/api/public/chat/health")
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        return [f"platform health unreachable: {exc}"]
    live = str(body.get("git_sha") or "")
    if not live:
        failures.append("platform health missing git_sha")
    elif not live.startswith(sha[:12]) and live != sha:
        failures.append(f"platform git_sha={live[:12]} expected={sha[:12]}")
    return failures


def verify_www(
    www_base: str,
    sha: str,
    *,
    provider_verified_release: bool = False,
) -> list[str]:
    failures: list[str] = []
    if not FULL_SHA.fullmatch(sha):
        return ["www expected SHA must be a full lowercase 40-character git SHA"]
    base = www_base.rstrip("/")
    hostname = (urllib.parse.urlsplit(base).hostname or "").lower()
    try:
        health, headers = fetch_json_response(f"{base}/api/health?nf_release={sha}")
        if not isinstance(health, dict):
            failures.append(f"www health payload is not an object from {www_base}")
            health = {}
        if health.get("service") != "noetfield-www":
            failures.append(f"www health unexpected payload from {www_base}")
        live_sha = str(health.get("git_sha") or "").strip().lower()
        if FULL_SHA.fullmatch(live_sha) and live_sha != sha:
            failures.append(f"www health git_sha={live_sha} expected={sha}")

        release_header = headers.get("x-noetfield-release", "").strip().lower()
        proxy_header = headers.get("x-noetfield-proxy", "").strip().lower()
        if hostname == "www.noetfield.com":
            if proxy_header != "cf-www-proxy":
                failures.append(
                    f"www canonical proxy identity={proxy_header or 'missing'}"
                )
            if release_header != sha:
                failures.append(
                    f"www canonical release={release_header or 'missing'} expected={sha}"
                )
        elif not provider_verified_release and live_sha != sha:
            failures.append(
                "www direct release identity unavailable; exact provider metadata was not asserted"
            )
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        failures.append(f"www health unreachable at {www_base}: {exc}")

    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "verify_chat_greeting_coupling.py"),
            "--live",
            "--www-base",
            www_base,
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        failures.append(detail[-1] if detail else "www greeting coupling failed")
    return failures


def send_telegram_alert(*, title: str, lines: list[str]) -> bool:
    token = read_vault("TELEGRAM_NOETFIELD_OPS_BOT_TOKEN")
    chat_id = read_vault("TELEGRAM_OPS_CHAT_ID")
    if not token or not chat_id:
        print(
            "WARN: TELEGRAM_NOETFIELD_OPS_BOT_TOKEN or TELEGRAM_OPS_CHAT_ID missing in ~/.sina/secrets.env",
            file=sys.stderr,
        )
        return False
    text = f"<b>{title}</b>\n" + "\n".join(lines)
    payload = json.dumps(
        {
            "chat_id": chat_id,
            "text": text[:4096],
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=payload,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        return bool(body.get("ok"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        print(f"WARN: telegram alert failed: {exc}", file=sys.stderr)
        return False


def intake_e2e_failure_detail(result: subprocess.CompletedProcess[str]) -> str:
    """Summarize a failed JSON receipt without leaking submitted contact data."""
    stdout = (result.stdout or "").strip()
    stderr = (result.stderr or "").strip()
    receipt: dict[str, object] | None = None

    if stdout:
        try:
            parsed = json.loads(stdout)
            if isinstance(parsed, dict):
                receipt = parsed
        except json.JSONDecodeError:
            # Preserve useful diagnostics if a warning was printed before the JSON.
            start = stdout.find("{")
            end = stdout.rfind("}")
            if start >= 0 and end > start:
                try:
                    parsed = json.loads(stdout[start : end + 1])
                    if isinstance(parsed, dict):
                        receipt = parsed
                except json.JSONDecodeError:
                    pass

    if receipt is not None:
        status = str(receipt.get("status") or "unknown")
        reason = str(receipt.get("reason") or "unspecified")
        parts = [
            f"intake_e2e status={status}",
            f"reason={reason}",
            f"exit_code={result.returncode}",
        ]

        submit = receipt.get("submit")
        if isinstance(submit, dict):
            if submit.get("http_status") is not None:
                parts.append(f"submit_http={submit['http_status']}")
            for key, label in (
                ("submission_state", "state"),
                ("intake_kind", "kind"),
                ("telegram_mode", "telegram_mode"),
                ("platform_http_status", "platform_http"),
                ("platform_response_ok", "platform_ok"),
                ("platform_response_intake_id_present", "platform_intake_id"),
                ("platform_response_state", "platform_state"),
                ("platform_response_persisted", "platform_persisted"),
                ("platform_error_code", "platform_error"),
                ("platform_fetch_error_class", "platform_fetch_error"),
            ):
                value = submit.get(key)
                if value is not None:
                    rendered = str(value).lower() if isinstance(value, bool) else str(value)[:48]
                    parts.append(f"{label}={rendered}")
            for key, label in (
                ("intake_persisted", "persisted"),
                ("telegram_delivered", "telegram_delivered"),
                ("telegram_skipped_probe", "telegram_skipped_probe"),
                ("www_telegram_configured", "www_telegram_configured"),
                ("ops_telegram_configured", "ops_telegram_configured"),
                ("www_email_configured", "www_email_configured"),
            ):
                if key in submit:
                    parts.append(f"{label}={str(bool(submit[key])).lower()}")

        dedupe = receipt.get("dedupe")
        if isinstance(dedupe, dict):
            if dedupe.get("http_status") is not None:
                parts.append(f"dedupe_http={dedupe['http_status']}")
            if "dedupe_ok" in dedupe:
                parts.append(f"dedupe_ok={str(bool(dedupe['dedupe_ok'])).lower()}")
            if "deduped" in dedupe:
                parts.append(f"deduped={str(bool(dedupe['deduped'])).lower()}")
        return " ".join(parts)

    # A non-JSON failure still gets a bounded, useful diagnostic. Never echo
    # arbitrary request payloads or the full stdout, which can contain PII.
    line = next((item.strip() for item in stderr.splitlines() if item.strip()), "")
    if not line:
        line = next((item.strip() for item in stdout.splitlines() if item.strip()), "")
    if not line:
        line = "no diagnostic output"
    return f"intake_e2e exit_code={result.returncode} output={line[:240]}"


def verify_intake_e2e(*, www_base: str, platform_base: str, surface: str) -> list[str]:
    # Independent request IDs distinguish a CRM (Cloudflare D1) failure from a WWW
    # Pages/Worker forwarding failure. Both paths must persist and deduplicate.
    checks = (
        ("crm_direct", f"{platform_base.rstrip('/')}/api/intake"),
        ("www_canonical", f"{www_base.rstrip('/')}/api/intake"),
    )
    failures: list[str] = []
    for label, intake_url in checks:
        result = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts" / "nf_intake_e2e.py"),
                "--intake-url",
                intake_url,
                "--platform-base",
                platform_base.rstrip("/"),
                "--json",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            failures.append(f"{label}: {intake_e2e_failure_detail(result)}")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--expected-sha", default="")
    parser.add_argument("--surface", choices=("www", "platform", "both"), default="both")
    parser.add_argument("--deploy-failed", default="", help="Set when deploy command failed before verify")
    parser.add_argument("--www-base", default=WWW_BASE, help="WWW base URL for live checks")
    parser.add_argument("--platform-base", default=CRM_BASE, help="Durable CRM base URL for intake E2E (Cloudflare D1)")
    parser.add_argument(
        "--provider-verified-release",
        action="store_true",
        help="Accept exact Pages provider metadata as direct-origin release identity",
    )
    parser.add_argument(
        "--skip-intake-e2e",
        action="store_true",
        help="Skip intake Telegram+DB E2E check",
    )
    args = parser.parse_args()

    sha = expected_sha(args.expected_sha or None, surface=args.surface)
    failures: list[str] = []

    if args.deploy_failed:
        failures.append(f"deploy failed: {args.deploy_failed}")

    if args.surface in ("platform", "both"):
        failures.extend(verify_platform(sha))
    if args.surface in ("www", "both"):
        failures.extend(
            verify_www(
                args.www_base,
                sha,
                provider_verified_release=args.provider_verified_release,
            )
        )

    if not failures and not args.skip_intake_e2e and not args.deploy_failed:
        failures.extend(
            verify_intake_e2e(
                www_base=args.www_base,
                platform_base=args.platform_base,
                surface=args.surface,
            )
        )

    if failures:
        title = "Noetfield deploy check FAIL"
        lines = [f"expected_sha: {sha[:12]}", f"surface: {args.surface}", f"www_base: {args.www_base}", *failures]
        for item in failures:
            print(f"FAIL {item}", file=sys.stderr)
        send_telegram_alert(title=title, lines=lines)
        return 1

    print(f"nf_post_deploy_verify: PASS sha={sha[:12]} surface={args.surface} www={args.www_base}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
