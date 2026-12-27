"""Source-only Fieldwork import regression; no external calls or CRM writes."""
from contextlib import asynccontextmanager
import sqlite3
import unittest
from unittest.mock import AsyncMock, patch

from noetfield_governance import corporate_discovery as discovery


def source(status="DISCOVERED_ACCOUNT", key="FIELDWORK:ACME", url="https://acme.invalid/about"):
    return {
        "identity_status":"SOURCE_ACCOUNT_NOT_VERIFIED_CUSTOMER",
        "person_contact_exported":False, "message_sent":False,
        "original_source_id":key, "organization":"ACME", "research_lane":"CORPORATE",
        "official_source_url":url, "evidence_url":"https://acme.invalid/evidence",
        "original_public_research_score":72, "review_status":status,
    }


class FixtureDB:
    """Exercise the actual SQL on SQLite, adapting only PostgreSQL syntax."""
    def __init__(self):
        self.conn=sqlite3.connect(":memory:")
        self.conn.row_factory=sqlite3.Row
        self.conn.create_function("now",0,lambda:"2026-12-27T00:00:00Z")
        self.conn.execute("""CREATE TABLE corp_research_sources (
           source_key text PRIMARY KEY, organization text, lane text, original_url text UNIQUE,
           website text, evidence_url text, review_status text, score integer, provider text,
           reviewed_at text, last_sync_at text, promoted_deal_id text)""")

    def query(self,statement,args):
        import re
        statement=statement.replace("noetfield.","").replace("::int","")
        statement=re.sub(r"\$(\d+)",lambda m:"?"+m.group(1),statement)
        return self.conn.execute(statement,args)

    async def fetchrow(self,statement,*args):
        return self.query(statement,args).fetchone()

    async def fetchval(self,statement,*args):
        return self.query(statement,args).fetchone()[0]

    async def fetch(self,statement,*args):
        return self.query(statement,args).fetchall()

    @asynccontextmanager
    async def transaction(self):
        with self.conn:
            yield

    async def close(self):
        pass

    def status(self,key="FIELDWORK:ACME"):
        row=self.conn.execute("SELECT review_status FROM corp_research_sources WHERE source_key=?",(key,)).fetchone()
        return row[0] if row else None


class DiscoverySuppressionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db=FixtureDB()

    async def sync(self,items):
        data={"schema":"fieldwork.noetfield-corporate-source.v1",
              "scope":"PUBLIC_ORGANIZATION_RESEARCH_ONLY",
              "private_contacts_exported":0,"sent_messages":0,"items":items}
        class Reply:
            status_code=200
            def json(self): return data
        class Client:
            def __init__(self,**kwargs): pass
            async def __aenter__(self): return self
            async def __aexit__(self,*args): pass
            async def get(self,*args,**kwargs): return Reply()
        with patch.object(discovery,"_fieldwork_config",return_value=("https://unused.invalid","unused")), \
             patch.object(discovery.httpx,"AsyncClient",Client), \
             patch.object(discovery,"_database_url",return_value="unused"), \
             patch.object(discovery.asyncpg,"connect",AsyncMock(return_value=self.db)), \
             patch.object(discovery,"_schema",AsyncMock()):
            return await discovery.sync_corporate_research(object())

    async def test_later_suppression_preserves_promoted_identity_and_cannot_be_reactivated(self):
        await self.sync([source()])
        self.db.conn.execute("UPDATE corp_research_sources SET promoted_deal_id='original-deal'")
        result=await self.sync([source("DO_NOT_CONTACT",url="https://acme.invalid/about/?ref=irrelevant")])
        self.assertEqual(result["suppression_observations"],1)
        self.assertEqual(self.db.status(),"DO_NOT_CONTACT")
        await self.sync([source(),source("DISQUALIFIED")])
        self.assertEqual(self.db.status(),"DO_NOT_CONTACT")
        self.assertEqual(self.db.conn.execute("SELECT promoted_deal_id FROM corp_research_sources").fetchone()[0],"original-deal")

    async def test_initial_suppression_beats_same_page_duplicate_both_orders(self):
        for items in ([source(),source("DISQUALIFIED")],[source("DISQUALIFIED"),source()]):
            self.db=FixtureDB()
            await self.sync(items)
            self.assertEqual(self.db.status(),"DISQUALIFIED")
            await self.sync([source()])
            self.assertEqual(self.db.status(),"DISQUALIFIED")

    async def test_conflicting_identity_is_reported_and_not_silently_relabelled(self):
        await self.sync([source()])
        result=await self.sync([source("DO_NOT_CONTACT",url="https://different.invalid/about")])
        self.assertEqual(result["suppression_identity_conflicts"],1)
        self.assertEqual(self.db.status(),"DISCOVERED_ACCOUNT")

    async def test_malformed_source_rejected_without_aborting_page(self):
        no_proof=source(key="FIELDWORK:MISSING",url="https://missing.invalid")
        no_proof["evidence_url"]=""
        bad_score=source(key="FIELDWORK:SCORE",url="https://score.invalid")
        bad_score["original_public_research_score"]="not-a-number"
        result=await self.sync([no_proof,bad_score,source()])
        self.assertEqual(result["rejected"],2)
        self.assertEqual(result["created"],1)

    async def test_suppressed_promoted_source_fails_closed_on_replay(self):
        from unittest.mock import MagicMock
        db=AsyncMock()
        db.transaction=MagicMock(return_value=self.db.transaction())
        db.fetchrow.return_value={"review_status":"DO_NOT_CONTACT","promoted_deal_id":"already-promoted"}
        with patch.object(discovery,"_database_url",return_value="unused"), \
             patch.object(discovery.asyncpg,"connect",AsyncMock(return_value=db)), \
             patch.object(discovery,"_schema",AsyncMock()):
            with self.assertRaisesRegex(discovery.CorporateCRMError,"SOURCE_SUPPRESSED"):
                await discovery.promote_corporate_source(object(),source_key="FIELDWORK:ACME",
                  contact_name="Fixture",contact_email="fixture@acme.invalid",contact_basis="OPTED_IN",
                  contact_evidence="https://acme.invalid/evidence",owner="fixture",next_action="review")
        self.assertEqual(db.fetchrow.await_count,1)
