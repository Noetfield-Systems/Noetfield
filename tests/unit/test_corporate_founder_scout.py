"""Founder scout acceptance: no invented buyers, public-source evidence and bounded work."""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from noetfield_governance.api import app
from noetfield_governance.corporate_founder_scout import (
    _source_url, _page_summary, _priority, fetch_official_signals,
    run_scout_batch, founder_scout_board,
)


def test_only_original_public_https_company_websites_are_valid():
    assert _source_url("https://www.example.org/about?utm=source")=="https://www.example.org/about"
    for host in ("http://example.org", "https://127.0.0.1/admin",
                 "https://localhost.localdomain", "https://metadata.internal/health",
                 "https://username:pass@example.org", "https://example.org:444/admin",
                 "https://example.org.evil.local", "https://[::1]/",
                 "https://example.org/?redirect=https://127.0.0.1"):
        if host.startswith("https://example.org/?"):
            # Tracking queries are discarded before the request.
            assert _source_url(host)=="https://example.org/"
        else:
            assert _source_url(host)==""


def test_published_generic_mailbox_is_not_made_up_person_or_permission():
    page='''<html><head><title>Example &amp; Co.</title>
     <meta name="description" content="Business process and sales operations"></head>
     <body><a href="mailto:founder@example.org">Personal founder mailbox</a>
      <a href="mailto:partnerships@example.org?subject=Hi">Partnerships</a>
      <a href="/contact">Contact team</a><a href="/team">Leadership team</a>
      <a href="https://evil.example.net/contact">Outside URL</a></body></html>'''
    result=_page_summary("https://www.example.org/",page)
    assert result["title"]=="Example & Co."
    assert result["public_channel"]=="partnerships@example.org"
    assert result["contact_url"]=="https://www.example.org/contact"
    assert result["team_url"]=="https://www.example.org/team"
    assert result["scan_state"]=="PUBLISHED_GENERAL_BUSINESS_EMAIL"
    assert "founder@example.org" not in str(result)
    assert "evil.example.net" not in str(result)


def test_first_party_contact_page_is_research_not_a_verified_person():
    page='<a href="/contact-us">Reach our sales team</a><a href="/leadership">Team</a>'
    out=_page_summary("https://example.org/",page)
    assert out["scan_state"]=="NO_CHANNEL_OBSERVED" or out["team_url"]
    card=_priority({"source_key":"sme:source:1","organization":"Company One",
        "lane":"CORPORATE","score":87,"original_url":"https://example.org"})
    assert card["contact_verified_person"] is False
    assert card["customer_qualified"] is False
    assert card["email_sent"] is False
    assert card["paid"] is False
    assert card["recommendation_basis"]=="ORIGINAL_SOURCE_ONLY"
    assert "AI Sales OS" in card["offer_hypothesis"]


def test_real_first_party_contact_and_team_pages_are_followed_with_source_receipts():
    """No guessed decision-maker: observed mailto + explicit company JSON-LD."""
    import json
    from urllib.parse import urlsplit

    home='<a href="/contact">Business enquiries</a><a href="/team">Our team</a>'
    contact='<a href="mailto:partnerships@example.org">Partnerships desk</a>'
    team='<script type="application/ld+json">'+json.dumps({
      "@graph":[{"@type":"Person","name":"Jane Example",
                 "jobTitle":"Head of Partnerships"},
                {"@type":"Person","name":"Alan Someone","jobTitle":"Janitor"}]
    })+'</script>'
    contents={"/":home,"/contact":contact,"/team":team}
    requested=[]
    class FakeResponse:
        status_code=200
        headers={"content-type":"text/html; charset=utf-8"}
        def __init__(self,page):self.page=page
        async def __aenter__(self):return self
        async def __aexit__(self,*args):return False
        async def aiter_bytes(self):
            yield contents[self.page].encode("utf-8")
    class FakeClient:
        def __init__(self,*args,**kwargs):pass
        async def __aenter__(self):return self
        async def __aexit__(self,*args):return False
        def stream(self,method,dest,**kwargs):
            assert method=="GET" and kwargs["headers"]["Host"]=="www.example.org"
            assert kwargs["extensions"]["sni_hostname"]=="www.example.org"
            page=urlsplit(dest).path
            requested.append(page)
            return FakeResponse(page)
    async def execute():
        with patch("noetfield_governance.corporate_founder_scout._public_ip",
                   new_callable=AsyncMock,return_value="1.1.1.1"),patch(
             "noetfield_governance.corporate_founder_scout.httpx.AsyncClient",
             FakeClient):
            result=await fetch_official_signals("https://www.example.org")
        assert result["public_channel"]=="partnerships@example.org"
        assert result["channel_evidence_url"]=="https://www.example.org/contact"
        assert result["scan_state"]=="PUBLISHED_GENERAL_BUSINESS_EMAIL"
        assert result["public_people"]==[{
            "name":"Jane Example","role":"Head of Partnerships",
            "evidence_url":"https://www.example.org/team",
            "verification":"PUBLIC_SITE_LISTING_NOT_IDENTITY_VERIFIED"
        }]
        assert requested==["/","/contact","/team"] or (
            requested[0]=="/" and set(requested[1:])=={"/contact","/team"})
    asyncio.run(execute())


