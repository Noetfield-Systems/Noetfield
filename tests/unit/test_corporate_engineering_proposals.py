from noetfield_governance.corporate_engineering_proposals import prepare_proposal, catalog, PAGE
from noetfield_governance.corporate_crm import CorporateCRMError
from noetfield_governance.corporate_founder_missions import _plain
import pytest

def candidate(**changes):
    return dict(organization="Test organization",website="https://example.org",
                evidence_url="https://example.org/release",evidence_summary="Public integration release.",
                reviewed_at="2026-11-30",buyer_role="Engineering lead",contact_route="Official partnership form",
                offer_id="agent-ready-api",deliverable="MCP read-only API adapter",
                value_hypothesis="Potential reduction in integration lead time",
                subject="API integration",message="Could we deliver an authenticated read-only MCP adapter for your published API?",
                signal_strength="WORKFLOW_SIGNAL",**changes)

def test_catalog_and_deep_link_are_authoritative():
    offers=catalog()
    p=prepare_proposal(candidate(),offers)
    assert p["indicative_fee_usd"]==offers["agent-ready-api"]["price"]
    assert p["offer_url"]==PAGE+"#agent-ready-api"
    assert p["offer_url"] in p["body"]
    assert not p["need_confirmed"] and not p["permission_to_send"]

def test_no_model_invented_fee_or_homepage():
    for message in ("Our offer costs $5.", "See https://noetfield.com"):
        with pytest.raises(CorporateCRMError):
            prepare_proposal({**candidate(),"message":message})

def test_saved_proposal_replaces_generic_draft_without_inventing_contact():
    proposal=prepare_proposal(candidate())
    row=dict(source_key="engineering:test",organization="Test organization",lane="CORPORATE",
             score=80,engineering_proposal_json=proposal,published_general_channel="partner@example.org")
    m=_plain(row)
    assert m["offer"]=="agent-ready-api"
    assert m["draft"]["body"]==proposal["body"]
    assert not m["permission_to_send_inferred"]
    assert _plain({**row,"published_general_channel":""})["draft"] is None
    assert _plain({**row,"review_status":"DO_NOT_CONTACT"})["draft"] is None
