"""Public HTML must align with final GTM simplification (no legacy surfaces)."""

from pathlib import Path
import json
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]

FORBIDDEN_IN_HOME = (
    "Cross-Border Payments",
    "Payment Intent",
    "FX Calculator",
    "Active Corridors",
    "Submit Payment",
)

TIER_PAGES = (
    "index.html",
    "governance/index.html",
    "enterprise/index.html",
    "trust-brief/index.html",
    "copilot/index.html",
    "console/index.html",
)

PILOT_CTA = "Apply for pilot"


def test_homepage_has_no_prohibited_payment_language() -> None:
    text = (ROOT / "index.html").read_text(encoding="utf-8")
    for phrase in FORBIDDEN_IN_HOME:
        assert phrase not in text, f"index.html still contains: {phrase}"


def test_homepage_is_corporate_entry_surface() -> None:
    """`/` explains the company narrative, proof focus, and contact paths."""
    text = (ROOT / "index.html").read_text(encoding="utf-8")
    lower = text.lower()
    assert "nf-corp" in text
    assert "noetfield-corporate-v1.css" in text
    assert "/system/" in text
    assert "/applications/" in text
    assert "/about/" in text
    assert "/proof/" in text
    assert "/public-interest/" in text
    assert "/invest/" not in text
    assert "trustfield" in lower
    assert "invest in noetfield" not in lower
    assert "sourceb" not in lower


def test_governance_page_states_copilot_positioning() -> None:
    text = (ROOT / "governance" / "index.html").read_text(encoding="utf-8").lower()
    assert "governance" in text
    assert "the audit trail your copilot deployment will be asked for later" in text
    assert "apply for pilot" in text
    assert "eu ai act art. 12" in text
    assert "tamper-evident" in text


def test_corporate_header_uses_three_worlds_and_preserves_specializations() -> None:
    text = (ROOT / "assets" / "partials" / "header.html").read_text(encoding="utf-8")
    for route in ("/work-with-us/", "/company-os/", "/onchain/", "/governance/", "/investors/"):
        assert route in text
    assert "Start a Request" in text


def test_public_www_has_no_design_partner_language() -> None:
    paths = (
        "index.html",
        "copilot/pilot/index.html",
        "templates/index.html",
        "assets/partials/header.html",
        "assets/partials/footer.html",
        "investors/index.html",
    )
    for rel in paths:
        text = (ROOT / rel).read_text(encoding="utf-8").lower()
        assert "design-partner" not in text, rel
        assert "design partner" not in text, rel


def test_public_www_has_no_legacy_comparison_headlines() -> None:
    text = (ROOT / "investors/index.html").read_text(encoding="utf-8")
    assert "Available now vs what capital accelerates" not in text


def test_homepage_section_count_bounded_for_documentary_corporate_story() -> None:
    text = (ROOT / "index.html").read_text(encoding="utf-8")
    count = text.count("<section")
    assert count <= 13, f"homepage has {count} sections; expected ≤13 (homepage v5 including 2 cinematic editorial chapters)"


def test_homepage_corporate_structure_locked() -> None:
    """Canonical v2 company entry — governed execution, live founder-operated alpha."""
    text = (ROOT / "index.html").read_text(encoding="utf-8")
    assert "nf-corp" in text
    for label in (
        "SOFTWARE CREATION · REAL SOURCE · INDEPENDENT EVIDENCE",
        "From ambitious ideas to real, editable software.",
        "Make your next move operational.",
        "Governed replacement",
        "Claims-boundary correction",
        "TrustField",
        "TRY THE CURRENT APP",
        "EXAMINE A VERIFIED RUN",
        "/assets/noetfield-home-v2.css",
        "/system/",
        "/applications/",
    ):
        assert label in text
    assert "SourceB" not in text
    assert "Investor Workflows" not in text
    assert "/invest/" not in text
    assert "nfLiveProofHero" not in text
    assert "nfScenarioDeck" not in text