def test_website_coverage_priority_reduces_scout_time_wasted_on_blank_urls():
    from noetfield_governance.corporate_founder_scout import _priority
    base={"source_key":"example:source:1","organization":"Company",
          "lane":"CORPORATE","score":83,"original_url":"https://example.org/research"}
    ranked=_priority({**base,"website":"https://example.org"})
    empty=_priority({**base,"website":""})
    assert ranked["fit_score"]>empty["fit_score"]
    assert empty["customer_qualified"] is False and ranked["customer_qualified"] is False


def test_no_website_does_not_fallback_to_arbitrary_github_source():
    async def case():
        r=await fetch_official_signals("")
        assert r["scan_state"]=="NO_USABLE_WEBSITE"
        assert r["page_url"]==""
    asyncio.run(case())


def test_private_agent_scout_api_and_bounded_work_without_email_or_llm_calls():
    async def case():
        async with AsyncClient(transport=ASGITransport(app=app),base_url="http://test") as c:
            guest=await c.get("/api/corporate-crm/founder/scout")
            assert guest.status_code in (403,503)
            denied=await c.post("/api/corporate-crm/founder/scout/run",json={"limit":5})
            assert denied.status_code in (403,503)
        report={"schema":"noetfield.founder-scout.v1",
                "summary":{"research_organizations":91,"websites_checked":2},
                "prospects":[],"messages_sent":0,"paid_sales_inferred":0}
        outcome={"state":"COMPLETE","scanned":2,"models_called":0,
                 "provider_cost_minor":0,"messages_sent":0,"contacts_qualified":0}
        with patch("noetfield_governance.api._require_connect_desk_operator",
                   return_value=None),patch(
             "noetfield_governance.corporate_founder_scout.founder_scout_board",
             new_callable=AsyncMock,return_value=report) as board,patch(
             "noetfield_governance.corporate_founder_scout.run_scout_batch",
             new_callable=AsyncMock,return_value=outcome) as run:
            async with AsyncClient(transport=ASGITransport(app=app),base_url="http://test") as c:
                got=await c.get("/api/corporate-crm/founder/scout?limit=10")
                scanned=await c.post("/api/corporate-crm/founder/scout/run",
                            json={"limit":2,"source_key":"original:corp:123"})
                too_many=await c.post("/api/corporate-crm/founder/scout/run",json={"limit":50})
            assert got.status_code==200 and got.json()["summary"]["research_organizations"]==91
            assert scanned.status_code==200 and scanned.json()["messages_sent"]==0
            assert scanned.json()["models_called"]==0
            assert too_many.status_code==422
            assert board.await_args.kwargs["limit"]==10
            assert run.await_args.kwargs["source_key"]=="original:corp:123"
    asyncio.run(case())


def test_source_batch_saves_automatically_without_any_person_or_deal_creation():
    async def case():
        source={"source_key":"github:company:example","organization":"Example Inc",
                "website":"https://example.org","original_url":"https://github.com/example"}
        db=AsyncMock()
        db.fetch.return_value=[source]
        read={"scan_state":"PUBLIC_CONTACT_PAGE","page_url":"https://example.org/",
              "contact_url":"https://example.org/contact","title":"Example Inc",
              "description":"Sales systems","public_channel":"","team_url":"","error":""}
        with patch("noetfield_governance.corporate_founder_scout.asyncpg.connect",
                   new_callable=AsyncMock,return_value=db),patch(
             "noetfield_governance.corporate_founder_scout.prepare_scout",
             new_callable=AsyncMock),patch(
             "noetfield_governance.corporate_founder_scout.fetch_official_signals",
             new_callable=AsyncMock,return_value=read) as research:
            result=await run_scout_batch(object(),limit=5)
            assert result["scanned"]==1
            assert result["found_contact_pages"]==1
            assert result["contacts_qualified"]==0 and result["messages_sent"]==0
            assert result["models_called"]==0
            research.assert_awaited_once_with("https://example.org")
            writes=[c.args[0].lower() for c in db.execute.await_args_list]
            assert len(writes)==1 and "corp_founder_scout" in writes[0]
            assert "corp_crm_people" not in writes[0] and "corp_crm_deals" not in writes[0]
    with patch("noetfield_governance.corporate_founder_scout._database_url",return_value="postgresql://test"):
        asyncio.run(case())


