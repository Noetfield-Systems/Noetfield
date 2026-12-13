#!/usr/bin/env python3
"""Create and verify only the isolated Railway-only Platform API origin DNS records.

This does not change platform.noetfield.com or any Cloudflare Worker route.
Existing records with different values are deliberately not overwritten.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

ZONE_ID = "456aeba6b1a37d1fadbf6443cb929468"
BASE = f"https://api.cloudflare.com/client/v4/zones/{ZONE_ID}/dns_records"
TOKEN_ALIASES = ("CF_NOETFIELD_API_TOKEN", "CF_API_TOKEN", "CLOUDFLARE_API_TOKEN")
TOKEN_NAME = next((name for name in TOKEN_ALIASES if os.environ.get(name, "").strip()), None)
TOKEN = os.environ.get(TOKEN_NAME, "").strip() if TOKEN_NAME else ""

RECORDS = (
    {
        "type": "CNAME",
        "name": "origin-platform.noetfield.com",
        "content": "wpglfvam.up.railway.app",
        "ttl": 1,
        "proxied": False,
    },
    {
        "type": "TXT",
        "name": "_railway-verify.origin-platform.noetfield.com",
        "content": "railway-verify=62249aaa2e53c96e0a401973d5d72af82c7aa809545b39328f2ce39f1891b9f9",
        "ttl": 1,
    },
)


class CloudflareError(RuntimeError):
    pass


def request(method: str, url: str, payload: dict | None = None) -> dict:
    if not TOKEN:
        checked = ", ".join(TOKEN_ALIASES)
        raise CloudflareError(f"No credential alias configured; checked: {checked}")
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {TOKEN}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as response:
            result = json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        body = exc.read(8192).decode("utf-8", "replace").replace(TOKEN, "[REDACTED]")
        raise CloudflareError(f"Cloudflare API returned HTTP {exc.code}: {body[:1200]}") from None
    except (urllib.error.URLError, TimeoutError) as exc:
        raise CloudflareError(f"Cloudflare API transport failed: {type(exc).__name__}") from None
    if not result.get("success"):
        errors = result.get("errors", [])
        detail = json.dumps(errors).replace(TOKEN, "[REDACTED]")
        raise CloudflareError(f"Cloudflare API error: {detail[:1200]}")
    return result


def records(record_type: str, name: str) -> list[dict]:
    query = urllib.parse.urlencode({"type": record_type, "name": name, "per_page": 100})
    result = request("GET", f"{BASE}?{query}")
    return result.get("result", [])


def ensure(record: dict) -> str:
    existing = records(record["type"], record["name"])
    expected = record["content"]
    if len(existing) > 1:
        raise CloudflareError(
            f"Refusing ambiguous DNS state: {record['type']} {record['name']} has {len(existing)} records"
        )

    if not existing:
        request("POST", BASE, record)
        return "CREATED"

    current = existing[0]
    if current.get("content") != expected:
        raise CloudflareError(
            f"Refusing to overwrite existing {record['type']} {record['name']}: "
            "existing content does not match the Railway-issued value"
        )

    # Keep the isolated origin DNS-only to prevent a second edge hop or proxy loop.
    if record["type"] == "CNAME" and current.get("proxied") is True:
        request("PUT", f"{BASE}/{current['id']}", dict(record))
        return "UPDATED_TO_DNS_ONLY"

    return "ALREADY_CORRECT"


def main() -> int:
    try:
        print("Cloudflare zone:", ZONE_ID)
        print("Cloudflare credential alias:", TOKEN_NAME or "NONE")
        for record in RECORDS:
            state = ensure(record)
            print(f"{state}: {record['type']} {record['name']} -> {record['content']}")
        # Independently read back both exact record values after writes.
        for record in RECORDS:
            found = records(record["type"], record["name"])
            if len(found) != 1 or found[0].get("content") != record["content"]:
                raise CloudflareError(f"DNS API readback mismatch for {record['name']}")
            if record["type"] == "CNAME" and found[0].get("proxied") is not False:
                raise CloudflareError("Origin CNAME is not DNS-only")
        print("CLOUDFLARE_ORIGIN_DNS_READBACK_PASS")
        print("No canonical Platform domain or Worker route was changed.")
        return 0
    except CloudflareError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