def test_pilot_page_template_deploy_cta() -> None:
    text = (ROOT / "copilot" / "pilot" / "index.html").read_text(encoding="utf-8")
    assert "Deploy Copilot Governance Template" in text
    assert "nf-template-deploy" in text


def test_pilot_page_has_lane_depth_blocks() -> None:
    text = (ROOT / "copilot" / "pilot" / "index.html").read_text(encoding="utf-8")
    for needle in ("Digital trust lane", "Governance gaps", "Buyer voices", "Policy-bound workflows"):
        assert needle in text, needle


def test_global_intake_wiring_on_www() -> None:
    # Direction gate homepage intentionally has no intake JS — forms live on field pages.
    contact = (ROOT / "contact" / "index.html").read_text(encoding="utf-8")
    assert "nfContactForm" in contact
    assert "data-nf-intake-form" in contact
    investors = (ROOT / "investors" / "index.html").read_text(encoding="utf-8")
    # Investor page may be gate-style (company evaluate) without the diligence form embed.
    assert "/invest/" in investors or "nfInvestorForm" in investors or "/proof/" in investors
    routes = json.loads((ROOT / "governance" / "www-pages-routes.json").read_text(encoding="utf-8"))
    assert "/api/health" in json.dumps(routes)
    assert (ROOT / "api" / "public" / "chat" / "index.js").is_file()
    assert (ROOT / "api" / "intake.js").is_file()
    intake_api = (ROOT / "api" / "intake.js").read_text(encoding="utf-8")
    assert "sendIntakeEmails" in intake_api
    forms_js = (ROOT / "assets" / "noetfield-forms.js").read_text(encoding="utf-8")
    assert "nfSandboxForm" in forms_js


def test_governance_page_multi_product_playground() -> None:
    text = (ROOT / "governance" / "index.html").read_text(encoding="utf-8")
    assert "nf-live-proof-lanes" in text
    assert "nf-product-lane-strip" in text
    assert "Governance specialist" in text
    assert "agentic-specialist" in text
    assert "Trust Brief" in text
    assert "Bank Pilot" in text
    assert "Export assurance" in text
    assert "Explore product lanes" in text
    js = (ROOT / "assets" / "noetfield-live-proof.js").read_text(encoding="utf-8")
    assert "trust_brief" in js
    assert "bank_board_report" in js
    assert "bank_agentic_aml_triage" in js
    assert "agentic_workflow" in js
    assert "specialist_investigate" in js
    assert 'specialist: "Governance specialist"' in js
    assert "vc_shadow_evaluate" in js
    assert 'investor: "VC diligence"' in js
    assert "partner_claims_intake" in js
    assert "partner_agent_handoff" in js
    assert "confidenceFromRisk" in js
    assert "risk_score" in js
    assert "localEvaluateIntent" in js
    assert "RID-MAC-" in js


def test_investor_diligence_vault_page() -> None:
    text = (ROOT / "investors" / "diligence" / "index.html").read_text(encoding="utf-8")
    assert "Investor Diligence Vault" in text
    assert "nfInvestorDiligenceForm" in text
    assert 'data-intake-vector="investor-diligence"' in text
    assert "Shadow Governance Brief" in text
    assert "nf-vault-checklist" in text
    investors = (ROOT / "investors" / "index.html").read_text(encoding="utf-8")
    # Public investor hub remains an informational company-evaluation surface;
    # the detailed diligence vault stays on its scoped route.
    assert "/proof/" in investors or "/invest/" in investors or "/investors/diligence/" in investors


def test_msp_end_client_buyer_block() -> None:
    text = (ROOT / "msp" / "index.html").read_text(encoding="utf-8")
    assert "msp-end-client" in text
    assert "End client" in text
    assert "/copilot/pilot/" in text


def test_status_intake_health_widget() -> None:
    text = (ROOT / "status" / "index.html").read_text(encoding="utf-8")
    assert "data-intake-health-host" in text
    assert "noetfield-intake-status.js" in text


def test_next_steps_hub_page() -> None:
    text = (ROOT / "next" / "index.html").read_text(encoding="utf-8")
    assert "next-buyer" in text
    assert "next-investor" in text
    assert "next-ops" in text
    assert "Enterprise standard" in text
    assert "founder never" not in text.lower()
    assert "noetfield-intake-status.js" in text


