#!/usr/bin/env python3
"""Validate the DTD/Noetfield Cloudflare D1 migration against SQLite."""
from __future__ import annotations

import json
import pathlib
import sqlite3

ROOT = pathlib.Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "migrations" / "0001_corporate_crm.sql"


def main() -> None:
    connection = sqlite3.connect(":memory:")
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("CREATE TABLE leads (id TEXT PRIMARY KEY, lead_type TEXT, name TEXT, email TEXT, company TEXT)")
    sql = MIGRATION.read_text(encoding="utf-8")
    connection.executescript(sql)

    expected = {
        "corp_crm_accounts",
        "corp_crm_people",
        "corp_crm_deals",
        "corp_crm_activities",
        "corp_crm_dtd_events",
    }
    actual = {
        row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'corp_crm_%'"
        )
    }
    assert actual == expected, (actual, expected)

    indexes = {
        row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND name LIKE 'idx_corp_crm_%'"
        )
    }
    assert {
        "idx_corp_crm_people_email",
        "idx_corp_crm_deals_pipeline",
        "idx_corp_crm_deals_account",
        "idx_corp_crm_activities_timeline",
        "idx_corp_crm_dtd_created",
    }.issubset(indexes), indexes

    # Verify native foreign-key path and the terminal-disposition law.
    connection.execute(
        "INSERT INTO corp_crm_accounts VALUES (?,?,?,?,?,?,?,?,?,?)",
        ("acc-1", "example systems", "Example Systems", "", "buyer", "technology", "", "Owner", "", "now", "now"),
    )
    connection.execute(
        "INSERT INTO corp_crm_people VALUES (?,?,?,?,?,?,?,?,?)",
        ("person-1", "acc-1", "Alex Morgan", "alex@example.org", "Founder", 0, "", "now"),
    )
    connection.execute(
        "INSERT INTO corp_crm_deals (id,account_id,offer,stage,estimated_minor,currency,owner,next_action,source_channel,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        ("deal-1", "acc-1", "revenue_system_diagnostic", "NEW", 0, "cad", "Owner", "Review", "manual", "now", "now"),
    )
    connection.execute(
        "INSERT INTO corp_crm_activities (id,deal_id,kind,actor,note,decision_data,created_at) VALUES (?,?,?,?,?,?,?)",
        ("activity-1", "deal-1", "RELATIONSHIP_DECISION", "Founder", "Do not re-engage", json.dumps({"decision": "DO_NOT_REENGAGE"}), "now"),
    )
    stage = connection.execute("SELECT stage FROM corp_crm_deals WHERE id='deal-1'").fetchone()[0]
    assert stage == "LOST", stage
    try:
        connection.execute(
            "UPDATE corp_crm_deals SET stage='QUALIFYING',next_date='2026-12-31' WHERE id='deal-1'"
        )
    except sqlite3.IntegrityError as error:
        assert "CLOSED_RELATIONSHIP_REQUIRES_FOUNDER_REVERSAL" in str(error)
    else:
        raise AssertionError("Terminal relationship disposition was reopened.")

    # Reapplying the migration is safe and non-destructive.
    connection.executescript(sql)
    assert connection.execute("SELECT count(*) FROM corp_crm_accounts").fetchone()[0] == 1
    assert connection.execute("SELECT count(*) FROM corp_crm_people").fetchone()[0] == 1
    assert connection.execute("SELECT count(*) FROM corp_crm_deals").fetchone()[0] == 1
    connection.close()
    print("Cloudflare D1 CRM migration, indexes, terminal triggers and idempotency: PASS")


if __name__ == "__main__":
    main()
