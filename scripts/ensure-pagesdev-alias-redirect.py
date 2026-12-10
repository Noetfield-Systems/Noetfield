#!/usr/bin/env python3
"""Canonicalize the stable Cloudflare Pages alias without touching immutable deploy origins."""
import json
import os
import sys
import time
import urllib.error
import urllib.request

ACCOUNT_ID = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "0d0b967b77e2e5535455d39ff3dae72c")
API = f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT_ID}"
API_TOKEN = None
LIST_NAME = "nf_noetfield_www_pagesdev_canonical"
RULE_REF = "nf_noetfield_pagesdev_to_www"
SOURCE_URL = "noetfield-www.pages.dev/"
TARGET_URL = "https://www.noetfield.com/"
REDIRECT = {
    "source_url": SOURCE_URL,
    "target_url": TARGET_URL,
    "status_code": 301,
    "include_subdomains": False,
    "subpath_matching": True,
    "preserve_query_string": True,
    "preserve_path_suffix": True,
}
RULE = {
    "ref": RULE_REF,
    "description": (
        "Canonicalize the stable noetfield-www.pages.dev alias to www.noetfield.com. "
        "Exact-host only: do not redirect immutable hash-based Pages deployment origins."
    ),
    "expression": "http.request.full_uri in $" + LIST_NAME,
    "action": "redirect",
    "action_parameters": {
        "from_list": {"name": LIST_NAME, "key": "http.request.full_uri"}
    },
    "enabled": True,
}


class CloudflareError(RuntimeError):
    pass


