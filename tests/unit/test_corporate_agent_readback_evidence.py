import asyncio

from noetfield_governance import corporate_agent_readback as m


class FakeDB:
    """Dispatches on SQL fragments; no live database, no person data."""

    def __init__(self, outreach_present=True):
        self.outreach_present = outreach_present

    async def fetch(self, sql, *args):
        if "GROUP BY lane" in sql:
            return [{"k": "CORPORATE", "n": 60}, {"k": "RWA", "n": 30}]
        if "GROUP BY review_status" in sql:
            return [{"k": "SOURCE_REVIEWED", "n": 90}]
        if "GROUP BY provider" in sql:
            return [{"k": "FIELDWORK_ORIGINAL_PUBLIC_SOURCE", "n": 90}]
        if "sample" in sql or "LIMIT 5" in sql:
            lane = args[0]
            return [{"organization": lane + " Org", "lane": lane,
                     "original_url": "https://example.org/" + lane.lower(),
                     "review_status": "SOURCE_REVIEWED", "provider": "P",
                     "last_sync_at": "2026-12-27 00:00:00+00", "reviewed_at": ""}]
        if "GROUP BY kind" in sql:
            return [{"k": "EMAIL_SENT_REPORTED", "n": 1}]
        if "GROUP BY source_status" in sql:
            return [{"k": "OPERATOR_REPORTED", "n": 1}]
        if "GROUP BY status" in sql:
            return [{"k": "PROVIDER_ACCEPTED", "n": 1}]
        raise AssertionError(sql)

    async def fetchval(self, sql, *args):
        if "promoted_deal_id" in sql:
            return 2
        if "to_regclass" in sql:
            return self.outreach_present
        if "provider_ack_at" in sql:
            return 1
        if "corp_outreach_replies" in sql:
            return 0
        if "corp_outreach_suppression" in sql:
            return 0
        if "now()" in sql:
            return "2026-12-28 00:00:00+00"
        raise AssertionError(sql)

    async def fetchrow(self, sql, *args):
        if "distinct_original_urls" in sql:
            return {"total": 90, "distinct_original_urls": 90,
                    "distinct_website_domains": 88, "missing_website": 0}
        if "max_last_sync_at" in sql:
            return {"max_last_sync_at": "2026-12-27 00:00:00+00",
                    "min_last_sync_at": "2026-11-17 00:00:00+00",
                    "max_imported_at": "2026-11-17 00:00:00+00",
                    "max_reviewed_at": None}
        if "corp_crm_people" in sql:
            return {"total": 3, "with_email": 2, "with_role": 1,
                    "consent_marketing": 0, "accounts_with_people": 3}
        raise AssertionError(sql)


def test_evidence_counts_separate_states():
    out = asyncio.run(m.evidence_counts(FakeDB()))
    assert out["research"]["by_lane"] == {"CORPORATE": 60, "RWA": 30}
    assert out["research"]["dedupe"]["distinct_website_domains"] == 88
    assert len(out["research"]["sample_official_urls"]) == 2
    assert out["persons"]["total"] == 3
    assert "email" not in str(out["persons"]).replace("with_email", "")
    assert out["outreach"]["provider_ack"] == 1
    assert out["outreach"]["replies"] == 0
    assert out["booked_reported"] == 0
    assert out["email_sent_reported"] == 1


def test_missing_outreach_table_reports_null_not_fake_zero():
    out = asyncio.run(m.evidence_counts(FakeDB(outreach_present=False)))
    assert out["outreach"]["table_present"] is False
    assert out["outreach"]["provider_ack"] is None
    assert out["outreach"]["replies"] is None
