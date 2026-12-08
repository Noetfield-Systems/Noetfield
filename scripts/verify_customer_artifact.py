"""Read-only audit of exact public artifact. Static findings are not live browser acceptance."""
import json
from collections import Counter
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin, urlsplit
from pathlib import Path

SITE = "https://www.noetfield.com"
HOSTS = {"www.noetfield.com", "noetfield.com"}

class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ids = set()
        self.links = []
        self.forms = []
        self.navs = 0
        self.viewport = False
        self.canonicals = []
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get("id"): self.ids.add(a["id"])
        if tag == "a":
            if a.get("name"): self.ids.add(a["name"])
            if a.get("href"): self.links.append(a["href"])
        if tag == "nav": self.navs += 1
        if tag == "meta" and (a.get("name") or "").lower() == "viewport": self.viewport = True
        if tag == "link" and (a.get("rel") or "").lower() == "canonical": self.canonicals.append(a.get("href"))
        if tag == "form":
            self.forms.append({"id": a.get("id"), "action": a.get("action"), "method": (a.get("method") or "GET").upper(), "javascript_review_required": not bool(a.get("action"))})

def route(path):
    s = path.as_posix()
    return "/" + (s[:-10] if s.endswith("index.html") else s)

def audit_artifact(dist, output):
    pages = {}
    for p in sorted(dist.rglob("*.html")):
        parser = Page()
        parser.feed(p.read_text(encoding="utf-8", errors="replace"))
        pages[route(p.relative_to(dist))] = parser
    aliases = {}
    for path in pages:
        aliases[path] = path
        if path.endswith("/") and path != "/":
            aliases[path.rstrip("/")] = path
            aliases[path+"index.html"] = path
    files = {"/"+p.relative_to(dist).as_posix() for p in dist.rglob("*") if p.is_file()}
    findings, rows, external = [], [], set()
    counts = Counter()
    for path, p in pages.items():
        rows.append({"path": path, "links": len(p.links), "forms": p.forms, "navigation_elements": p.navs, "viewport": p.viewport})
        if not p.viewport: findings.append({"page": path, "kind": "missing_viewport"})
        for raw in p.links:
            if raw.startswith(("mailto:", "tel:", "javascript:", "data:")): continue
            target = urlsplit(urljoin(SITE+path, raw))
            if target.scheme not in ("http", "https"): continue
            if target.hostname not in HOSTS:
                counts["external_links"] += 1
                external.add(target.scheme+"://"+target.netloc+target.path)
                continue
            counts["internal_links"] += 1
            target_path = unquote(target.path or "/")
            local = aliases.get(target_path)
            if not local:
                if target_path not in files:
                    findings.append({"page": path, "href": raw, "kind": "route_requires_live_review"})
                continue
            if target.fragment and not target.fragment.startswith(":~:") and unquote(target.fragment) not in pages[local].ids:
                findings.append({"page": path, "href": raw, "kind": "fragment_requires_review"})
    # Every canonical corporate tab and Onchain service is represented in the XML sitemap.
    from xml.etree import ElementTree as ET
    sitemap = ET.parse(dist/"sitemap.xml")
    sitemap_urls = {el.text for el in sitemap.getroot().iter() if el.tag.endswith("}loc") or el.tag == "loc"}
    core_routes = {"/", "/solutions/", "/engineering/", "/clinic/cybersecurity/", "/applications/", "/company-os/", "/real-world-capital/", "/developers/", "/about/", "/onchain/", "/onchain/rwa/", "/onchain/policy/", "/onchain/stablecoin/", "/onchain/agents/", "/onchain/hub/", "/onchain/whitepaper/"}
    assert {SITE+r for r in core_routes} <= sitemap_urls
    assert core_routes <= pages.keys()
    for loc in sorted(sitemap_urls):
        target = urlsplit(loc)
        if target.hostname not in HOSTS or target.path not in pages:
            findings.append({"page":"/sitemap.xml","href":loc,"kind":"sitemap_target_requires_review"})
    # Core new journeys must resolve exactly from the source-owned catalog.
    catalog = json.loads((dist/"solutions/catalog.json").read_text())
    manifest = json.loads((dist/"corporate.json").read_text())
    ids = {o["id"] for o in catalog["offers"]}
    outcomes = manifest["technology_directory"]["customer_outcomes"]
    assert len(outcomes) == 11
    assert {i for o in outcomes for i in o["related_offer_ids"]} == ids
    home = (dist/"index.html").read_text()
    for offer in catalog["offers"]:
        href = urlsplit(offer["detailUrl"]).path
        assert href in pages, href
        assert offer["detailUrl"] in pages[href].canonicals, href
        assert ('data-offer-id="'+offer["id"]+'"') in home, offer["id"]
    report = {"schema":"noetfield.customer-artifact-audit.v1", "scope":"static built artifact; dynamic routes, JS forms, external links and live delivery require separate verification", "pages":len(pages), "forms":sum(len(p.forms) for p in pages.values()), "link_counts":dict(counts), "unique_external_routes":len(external), "external_routes":sorted(external), "offer_pages_verified":len(ids),"sitemap_urls":len(sitemap_urls),"sitemap_core_routes_verified":len(core_routes), "findings_by_kind":dict(Counter(x["kind"] for x in findings)), "findings":findings, "page_inventory":rows}
    output.write_text(json.dumps(report,indent=2)+"\n")
    summary = {k:v for k,v in report.items() if k not in {"page_inventory","findings","external_routes"}}
    print("CUSTOMER_ARTIFACT_AUDIT="+json.dumps(summary),flush=True)
    return summary
