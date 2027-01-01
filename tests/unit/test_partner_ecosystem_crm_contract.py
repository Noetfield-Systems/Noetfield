"""Contract tests for the WS-10 mapping into the existing Corporate CRM."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = ROOT / "schemas" / "partner-ecosystem-corporate-crm-mapping.v1.schema.json"
CONTRACT_PATH = (
    ROOT / "docs" / "strategy" / "NOETFIELD_GROWTH_TRANSFORMATION"
    / "04_WS10_PARTNER_CRM_INTEGRATION_CONTRACT.md"
)


def test_partner_mapping_schema_uses_existing_crm_roles_and_records():
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    assert schema["properties"]["schema"]["const"] == (
        "noetfield.ws10.partner-corporate-crm-mapping.v1"
    )
    assert set(schema["properties"]["account"]["properties"]["kind"]["enum"]) == {
        "referral_partner", "delivery_partner", "advisor", "capital_partner", "buyer"
    }
    assert schema["properties"]["attribution"]["properties"][
        "customer_account_is_separate"
    ]["const"] is True
    assert schema["properties"]["privacy"]["properties"][
        "investor_dossiers_in_crm"
    ]["const"] is False


def test_contract_preserves_investor_and_gotm_boundaries():
    text = CONTRACT_PATH.read_text(encoding="utf-8")
    assert "referrer_account_id" in text
    assert "REFERRAL_ACCEPTED" in text
    assert "does not currently expose a partner-commission ledger" in text
    assert "Noetfield-Systems/Investor" in text
    assert "No new CRM/table/registry" in text


def test_no_partner_payment_is_inferred_from_customer_receipt():
    text = CONTRACT_PATH.read_text(encoding="utf-8")
    assert "no partner payout endpoint" in text
    assert "no customer Stripe receipt is a partner payout receipt" in text
