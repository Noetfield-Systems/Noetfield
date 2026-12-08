#!/usr/bin/env python3
"""Build and attest the exact production Cloudflare Pages deployment units."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from noetfield_social_preview_v2 import apply_metadata_to_artifact

ROOT = Path(__file__).resolve().parents[1]
ALLOWLIST_PATH = ROOT / "governance" / "www-public-artifact-v1.json"
DIST = ROOT / "www-pages-dist"
RECEIPT_PATH = ROOT / "tmp" / "noetfield-www" / "public-artifact-manifest.json"
ASSET_VERSION_LENGTH = 16
CSS_IMPORT_PATTERN = re.compile(
    r"(?P<prefix>@import\s+url\(\s*(?P<quote>['\"]))"
    r"(?P<value>[^'\"]+)"
    r"(?P<suffix>(?P=quote)\s*\))",
    re.IGNORECASE,
)
HTML_ASSET_PATTERN = re.compile(
    r"(?P<prefix>\b(?:href|src)\s*=\s*(?P<quote>['\"]))"
    r"(?P<value>/assets/[^'\"]+)"
    r"(?P<suffix>(?P=quote))",
    re.IGNORECASE,
)

FORBIDDEN_ROOT_FILES = {
    "AGENTS.md",
    "README.md",
    "repo-policy.json",
    "Makefile",
    "PRODUCT_BRIEF.md",
    "FOUNDER_CANON.md",
    "package.json",
    "package-lock.json",
    "pyproject.toml",
    "wrangler.toml",
    "railway.toml",
}
FORBIDDEN_PREFIXES = {
    ".agents",
    ".claude",
    ".cursor",
    ".git",
    ".github",
    ".noetfield",
    ".sina-agent",
    ".vscode",
    "L0-law",
    "L1-operational",
    "L2-knowledge",
    "L3-external",
    "Noetfield-All-Documents",
    "_archive",
    "api",
    "apps",
    "data",
    "docs",
    "governance-console",
    "infra",
    "infrastructure",
    "node_modules",
    "ops",
    "os",
    "packages",
    "receipts",
    "reports",
    "scripts",
    "tests",
    "tmp",
    "var",
}
FORBIDDEN_SUFFIXES = {
    ".bak",
    ".gz",
    ".orig",
    ".py",
    ".pyc",
    ".rej",
    ".sh",
    ".sql",
    ".tar",
    ".tmp",
    ".toml",
    ".tsx",
    ".ts",
    ".zip",
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def source_git_sha() -> str:
    candidate = os.environ.get("GITHUB_SHA", "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{40}", candidate):
        candidate = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip().lower()
    if not re.fullmatch(r"[0-9a-f]{40}", candidate):
        raise ValueError("source git SHA must be a full lowercase commit SHA")
    return candidate


def deployed_at_iso() -> str:
    explicit = os.environ.get("NF_WWW_DEPLOYED_AT", "").strip()
    if explicit:
        if not explicit.endswith("Z"):
            raise ValueError("NF_WWW_DEPLOYED_AT must be an ISO-8601 UTC timestamp ending with Z")
        return explicit
    commit_time = subprocess.check_output(
        ["git", "show", "-s", "--format=%cI", "HEAD"], cwd=ROOT, text=True
    ).strip()
    dt = datetime.fromisoformat(commit_time)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )


def build_generated_static_files(data: dict[str, object]) -> list[str]:
    raw = data.get("build_generated_static_files", [])
    if raw is None:
        return []
    if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
        raise ValueError("build_generated_static_files must be a list of paths")
    if raw != sorted(set(raw)):
        raise ValueError("build_generated_static_files must be unique and byte-sorted")
    return raw


def write_version_json() -> None:
    payload = {
        "source_sha": source_git_sha(),
        "deployed_at": deployed_at_iso(),
        "surface": "www.noetfield.com",
    }
    (DIST / "version.json").write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def verify_version_json() -> list[str]:
    path = DIST / "version.json"
    if not path.is_file():
        return ["missing generated version.json"]
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return ["version.json is not valid JSON"]
    errors: list[str] = []
    for key in ("source_sha", "deployed_at", "surface"):
        if key not in payload:
            errors.append(f"version.json missing required field: {key}")
    if payload.get("source_sha") != source_git_sha():
        errors.append("version.json source_sha does not match build SHA")
    if payload.get("surface") != "www.noetfield.com":
        errors.append("version.json surface must be www.noetfield.com")
    deployed_at = payload.get("deployed_at")
    if not isinstance(deployed_at, str) or not deployed_at.endswith("Z"):
        errors.append("version.json deployed_at must be an ISO-8601 UTC timestamp")
    return errors


def load_allowlist() -> dict[str, object]:
    data = json.loads(ALLOWLIST_PATH.read_text(encoding="utf-8"))
    if data.get("schema") != "noetfield-www-public-artifact-allowlist-v1":
        raise ValueError("unsupported public artifact allowlist schema")
    return data


def exact_list(data: dict[str, object], key: str) -> list[str]:
    raw = data.get(key)
    if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
        raise ValueError(f"{key} must be a list of paths")
    if raw != sorted(set(raw)):
        raise ValueError(f"{key} must be unique and byte-sorted")
    return raw


def validate_relative_path(rel: str, *, function: bool = False) -> None:
    path = PurePosixPath(rel)
    if path.is_absolute() or ".." in path.parts or rel != path.as_posix():
        raise ValueError(f"unsafe artifact path: {rel}")
    if not path.parts:
        raise ValueError("empty artifact path")
    if rel != ".well-known/uhail.json" and any(part.startswith(".") for part in path.parts):
        raise ValueError(f"dot-path is not public: {rel}")
    if not function:
        if rel in FORBIDDEN_ROOT_FILES:
            raise ValueError(f"internal root file is not public: {rel}")
        if path.parts[0] in FORBIDDEN_PREFIXES:
            raise ValueError(f"internal prefix is not public: {rel}")
        lower_name = path.name.lower()
        if (
            path.suffix.lower() in FORBIDDEN_SUFFIXES
            or ".bak" in lower_name
            or lower_name.endswith(("~", ".swp", ".swo"))
        ):
            raise ValueError(f"backup/source/temporary file is not public: {rel}")
    elif path.parts[0] != "functions" or path.suffix != ".js":
        raise ValueError(f"invalid Pages Function path: {rel}")


def validate_source_files(data: dict[str, object]) -> tuple[list[str], list[str]]:
    static_files = exact_list(data, "static_files")
    function_files = exact_list(data, "pages_function_files")
    generated_files = build_generated_static_files(data)
    public_json = exact_list(data, "public_json_files")
    json_in_static = sorted(rel for rel in static_files if rel.endswith(".json"))
    if json_in_static != public_json:
        raise ValueError(
            "every deployed JSON file must be explicitly named in public_json_files"
        )
    if generated_files != sorted(rel for rel in generated_files if rel in static_files):
        raise ValueError("build_generated_static_files must be a subset of static_files")

    for rel in static_files:
        validate_relative_path(rel)
        if rel in generated_files:
            continue
        source = ROOT / rel
        if not source.is_file() or source.is_symlink():
            raise ValueError(f"missing or non-regular public source: {rel}")
    for rel in function_files:
        validate_relative_path(rel, function=True)
        source = ROOT / rel
        if not source.is_file() or source.is_symlink():
            raise ValueError(f"missing or non-regular Pages Function: {rel}")
    return static_files, function_files


def actual_files(root: Path) -> list[str]:
    if not root.is_dir():
        return []
    return sorted(path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file())


def function_files_on_disk() -> list[str]:
    root = ROOT / "functions"
    return sorted(
        f"functions/{path.relative_to(root).as_posix()}"
        for path in root.rglob("*")
        if path.is_file()
    )


def local_asset_target(source: Path, value: str) -> tuple[Path, str] | None:
    parsed = urlsplit(value)
    if parsed.scheme or parsed.netloc or not parsed.path:
        return None
    if parsed.path.startswith("/"):
        target = DIST / parsed.path.lstrip("/")
    else:
        target = source.parent / parsed.path
    try:
        target = target.resolve()
        target.relative_to(DIST.resolve())
    except ValueError as exc:
        raise ValueError(f"asset reference escapes public artifact: {value}") from exc
    return target, parsed.fragment


def versioned_value(source: Path, value: str) -> str:
    resolved = local_asset_target(source, value)
    if resolved is None:
        return value
    target, fragment = resolved
    if not target.is_file():
        raise ValueError(
            f"public asset reference is absent: {source.relative_to(DIST)} -> {value}"
        )
    path = urlsplit(value).path
    rendered = f"{path}?v={sha256_file(target)[:ASSET_VERSION_LENGTH]}"
    return f"{rendered}#{fragment}" if fragment else rendered


def rewrite_css_imports(static_files: list[str]) -> None:
    css_files = [DIST / rel for rel in static_files if rel.endswith(".css")]
    visiting: set[Path] = set()
    complete: set[Path] = set()

    def rewrite(path: Path) -> None:
        if path in complete:
            return
        if path in visiting:
            raise ValueError(f"cyclic public CSS import: {path.relative_to(DIST)}")
        visiting.add(path)
        text = path.read_text(encoding="utf-8")
        for match in CSS_IMPORT_PATTERN.finditer(text):
            resolved = local_asset_target(path, match.group("value"))
            if resolved is None:
                continue
            target, _fragment = resolved
            if target.suffix.lower() == ".css":
                if not target.is_file():
                    raise ValueError(
                        f"public CSS import is absent: {path.relative_to(DIST)} -> "
                        f"{match.group('value')}"
                    )
                rewrite(target)

        def replace(match: re.Match[str]) -> str:
            value = versioned_value(path, match.group("value"))
            return f"{match.group('prefix')}{value}{match.group('suffix')}"

        rendered = CSS_IMPORT_PATTERN.sub(replace, text)
        if rendered != text:
            path.write_text(rendered, encoding="utf-8")
        visiting.remove(path)
        complete.add(path)

    for path in css_files:
        rewrite(path)


def rewrite_html_asset_references(static_files: list[str]) -> None:
    for rel in static_files:
        if not rel.endswith(".html"):
            continue
        path = DIST / rel
        text = path.read_text(encoding="utf-8")

        def replace(match: re.Match[str]) -> str:
            value = versioned_value(path, match.group("value"))
            return f"{match.group('prefix')}{value}{match.group('suffix')}"

        rendered = HTML_ASSET_PATTERN.sub(replace, text)
        if rendered != text:
            path.write_text(rendered, encoding="utf-8")


def verify_versioned_asset_references(static_files: list[str]) -> list[str]:
    errors: list[str] = []
    patterns = {
        ".css": CSS_IMPORT_PATTERN,
        ".html": HTML_ASSET_PATTERN,
    }
    for rel in static_files:
        path = DIST / rel
        pattern = patterns.get(path.suffix.lower())
        if pattern is None:
            continue
        text = path.read_text(encoding="utf-8")
        for match in pattern.finditer(text):
            value = match.group("value")
            resolved = local_asset_target(path, value)
            if resolved is None:
                continue
            target, _fragment = resolved
            if not target.is_file():
                errors.append(f"missing versioned asset: {rel} -> {value}")
                continue
            expected = f"v={sha256_file(target)[:ASSET_VERSION_LENGTH]}"
            if urlsplit(value).query != expected:
                errors.append(
                    f"non-deterministic asset reference: {rel} -> {value} "
                    f"(expected ?{expected})"
                )
    return errors


def build_receipt(
    data: dict[str, object], static_files: list[str], function_files: list[str]
) -> dict[str, object]:
    static_rows = [
        {
            "deployment_path": f"/{rel}",
            "source_path": rel,
            "sha256": sha256_file(DIST / rel),
        }
        for rel in static_files
    ]
    function_rows = [
        {
            "deployment_path": rel,
            "source_path": rel,
            "sha256": sha256_file(ROOT / rel),
        }
        for rel in function_files
    ]
    return {
        "schema": "noetfield-www-public-artifact-manifest-v1",
        "source_git_sha": source_git_sha(),
        "allowlist_path": ALLOWLIST_PATH.relative_to(ROOT).as_posix(),
        "allowlist_sha256": sha256_file(ALLOWLIST_PATH),
        "asset_reference_versioning": f"sha256-{ASSET_VERSION_LENGTH}",
        "static_file_count": len(static_rows),
        "pages_function_file_count": len(function_rows),
        "artifact_file_count": len(static_rows) + len(function_rows),
        "static_files": static_rows,
        "pages_functions": function_rows,
    }


def render_receipt(receipt: dict[str, object]) -> str:
    return json.dumps(receipt, indent=2, sort_keys=True) + "\n"


def verify_exact(
    data: dict[str, object], static_files: list[str], function_files: list[str]
) -> tuple[dict[str, object], list[str]]:
    errors: list[str] = []
    if not DIST.is_dir():
        errors.append("artifact directory is absent")
        return {}, errors

    actual_static = actual_files(DIST)
    if actual_static != static_files:
        missing = sorted(set(static_files) - set(actual_static))
        unexpected = sorted(set(actual_static) - set(static_files))
        errors.extend(f"missing static artifact path: {path}" for path in missing)
        errors.extend(f"unexpected static artifact path: {path}" for path in unexpected)

    actual_functions = function_files_on_disk()
    if actual_functions != function_files:
        missing = sorted(set(function_files) - set(actual_functions))
        unexpected = sorted(set(actual_functions) - set(function_files))
        errors.extend(f"missing Pages Function: {path}" for path in missing)
        errors.extend(f"unexpected Pages Function: {path}" for path in unexpected)

    if errors:
        return {}, errors

    errors.extend(verify_version_json())
    errors.extend(verify_versioned_asset_references(static_files))
    if errors:
        return {}, errors

    receipt = build_receipt(data, static_files, function_files)
    expected_text = render_receipt(receipt)
    if not RECEIPT_PATH.is_file():
        errors.append(f"artifact manifest is absent: {RECEIPT_PATH.relative_to(ROOT)}")
    elif RECEIPT_PATH.read_text(encoding="utf-8") != expected_text:
        errors.append("artifact manifest content/hash set does not match exact artifact")
    return receipt, errors



# Corporate chrome is generated from the actual homepage navigation, not a second
# hand-maintained menu. Preserve product-specific and in-page local controls.
def unify_corporate_chrome(static_files: list[str]) -> int:
    home = (DIST / "index.html").read_text(encoding="utf-8")
    match = re.search(r'<div class="nf-ins-top-links"[^>]*>(.*?)</div>', home, re.S)
    if not match:
        raise ValueError("homepage corporate navigation missing")
    nav = match.group(1)
    routes = re.findall(r'href="([^"]+)"', nav)
    if len(routes) != 8 or any(not (DIST / x.lstrip("/") / "index.html").is_file() for x in routes):
        raise ValueError("corporate navigation does not resolve to eight public destinations")
    # Distinct product UIs, account flows and white-label surfaces retain their own chrome.
    exclusions = ("auth/", "portal/", "console/", "login/", "signup/", "app/", "gate/", "invest/", "deterministic-api/workspace/", "deterministic-api/signin/", "inquiry/", "applications/trustfield/", "tools/embed/", "trust-ledger/output", "trust-ledger/online-report/")
    common_css = """