def test_work_with_us_program_page() -> None:
    text = (ROOT / "work-with-us" / "index.html").read_text(encoding="utf-8")
    for marker in (
        "Work With Noetfield", "Founder or cofounder", "Human specialist",
        "AI agent with responsible operator",
        "Investor or ecosystem contributor", "nfCorporateCollaborationForm",
        "nfCorporateCollaborationStatus", 'name="consent"',
        "/investors/", "noetfield-collaboration-entry.js", "noetfield-intake-core.js",
    ):
        assert marker in text


def test_engineering_and_talent_streams_are_independent() -> None:
    talent = (ROOT / "work-with-us" / "index.html").read_text(encoding="utf-8")
    engineering = (ROOT / "engineering" / "index.html").read_text(encoding="utf-8")
    assert 'data-collab-role="client"' not in talent
    assert 'data-collab-role="technology"' not in talent
    assert 'id="engineering-form"' in engineering
    assert "NFIntakeCore.postIntake" in engineering
    assert 'name="engagement"' in engineering
    assert '/engineering/' in talent


def test_async_intake_core_wired_on_apply_forms() -> None:
    core = (ROOT / "assets" / "noetfield-intake-core.js").read_text(encoding="utf-8")
    assert "submitAsync" in core
    assert "work-with-us" in core
    pilot = (ROOT / "copilot" / "pilot" / "index.html").read_text(encoding="utf-8")
    partner = (ROOT / "work-with-us" / "index.html").read_text(encoding="utf-8")
    for text, status_id in ((pilot, "nfPilotApplyStatus"), (partner, "nfCorporateCollaborationStatus")):
        assert "noetfield-intake-core.js" in text
        assert status_id in text
    pilot_js = (ROOT / "assets" / "noetfield-pilot-intake.js").read_text(encoding="utf-8")
    partner_js = (ROOT / "assets" / "noetfield-collaboration-entry.js").read_text(encoding="utf-8")
    assert "NFIntakeCore.submitAsync" in pilot_js
    assert "NFIntakeCore.submitAsync" in partner_js
    assert "location.href" not in pilot_js
    assert "location.href" not in partner_js


def test_intake_api_uses_core() -> None:
    api_js = (ROOT / "assets" / "noetfield-intake-api.js").read_text(encoding="utf-8")
    assert "NFIntakeCore" in api_js
    intake_html = (ROOT / "trust-brief" / "intake" / "index.html").read_text(encoding="utf-8")
    assert "noetfield-intake-core.js" in intake_html


def test_pilot_intake_hides_legacy_sticky_and_prepare() -> None:
    js = (ROOT / "assets" / "noetfield-intake-pilot-mode.js").read_text(encoding="utf-8")
    assert "intakeStickyCta" in js
    assert "tbPrepareTrustBrief" in js
    assert "sticky.hidden = true" in js or "sticky) sticky.hidden = true" in js


def test_pilot_intake_page_has_governance_pack_mode() -> None:
    text = (ROOT / "trust-brief" / "intake" / "index.html").read_text(encoding="utf-8")
    assert "noetfield-intake-pilot-mode.js" in text
    assert "intakeHeroPilot" in text
    assert "Copilot Governance Pack" in text
    assert "Submit pilot application" in text
    assert "tb_pilot_band" in text


def test_positioning_locked_sentence() -> None:
    text = (ROOT / "POSITIONING.md").read_text(encoding="utf-8")
    assert (
        "Governance Execution Infrastructure that evaluates AI-driven operational intent before execution in regulated environments."
        in text
    )


def test_offerings_locked_three_tiers() -> None:
    text = (ROOT / "OFFERINGS_LOCKED.md").read_text(encoding="utf-8")
    assert "Trust Brief" in text
    assert "$10,000" in text or "$10k" in text.lower()
    assert "Copilot Governance Pack" in text
    assert "Bank Pilot" in text
    assert "interest=pilot" in text.lower()
    assert "v6.1" not in text