def request_json(token, method, url):
    request = urllib.request.Request(
        url,
        method=method,
        headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "Noetfield-Pages-Alias-Canonicalizer/1.0",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            return response.status, json.loads(response.read(1_000_000))
    except urllib.error.HTTPError as error:
        try:
            return error.code, json.loads(error.read(16_384))
        except Exception:
            return error.code, {}
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        return 0, {}


def select_token():
    global API_TOKEN
    candidates = (
        "CLOUDFLARE_API_TOKEN",
        "CF_NOETFIELD_API_TOKEN",
        "CF_API_TOKEN",
    )
    diagnostics = []
    for variable in candidates:
        token = os.environ.get(variable, "")
        if not token:
            continue
        verify_status, verified = request_json(
            token, "GET", "https://api.cloudflare.com/client/v4/user/tokens/verify"
        )
        if verify_status != 200 or verified.get("success") is not True:
            diagnostics.append(variable + ":token_invalid_or_inactive")
            continue
        list_status, list_result = request_json(
            token, "GET",
            API + "/rules/lists?kind=redirect&per_page=1&page=1",
        )
        if list_status != 200 or list_result.get("success") is not True:
            diagnostics.append(variable + ":missing_account_filter_list_access")
            continue
        rules_status, rules_result = request_json(
            token, "GET",
            API + "/rulesets/phases/http_request_redirect/entrypoint",
        )
        if rules_status not in (200, 404) or (
            rules_status == 200 and rules_result.get("success") is not True
        ):
            diagnostics.append(variable + ":missing_account_ruleset_access")
            continue
        API_TOKEN = token
        print("CLOUDFLARE_API_CREDENTIAL_SELECTED " + variable)
        return
    raise CloudflareError(
        "NO_USABLE_CLOUDFLARE_ACCOUNT_TOKEN "
        + ",".join(diagnostics or ["no_token_candidates_present"])
    )


def api(method, path, payload=None, allow_404=False):
    token = API_TOKEN
    if not token:
        raise CloudflareError("CLOUDFLARE_API_TOKEN_NOT_SELECTED")
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        API + path,
        data=body,
        method=method,
        headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "Noetfield-Pages-Alias-Canonicalizer/1.0",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read(2_000_000)
            document = json.loads(raw)
    except urllib.error.HTTPError as error:
        raw = error.read(16_384)
        try:
            document = json.loads(raw)
        except Exception:
            document = {}
        if allow_404 and error.code == 404:
            return None
        errors = document.get("errors", [])
        safe_errors = [
            {"code": item.get("code"), "message": str(item.get("message", ""))[:240]}
            for item in errors[:4]
        ]
        raise CloudflareError(
            f"CLOUDFLARE_HTTP_{error.code} {json.dumps(safe_errors, sort_keys=True)}"
        ) from None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
        raise CloudflareError(f"CLOUDFLARE_TRANSPORT_{type(error).__name__}") from None

    if document.get("success") is not True:
        errors = document.get("errors", [])
        safe_errors = [
            {"code": item.get("code"), "message": str(item.get("message", ""))[:240]}
            for item in errors[:4]
        ]
        raise CloudflareError(
            "CLOUDFLARE_API_FAILURE " + json.dumps(safe_errors, sort_keys=True)
        )
    return document.get("result")


def find_or_create_list():
    result = api("GET", "/rules/lists?kind=redirect&per_page=100&page=1") or []
    if isinstance(result, dict):
        rows = result.get("result", [])
    else:
        rows = result
    existing = next((item for item in rows if item.get("name") == LIST_NAME), None)
    if existing:
        if existing.get("kind") != "redirect":
            raise CloudflareError("REDIRECT_LIST_NAME_COLLISION")
        return existing["id"]

    created = api(
        "POST",
        "/rules/lists",
        {
            "name": LIST_NAME,
            "description": (
                "One exact-host redirect from the stable Pages alias to the canonical "
                "Noetfield WWW domain. Immutable deployment subdomains are excluded."
            ),
            "kind": "redirect",
        },
    )
    if not created or not created.get("id"):
        raise CloudflareError("REDIRECT_LIST_CREATE_MISSING_ID")
    return created["id"]


def wait_for_operation(operation_id):
    for _ in range(40):
        status = api("GET", f"/rules/lists/bulk_operations/{operation_id}")
        state = (status or {}).get("status")
        if state == "completed":
            return
        if state in {"failed", "errored", "cancelled"}:
            raise CloudflareError("REDIRECT_LIST_OPERATION_" + state.upper())
        time.sleep(3)
    raise CloudflareError("REDIRECT_LIST_OPERATION_TIMEOUT")


def ensure_redirect_item(list_id):
    items = api("GET", f"/rules/lists/{list_id}/items?per_page=100&page=1") or []
    if isinstance(items, dict):
        items = items.get("result", [])
    matching = [
        item for item in items
        if (item.get("redirect") or {}).get("source_url") == SOURCE_URL
    ]
    if len(matching) == 1 and matching[0].get("redirect") == REDIRECT:
        print("REDIRECT_LIST_ITEM_ALREADY_CORRECT")
        return
    operation = api(
        "POST",
        f"/rules/lists/{list_id}/items",
        [{
            "redirect": REDIRECT,
            "comment": (
                "Canonical Pages alias to www; preserves path/query and excludes "
                "immutable hash-based deployment subdomains."
            ),
        }],
    )
    operation_id = (operation or {}).get("operation_id")
    if not operation_id:
        raise CloudflareError("REDIRECT_LIST_ITEM_OPERATION_ID_MISSING")
    wait_for_operation(operation_id)
    print("REDIRECT_LIST_ITEM_APPLIED")


def ensure_ruleset():
    entrypoint = api(
        "GET",
        "/rulesets/phases/http_request_redirect/entrypoint",
        allow_404=True,
    )
    if entrypoint is None:
        created = api(
            "POST",
            "/rulesets",
            {
                "name": "Noetfield account redirects",
                "description": "Account-level URL redirects managed by Noetfield.",
                "kind": "root",
                "phase": "http_request_redirect",
                "rules": [RULE],
            },
        )
        if not created or not created.get("id"):
            raise CloudflareError("REDIRECT_RULESET_CREATE_MISSING_ID")
        print("ACCOUNT_REDIRECT_ENTRYPOINT_CREATED")
        return

    ruleset_id = entrypoint.get("id")
    if not ruleset_id:
        raise CloudflareError("REDIRECT_RULESET_ENTRYPOINT_MISSING_ID")
    rules = entrypoint.get("rules", [])
    current_index = next(
        (index for index, item in enumerate(rules) if item.get("ref") == RULE_REF),
        None,
    )
    if current_index is not None:
        current = rules[current_index]
        is_correct = all(
            current.get(key) == RULE.get(key)
            for key in ("ref", "description", "expression", "action", "action_parameters", "enabled")
        )
        if is_correct and current_index == 0:
            print("ACCOUNT_REDIRECT_RULE_ALREADY_CORRECT")
            return
        rule_id = current.get("id")
        if not rule_id:
            raise CloudflareError("EXISTING_REDIRECT_RULE_MISSING_ID")
        patch = dict(RULE)
        patch["position"] = {"index": 1}
        api("PATCH", f"/rulesets/{ruleset_id}/rules/{rule_id}", patch)
        print("ACCOUNT_REDIRECT_RULE_UPDATED")
        return

    new_rule = dict(RULE)
    new_rule["position"] = {"index": 1}
    api("POST", f"/rulesets/{ruleset_id}/rules", new_rule)
    print("ACCOUNT_REDIRECT_RULE_ADDED")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, file_pointer, code, message, headers, new_url):
        return None