@pytest.mark.skipif(not __import__("os").environ.get("CONNECT_TEST_POSTGRES_URL"),
                    reason="Disposable PostgreSQL required")
def test_real_postgres_preserves_exact_public_person_and_mailbox_source_without_crm_lead():
    """Real migrations and source-key persistence; absolutely no network or email."""
    import os
    import json
    from uuid import uuid4
    import asyncpg
    from noetfield_governance.corporate_founder_scout import prepare_scout
    async def scenario():
        url=os.environ["CONNECT_TEST_POSTGRES_URL"]
        key="founder:scout:test:"+uuid4().hex
        db=await asyncpg.connect(url)
        try:
            await db.execute("CREATE SCHEMA IF NOT EXISTS noetfield")
            await prepare_scout(db)
            await db.execute("""INSERT INTO noetfield.corp_research_sources(
              source_key,organization,lane,original_url,website,evidence_url,
              review_status,score)
              VALUES($1,'Public Business Research','CORPORATE',$2,'https://example.org',
                $2,'PROFILE_REVIEWED',91)""",key,"https://example.org/original/"+key)
        finally:
            await db.close()
        observed={"scan_state":"PUBLISHED_GENERAL_BUSINESS_EMAIL",
           "page_url":"https://example.org/","title":"Public Business Research",
           "description":"Professional technology consultancy",
           "public_channel":"partnerships@example.org",
           "channel_evidence_url":"https://example.org/contact",
           "public_people":[{"name":"Jane Example","role":"Head of Partnerships",
              "evidence_url":"https://example.org/team",
              "verification":"PUBLIC_SITE_LISTING_NOT_IDENTITY_VERIFIED"}],
           "contact_url":"https://example.org/contact","team_url":"https://example.org/team",
           "error":""}
        with patch("noetfield_governance.corporate_founder_scout._database_url",
                   return_value=url),patch(
             "noetfield_governance.corporate_founder_scout.fetch_official_signals",
             new_callable=AsyncMock,return_value=observed):
            done=await run_scout_batch(object(),source_key=key,limit=1)
        assert done["scanned"]==1 and done["contacts_qualified"]==0
        assert done["messages_sent"]==0
        db=await asyncpg.connect(url)
        try:
            saved=await db.fetchrow("""SELECT s.published_general_channel,
              s.channel_evidence_url,s.public_role_people_json,s.scan_state
              FROM noetfield.corp_founder_scout s WHERE s.source_key=$1""",key)
            assert saved is not None
            assert saved["channel_evidence_url"]=="https://example.org/contact"
            assert json.loads(saved["public_role_people_json"])==observed["public_people"]
            assert await db.fetchval("""SELECT count(*)::int
              FROM noetfield.corp_crm_deals d WHERE d.summary LIKE $1""","%"+key+"%")==0
        finally:
            await db.close()
    asyncio.run(scenario())


def test_founder_cockpit_language_and_manual_ops_are_secondary():
    from pathlib import Path
    src=(Path(__file__).resolve().parents[2]/
         "services/governance/noetfield_governance/private_corporate_crm.html").read_text()
    assert "Your next customers, without the busywork." in src
    assert 'id="founder-scan-next"' in src
    assert 'id="founder-scout-list"' in src
    assert 'id="operator-tools"' in src
    assert '<details class="advanced-tools"' in src
    assert "/api/corporate-crm/founder/scout/run" in src
    assert "data-founder-scan" in src
    assert "No unverified names, customers" in src


def test_missing_metadata_uses_observed_first_party_text():
    html='<html><head><title>Example</title><script>Invisible fake commercial evidence</script></head><body><h1>Professional engineering and integration services</h1><p>We support clients with existing operational workflows.</p></body></html>'
    result=_page_summary("https://example.org/",html)
    assert "Professional engineering and integration services" in result["description"]
    assert "existing operational workflows" in result["description"]
    assert "Invisible fake" not in result["description"]