def test_enterprise_page_structure() -> None:
    text = (ROOT / "enterprise" / "index.html").read_text(encoding="utf-8")
    assert PILOT_CTA in text
    assert "10,000" in text or "$10k" in text.lower()
    assert "regulated" in text.lower()
    assert "Golden Edge" not in text


def test_directory_redirects_home() -> None:
    text = (ROOT / "directory" / "index.html").read_text(encoding="utf-8")
    assert 'url="/"' in text or 'url=/' in text


def test_resources_redirects_enterprise() -> None:
    text = (ROOT / "resources" / "index.html").read_text(encoding="utf-8")
    assert "/enterprise/" in text


def test_gate_index_redirects_enterprise() -> None:
    text = (ROOT / "gate" / "index.html").read_text(encoding="utf-8")
    assert "/enterprise/" in text


def test_trust_ledger_explainer_not_subscription() -> None:
    text = (ROOT / "trust-ledger" / "index.html").read_text(encoding="utf-8")
    assert "Trust Ledger" in text
    assert "tamper-evident" in text.lower() or "evaluate" in text.lower()
    assert "stripe-buy-button" not in text.lower()
    assert 'http-equiv="refresh"' not in text


def test_offerings_strip_partial_exists() -> None:
    text = (ROOT / "assets" / "partials" / "offerings-strip.html").read_text(encoding="utf-8")
    assert "Book Diagnostic" in text or "Diagnostic" in text
    assert "/intelligence/intake/" in text
    assert "Copilot" in text


def test_footer_partial_corporate_navigation() -> None:
    text = (ROOT / "assets" / "partials" / "footer.html").read_text(encoding="utf-8")
    for marker in ("Build a Business", "Transform Operations", "Bring Value Onchain",
                   "Corporate manifest", "Independent", "/proof/", "/investors/"):
        assert marker in text


def test_intelligence_diagnostic_intake_page() -> None:
    text = (ROOT / "intelligence" / "intake" / "index.html").read_text(encoding="utf-8")
    assert "nfIntelligenceDiagnosticForm" in text
    assert 'data-intake-vector="intelligence-diagnostic"' in text
    assert 'data-intake-sku="intelligence-diagnostic"' in text
    assert "$2,500" in text


def test_tier_pages_have_shell_and_cta() -> None:
    for rel in TIER_PAGES:
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert 'name="viewport"' in text, rel
        if rel == "index.html":
            assert "nf-corp" in text, rel
            assert "/system/" in text, rel
            assert "/applications/" in text, rel
            assert "/proof/" in text, rel
            continue
        # Institutional pages: shell OR nf-gate migration.
        assert "nfHeader" in text or "nf-gate" in text, rel
        if "nf-gate" not in text:
            assert PILOT_CTA in text, rel


def test_pilot_page_full_landing() -> None:
    text = (ROOT / "copilot" / "pilot" / "index.html").read_text(encoding="utf-8")
    assert "GTM-locked pilot success signals" in text
    assert "Pilot deliverables" in text
    assert "interest=pilot" in text
    assert "QuickScan" in text


def test_bank_grade_p0_pages_have_responsive_shell() -> None:
    for rel in ("bank-pilot/index.html", "enterprise/index.html", "trust-brief/intake/index.html"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert 'name="viewport"' in text, rel
        assert "noetfield-tokens.css" in text, rel
        assert "nfHeader" in text or "nf-page" in text or "wrap" in text, rel


def test_bank_grade_html_smoke_script() -> None:
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "smoke_bank_grade_html.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_public_site_health_script() -> None:
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "audit_public_site_health.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_product_brief_external_only() -> None:
    text = (ROOT / "PRODUCT_BRIEF.md").read_text(encoding="utf-8")
    assert "Golden Edge" not in text
    assert "GCIP" not in text


def test_internal_docs_still_present_for_repo() -> None:
    assert (ROOT / "NORTH_STAR.md").is_file()
    assert (ROOT / "PRODUCT_TRUTH.md").is_file()
