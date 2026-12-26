"""Site-audit machine — receipts, lenses, crawl guards."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_site_audit_registry_locked_files_exist() -> None:
    for rel in (
        "data/nf-site-audit-registry-v1.json",
        "docs/www/NF_SITE_AUDIT_MACHINE_LOCKED_v1.md",
        "scripts/site_audit/lenses/noetfield-lenses-v1.json",
        "scripts/site_audit/lenses/noetfield-pricing-table.json",
        "scripts/nf_site_audit_v1.py",
        "scripts/verify-site-audit.sh",
    ):
        assert (ROOT / rel).is_file(), rel


def test_site_audit_disk_run_p0_clean() -> None:
    import subprocess

    proc = subprocess.run(
        ["python3", "scripts/nf_site_audit_v1.py", "--mode", "disk", "--fail-on", "P0", "--json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "P0=0" in proc.stdout or "PASS" in proc.stdout


def test_latest_receipt_has_schema_v2() -> None:
    manifest = ROOT / "reports" / "www-audit" / "MANIFEST.json"
    if not manifest.is_file():
        return
    data = json.loads(manifest.read_text(encoding="utf-8"))
    assert data.get("receipts"), "manifest should list receipts"
    receipt_path = ROOT / data["receipts"][0]["path"]
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt.get("schema") == "nf-site-audit-receipt-v2"
    assert "/Users/" not in json.dumps(receipt)


def _load_module(path: str, name: str):
    import importlib.util

    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_superseded_proof_route_is_statically_noindex_nofollow() -> None:
    import re

    page = (ROOT / "proof/noetfield/index.html").read_text(encoding="utf-8")
    match = re.search(
        r'<meta\s+name=["\']robots["\']\s+content=["\']([^"\']+)["\']',
        page,
        re.IGNORECASE,
    )
    assert match is not None, "superseded page must have a robots meta tag"
    directives = {part.strip().lower() for part in match.group(1).split(",")}
    assert {"noindex", "nofollow"}.issubset(directives)
    assert "index" not in directives


def test_superseded_proof_route_cannot_be_reopened_for_indexing() -> None:
    module = _load_module(
        "scripts/open_public_pages_for_index_v1.py",
        "open_public_pages_for_index_v1",
    )
    assert module.must_stay_noindex("/proof/noetfield/")


def test_superseded_proof_route_is_absent_from_sitemap() -> None:
    import xml.etree.ElementTree as ET

    root = ET.parse(ROOT / "sitemap.xml").getroot()
    namespace = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    locations = {
        node.text.strip()
        for node in root.findall("sm:url/sm:loc", namespace)
        if node.text
    }
    assert "https://www.noetfield.com/proof/noetfield/" not in locations


def test_superseded_reconciliation_checks_real_robots_directives() -> None:
    module = _load_module(
        "scripts/nf_sff_final_reconciliation_v1.py",
        "nf_sff_final_reconciliation_v1",
    )
    findings = module.route_audit()["findings"]
    retired_route_findings = [
        finding for finding in findings
        if finding.get("route") in {"/proof/noetfield/", "sitemap.xml"}
    ]
    assert retired_route_findings == [], retired_route_findings