<style id="nf-canonical-corporate-chrome">
.nf-global-bar{box-sizing:border-box;position:relative;z-index:51;background:#f6f5f2!important;color:#202927!important;border-bottom:1px solid #d5d9d2!important;margin:0;padding:0!important;font:500 13px/1.5 Inter,system-ui,sans-serif!important;text-align:left}
.nf-global-bar *{box-sizing:border-box}
.nf-global-bar .nf-global-wrap{width:min(calc(100% - 2 * clamp(16px,3vw,48px)),1560px);margin:auto;min-height:72px;display:flex;align-items:center;justify-content:space-between;gap:20px}
.nf-global-bar .nf-global-brand{display:flex;align-items:center;gap:12px;color:#202927!important;text-decoration:none!important;flex:none}
.nf-global-bar .nf-global-brand b{font-size:36px;line-height:1;font-style:italic;letter-spacing:-.09em}
.nf-global-bar .nf-global-brand strong{font-size:20px;line-height:1.05;letter-spacing:-.045em;display:block}
.nf-global-bar .nf-global-brand small{display:block;font-size:8px;letter-spacing:.2em;margin-top:5px}
.nf-global-bar .nf-global-links{display:flex;justify-content:flex-end;align-items:center;gap:clamp(9px,1.05vw,18px);flex-wrap:nowrap;min-width:0}
.nf-global-bar .nf-global-links a,.nf-global-bar .nf-global-mobile a{color:#202927!important;text-decoration:none!important;font:500 12px/1.35 Inter,system-ui,sans-serif!important;white-space:nowrap}
.nf-global-bar a:hover,.nf-global-bar a[aria-current=page]{text-decoration:underline!important;text-underline-offset:5px}
.nf-global-bar .nf-global-actions{display:flex;gap:9px;flex:none;align-items:center}
.nf-global-bar .nf-global-actions a,.nf-global-bar .nf-global-mobile .nf-global-cta{display:inline-flex;align-items:center;padding:10px 13px;border-radius:3px;border:1px solid #a5b2aa;font:600 12px/1.4 Inter,system-ui,sans-serif!important;color:#263639!important;text-decoration:none!important;white-space:nowrap;min-height:42px}
.nf-global-bar .nf-global-actions a:last-child,.nf-global-bar .nf-global-mobile .nf-global-cta{background:#263639!important;border-color:#263639!important;color:#f7f4ee!important}
.nf-global-bar .nf-global-menu{display:none}
.nf-global-bar .nf-global-menu:not([open])>.nf-global-mobile{display:none!important}
.nf-global-bar .nf-global-menu,.nf-global-bar .nf-global-mobile,.nf-global-bar .nf-global-mobile a{box-sizing:border-box;min-width:0;max-width:100%}
.nf-return-nav{box-sizing:border-box;background:#f6f5f2!important;border-bottom:1px solid #d5d9d2;color:#47544f!important;font:500 12px/1.5 Inter,system-ui,sans-serif!important;margin:0!important;padding:10px max(clamp(16px,3vw,48px),calc((100vw - 1560px)/2))!important;display:flex;flex-wrap:wrap;align-items:center;gap:8px;position:relative;z-index:1}
.nf-return-nav a{color:#263639!important;text-decoration:underline!important;text-underline-offset:3px}
.nf-return-nav span[aria-current]{overflow-wrap:anywhere;min-width:0}
.nf-return-nav a:focus-visible{outline:2px solid #263639;outline-offset:3px}

.nf-global-bar a:focus-visible,.nf-global-bar summary:focus-visible{outline:2px solid #263639!important;outline-offset:3px}
[data-nf-legacy-global]{display:none!important}
[data-nf-section-nav]{position:relative!important;top:auto!important;z-index:auto!important;background:#f6f5f2!important;color:#202927!important;border-bottom:1px solid #d5d9d2!important}
[data-nf-section-nav] .logo,[data-nf-section-nav] .brand,[data-nf-section-nav] .identity,[data-nf-section-nav] .v5-brand{display:none!important}
[data-nf-section-nav] nav a{color:#263639!important}
[data-nf-section-nav] .header-inner,[data-nf-section-nav]>.wrap{min-height:48px!important}
@media(max-width:1180px){.nf-global-bar .nf-global-links,.nf-global-bar .nf-global-actions{display:none!important}.nf-global-bar .nf-global-menu{display:block;margin:0}.nf-global-bar .nf-global-menu summary{list-style:none;cursor:pointer;padding:10px 14px;border:1px solid #a5b2aa;color:#263639;background:#f6f5f2;min-height:44px;border-radius:3px;font:600 13px/1.6 Inter,system-ui,sans-serif}.nf-global-bar .nf-global-menu summary::-webkit-details-marker{display:none}.nf-global-bar .nf-global-mobile{position:absolute;top:100%;left:0;right:0;max-height:75vh;overflow:auto;background:#f6f5f2;padding:18px 24px;border-bottom:1px solid #a5b2aa;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;box-shadow:0 10px 24px #101c1e18}.nf-global-bar .nf-global-mobile a{white-space:normal;display:flex;align-items:center;min-height:44px;border-bottom:1px solid #d5d9d2;padding:8px 0}.nf-global-bar .nf-global-mobile .nf-global-cta{padding:10px 12px;justify-content:center}}
.nf-global-bar + [data-nf-product-local]{position:relative!important;top:auto!important;min-width:0;max-width:100%;z-index:30!important}
@media(max-width:400px){.nf-global-bar .nf-global-mobile{grid-template-columns:1fr}.nf-global-bar .nf-global-wrap{gap:10px}.nf-global-bar .nf-global-brand strong{font-size:19px}}
/* Restore contrast and corporate palette only on the public corporate pages. */
body[data-nf-corporate-palette]{--nf-e-paper:#f6f5f2;--nf-e-ink:#202927;--nf-e-muted:#47544f;--nf-e-cobalt:#263639;--nf-e-blue-dark:#234b49;--nf-e-pale:#e6eae3;--nf-e-line:#d5d9d2;--nf-e-navy:#101c1e}
body[data-nf-corporate-palette].nf-editorial{background:#f6f5f2!important;color:#202927}
body[data-nf-corporate-palette] .nf-corp-footer{background:#101c1e!important;color:#f7f4ee!important;border-color:#52635f!important}
body[data-nf-corporate-palette] .nf-corp-footer .nf-corp-brand,body[data-nf-corporate-palette] .nf-corp-footer .nf-corp-brand__mark,body[data-nf-corporate-palette] .nf-corp-footer .nf-corp-brand small{color:#f7f4ee!important;-webkit-text-fill-color:#f7f4ee!important}
body[data-nf-corporate-palette] .nf-corp-footer p,body[data-nf-corporate-palette] .nf-corp-footer nav a,body[data-nf-corporate-palette] .nf-corp-footer__base{color:#c6d0c9!important}
body[data-nf-corporate-palette] .nf-corp-footer nav strong{color:#dcc2a2!important}
body[data-nf-corporate-palette] .nf-e-action,body[data-nf-corporate-palette] .nf-corp-nav__cta,body[data-nf-corporate-palette] .nf-editorial .nav-cta{background:#263639!important;border-color:#263639!important;color:#f7f4ee!important}
body[data-nf-corporate-palette].nf-e-engineering .button:not(.secondary):not(.light),body[data-nf-corporate-palette].nf-e-operations .btn:not(.alt),body[data-nf-corporate-palette].nf-e-operations .navcta{background:#263639!important;border-color:#263639!important;color:#f7f4ee!important}
body[data-nf-corporate-palette].nf-e-engineering .audience>span{color:#47544f!important}
body[data-nf-corporate-palette].nf-e-engineering .hero h1,body[data-nf-corporate-palette].nf-e-engineering .hero h1 em{color:#202927!important}
body[data-nf-corporate-palette].nf-e-engineering .hero-description{color:#47544f!important}
body[data-nf-corporate-palette].nf-e-engineering .partnership,body[data-nf-corporate-palette].nf-e-operations .visual,body[data-nf-corporate-palette].nf-e-operations .nf-cos-proof{background:#101c1e!important}
body[data-nf-corporate-palette].nf-e-engineering .partnership p{color:#c6d0c9!important}
body[data-nf-corporate-palette].nf-e-engineering .partnership .eyebrow{color:#dcc2a2!important}
body[data-nf-corporate-palette].nf-e-operations .nf-cos-proof .proof-item{background:#263639!important}
body[data-nf-corporate-palette].nf-e-capital .btn--dark,body[data-nf-corporate-palette].nf-e-capital .nav-cta,body[data-nf-corporate-palette].nf-e-community .button--primary,body[data-nf-corporate-palette].nf-e-community .join,body[data-nf-corporate-palette].nf-e-institutional .im-cta:not(.im-secondary){background:#263639!important;border-color:#263639!important;color:#f7f4ee!important}
body[data-nf-corporate-palette] a:focus-visible,body[data-nf-corporate-palette] button:focus-visible,body[data-nf-corporate-palette] summary:focus-visible{outline-color:#52766b!important}
</style>
"""
    from html import escape, unescape
    from xml.etree import ElementTree as ET
    sitemap_routes = {urlsplit(e.text or "").path for e in ET.parse(DIST / "sitemap.xml").getroot().iter() if e.tag.endswith("}loc") or e.tag == "loc"}
    count = 0
    for rel in static_files:
        if not rel.endswith(".html") or rel == "index.html" or rel.startswith("assets/partials/"):
            continue
        path = DIST / rel
        html = path.read_text(encoding="utf-8")
        route = "/" + rel.removesuffix("index.html")
        if route not in sitemap_routes and rel.startswith(exclusions):
            continue
        if re.search(r'<meta\b[^>]*http-equiv=["\']?refresh\b', html, re.I):
            continue
        body = re.search(r"<body\b[^>]*>", html, re.I)
        if not body:
            continue
        # Existing public corporate shell, editorial surfaces and offer detail pages.
        first = re.search(r"<header\b[^>]*>.*?</header>", html[body.end():], re.S | re.I)
        header = first.group() if first else ""
        existing_corporate = ("nf-editorial" in body.group() or "nf-corp" in body.group() or 'id="nfHeader"' in header or rel.startswith("solutions/offers/") or rel.startswith("onchain/"))
        if route not in sitemap_routes and not existing_corporate:
            continue
        # Preserve local menus, including engineering's tested in-page mobile toggle.
        # Pure global legacy nav is superseded; shell DOM stays available to RID and intake code.
        local = bool(re.search(r'href="#[^"]+"', header)) or rel.startswith("onchain/") or rel in {"engineering/index.html", "company-os/index.html", "real-world-capital/index.html"}
        flag = "data-nf-product-local" if rel.startswith("onchain/") else ("data-nf-section-nav" if local else "data-nf-legacy-global")
        is_menu = bool(re.search(r'<nav\b|id="nfHeader"|aria-label="Primary navigation"', header, re.I))
        legacy = header.replace("<header", "<header "+flag, 1) if existing_corporate and is_menu else header
        parents = [p for p in sitemap_routes if p != "/" and p != route and p.endswith("/") and route.startswith(p)]
        parent = max(parents, key=len, default="/")
        title_match = re.search(r"<title[^>]*>(.*?)</title>", html, re.S|re.I)
        title = unescape(re.sub(r"<[^>]+>", "", title_match.group(1))).strip() if title_match else route.strip("/").replace("-", " ")
        title = re.split(r"\s+[|—]\s+", title, maxsplit=1)[0]
        label = parent.rstrip("/").split("/")[-1].replace("-", " ").title()
        breadcrumb = '<nav class="nf-return-nav" aria-label="Breadcrumb"><a href="/">Home</a>'
        if parent != "/":
            breadcrumb += '<span aria-hidden="true">/</span><a href="'+escape(parent,quote=True)+'">'+escape(label)+'</a>'
        breadcrumb += '<span aria-hidden="true">/</span><span aria-current="page">'+escape(title)+'</span></nav>'
        def active(m):
            href = m.group(1)
            return m.group(0).replace(">", ' aria-current="page">', 1) if route == href or route.startswith(href) else m.group(0)
        menu = re.sub(r'<a href="([^"]+)">[^<]+</a>', active, nav)
        actions = '<a href="/investors/">For Investors</a><a href="/engineering/#project-enquiry">Discuss a Project ↗</a>'
        global_header = '<div class="nf-global-bar" role="banner" data-nf-global-nav><div class="nf-global-wrap"><a class="nf-global-brand" href="/" aria-label="Noetfield Systems homepage"><b aria-hidden="true">N</b><span><strong>Noetfield</strong><small>SYSTEMS</small></span></a><nav class="nf-global-links" aria-label="Corporate navigation">'+menu+'</nav><div class="nf-global-actions">'+actions+'</div><details class="nf-global-menu"><summary>Menu ☰</summary><nav class="nf-global-mobile" aria-label="Corporate mobile navigation">'+menu+'<a href="/investors/">For Investors</a><a class="nf-global-cta" href="/engineering/#project-enquiry">Discuss a Project ↗</a></nav></details></div></div>'
        start, end = (body.end()+first.start(), body.end()+first.end()) if first else (body.end(),body.end())
        rendered = html[:start]+global_header+breadcrumb+legacy+html[end:]
        if existing_corporate:
            rendered = rendered.replace(body.group(), body.group()[:-1]+" data-nf-corporate-palette>", 1)
        rendered = re.sub(r"</head>", lambda _:common_css+"</head>", rendered, count=1, flags=re.I)
        path.write_text(rendered, encoding="utf-8")
        count += 1
    return count


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("build", "verify"), required=True)
    args = parser.parse_args()

    try:
        data = load_allowlist()
        static_files, function_files = validate_source_files(data)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"FAIL public artifact allowlist: {exc}")
        return 1

    if args.mode == "build":
        if not DIST.is_dir():
            print("FAIL public artifact build: www-pages-dist must be recreated first")
            return 1
        if actual_files(DIST):
            print("FAIL public artifact build: www-pages-dist must start empty")
            return 1
        generated_files = build_generated_static_files(data)
        for rel in static_files:
            if rel in generated_files:
                continue
            destination = DIST / rel
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / rel, destination)
        try:
            applied = apply_metadata_to_artifact(ROOT, DIST, [
                rel for rel in static_files if rel.endswith(".html")
            ])
            corporate_pages = unify_corporate_chrome(static_files)
            print(f'CORPORATE_CHROME_PAGES={corporate_pages}', flush=True)
            rewrite_css_imports(static_files)
            rewrite_html_asset_references(static_files)
            if "version.json" in generated_files:
                write_version_json()
        except (OSError, UnicodeError, ValueError) as exc:
            print(f"FAIL public artifact asset versioning: {exc}")
            return 1
        receipt = build_receipt(data, static_files, function_files)
        RECEIPT_PATH.parent.mkdir(parents=True, exist_ok=True)
        RECEIPT_PATH.write_text(render_receipt(receipt), encoding="utf-8")
        print(
            "build-public-www-artifact: "
            f"{len(static_files)} static + {len(function_files)} function files; "
            f"social_metadata={applied}"
        )
        return 0

    receipt, errors = verify_exact(data, static_files, function_files)
    if errors:
        for error in errors:
            print(f"FAIL public artifact: {error}")
        return 1
    receipt_hash = sha256_file(RECEIPT_PATH)
    print(
        "verify-public-www-artifact: PASS "
        f"({receipt['artifact_file_count']} files, manifest_sha256={receipt_hash})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
