#!/usr/bin/env python3
"""Authorize an exact canonical release; a green/no-op CI run is not a merge."""
from __future__ import annotations
import argparse
import json
import re
from pathlib import Path

_SHA = re.compile(r"^[a-f0-9]{40}$")
def valid_sha(value: object) -> bool:
    return isinstance(value, str) and bool(_SHA.fullmatch(value))

def load(path: str) -> dict:
    try:
        value = json.loads(Path(path).read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}

def release_allowed(*, name: str, event: dict, repository: str, main: str,
                    published: str, authorized: str = "", relevant: bool = True,
                    receipt: dict | None = None, pr: dict | None = None) -> bool:
    if not valid_sha(main) or published == main:
        return False
    # A manual operator may recover an unavailable canonical readback, but
    # cannot deploy an arbitrary ref or silently re-run the published commit.
    if name == "workflow_dispatch":
        return authorized == main
    if not valid_sha(published) or not relevant:
        return False
    if name == "schedule":
        return True
    if name == "push":
        return (event.get("ref") == "refs/heads/main"
                and event.get("after") == main
                and valid_sha(event.get("before")) and event["before"] != main)
    if name == "pull_request":
        pull = event.get("pull_request") or {}
        base = pull.get("base") or {}
        return (event.get("action") == "closed" and pull.get("merged") is True
                and base.get("ref") == "main"
                and (base.get("repo") or {}).get("full_name") == repository
                and pull.get("merge_commit_sha") == main)
    if name != "workflow_run":
        return False
    run = event.get("workflow_run") or {}
    if (run.get("conclusion") != "success" or run.get("head_branch") != "main"
            or (run.get("head_repository") or {}).get("full_name") != repository):
        return False
    if run.get("name") in {"validate", "Push on main"}:
        return run.get("head_sha") == main
    if run.get("name") != "WWW PR GitHub auto-merge":
        return False
    receipt, pr = receipt or {}, pr or {}
    base = pr.get("base") or {}
    number = receipt.get("pr")
    return (receipt.get("schema") == "noetfield.www-automerge-receipt.v1"
            and receipt.get("repository") == repository
            and str(receipt.get("run_id")) == str(run.get("id"))
            and isinstance(number, int) and not isinstance(number, bool) and number > 0
            and valid_sha(receipt.get("before_sha")) and receipt["before_sha"] != main
            and receipt.get("after_sha") == main
            and pr.get("number") == number and pr.get("merged") is True
            and base.get("ref") == "main"
            and (base.get("repo") or {}).get("full_name") == repository
            and pr.get("merge_commit_sha") == main)

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for key in ("event", "event-name", "repository", "main", "published",
                "authorized", "receipt", "pr", "relevant"):
        parser.add_argument("--" + key, required=True)
    a = parser.parse_args()
    required = release_allowed(name=a.event_name, event=load(a.event),
                               repository=a.repository, main=a.main, published=a.published,
                               authorized=a.authorized, relevant=a.relevant == "true",
                               receipt=load(a.receipt), pr=load(a.pr))
    print("required=" + str(required).lower())
