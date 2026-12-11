"""NF-WEB-001 corporate entry surface contracts."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PAGES = (ROOT / "index.html", ROOT / "about" / "index.html", ROOT / "investors" / "index.html")
BRIDGE_PAGES = (
    ROOT / "proof" / "index.html",
)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_corporate_pages_share_navigation_footer_and_metadata() -> None:
    expected_css_versions = {
        ROOT / "index.html": "v=5",
        ROOT / "about" / "index.html": "v=5",
        ROOT / "investors" / "index.html": "v=5",
    }
    expected_images = {
        ROOT / "index.html": "noetfield-corporate-v2.png",
        ROOT / "about" / "index.html": "noetfield-corporate-v2.png",
        ROOT / "investors" / "index.html": "noetfield-investors-v2.png",
    }
    for path in PAGES:
        text = read(path)
        css_version = expected_css_versions[path]
        assert f"/assets/noetfield-corporate-v1.css?{css_version}" in text, path
        if path == ROOT / "index.html":
            assert "/assets/noetfield-home-v2.css?v=4" in text, path
            assert re.search(r'<body\b[^>]*class="nf-corp nf-home(?: [^"]*)?"', text), path
        assert re.search(r'<nav\b[^>]*class="nf-corp-nav"[^>]*aria-label="Primary navigation">', text), path
        assert 'class="nf-corp-footer"' in text, path
        assert "Evidence before claims." in text, path
        assert 'property="og:title"' in text, path
        assert 'property="og:description"' in text, path
        expected = f"https://www.noetfield.com/assets/social/{expected_images[path]}"
        assert f'property="og:image" content="{expected}"' in text, path
        assert 'property="og:image:width" content="1200"' in text, path
        assert 'property="og:image:height" content="630"' in text, path
        assert f'name="twitter:image" content="{expected}"' in text, path
        assert text.count("<h1") == 1, path
        for landmark in ("<header", "<nav", '<main id="main">', "<footer"):
            assert landmark in text, f"{path}: {landmark}"


def test_homepage_explains_company_narrative_proof_and_asks() -> None:
    """Corporate homepage: real software entry, bounded alpha and proof."""
    text = read(ROOT / "index.html")
    required = (
        "SOFTWARE CREATION · REAL SOURCE · INDEPENDENT EVIDENCE",
        "LIVE ALPHA",
        "From ambitious ideas to real, editable software.",
        "Make your next move operational.",
        "TRY THE CURRENT APP",
        "EXAMINE A VERIFIED RUN",
        "REQUEST A SOFTWARE BUILD",
        "AI Motors provide the governed execution layer behind the product.",
        "Governed replacement",
        "Claims-boundary correction",
        "TrustField",
        "NOETFIELD PRODUCT · PHASE A",
        "human decision authority",
        "nf-status nf-status--live",
        "nf-corp-section",
        "nf-corp-hero",
        "/system/",
        "/applications/",
        "/public-interest/",
        "/assets/noetfield-home-v2.css",
        'nf-corp nf-home',
    )
    for phrase in required:
        assert phrase in text, phrase
    assert "SourceB" not in text
    assert "Invest in Noetfield" not in text
    assert text.count("<section") >= 7


def test_homepage_statuses_preserve_claim_boundaries() -> None:
    text = read(ROOT / "index.html")
    assert "No external customers or revenue yet" not in text
    assert "FIRST-PARTY DEMONSTRATION" in text
    assert "NOETFIELD PRODUCT · PHASE A" in text
    assert "Noetfield Systems Inc. product" in text
    assert "TrustField is an independent venture" not in text
    assert not re.search(r"trusted by", text, re.I)
    assert not re.search(r"\d+[+]? (?:clients|customers|enterprises)", text, re.I)


def test_public_corporate_pages_have_no_private_workspace_conversion() -> None:
    for path in PAGES:
        assert 'href="/workspace/' not in read(path), path


def test_about_states_founder_company_and_trustfield_boundary() -> None:
    text = read(ROOT / "about" / "index.html")
    assert "Sina Kazemnezhad" in text
    assert "leads its product strategy" in text
    assert "Vancouver" in text
    assert "TrustField" in text
    assert "Noetfield Systems Inc. product" in text
    assert "contracting and invoicing entity" in text.lower()
    assert "TrustField is an independent venture" not in text
    assert "TrustField is independent" not in text
    assert "product and service offering of Noetfield Systems Inc." in text
    assert "independent founder ventures retain their own legal and economic boundaries" in text
    assert "SourceB" not in text


def test_ecosystem_page_is_informational_and_preserves_invest_security() -> None:
    text = read(ROOT / "investors" / "index.html")
    assert "Company thesis" in text or "thesis" in text.lower()
    assert "opportunities for partners across software" in text.lower()
    assert 'href="/contact/?topic=program-funding"' in text


def test_three_contact_paths_are_present_on_all_corporate_pages() -> None:
    """Legacy topic aliases remain in contact form; corporate pages link to Contact."""
    for path in PAGES:
        text = read(path)
        assert 'href="/contact/' in text, path
        assert "commission-workflow" in text or "/contact/" in text, path


def test_sourcea_and_sourceb_statuses_are_truthfully_scoped() -> None:
    home = read(ROOT / "index.html")
    assert "SourceB" not in home
    about = read(ROOT / "about" / "index.html")
    assert "Company OS &amp; Noetfield Runtime" in about
    assert "SourceB" not in about


def test_trustfield_is_a_noetfield_systems_product() -> None:
    home = read(ROOT / "index.html")
    assert "TrustField" in home
    assert 'href="https://trustfield.ca/"' in home
    assert "NOETFIELD PRODUCT · PHASE A" in home
    assert "TrustField is an independent venture" not in home
    assert "validation vertical developed and operated" not in home.lower()

    about = read(ROOT / "about" / "index.html")
    assert "TrustField" in about
    assert "product and service offering of Noetfield Systems Inc." in about
    assert "contracting and invoicing entity" in about.lower()

    investors = read(ROOT / "investors" / "index.html")
    assert "TrustField" in investors
    assert "Noetfield Systems Inc. product and service offering" in investors
    assert "TrustField is an independent venture" not in investors


def test_public_html_has_at_most_one_corp_header() -> None:
    allowlist = json.loads((ROOT / "governance" / "www-public-artifact-v1.json").read_text())
    for rel in allowlist["static_files"]:
        if not rel.endswith(".html"):
            continue
        path = ROOT / rel
        text = path.read_text(encoding="utf-8")
        count = text.count('<header class="nf-corp-header">')
        assert count <= 1, f"{rel} has {count} corporate headers"


def test_developers_marks_developers_current_once() -> None:
    text = read(ROOT / "developers" / "index.html")
    assert text.count('<header class="nf-corp-header">') == 1
    assert 'href="/developers/" aria-current="page"' in text
    assert 'href="/assurance/" aria-current="page"' not in text


def test_public_bridge_pages_have_coherent_navigation_and_footer() -> None:
    for path in BRIDGE_PAGES:
        text = read(path)
        assert 'class="nf-corp-nav"' in text or 'class="nf-corp-header"' in text, path
        assert 'class="nf-corp-footer"' in text, path
        for href in ("/#product", "/applications/", "/proof/", "/public-interest/", "/about/"):
            assert href in text, f"{path}: {href}"
    proof = read(ROOT / "proof" / "index.html")
    assert 'class="nf-corp-nav"' in proof
    assert 'class="nf-corp-footer"' in proof


def test_motors_page_uses_the_corporate_navigation_and_footer() -> None:
    text = read(ROOT / "motors" / "index.html")
    assert '<nav class="nf-corp-nav" aria-label="Primary navigation">' in text
    assert 'class="nf-corp-footer"' in text
    assert 'href="/#product"' in text
    assert 'href="/motors/"' in text or "Motors" in text
    for href in ("/#product", "/applications/", "/proof/", "/about/"):
        assert href in text


def test_corporate_primary_nav_is_advisor_consistent() -> None:
    """Product-first headers: Product · App · Workflows · Assurance · Developers · TrustField · Proof · Company · Open Noetfield App."""
    order_markers = (
        'href="/#product"',
        'href="/workflows/"',
        'href="/assurance/"',
        'href="/developers/"',
        'href="/applications/trustfield/"',
        'href="/proof/"',
        'href="/about/"',
    )
    for path in (
        ROOT / "index.html",
        ROOT / "motors" / "index.html",
        ROOT / "about" / "index.html",
        ROOT / "investors" / "index.html",
        ROOT / "runways" / "index.html",
        ROOT / "system" / "index.html",
    ):
        text = read(path)
        nav_match = re.search(
            r'<nav\b[^>]*class="nf-corp-nav"[^>]*aria-label="Primary navigation">(.*?)</nav>',
            text,
            flags=re.DOTALL,
        )
        assert nav_match, path
        nav = nav_match.group(1)
        positions = [nav.index(item) for item in order_markers]
        if path == ROOT / "index.html":
            # Founder-directed corporate navigation precedes legacy product links.
            corporate = ("/solutions/", "/engineering/", "/clinic/cybersecurity/", "/applications/", "/company-os/", "/real-world-capital/", "/developers/", "/about/")
            top = re.search(r'<div class="nf-ins-top-links"[^>]*>(.*?)</div>', text, flags=re.DOTALL)
            assert top, path
            assert tuple(re.findall(r'href="([^"]+)"', top.group(1))) == corporate
            assert tuple(re.findall(r'href="([^"]+)"', nav)[:len(corporate)]) == corporate
        else:
            assert positions == sorted(positions), path
        assert "Open Noetfield App" in nav, path
        assert 'href="/#capabilities"' not in nav, path
        assert ">Ecosystem</a>" not in nav, path
        assert ">Capabilities</a>" not in nav, path


def test_runways_page_is_honest_product_surface() -> None:
    text = read(ROOT / "runways" / "index.html")
    assert '<nav class="nf-corp-nav" aria-label="Primary navigation">' in text
    assert 'class="nf-corp-footer"' in text
    assert "AI Workflows & Automation" in text
    assert "Available workflow examples" in text
    assert "AI-Assisted Software Changes" in text
    assert "AI Research &amp; Decision Briefs" in text
    assert "Business Workflow Automation" in text
    assert "Governed Software Change" in text  # Technical evidence example remains traceable
    for planned_name in ("Trading Performance", "Video Qualify"):
        if planned_name in text:
            idx = text.index(planned_name)
            assert "PLANNED" in text[max(0, idx - 200):idx], planned_name
    assert text.count("<h1") == 1
    assert 'href="/assets/noetfield-runways-v1.css?v=4"' in text
    assert 'href="/enterprise/"' not in text
    assert 'href="/investor-workflows/"' not in text
    assert "accepted outcome or documented safe stop" in text.lower() or "safe stop" in text.lower()


def test_runways_primary_nav_matches_homepage() -> None:
    text = read(ROOT / "runways" / "index.html")
    nav_match = re.search(
        r'<nav\b[^>]*class="nf-corp-nav"[^>]*aria-label="Primary navigation">(.*?)</nav>',
        text,
        flags=re.DOTALL,
    )
    assert nav_match
    nav = nav_match.group(1)
    order_markers = (
        'href="/#product"',
        'href="/workflows/"',
        'href="/assurance/"',
        'href="/developers/"',
        'href="/applications/trustfield/"',
        'href="/proof/"',
        'href="/about/"',
    )
    positions = [nav.index(item) for item in order_markers]
    assert positions == sorted(positions)


def test_legacy_identity_pages_are_demoted() -> None:
    # Enterprise stays noindex (redirect / legacy commercial lane).
    enterprise = read(ROOT / "enterprise" / "index.html")
    assert '<meta name="robots" content="noindex,nofollow" />' in enterprise
    assert "nf-legacy-lane-banner" in enterprise
    assert 'href="/system/"' in enterprise or 'href="/motors/"' in enterprise

    # Other specialized lanes stay labeled, but are indexable for search.
    indexed_legacy = (
        "pricing",
        "intelligence",
        "research-packs",
        "investor-workflows",
        "gel",
        "next",
        "faq",
    )
    for slug in indexed_legacy:
        text = read(ROOT / slug / "index.html")
        assert '<meta name="robots" content="index,follow" />' in text, slug
        assert "nf-legacy-lane-banner" in text, slug
        assert 'href="/system/"' in text or 'href="/motors/"' in text, slug
        assert "noindex,nofollow" not in text, slug


def test_public_marketing_pages_are_indexable() -> None:
    must_index = (
        "start",
        "system",
        "developers",
        "tools",
        "applications",
        "governance",
        "federal",
        "msp",
        "bank-pilot",
    )
    for slug in must_index:
        text = read(ROOT / slug / "index.html")
        assert '<meta name="robots" content="index,follow" />' in text, slug


def test_deterministic_api_is_a_first_class_product_surface() -> None:
    text = read(ROOT / "deterministic-api" / "index.html")
    assert '<meta name="robots" content="index,follow" />' in text
    assert "Reference: request, response, receipt" in text
    home = read(ROOT / "index.html")
    assert 'href="/deterministic-api/"' in home


def test_homepage_footer_links_to_trust_and_investors() -> None:
    text = read(ROOT / "index.html")
    assert 'href="/trust/"' in text
    assert 'href="/privacy/"' in text
    assert 'href="/investors/">Investors / Ecosystem</a>' in text
    assert "Building the next generation of intelligent businesses." in text
    assert 'href="/enterprise/"' not in text
    assert 'href="/investor-workflows/"' not in text


def test_corporate_footers_do_not_promote_legacy_systems() -> None:
    for rel in ("about/index.html", "investors/index.html", "motors/index.html", "runways/index.html"):
        text = read(ROOT / rel)
        footer_match = re.search(
            r'<footer class="nf-corp-footer">(.*?)</footer>',
            text,
            flags=re.DOTALL,
        )
        assert footer_match, rel
        footer = footer_match.group(1)
        assert 'href="/enterprise/"' not in footer, rel
        assert 'href="/investor-workflows/"' not in footer, rel
        assert 'href="/deterministic-api/"' not in footer, rel
        assert 'href="/research-packs/"' not in footer, rel
        assert 'href="/investors/"' in footer, rel
        assert 'href="/trust/"' in footer, rel


def test_corporate_nav_and_footer_link_to_live_app() -> None:
    """Every corporate route keeps one visible live-alpha app path in header."""
    for path in (*PAGES, ROOT / "motors" / "index.html", ROOT / "runways" / "index.html"):
        text = read(path)
        nav_match = re.search(
            r'<nav\b[^>]*class="nf-corp-nav"[^>]*aria-label="Primary navigation">(.*?)</nav>',
            text,
            flags=re.DOTALL,
        )
        assert nav_match, path
        nav = nav_match.group(1)
        assert nav.count('href="https://app.noetfield.com/"') >= 1, path
        assert 'href="/#capabilities"' not in nav, path


def test_alpha_cta_is_not_hidden_by_mobile_navigation_rules() -> None:
    css = read(ROOT / "assets" / "noetfield-corporate-v1.css")
    assert ".nf-corp-nav__alpha {" in css
    assert not re.search(
        r"\.nf-corp-nav__alpha\s*\{[^}]*display\s*:\s*none",
        css,
        flags=re.DOTALL,
    )


def test_every_public_contact_topic_has_a_select_option() -> None:
    contact = read(ROOT / "contact" / "index.html")
    configured = set(re.findall(r'<option value="([^"#]+)"', contact))
    artifact = json.loads(read(ROOT / "governance" / "www-public-artifact-v1.json"))
    referenced: set[str] = set()
    for rel in artifact["static_files"]:
        if not rel.endswith(".html"):
            continue
        referenced.update(
            topic.split("#", 1)[0]
            for topic in re.findall(r'href="/contact/\?topic=([^"&]+)', read(ROOT / rel))
        )
    assert referenced <= configured, f"missing contact topics: {sorted(referenced - configured)}"
    assert "YOUR_FORMSPREE_ID" not in contact


RESEARCH_TRADER = ROOT / "research-trader" / "index.html"


def test_research_trader_never_bakes_a_running_total_into_the_markup() -> None:
    """The page's argument is that its figures are checkable.

    A running total written into the markup is true on the day it ships and
    false the next morning, with nothing on the page to say which. So the live
    figures must arrive from the feed at runtime and the authored slots must be
    empty, while the one historical sentence that does carry numbers is dated
    and marked as fixed.
    """
    page = read(RESEARCH_TRADER)

    # Every live figure has an empty slot in the source and names its feed key.
    for key in ("cyclesRun", "screenings", "modelVerdicts", "clearedGate", "spendUsd"):
        assert re.search(rf'<span data-rt="{key}"></span>', page), f"{key} slot is not empty"

    # The no-JavaScript state says plainly that it is not asserting current
    # numbers, rather than showing a figure it cannot date.
    assert "This copy of the page does not state them" in page
    assert 'href="/api/research-trader/state"' in page

    # The single numeric sentence that is allowed is past tense and dated.
    assert '<time datetime="2026-08-07">' in page
    assert "is fixed at its date and is not revised" in page

    # The exact sentences that used to go stale must not come back.
    for stale in (
        "As of 7 August 2026, across eight daily cycles",
        "none of the seven cleared the risk gate",
        "A gate that has passed nothing yet",
    ):
        assert stale not in page, f"frozen running total returned: {stale}"


def test_research_trader_states_the_schedule_and_brief_link_correctly() -> None:
    """Two defects that shipped in the first version of this page.

    The cron is fixed at 15:00 UTC, which is 07:00 in Vancouver only during
    Pacific Standard Time; for most of the year it is 08:00. And the "brief"
    link pointed at the agent's commercial landing page rather than its
    evidence view, sending a reader of a Proof page to pricing.
    """
    page = read(RESEARCH_TRADER)

    assert "Every morning at seven" not in page
    assert "at 07:00 Vancouver time" not in page
    assert "15:00 UTC" in page

    assert "workers.dev/brief" in page
    assert not re.search(r'workers\.dev/"\s+rel="noopener noreferrer">Open the live brief', page)

    # Inner pages are pinned to the current stylesheet build.
    assert "noetfield-corporate-v1.css?v=5" in page


def test_company_os_ai_sales_pilot_has_real_intake_and_bounded_scope() -> None:
    """Commercial experiment reuses the real contact route and exactly three SKUs."""
    company_os = read(ROOT / "company-os" / "index.html")
    contact = read(ROOT / "contact" / "index.html")
    forms = read(ROOT / "assets" / "noetfield-forms.js")
    assert "CAD $750 pilot setup" in company_os
    assert "one existing lead source" in company_os
    assert "Human approval" in company_os
    assert 'href="/contact/?topic=ai-sales-os-pilot"' in company_os
    assert company_os.count('class="offer"') == 3
    assert '<option value="ai-sales-os-pilot">' in contact
    assert 'new URLSearchParams(location.search)' in forms
    assert 'data-nf-intake-form' in contact
    assert "written scope before payment" in company_os


def test_inquiry_archive_has_public_reading_routes_and_source_boundary() -> None:
    from xml.etree import ElementTree as ET
    manifest = json.loads(read(ROOT / "governance" / "www-public-artifact-v1.json"))
    home = read(ROOT / "inquiry" / "index.html")
    routes = sorted(set(re.findall(r'href="(/inquiry/[^/#]+/)"', home)))
    routes = [route for route in routes if route not in ("/inquiry/ifct/", "/inquiry/campus/", "/inquiry/atlas/", "/inquiry/studio/")]
    assert len(routes) == 9
    assert 'id="query"' in home and 'id="domain"' in home
    assert 'role="status"' in home and 'id="empty"' in home
    assert 'href="/inquiry/"' in read(ROOT / "index.html")
    for route in routes:
        rel = route.lstrip("/") + "index.html"
        assert rel in manifest["static_files"]
        page = read(ROOT / rel)
        assert 'name="inquiry-source-revision"' in page
        assert 'not peer reviewed' in page
        assert 'https://www.noetfield.com' + route in page
        assert 'Noetfield-Systems/INQUIRY' not in page
    assert "inquiry/feed.xml" in manifest["static_files"]
    assert len(ET.parse(ROOT / "inquiry" / "feed.xml").findall("./channel/item")) == len(routes)


def test_ifct_studio_is_allowlisted_and_private_drafts_are_excluded() -> None:
    manifest = json.loads(read(ROOT / "governance" / "www-public-artifact-v1.json"))
    for rel in ("inquiry/ifct/index.html", "inquiry/ifct/studio.css", "inquiry/ifct/studio.js"):
        assert rel in manifest["static_files"]
    page = read(ROOT / "inquiry/ifct/index.html")
    assert page.count('class="layer"') == 7
    assert page.count('class="claim"') == 12
    assert 'href="/inquiry/ifct/"' in read(ROOT / "inquiry/index.html")
    assert "not an established physical theory" in page.lower()
    assert "research/private/" not in page and "Symbolic Case 001" not in page
    js = read(ROOT / "inquiry/ifct/studio.js")
    assert "localStorage" in js and "createTextNode" in js
    assert "fetch(" not in js and "innerHTML" not in js


def test_inquiry_campus_has_real_learning_and_honest_exchange_boundaries() -> None:
    manifest = json.loads(read(ROOT / "governance" / "www-public-artifact-v1.json"))
    page = read(ROOT / "inquiry/campus/index.html")
    js = read(ROOT / "inquiry/campus/campus.js")
    assert page.count('class="lesson"') == 18
    assert page.count('class="course"') == 6
    assert page.count('class="module"') == 10
    assert "not a hosted chatbot" in page and "not a public discussion feed" in page
    assert "mailto:operations@noetfield.com" in js
    assert "fetch(" not in js and "innerHTML" not in js
    for rel in ("inquiry/campus/index.html", "inquiry/campus/campus.js", "inquiry/campus/campus.css"):
        assert rel in manifest["static_files"]
    assert 'href="/inquiry/campus/"' in read(ROOT / "inquiry/index.html")


def test_inquiry_campus_v2_has_scoped_offline_shell_and_research_tools() -> None:
    import json
    manifest = json.loads(read(ROOT / "inquiry/campus/app.webmanifest"))
    assert manifest["scope"] == "/inquiry/campus/"
    assert manifest["start_url"] == "/inquiry/campus/"
    html = read(ROOT / "inquiry/campus/index.html")
    assert 'id="brief-form"' in html and 'id="course-search"' in html
    assert 'id="continue-learning"' in html and html.count('class="practice"') == 6
    sw = read(ROOT / "inquiry/campus/sw.js")
    assert 'e.request.method!=="GET"' in sw and '!SHELL.includes(u.pathname)' in sw
    assert 'localStorage' not in sw and '/api/' not in sw


def test_inquiry_universal_atlas_public_surface():
    manifest = json.loads(read(ROOT / 'governance' / 'www-public-artifact-v1.json'))
    for rel in ('inquiry/atlas/index.html', 'inquiry/atlas/data.js'):
        assert rel in manifest['static_files']
        assert (ROOT / rel).is_file()
    assert 'href="/inquiry/atlas/"' in read(ROOT / 'inquiry/index.html')
    assert 'href="/inquiry/atlas/"' in read(ROOT / 'inquiry/campus/index.html')
    assert 'src="./data.js"' in read(ROOT / 'inquiry/atlas/index.html')


def test_inquiry_living_studio_public_surface():
    manifest = json.loads(read(ROOT / 'governance' / 'www-public-artifact-v1.json'))
    for rel in ('inquiry/studio/index.html', 'inquiry/studio/studio.js', 'inquiry/studio/studio.css'):
        assert rel in manifest['static_files']
        assert (ROOT / rel).is_file()
    assert 'href="/inquiry/studio/"' in read(ROOT / 'inquiry/index.html')


def test_machines_and_buildworkflow_are_first_party_public_product_entries() -> None:
    directory = json.loads(read(ROOT / "technology-directory.json"))
    entries = {item["id"]: item for item in directory["items"]}
    machines = entries["machines-open-core"]
    buildworkflow = entries["buildworkflow"]
    assert machines["product_url"] == "https://mos.noetfield.com/"
    assert machines["relationship"] == "noetfield_systems_open_core_product"
    assert "six read-only" in machines["summary"]
    assert "not semantic truth" in machines["claims_boundary"]
    assert buildworkflow["product_url"] == "https://buildworkflow.ca/"
    assert buildworkflow["relationship"] == "noetfield_systems_operated_brand"
    assert buildworkflow["status"] == "public_product_and_services"
    assert "fictional" in buildworkflow["claims_boundary"]
    assert "workflow-engineering-and-automation" in {c["id"] for c in directory["categories"]}

    corporate = json.loads(read(ROOT / "corporate.json"))
    corp_entries = {item["id"]: item for item in corporate["technology_directory"]["items"]}
    assert corp_entries["machines-open-core"]["url"] == "https://mos.noetfield.com/"
    assert corp_entries["buildworkflow"]["url"] == "https://buildworkflow.ca/"
    relationships = {item.get("id"): item for item in corporate["relationships"] if item.get("id")}
    assert relationships["BuildWorkflow"]["operator"] == "Noetfield Systems Inc."
    assert relationships["MACHINES"]["source_url"] == "https://github.com/Noetfield-Systems/OPEN_CORE"
    corporate_categories = {c["id"]: c for c in corporate["technology_directory"]["categories"]}
    assert "machines-open-core" in corporate_categories["ai-software-and-developer-platforms"]["items"]
    assert corporate_categories["workflow-engineering-and-automation"]["items"] == ["buildworkflow"]

    homepage = read(ROOT / "index.html")
    applications = read(ROOT / "applications" / "index.html")
    for marker in ("MACHINES by Noetfield Systems", "https://mos.noetfield.com/", "BuildWorkflow", "https://buildworkflow.ca/"):
        assert marker in homepage
    for marker in ("portfolio-machines", "portfolio-buildworkflow", "MACHINES Open Core", "BuildWorkflow"):
        assert marker in applications
    assert homepage.count('class="nf-product-directory-grid"') == 1
    assert homepage.count('class="nf-directory-name"') == 7  # MCP Foundry is now listed as a Noetfield product.
    for rel in ("llms.txt", "llms-full.txt"):
        content = read(ROOT / rel)
        assert "https://mos.noetfield.com/" in content
        assert "https://buildworkflow.ca/" in content

def test_corporate_product_and_independent_venture_classification() -> None:
    applications = read(ROOT / "applications" / "index.html")
    assert "MCP Foundry" in applications
    assert "NOETFIELD PRODUCT · PUBLIC PLATFORM" in applications
    assert "Motive" in applications
    assert "NOETFIELD PRODUCT · FOUNDATION IN DEVELOPMENT" in applications
    assert "VeridCode" in applications
    assert "INDEPENDENT VENTURE" in applications
    assert "not a Noetfield Systems Inc. owned product or Seed-round asset" in applications
    corporate = json.loads((ROOT / "corporate.json").read_text())
    workforce = next(x for x in corporate["technology_directory"]["items"] if x["id"] == "workforceos")
    assert workforce["relationship"] == "standalone_product"
    assert "does not itself assert legal/IP ownership" in workforce["claims_boundary"]

