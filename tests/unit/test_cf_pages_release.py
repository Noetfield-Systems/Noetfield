"""Exact Cloudflare Pages release-metadata contracts for NF-WEB-002."""

from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "resolve-cf-pages-release.py"
SPEC = importlib.util.spec_from_file_location("resolve_cf_pages_release", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

SHA = "626b9b68512b6c474f759bff134ca251b053960d"
DEPLOYMENT_ID = "01234567-89ab-cdef-0123-456789abcdef"
IMMUTABLE_URL = "https://abcdef12.noetfield-www.pages.dev"


def _shell_function(name: str, next_name: str) -> str:
    text = (ROOT / "scripts" / "deploy-www-cloudflare.sh").read_text(
        encoding="utf-8"
    )
    start = text.index(f"{name}() {{")
    end = text.index(f"\n\n{next_name}() {{", start)
    return text[start:end]


def test_project_requires_the_expected_production_branch() -> None:
    document = [{"name": "noetfield-www", "production_branch": "main"}]
    assert (
        MODULE.validate_project(
            document,
            project_name="noetfield-www",
            expected_branch="main",
        )
        == "main"
    )


def test_project_accepts_authoritative_api_object() -> None:
    document = {
        "success": True,
        "result": {"name": "noetfield-www", "production_branch": "main"},
    }
    assert (
        MODULE.validate_project(
            document,
            project_name="noetfield-www",
            expected_branch="main",
        )
        == "main"
    )


@pytest.mark.parametrize(
    "document",
    [
        [
            {
                "id": DEPLOYMENT_ID,
                "url": IMMUTABLE_URL,
                "environment": "production",
                "deployment_trigger": {
                    "metadata": {"branch": "main", "commit_hash": SHA}
                },
            }
        ],
        [
            {
                "Id": DEPLOYMENT_ID,
                "Deployment": IMMUTABLE_URL,
                "Environment": "Production",
                "Branch": "main",
                "Source": SHA,
            }
        ],
    ],
)
def test_exact_production_deployment_accepts_api_and_wrangler_shapes(
    document: list[dict[str, object]],
) -> None:
    deployment = MODULE.validate_deployment(
        document,
        project_name="noetfield-www",
        expected_branch="main",
        expected_sha=SHA,
    )
    assert deployment == {
        "id": DEPLOYMENT_ID,
        "url": IMMUTABLE_URL,
        "environment": "production",
        "branch": "main",
        "commit_hash": SHA,
    }


@pytest.mark.parametrize(
    ("url", "environment", "commit_hash"),
    [
        ("https://noetfield-www.pages.dev", "production", SHA),
        ("https://main.noetfield-www.pages.dev", "production", SHA),
        (IMMUTABLE_URL, "preview", SHA),
        (IMMUTABLE_URL, "production", "0" * 40),
    ],
)
def test_deployment_rejects_mutable_or_inexact_release_identity(
    url: str,
    environment: str,
    commit_hash: str,
) -> None:
    document = [
        {
            "id": DEPLOYMENT_ID,
            "url": url,
            "environment": environment,
            "deployment_trigger": {
                "metadata": {"branch": "main", "commit_hash": commit_hash}
            },
        }
    ]
    with pytest.raises(ValueError, match="no production deployment matches"):
        MODULE.validate_deployment(
            document,
            project_name="noetfield-www",
            expected_branch="main",
            expected_sha=SHA,
        )


def test_failed_content_fetch_does_not_hash_an_empty_response() -> None:
    function = _shell_function("sha256_url", "compare_release_content")
    script = f"""
set -euo pipefail
curl() {{ return 22; }}
{function}
if output="$(sha256_url https://example.invalid / {SHA})"; then
  exit 9
fi
test -z "$output"
"""
    result = subprocess.run(
        ["bash", "-c", script],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_surface_verification_retries_transient_asset_propagation(
    tmp_path: Path,
) -> None:
    function = _shell_function("verify_release_surface", "sha256_url")
    counter = tmp_path / "calls"
    counter.write_text("0", encoding="utf-8")
    script = f"""
set -euo pipefail
counter="$1"
log() {{ printf '%s\n' "$*"; }}
sleep() {{ :; }}
python3() {{
  local count
  count="$(cat "$counter")"
  count=$((count + 1))
  printf '%s' "$count" > "$counter"
  [[ "$count" -ge 2 ]]
}}
{function}
verify_release_surface https://immutable.example --expected-sha {SHA} --surface www
test "$(cat "$counter")" -eq 2
"""
    result = subprocess.run(
        ["bash", "-c", script, "bash", str(counter)],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "full surface verification pending (1/12)" in result.stdout
    assert "full surface verification ready (2)" in result.stdout


def test_surface_verification_remains_fail_closed_after_retry_budget(
    tmp_path: Path,
) -> None:
    function = _shell_function("verify_release_surface", "sha256_url")
    counter = tmp_path / "calls"
    counter.write_text("0", encoding="utf-8")
    script = f"""
set -euo pipefail
counter="$1"
log() {{ printf '%s\n' "$*"; }}
sleep() {{ :; }}
python3() {{
  local count
  count="$(cat "$counter")"
  printf '%s' "$((count + 1))" > "$counter"
  return 1
}}
{function}
if verify_release_surface https://immutable.example --expected-sha {SHA} --surface www; then
  exit 9
fi
test "$(cat "$counter")" -eq 12
"""
    result = subprocess.run(
        ["bash", "-c", script, "bash", str(counter)],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "full surface verification pending (12/12)" in result.stdout


def test_content_comparison_retries_a_transient_pages_404(tmp_path: Path) -> None:
    function = _shell_function("compare_release_content", "confirm_proxy_pin")
    offer_count = len(json.loads((ROOT / "solutions/catalog.json").read_text())["offers"])
    path_count = 21 + offer_count
    counter = tmp_path / "calls"
    counter.write_text("0", encoding="utf-8")
    script = f"""
set -euo pipefail
counter="$1"
log() {{ printf '%s\n' "$*"; }}
sleep() {{ :; }}
sha256_url() {{
  local count
  count="$(cat "$counter")"
  count=$((count + 1))
  printf '%s' "$count" > "$counter"
  if [[ "$count" == "1" ]]; then
    return 22
  fi
  printf 'matching-content-hash'
}}
{function}
compare_release_content https://immutable.example https://canonical.example {SHA}
test "$(cat "$counter")" -eq {2 * path_count + 1}
"""
    result = subprocess.run(
        ["bash", "-c", script, "bash", str(counter)],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "release content pending path=/" in result.stdout
    assert result.stdout.count("release content match path=") == path_count
    for offer in json.loads((ROOT / "solutions/catalog.json").read_text())["offers"]:
        assert "release content match path=/solutions/offers/" + offer["id"] + "/" in result.stdout
    assert "release content match path=/engineering/" in result.stdout


def test_content_comparison_remains_fail_closed_after_retry_budget(
    tmp_path: Path,
) -> None:
    function = _shell_function("compare_release_content", "confirm_proxy_pin")
    counter = tmp_path / "calls"
    counter.write_text("0", encoding="utf-8")
    script = f"""
set -euo pipefail
counter="$1"
log() {{ printf '%s\n' "$*"; }}
sleep() {{ :; }}
sha256_url() {{
  local count
  count="$(cat "$counter")"
  printf '%s' "$((count + 1))" > "$counter"
  return 22
}}
{function}
if compare_release_content https://immutable.example https://canonical.example {SHA}; then
  exit 9
fi
test "$(cat "$counter")" -eq 12
"""
    result = subprocess.run(
        ["bash", "-c", script, "bash", str(counter)],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "FAIL: release content mismatch path=/" in result.stdout

def test_release_cleanliness_allows_only_regenerated_pages_artifacts(
    tmp_path: Path,
) -> None:
    function = _shell_function("assert_clean_release_source", "sync_pages_secrets")
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Release Guard Test"], cwd=repo, check=True)
    subprocess.run(
        ["git", "config", "user.email", "release-guard-test@example.invalid"],
        cwd=repo,
        check=True,
    )

    generated_paths = (
        "functions/api/intake.js",
        "functions/api/intake/health.js",
        "receipts/noetfield-social-preview-v2.json",
    )
    source_path = "api/intake.js"
    all_paths = (*generated_paths, source_path)
    for path in all_paths:
        target = repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("committed baseline\\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "baseline"], cwd=repo, check=True)

    for path in generated_paths:
        (repo / path).write_text("regenerated build output\\n", encoding="utf-8")

    guard_script = f"""
set -euo pipefail
log() {{ printf '%s\\n' "$*"; }}
{function}
assert_clean_release_source "after build"
"""
    allowed = subprocess.run(
        ["bash", "-c", guard_script],
        cwd=repo,
        check=False,
        capture_output=True,
        text=True,
    )
    assert allowed.returncode == 0, allowed.stderr + allowed.stdout

    (repo / source_path).write_text("unexpected source edit\\n", encoding="utf-8")
    blocked = subprocess.run(
        ["bash", "-c", guard_script],
        cwd=repo,
        check=False,
        capture_output=True,
        text=True,
    )
    assert blocked.returncode != 0
    assert "tracked worktree changes detected after build" in blocked.stdout
    assert source_path in blocked.stderr


def test_pages_alias_is_validated_as_a_canonical_redirect_not_an_origin(
    tmp_path: Path,
) -> None:
    function = _shell_function("verify_pages_alias_redirect", "verify_release_surface")
    counter = tmp_path / "calls"
    counter.write_text("", encoding="utf-8")
    script = f"""
set -euo pipefail
counter="$1"
log() {{ printf '%s\\n' "$*"; }}
sleep() {{ :; }}
curl() {{
  local header_file="$5"
  local url="${{10}}"
  local suffix="${{url#https://noetfield-www.pages.dev}}"
  printf 'HTTP/2 301\\r\\nLocation: https://www.noetfield.com%s\\r\\n' "$suffix" > "$header_file"
  printf '301'
  printf '%s\\n' "$url" >> "$counter"
}}
{function}
verify_pages_alias_redirect https://noetfield-www.pages.dev https://www.noetfield.com
test "$(wc -l < "$counter")" -eq 2
grep -qF 'https://noetfield-www.pages.dev/terms/?nf_alias_check=1' "$counter"
grep -qF 'https://noetfield-www.pages.dev/' "$counter"
"""
    result = subprocess.run(
        ["bash", "-c", script, "bash", str(counter)],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr + result.stdout
    assert "Pages alias redirect verified path=/terms/" in result.stdout
    assert "Pages alias redirect verified path=/" in result.stdout


def test_pages_alias_redirect_must_be_exact_and_preserve_path_and_query(
    tmp_path: Path,
) -> None:
    function = _shell_function("verify_pages_alias_redirect", "verify_release_surface")
    counter = tmp_path / "calls"
    counter.write_text("0", encoding="utf-8")
    script = f"""
set -euo pipefail
counter="$1"
log() {{ printf '%s\\n' "$*"; }}
sleep() {{ :; }}
curl() {{
  local header_file="$5"
  local url="${{10}}"
  local suffix="${{url#https://noetfield-www.pages.dev}}"
  local count
  count="$(cat "$counter")"
  printf '%s' "$((count + 1))" > "$counter"
  printf 'HTTP/2 301\\r\\nLocation: https://wrong.example%s\\r\\n' "$suffix" > "$header_file"
  printf '301'
}}
{function}
if verify_pages_alias_redirect https://noetfield-www.pages.dev https://www.noetfield.com; then
  exit 9
fi
test "$(cat "$counter")" -eq 12
"""
    result = subprocess.run(
        ["bash", "-c", script, "bash", str(counter)],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr + result.stdout
    assert "Pages alias redirect pending status=301" in result.stdout
    assert "FAIL: Pages alias must redirect to the canonical host" in result.stdout


def test_release_deploy_verifies_canonical_content_after_proxy_promotion() -> None:
    script = (ROOT / "scripts" / "deploy-www-cloudflare.sh").read_text(encoding="utf-8")
    assert 'verify_pages_alias_redirect "$PAGES_ALIAS" "$CANONICAL"' in script
    assert 'wait_for_service_health "$PAGES_ALIAS"' not in script
    assert 'compare_release_content "$IMMUTABLE_URL" "$PAGES_ALIAS"' not in script
    assert 'compare_release_content "$IMMUTABLE_URL" "$CANONICAL" "$EXPECTED_SHA"' in script


def test_pages_health_pin_has_an_explicit_worker_route() -> None:
    wrangler = (ROOT / "infra" / "cf-www-proxy" / "wrangler.toml").read_text(
        encoding="utf-8"
    )
    assert 'pattern = "www.noetfield.com/api/health*"' in wrangler
    assert 'pattern = "www.noetfield.com/*"' in wrangler
    assert 'pattern = "www.noetfield.com/solutions/*"' in wrangler
    assert 'pattern = "www.noetfield.com/onchain/*"' in wrangler


def test_worker_no_store_fetch_has_its_compatibility_flag() -> None:
    wrangler = (ROOT / "infra" / "cf-www-proxy" / "wrangler.toml").read_text(
        encoding="utf-8"
    )
    worker = (ROOT / "infra" / "cf-www-proxy" / "src" / "worker.js").read_text(
        encoding="utf-8"
    )
    assert 'cache: "no-store"' in worker
    assert 'compatibility_flags = ["cache_option_enabled"]' in wrangler


def test_onchain_mobile_service_navigation_contract_is_browser_verified() -> None:
    css = (ROOT / "onchain" / "precision-polish.css").read_text(encoding="utf-8")
    browser = (ROOT / "scripts" / "verify-www-home-browser.py").read_text(encoding="utf-8")
    for route in (
        '"/onchain/rwa/"',
        '"/onchain/policy/"',
        '"/onchain/stablecoin/"',
        '"/onchain/agents/"',
    ):
        assert route in browser
    assert "ONCHAIN_SERVICE_ROUTES" in browser
    assert 'local_header.locator(".nf-menu")' in browser
    assert 'local_header.locator(".nf-nav")' in browser
    assert 'page.keyboard.press("Escape")' in browser
    assert 'service navigation did not complete cross-page navigation' in browser
    assert "Accessible service navigation on tablet and mobile" in css
    assert ".nf-menu{display:flex;width:44px;height:44px;min-width:44px;min-height:44px}" in css
    assert ".nf-nav a{display:flex;align-items:center;min-height:44px;padding-block:0}" in css


def test_company_os_outcome_navigation_and_mobile_contract() -> None:
    page = (ROOT / "company-os" / "index.html").read_text(encoding="utf-8")
    browser = (ROOT / "scripts" / "verify-www-home-browser.py").read_text(encoding="utf-8")
    for anchor in ("sales-operations", "support-operations", "marketing-operations", "recorded-workflow"):
        assert f'id="{anchor}"' in page
    for link in ('href="#roles"', 'href="#method"', 'href="#engage"', 'href="#recorded-workflow"'):
        assert link in page
    assert 'class="role-action"' in page
    assert "CAD $750" in page
    assert "Company OS navigation has a touch target below 44px" in browser
    assert "Company OS local header overflows" in browser
    assert "Company OS support anchor is obscured by sticky navigation" in browser
    assert "company_os_navigation_checks" in browser


def _load_nf_post_deploy_verifier():
    spec = importlib.util.spec_from_file_location(
        "nf_post_deploy_verify_test_module",
        ROOT / "scripts" / "nf_post_deploy_verify.py",
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_intake_e2e_failure_reports_structured_reason_without_contact_data(monkeypatch) -> None:
    module = _load_nf_post_deploy_verifier()
    receipt = {
        "status": "fail",
        "reason": "intake_submit_failed",
        "contact_email": "private-contact@example.invalid",
        "submit": {
            "http_status": 502,
            "submission_state": "NOT_DELIVERED",
            "intake_kind": "test",
            "intake_persisted": False,
            "telegram_delivered": False,
            "www_telegram_configured": False,
            "www_email_configured": True,
            "detail": "Private details must not be echoed",
        },
        "dedupe": None,
    }
    result = subprocess.CompletedProcess(
        args=["nf_intake_e2e.py", "--json"],
        returncode=1,
        stdout=json.dumps(receipt, indent=2),
        stderr="",
    )
    results = iter([
        subprocess.CompletedProcess(
            args=["nf_intake_e2e.py", "--intake-url", "https://platform.noetfield.com/api/intake"],
            returncode=0,
            stdout=json.dumps({"ok": True, "status": "pass"}),
            stderr="",
        ),
        result,
    ])
    monkeypatch.setattr(module.subprocess, "run", lambda *args, **kwargs: next(results))

    failures = module.verify_intake_e2e(
        www_base="https://www.noetfield.com",
        platform_base="https://platform.noetfield.com",
        surface="www",
    )

    assert len(failures) == 1
    assert "www_canonical: intake_e2e status=fail" in failures[0]
    assert "reason=intake_submit_failed" in failures[0]
    assert "submit_http=502" in failures[0]
    assert "state=NOT_DELIVERED" in failures[0]
    assert "persisted=false" in failures[0]
    assert "www_telegram_configured=false" in failures[0]
    assert failures[0] != "}"
    assert "private-contact@example.invalid" not in failures[0]
    assert "Private details must not be echoed" not in failures[0]


def test_intake_e2e_dedupe_failure_reports_dedupe_status(monkeypatch) -> None:
    module = _load_nf_post_deploy_verifier()
    receipt = {
        "status": "fail",
        "reason": "db_dedupe_failed",
        "submit": {
            "http_status": 200,
            "intake_persisted": True,
            "telegram_skipped_probe": True,
        },
        "dedupe": {
            "http_status": 200,
            "dedupe_ok": False,
            "deduped": False,
        },
    }
    result = subprocess.CompletedProcess(
        args=["nf_intake_e2e.py", "--json"],
        returncode=1,
        stdout=json.dumps(receipt, indent=2),
        stderr="",
    )
    results = iter([
        subprocess.CompletedProcess(
            args=["nf_intake_e2e.py", "--intake-url", "https://platform.noetfield.com/api/intake"],
            returncode=0,
            stdout=json.dumps({"ok": True, "status": "pass"}),
            stderr="",
        ),
        result,
    ])
    monkeypatch.setattr(module.subprocess, "run", lambda *args, **kwargs: next(results))

    failures = module.verify_intake_e2e(
        www_base="https://www.noetfield.com",
        platform_base="https://platform.noetfield.com",
        surface="www",
    )

    assert len(failures) == 1
    assert "reason=db_dedupe_failed" in failures[0]
    assert "submit_http=200" in failures[0]
    assert "persisted=true" in failures[0]
    assert "dedupe_http=200" in failures[0]
    assert "dedupe_ok=false" in failures[0]


def test_intake_e2e_non_json_failure_does_not_collapse_to_json_closing_brace(monkeypatch) -> None:
    module = _load_nf_post_deploy_verifier()
    result = subprocess.CompletedProcess(
        args=["nf_intake_e2e.py", "--json"],
        returncode=1,
        stdout="}",
        stderr="nf_intake_e2e: transport unavailable",
    )
    results = iter([
        subprocess.CompletedProcess(
            args=["nf_intake_e2e.py", "--intake-url", "https://platform.noetfield.com/api/intake"],
            returncode=0,
            stdout=json.dumps({"ok": True, "status": "pass"}),
            stderr="",
        ),
        result,
    ])
    monkeypatch.setattr(module.subprocess, "run", lambda *args, **kwargs: next(results))

    failures = module.verify_intake_e2e(
        www_base="https://www.noetfield.com",
        platform_base="https://platform.noetfield.com",
        surface="www",
    )

    assert failures == ["www_canonical: intake_e2e exit_code=1 output=nf_intake_e2e: transport unavailable"]


def test_www_function_bundle_verifier_guards_current_intake_persistence_contract() -> None:
    verifier = (
        ROOT / "scripts" / "verify-www-greeting-function-bundle.py"
    ).read_text(encoding="utf-8")
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")

    assert 'INTAKE_SOURCE = ROOT / "api" / "intake.js"' in verifier
    assert 'INTAKE_BUNDLE = ROOT / "functions" / "api" / "intake.js"' in verifier
    for marker in ("platformPersisted", "NOTIFIED_NOT_PERSISTED", "intake_persisted"):
        assert marker in verifier
    assert "verify-www-greeting-function-bundle.py" in makefile


def test_intake_e2e_checks_direct_crm_then_canonical_www(monkeypatch) -> None:
    module = _load_nf_post_deploy_verifier()
    calls = []
    passed = subprocess.CompletedProcess(
        args=["nf_intake_e2e.py"],
        returncode=0,
        stdout=json.dumps({"ok": True, "status": "pass"}),
        stderr="",
    )

    def fake_run(args, **kwargs):
        calls.append(args)
        return passed

    monkeypatch.setattr(module.subprocess, "run", fake_run)
    failures = module.verify_intake_e2e(
        www_base="https://www.noetfield.com",
        platform_base="https://platform.noetfield.com",
        surface="www",
    )

    assert failures == []
    assert len(calls) == 2
    assert "https://platform.noetfield.com/api/intake" in calls[0]  # platform_base arg is the durable CRM base
    assert "https://www.noetfield.com/api/intake" in calls[1]


def test_direct_crm_failure_is_reported_separately_from_www(monkeypatch) -> None:
    module = _load_nf_post_deploy_verifier()
    direct_receipt = {
        "status": "fail",
        "reason": "intake_submit_failed",
        "submit": {
            "http_status": 202,
            "submission_state": "NOTIFIED_NOT_PERSISTED",
            "platform_http_status": 202,
            "platform_response_intake_id_present": False,
        },
    }
    direct_fail = subprocess.CompletedProcess(
        args=["nf_intake_e2e.py"],
        returncode=1,
        stdout=json.dumps(direct_receipt),
        stderr="",
    )
    canonical_pass = subprocess.CompletedProcess(
        args=["nf_intake_e2e.py"],
        returncode=0,
        stdout=json.dumps({"ok": True}),
        stderr="",
    )
    results = iter([direct_fail, canonical_pass])
    monkeypatch.setattr(module.subprocess, "run", lambda *args, **kwargs: next(results))

    failures = module.verify_intake_e2e(
        www_base="https://www.noetfield.com",
        platform_base="https://platform.noetfield.com",
        surface="www",
    )

    assert len(failures) == 1
    assert failures[0].startswith("crm_direct:")
    assert "platform_http=202" in failures[0]
    assert "platform_intake_id=false" in failures[0]


def test_intake_test_response_exposes_only_safe_upstream_diagnostics() -> None:
    source = (ROOT / "api" / "intake.js").read_text(encoding="utf-8")
    assert "platform_http_status" in source
    assert "platform_response_intake_id_present" in source
    assert "platform_response_keys" in source
    assert "platformFetchErrorClass" in source
    assert "notifyExtras.intake_persisted = platformPersisted" in source
    assert "platformData.detail" not in source


def test_intake_e2e_request_ids_are_unique_at_subsecond_resolution() -> None:
    spec = importlib.util.spec_from_file_location(
        "nf_intake_e2e_unique_request_id",
        ROOT / "scripts" / "nf_intake_e2e.py",
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    first = module.make_request_id()
    second = module.make_request_id()
    assert first.startswith("RID-E2E-")
    assert second.startswith("RID-E2E-")
    assert first != second