def request_without_following_redirect(url):
    opener = urllib.request.build_opener(NoRedirect)
    request = urllib.request.Request(
        url,
        headers={
            "Cache-Control": "no-cache",
            "User-Agent": "Noetfield-Pages-Alias-Verification/1.0",
        },
    )
    try:
        with opener.open(request, timeout=25) as response:
            return response.status, response.headers
    except urllib.error.HTTPError as error:
        return error.code, error.headers


def verify_public_routes():
    checks = [
        (
            "https://noetfield-www.pages.dev/terms/?nf_alias_check=1",
            "https://www.noetfield.com/terms/?nf_alias_check=1",
        ),
        (
            "https://noetfield-www.pages.dev/",
            "https://www.noetfield.com/",
        ),
    ]
    for url, expected_location in checks:
        last = None
        for _ in range(20):
            status, headers = request_without_following_redirect(url)
            location = headers.get("Location", "")
            if status == 301 and location == expected_location:
                last = (status, location)
                break
            last = (status, location)
            time.sleep(3)
        if last != (301, expected_location):
            raise CloudflareError(
                "PUBLIC_ALIAS_REDIRECT_VERIFY_FAILED "
                + json.dumps({"url": url, "status": last[0], "location": last[1]})
            )
        print("PUBLIC_ALIAS_REDIRECT_PASS " + url)

    status, _ = request_without_following_redirect("https://www.noetfield.com/terms/")
    if status != 200:
        raise CloudflareError(f"CANONICAL_TERMS_ROUTE_NOT_200_{status}")
    print("CANONICAL_TERMS_ROUTE_PASS https://www.noetfield.com/terms/")


def main():
    if len(ACCOUNT_ID) != 32:
        raise CloudflareError("CLOUDFLARE_ACCOUNT_ID_INVALID")
    select_token()
    list_id = find_or_create_list()
    ensure_redirect_item(list_id)
    ensure_ruleset()
    verify_public_routes()
    print(json.dumps({
        "result": "PASS",
        "redirect": "https://noetfield-www.pages.dev/* -> https://www.noetfield.com/*",
        "status_code": 301,
        "path_suffix_preserved": True,
        "query_string_preserved": True,
        "include_subdomains": False,
        "canonical_terms_preserved": True,
        "immutable_hash_deployment_origins_covered": False,
    }, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except CloudflareError as error:
        print("PAGES_ALIAS_CANONICALIZATION_FAILED " + str(error), file=sys.stderr)
        raise SystemExit(1)
