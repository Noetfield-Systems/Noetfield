"""Native engineering proposals: exact catalogue and safe private CRM projection."""
import json
from pathlib import Path
import pytest
from noetfield_governance.corporate_engineering_proposals import (
    OFFER_STARTING_USD,ENGINEERING_URL,validate_proposal,matching_sources,proposal_draft,
)
from noetfield_governance.corporate_founder_missions import _plain
from noetfield_governance.corporate_crm import CorporateCRMError

def item():
    return dict(organization="Example Systems",website="https://example.org",
        evidence_url="https://example.org/product",evidence_observation="Published agent integration workflow.",
        related_source_url="",buyer_role="Engineering director",contact_path="Role to research",
        observed_on="2026-11-30",source_status="RECHECKED_PRIMARY",evidence_grade="B",
        offer_id="agent-ready-api",proposal_scope="One read-only API integration with tests.",
        business_value="Reduce repeat integration effort.",proposed_price_usd=2490,
        subject="Agent interface implementation",
        email_body="Noetfield Engineering can implement one authenticated read-only API integration. Starting at US$2,490. "+ENGINEERING_URL+"#agent-ready-api")

def test_prices_and_links_match_public_catalog():
    root=Path(__file__).resolve().parents[2]
    catalog=json.loads((root/"work-with-us/engineering/catalog.json").read_text())
    assert OFFER_STARTING_USD=={x["id"]:x["price"] for x in catalog["offers"]}
    html=(root/"engineering/index.html").read_text()
    assert all(('id="'+key+'"') in html for key in OFFER_STARTING_USD)

def test_price_and_link_are_not_invented():
    value=validate_proposal(item())
    assert proposal_draft(value)["offer_url"]==ENGINEERING_URL+"#agent-ready-api"
    for change in ({"proposed_price_usd":1},{"email_body":"Go to https://noetfield.com"},
                   {"offer_id":"invented"},{"source_status":"BUYER_CONFIRMED"}):
        with pytest.raises(CorporateCRMError):
            validate_proposal({**item(),**change})

def test_dedup_matches_existing_company_or_evidence():
    existing=[dict(source_key="one",organization="Example Systems",original_url="https://example.org/other",website="https://www.example.org")]
    assert matching_sources(existing,item())==existing
    assert matching_sources(existing,{**item(),"organization":"Different","website":"https://other.example","evidence_url":"https://other.example/other"})==[]

def test_engineering_proposal_survives_canonical_projection_without_false_qualification():
    row=dict(source_key="engineering:example",organization="Example Systems",lane="CORPORATE",
             original_url="https://example.org/product",website="https://example.org",
             review_status="DISCOVERED_ACCOUNT",engineering_proposal_json=json.dumps(item()))
    result=_plain(row)
    assert result["engineering_proposal"]["offer_id"]=="agent-ready-api"
    assert result["draft"]["subject"]==item()["subject"]
    assert result["draft"]["send_permission_verified"] is False
    assert result["source_verified_as_buyer"] is False
    assert result["email_sent_by_mission"] is False
    assert _plain({**row,"review_status":"DO_NOT_CONTACT"})["draft"] is None
    assert _plain({**row,"promoted_deal_id":"deal","send_status":"PROVIDER_ACCEPTED"})["draft"] is None

def capture():
    return {"capture_id":"TEST-1","stream":"CS-02","customer":"Synthetic buyer",
            "award_id":"synthetic","award_date":"2026-12-01","parent_award_usd":20000000,
            "amount_kind":"CEILING","obligated_usd":None,"target_min_usd":100000,
            "target_max_usd":300000,"counterevidence":"No allocation confirmed",
            "next_action":"Identify funded external scope"}

def test_contract_capture_preserves_unknown_and_separates_values():
    proposal=item()
    proposal["proposed_price_usd"]=150000
    proposal["contract_capture"]=capture()
    result=validate_proposal(proposal)
    assert result["contract_capture"]["obligated_usd"] is None
    assert result["contract_capture"]["parent_award_usd"] == 20000000
    assert proposal_draft(result)["status"]=="DRAFT_ONLY_NOT_SENT"

def test_contract_capture_rejects_invalid_range_and_stream():
    import pytest
    from noetfield_governance.corporate_crm import CorporateCRMError
    proposal=item()
    proposal["proposed_price_usd"]=150000
    for key,bad in [("stream","CS-99"),("target_max_usd",1),("parent_award_usd",True),("target_min_usd",200000)]:
        proposal["contract_capture"]={**capture(),key:bad}
        with pytest.raises(CorporateCRMError):
            validate_proposal(proposal)


def test_legacy_unsent_offer_link_normalizes_without_mutating_input():
    original=item()
    original["email_body"]=original["email_body"].replace(ENGINEERING_URL,"https://www.noetfield.com/work-with-us/engineering/")
    result=validate_proposal(original)
    assert ENGINEERING_URL+"#agent-ready-api" in result["email_body"]
    assert "/work-with-us/engineering/" in original["email_body"]
    assert "/work-with-us/engineering/" not in result["email_body"]
    assert proposal_draft(result)["offer_url"]==ENGINEERING_URL+"#agent-ready-api"


def test_engineering_canonical_sales_routes_and_legacy_redirect():
    root=Path(__file__).resolve().parents[2]
    page=(root/"engineering/index.html").read_text()
    assert 'rel="canonical" href="'+ENGINEERING_URL+'"' in page
    assert 'form_id:"engineering-form"' in page
    assert 'category:"commercial-client"' in page
    assert 'data.intake_persisted===true' in page
    assert 'id="partner-delivery"' in page and 'id="custom-engineering"' in page
    old=(root/"work-with-us/engineering/index.html").read_text()
    assert 'location.search+location.hash' in old
    assert 'rel="canonical" href="'+ENGINEERING_URL+'"' in old
    redirects=json.loads((root/"governance/www-pages-routes.json").read_text())["redirects"]
    for source in ("/work-with-us/engineering","/work-with-us/engineering/","/work-with-us/engineering/index.html"):
        assert any(x["source"]==source and x["destination"]=="/engineering/" and x["statusCode"]==301 for x in redirects)
    sitemap=(root/"sitemap.xml").read_text()
    assert "<loc>"+ENGINEERING_URL+"</loc>" in sitemap
    assert "<loc>https://www.noetfield.com/work-with-us/engineering/</loc>" not in sitemap
    catalog=json.loads((root/"work-with-us/engineering/catalog.json").read_text())
    for o in catalog["offers"]:
        assert o["offerUrl"]==ENGINEERING_URL+"#"+o["id"]
        assert o["intakeUrl"].startswith(ENGINEERING_URL+"?offer="+o["id"])
        detail=(root/"solutions/offers"/o["id"]/"index.html").read_text()
        assert 'href="/engineering/?offer='+o["id"] in detail
