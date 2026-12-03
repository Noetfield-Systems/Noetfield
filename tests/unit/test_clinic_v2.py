from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
import json
import re

ROOT=Path(__file__).resolve().parents[2]

class Page(HTMLParser):
    def __init__(self, path):
        super().__init__()
        self.ids=set();self.links=[];self.forms=[];self.options=set();self.h1=0
        self.feed(path.read_text(encoding="utf-8"))
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if "id" in a:self.ids.add(a["id"])
        if tag=="a":self.links.append(a.get("href",""))
        if tag=="form":self.forms.append(a)
        if tag=="option":self.options.add(a.get("value"))
        if tag=="h1":self.h1+=1

def test_clinic_v2_routes_and_offer_prefill():
    home=Page(ROOT/"clinic/index.html")
    contact=Page(ROOT/"clinic/contact/index.html")
    assert home.h1==1
    assert {"expertise","engagements","industries","diagnostic","method","evidence"}<=home.ids
    assert any(f.get("id")=="nfClinicIntake" and f.get("data-intake-vector")=="contact" and f.get("data-intake-sku")=="general" for f in contact.forms)
    for href in home.links:
        u=urlsplit(href)
        if u.path.startswith("/clinic/"):
            p=ROOT/u.path.lstrip("/")
            if u.path.endswith("/"):p=p/"index.html"
            assert p.is_file(),href
        topic=parse_qs(u.query).get("topic")
        if topic:assert topic[0] in contact.options
        if not u.path and u.fragment:assert u.fragment in home.ids

def test_diagnostic_local_only_and_public_assets():
    script=(ROOT/"clinic/diagnostic.js").read_text()
    assert "clinicDiagnostic" in script and "nfClinicIntake" in script
    assert not re.search(r"\b(fetch|XMLHttpRequest|localStorage|sessionStorage|sendBeacon)\s*[.(]",script)
    assert "not a security score" in script
    m=json.loads((ROOT/"governance/www-public-artifact-v1.json").read_text())
    assert {"clinic/diagnostic.js","clinic/sample-assessment.txt","clinic/assurance-map.svg"}<=set(m["static_files"])
    assert "synthetic example, not customer work" in (ROOT/"clinic/sample-assessment.txt").read_text()


def test_clinic_specialist_hero_and_primary_offers():
    s=(ROOT/"clinic/index.html").read_text()
    assert "/clinic/assurance-map.svg" in s and "Not live telemetry or client data" in s
    assert s.index('id="engagements"') < s.index('id="expertise"')
    assert 'topic=ai-agent-security' in s and 'topic=mcp-security-sprint' in s and 'topic=software-security-sprint' in s
    assert "Synthetic laboratory example" in (ROOT/"clinic/evidence/index.html").read_text()
