"""Local source identity boundary. No actual CRM or provider is contacted."""
import unittest
from unittest.mock import AsyncMock

from noetfield_governance.corporate_source_identity import (
    source_domain_hint, domain_hint_sql, promotion_identity_conflict,
)


class CorporateSourceIdentityTests(unittest.IsolatedAsyncioTestCase):
    def test_canonical_host_hints_are_conservative_not_identity(self):
        for url in ("https://WWW.Acme.test/about", "HTTPS://acme.test.:443/x",
                    "https://acme.test?x=y", "https://acme.test/#about"):
            self.assertEqual(source_domain_hint(url), "acme.test")
        self.assertEqual(source_domain_hint("https://subs.acme.test"), "subs.acme.test")
        for url in ("", None, "https://example.test@evil.test", "http://acme.test",
                    "https://acme.test:8443", "https://localhost", "https://192.0.2.1",
                    "https://-bad.test", "https://acme..test"):
            self.assertIsNone(source_domain_hint(url))
        with self.assertRaisesRegex(ValueError, "INVALID_DOMAIN_HINT_COLUMN"):
            domain_hint_sql("website; DROP TABLE")

    async def test_prior_alias_is_held_with_deterministic_identity_locks(self):
        db=AsyncMock()
        db.fetchval.side_effect=[None,1]
        result=await promotion_identity_conflict(db,source_key="FW:ALIAS",
            normalized_name="acme",website="https://www.acme.test/other")
        self.assertEqual(result,"SOURCE_ALREADY_PROMOTED_ALIAS_REVIEW_REQUIRED")
        self.assertEqual([c.args[1] for c in db.execute.await_args_list],
                         ["corporate-source-domain:acme.test","corporate-source-name:acme"])
        self.assertIn("s.source_key<>$1",db.fetchval.await_args_list[1].args[0])
        self.assertEqual(db.fetchval.await_args_list[1].args[1:],
                         ("FW:ALIAS","acme","acme.test"))

    async def test_conflicting_existing_account_is_not_merged(self):
        db=AsyncMock()
        db.fetchval.return_value=1
        self.assertEqual(await promotion_identity_conflict(db,source_key="FW:01",
            normalized_name="acme",website="https://unrelated.test"),
            "SOURCE_ACCOUNT_IDENTITY_REVIEW_REQUIRED")
        self.assertEqual(db.fetchval.await_count,1)
        self.assertIn("a.normalized_name<>$2",db.fetchval.await_args.args[0])

    async def test_empty_domain_retains_name_lock_without_domain_guess(self):
        db=AsyncMock()
        db.fetchval.side_effect=[None,None]
        self.assertIsNone(await promotion_identity_conflict(db,source_key="FW:UNIQUE",
            normalized_name="a unique organization",website=""))
        self.assertEqual(db.execute.await_count,1)
        self.assertEqual(db.execute.await_args.args[1],"corporate-source-name:a unique organization")
        self.assertIsNone(db.fetchval.await_args_list[1].args[-1])

    async def test_promotion_conflict_blocks_before_any_account_write(self):
        from noetfield_governance import corporate_discovery as discovery
        from contextlib import asynccontextmanager
        from unittest.mock import patch, MagicMock
        @asynccontextmanager
        async def transaction():
            yield
        db=AsyncMock();db.transaction=MagicMock(return_value=transaction())
        db.fetchrow.return_value={"organization":"Acme","website":"https://acme.test",
            "review_status":"DISCOVERED_ACCOUNT","promoted_deal_id":None}
        db.fetchval.side_effect=[None,1]
        with patch.object(discovery,"_schema",AsyncMock()), \
             patch.object(discovery,"_database_url",return_value="unused"), \
             patch.object(discovery.asyncpg,"connect",AsyncMock(return_value=db)), \
             patch.object(discovery,"account_create",AsyncMock()) as account, \
             patch.object(discovery,"person_create",AsyncMock()) as person, \
             patch.object(discovery,"deal_create",AsyncMock()) as deal:
            with self.assertRaisesRegex(discovery.CorporateCRMError,"SOURCE_ALREADY_PROMOTED_ALIAS_REVIEW_REQUIRED"):
                await discovery.promote_corporate_source(object(),source_key="FW:ALIAS",
                    contact_name="Fixture",contact_email="contact@acme.test",contact_basis="OPTED_IN",
                    contact_evidence="https://acme.test/evidence",owner="fixture",next_action="review")
        account.assert_not_awaited();person.assert_not_awaited();deal.assert_not_awaited()
        db.close.assert_awaited_once()
