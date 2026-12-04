"""Corporate-only approved showcase paths and bounded signed-out HTTP observations.
No arbitrary recipient URLs, browser proof, or sending authority.
"""
import hashlib
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urlsplit
import httpx

BASE="https://www.noetfield.com"
OFFERS={
    "rwa_technical_sprint":("/solutions/offers/rwa-feasibility/","RWA Feasibility"),
    "ai_sales_os_pilot":("/solutions/offers/agent-workflow/","Agent Workflow Pilot"),
    "engineering_services":("/engineering/","Engineering Services"),
    "clinic_technology_assessment":("/clinic/technology-assessment/","Technology assessment"),
    "strategic_partnership":("/connect/","Noetfield Connect"),
}
DEFAULT=("/solutions/","engineering solutions")
# These are evidence-only references from the original product owners.
# They are not corporate offers, legal ownership assertions or sender grants.
# AEGIS README / public/index.html; MCP README / public/index.html.
SUPPORTING_EVIDENCE=(
    {"name":"AEGIS","url":"https://aegis.noetfield.com/","title":"AEGIS",
     "owner_source":"Noetfield-Systems/AEGIS:README.md; public/index.html",
     "relationship":"TECHNICAL_EVIDENCE_ONLY"},
    {"name":"MCP Foundry","url":"https://mcp.noetfield.com/","title":"MCP Foundry",
     "owner_source":"Noetfield-Systems/MCP:README.md; public/index.html",
     "relationship":"TECHNICAL_EVIDENCE_ONLY"},
)

def evidence_references(subject,body):
    """Resolve supporting references, never routing authority, from exact owner URLs.
    A corporate offer remains the primary commercial identity.
    """
    prose=subject+"\n"+body
    links={x.rstrip(".,;:!?)]") for x in re.findall(r'https?://[^\s<>"\']+',body)}
    results=[]
    for ref in SUPPORTING_EVIDENCE:
        host=urlsplit(ref["url"]).hostname
        mentioned=bool(re.search(r"\b"+re.escape(ref["name"])+r"\b",prose,re.I))
        cited=[link for link in links if urlsplit(link).hostname==host]
        if cited and any(link!=ref["url"] for link in cited):
            raise ValueError("SUPPORTING_PRODUCT_REFERENCE_MISMATCH")
        if mentioned or cited:
            results.append({k:v for k,v in ref.items() if k!="title"})
    return results


def showcase(offer):
    path, title=OFFERS.get(offer,DEFAULT)
    return BASE+path, title

class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.canonical=None
        self.title=""
        self.in_title=False
        self.ids=set()
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=="link" and a.get("rel")=="canonical":
            self.canonical=a.get("href")
        if tag=="title":
            self.in_title=True
        if a.get("id"):
            self.ids.add(a["id"])
    def handle_endtag(self,tag):
        if tag=="title":
            self.in_title=False
    def handle_data(self,data):
        if self.in_title:
            self.title+=data

async def observe_showcase(url, *, transport=None):
    """Observe known source-owned pages only. Do not confuse this with browser CTA verification."""
    u=urlsplit(url)
    approved=dict(OFFERS.values())
    approved.update([DEFAULT])
    evidence=next((ref for ref in SUPPORTING_EVIDENCE if ref["url"]==url),None)
    if evidence:
        request_url=url
        expected_title=evidence["title"]
    else:
        if u.scheme!="https" or u.netloc!="www.noetfield.com" or u.query or u.path not in approved:
            return {"state":"UNAPPROVED_SHOWCASE","url":url}
        if u.fragment and u.path!="/engineering/":
            return {"state":"UNAPPROVED_SHOWCASE_FRAGMENT","url":url}
        request_url=BASE+u.path
        expected_title=approved[u.path]
    try:
        async with httpx.AsyncClient(timeout=8,follow_redirects=False,transport=transport,trust_env=False) as client:
            async with client.stream("GET",request_url,headers={"Accept":"text/html"}) as response:
                if response.status_code!=200 or "text/html" not in response.headers.get("content-type","").lower():
                    return {"state":"SHOWCASE_HTTP_UNCONFIRMED","url":url,"status_code":response.status_code}
                chunks=[]
                size=0
                async for chunk in response.aiter_bytes():
                    size+=len(chunk)
                    if size>1_500_000:
                        return {"state":"SHOWCASE_TOO_LARGE","url":url}
                    chunks.append(chunk)
        raw=b"".join(chunks)
        page=Page()
        page.feed(raw.decode("utf-8","replace"))
        # AEGIS owner landing source does not declare a canonical tag. Its
        # fixed exact host, nonredirected HTTPS response and title are required.
        canonical_ok=(page.canonical==request_url or (evidence and evidence["name"]=="AEGIS" and page.canonical is None))
        if not canonical_ok or expected_title.casefold() not in page.title.casefold() or (u.fragment and u.fragment not in page.ids):
            return {"state":"SHOWCASE_CONTENT_MISMATCH","url":url}
        return {"state":"SIGNED_OUT_HTTP_CONTENT_OBSERVED","url":url,
                "sha256":hashlib.sha256(raw).hexdigest(),"observed_at":datetime.now(timezone.utc).isoformat(),
                "browser_journey_verified":False}
    except (httpx.HTTPError,ValueError):
        return {"state":"SHOWCASE_READBACK_UNCONFIRMED","url":url}
