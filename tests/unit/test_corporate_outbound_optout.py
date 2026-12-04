"""Real B2B outreach: published-channel evidence, sender identity and opt-out."""
from __future__ import annotations

import asyncio
from email.message import EmailMessage
from unittest.mock import AsyncMock,MagicMock,patch
from uuid import uuid4

import pytest
from httpx import ASGITransport,AsyncClient
from noetfield_governance.api import app
from noetfield_governance.corporate_crm import CorporateCRMError
from noetfield_governance.corporate_outbound import (
 _sender_footer,_send_provider,_digest,unsubscribe_subject,_corporate_identity,
 send_sourced_outreach,reconcile_real_replies,_imap_headers,
)
from noetfield_governance.corporate_discovery import promote_corporate_source
from noetfield_governance.communication_policy import Relationship


@pytest.fixture(autouse=True)
def controlled_editorial_provider_fixture(monkeypatch):
    """Unit fixtures only; a real reviewer invocation is separate live acceptance."""
    from noetfield_governance import corporate_outbound as outbound
    async def fixture(candidate,evidence,role_context):
        digest=outbound.external_experience.digest(candidate)
        return {"schema":"sina.communication.editorial-review.v1",
            "candidate_sha256":digest,"state":"PASS","provider":"cloudflare",
            "reviewer_id":"resident-fabric-editorial:cloudflare:fixture",
            "invocation_id":"email-review-"+"a"*48,"review_sha256":"b"*64,
            "checks":{x:"PASS" for x in outbound._EDITORIAL_IDS},
            "send_authorized":False,"independent_outcome_verified":False,
            "cost_basis":"ESTIMATED_FROM_REPORTED_TOKENS_AND_DATED_RATES",
            "estimated_cost_usd":0.0001}
    monkeypatch.setattr(outbound,"_independent_editorial_review",fixture)


def test_only_explicit_unsubscribe_subjects_trigger_suppression():
    for subject in ["Unsubscribe","RE: Unsubscribe","remove me","stop emails","stop messages"]:
        assert unsubscribe_subject(subject)
    for subject in ["Re: Operations pilot discussion","this email discusses unsubscribes",
                    "not unsubscribe","", "subject: unrelated"]:
        assert not unsubscribe_subject(subject)


def test_outbound_commercial_sender_requires_real_mailing_address(monkeypatch):
    monkeypatch.delenv("CORPORATE_OUTREACH_MAILING_ADDRESS",raising=False)
    with pytest.raises(CorporateCRMError,match="REAL_BUSINESS_POSTAL_ADDRESS"):
        _sender_footer("operations@noetfield.com")
    monkeypatch.setenv("CORPORATE_OUTREACH_MAILING_ADDRESS",
                       "123 Verified Business Street, Vancouver, BC, Canada")
    footer=_sender_footer("operations@noetfield.com")
    assert "Noetfield Systems Inc." in footer
    assert "123 Verified Business Street" in footer
    assert "Unsubscribe" in footer
    assert "—" not in footer
    assert "operations@noetfield.com" in footer


def test_real_smtp_message_has_identification_and_unsubscribe_headers(monkeypatch):
    from noetfield_governance.corporate_outbound import _qualify_corporate_copy
    monkeypatch.setenv("CORPORATE_OUTREACH_MAILING_ADDRESS",
                       "123 Verified Business Street, Vancouver, BC, Canada")
    mailbox="operations@noetfield.com"
    recipient="buyer@example.org"
    identity=_corporate_identity(mailbox)
    relationship=Relationship("noetfield-corporate","Noetfield Systems Inc.",
        recipient,"fixture","NOETFIELD_CORPORATE","Revenue","Review response",context_checked=True)
    with patch("noetfield_governance.corporate_outbound.observe_showcase",new_callable=AsyncMock,
               return_value={"state":"SIGNED_OUT_HTTP_CONTENT_OBSERVED","sha256":"a"*64}):
        subject,body,quality=asyncio.run(_qualify_corporate_copy(
            "Operations pilot","Would a scoped engineering discussion be useful?",
            {"offer":"engineering_services","engineering_offer":""},mailbox,recipient,mailbox))
    sent=[]
    class FakeSMTP:
        def __enter__(self):return self
        def __exit__(self,*args):return False
        def login(self,*args):return None
        def sendmail(self,mailbox,recipients,wire):
            from email.parser import BytesParser
            from email.policy import default
            assert mailbox=="operations@noetfield.com" and recipients==["buyer@example.org"]
            sent.append(BytesParser(policy=default).parsebytes(wire));return {}
    with patch("noetfield_governance.corporate_outbound.smtplib.SMTP_SSL",return_value=FakeSMTP()) as smtp:
        with pytest.raises(CorporateCRMError,match="FINAL_COPY_QUALITY_RECEIPT_REQUIRED"):
            _send_provider(mailbox,"private-password",recipient,subject,body,
                "<receipt-id@noetfield.com>",identity=identity,relationship=relationship)
        with pytest.raises(CorporateCRMError,match="FINAL_COPY_OR_ENVELOPE_CHANGED"):
            _send_provider(mailbox,"private-password",recipient,subject,body+" changed",
                "<receipt-id@noetfield.com>",identity=identity,relationship=relationship,quality_json=quality)
        smtp.assert_not_called()
        accepted=_send_provider(mailbox,"private-password",recipient,subject,body,
            "<receipt-id@noetfield.com>",identity=identity,relationship=relationship,quality_json=quality)
    assert accepted and len(sent)==1
    msg=sent[0]
    assert str(msg["From"])==mailbox and str(msg["Reply-To"])==mailbox
    assert str(msg["To"])==recipient and str(msg["Subject"])==subject
    assert "mailto:operations@noetfield.com?subject=Unsubscribe" in msg["List-Unsubscribe"]
    assert "Verified Business Street" in msg.get_content()
    assert "Noetfield Systems Inc." in msg.get_content()
    assert "https://www.noetfield.com/engineering/" in msg.get_content()
    import json
    bad=json.loads(quality)
    bad["editorial_review"]["candidate_sha256"]="d"*64
    with patch("noetfield_governance.corporate_outbound.smtplib.SMTP_SSL") as smtp:
        with pytest.raises(CorporateCRMError,match="FINAL_COPY_OR_ENVELOPE_CHANGED"):
            _send_provider(mailbox,"private-password",recipient,subject,body,"<receipt-id@noetfield.com>",
                identity=identity,relationship=relationship,quality_json=json.dumps(bad))
        smtp.assert_not_called()


def test_publication_basis_fails_without_specific_original_review():
    async def run():
        with patch("noetfield_governance.corporate_discovery.asyncpg.connect",
                   new_callable=AsyncMock) as connect:
            for relevance,reviewed in [("",False),("Short",True),
                 ("This employee oversees the relevant workflow purchasing duties.",False)]:
                with pytest.raises(CorporateCRMError,match="PUBLICATION_NO_SOLICITATION"):
                    await promote_corporate_source(object(),source_key="directory:corporate:099",
                        contact_name="Jane Buyer",contact_email="buyer@example.org",
                        contact_basis="PUBLIC_BUSINESS_PARTNERSHIP_CHANNEL",
                        contact_evidence="https://example.org/contact",
                        owner="Revenue",next_action="Qualify buyer",
                        role_relevance=relevance,publication_no_solicitation=reviewed)
            connect.assert_not_awaited()
    asyncio.run(run())


def test_suppressed_recipient_is_not_emailed_even_with_original_permission():
    async def run():
        row={"email":"buyer@example.org","contact_basis":"OPTED_IN",
             "contact_evidence":"https://example.org/consent",
             "review_status":"CONTACT_CHANNEL_VERIFIED","stage":"QUALIFYING"}
        db=AsyncMock()
        db.fetchrow.return_value=row
        db.fetchval.return_value=1
        with patch("noetfield_governance.corporate_outbound._sender_footer",
                   return_value="Noetfield Systems Inc. Verified Address"),\
             patch("noetfield_governance.corporate_outbound._mailbox",
                   return_value=("operations@noetfield.com","private-password")),\
             patch("noetfield_governance.corporate_outbound._database_url",
                   return_value="postgresql://unused"),\
             patch("noetfield_governance.corporate_outbound.asyncpg.connect",
                   new_callable=AsyncMock,return_value=db),\
             patch("noetfield_governance.corporate_outbound._schema",new_callable=AsyncMock),\
             patch("noetfield_governance.corporate_outbound._send_provider") as provider:
            with pytest.raises(CorporateCRMError,match="OUTREACH_RECIPIENT_SUPPRESSED"):
                await send_sourced_outreach(object(),deal_id=str(uuid4()),
                    subject="Relevant workflow",body="An actual, relevant scoped workflow proposal.",
                    actor="Revenue")
            provider.assert_not_called()
    asyncio.run(run())


def test_imap_subject_unsubscribe_is_suppression_not_positive_buyer_reply():
    async def run():
        digest=_digest("buyer@example.org")
        sent={"id":uuid4(),"provider_message_id":"<msg@noetfield.com>",
              "recipient_hash":digest,"status":"PROVIDER_ACCEPTED"}
        msg=EmailMessage()
        msg["From"]="Buyer <buyer@example.org>"
        msg["Subject"]="Unsubscribe"
        msg["Message-ID"]="<optout-001@buyer.example>"
        msg["In-Reply-To"]="<msg@noetfield.com>"
        db=AsyncMock()
        db.fetch.side_effect=[[sent],[{"recipient_hash":digest}]]
        db.transaction=MagicMock()
        db.fetchrow.side_effect=[{"uidvalidity":77,"last_uid":100},{"recipient_hash":digest}]
        with patch("noetfield_governance.corporate_outbound._sender_footer",
                   return_value="Noetfield Systems Inc. Verified Address"),\
             patch("noetfield_governance.corporate_outbound._mailbox",
                   return_value=("operations@noetfield.com","private-password")),\
             patch("noetfield_governance.corporate_outbound._database_url",
                   return_value="postgresql://unused"),\
             patch("noetfield_governance.corporate_outbound.asyncpg.connect",
                   new_callable=AsyncMock,return_value=db),\
             patch("noetfield_governance.corporate_outbound._schema",new_callable=AsyncMock),\
             patch("noetfield_governance.corporate_outbound.reconcile_sent_mime",new_callable=AsyncMock,return_value=0),patch("noetfield_governance.corporate_outbound._imap_headers",
                   return_value=(77,[("155",msg)],False)):
            result=await reconcile_real_replies(object())
            assert result["new_suppressed_recipients"]==1
            assert result["new_verified_replies"]==0
            assert "corp_outreach_suppression" in db.fetchrow.await_args.args[0]
    asyncio.run(run())


def test_manual_suppression_not_exposed_to_public():
    async def run():
        async with AsyncClient(transport=ASGITransport(app=app),base_url="http://test") as client:
            resp=await client.post("/api/corporate-crm/outreach/suppress",
              json={"deal_id":str(uuid4()),"actor":"Revenue"})
            assert resp.status_code in (403,503)
    asyncio.run(run())


def test_missing_real_sender_postal_address_has_no_outbox_claim(monkeypatch):
    monkeypatch.delenv("CORPORATE_OUTREACH_MAILING_ADDRESS",raising=False)
    async def check():
        with patch("noetfield_governance.corporate_outbound._mailbox",
                   return_value=("operations@noetfield.com","private-password")),\
             patch("noetfield_governance.corporate_outbound.asyncpg.connect",
                   new_callable=AsyncMock) as connect,\
             patch("noetfield_governance.corporate_outbound._send_provider") as send:
            with pytest.raises(CorporateCRMError,match="REAL_BUSINESS_POSTAL_ADDRESS_REQUIRED"):
                await send_sourced_outreach(object(),deal_id=str(uuid4()),
                    subject="RWA scoped pilot opportunity",
                    body="Relevant commercial outreach with a traceable scope.",
                    actor="Noetfield Revenue")
            connect.assert_not_awaited()
            send.assert_not_called()
    asyncio.run(check())


def test_reconciliation_reuses_existing_six_hour_worker_and_distinguishes_reply_from_optout():
    from noetfield_governance.corporate_discovery_scheduler import reconcile_proven_outreach
    async def check():
        with patch("noetfield_governance.corporate_outbound.reconcile_real_replies",
                   new_callable=AsyncMock,
                   return_value={"provider_ack_sent":2,"scanned_headers":3,
                                 "new_verified_replies":1,"new_suppressed_recipients":1}) as impl:
            result=await reconcile_proven_outreach(object())
            assert result["state"]=="COMPLETE"
            assert result["new_verified_replies"]==1
            assert result["new_suppressed_recipients"]==1
            assert impl.await_args.kwargs["limit"]==120
    asyncio.run(check())


def test_imap_pages_never_skip_oldest_or_failed_fetch():
    class FakeIMAP:
        def __enter__(self): return self
        def __exit__(self,*args): return False
        def login(self,*args): pass
        def select(self,*args,**kwargs): return "OK",[]
        def response(self,*args): return "UIDVALIDITY",[b"77"]
        def uid(self,cmd,*args):
            if cmd=="SEARCH":
                return "OK",[b"5 6 7 8"]
            if args[0]=="7":
                return "NO",[]
            return "OK",[(b"header",b"From: buyer@example.org\r\nMessage-ID: <reply@example.org>\r\n\r\n")]
    with patch("noetfield_governance.corporate_outbound.imaplib.IMAP4_SSL",return_value=FakeIMAP()):
        epoch,items,more=_imap_headers("operations@noetfield.com","fixture",2)
        assert epoch==77 and [uid for uid,_ in items]==["5","6"] and more
        epoch,items,more=_imap_headers("operations@noetfield.com","fixture",2,uidvalidity=77,last_uid=6)
        assert items==[] and more
        # UIDVALIDITY reset starts a fresh scan even if the previous UID was high.
        epoch,items,more=_imap_headers("operations@noetfield.com","fixture",2,uidvalidity=12,last_uid=999)
        assert [uid for uid,_ in items]==["5","6"]

def test_canonical_corporate_mailbox_is_not_self_authorized(monkeypatch):
    from noetfield_governance.corporate_outbound import _mailbox
    from noetfield_governance.communication_policy import CommunicationRejected
    monkeypatch.setenv("GMAIL_APP_PASSWORD","fixture-password-only")
    monkeypatch.setenv("GMAIL_MAILBOX","sales@noetfield.com")
    with pytest.raises(CorporateCRMError,match="CORPORATE_SENDER_IDENTITY_MISMATCH"):
        _mailbox()
    with pytest.raises(CommunicationRejected,match="CORPORATE_SENDER_IDENTITY_MISMATCH"):
        _corporate_identity("sales@noetfield.com")
    monkeypatch.setenv("GMAIL_MAILBOX","hello@trustfield.ca")
    with pytest.raises(CorporateCRMError,match="CORPORATE_SMTP_PROVIDER_NOT_CONFIGURED"):
        _mailbox()
    monkeypatch.setenv("GMAIL_MAILBOX","operations@noetfield.com")
    assert _mailbox()[0]=="operations@noetfield.com"

def test_independent_sent_mime_readback_matches_final_copy_and_envelope():
    from email.message import EmailMessage
    from noetfield_governance.corporate_outbound import _sent_mime_matches,_wire_body
    msg=EmailMessage()
    msg["Message-ID"]="<fixture@noetfield.com>"
    msg["From"]="operations@noetfield.com"
    msg["To"]="buyer@example.org"
    msg["Reply-To"]="operations@noetfield.com"
    msg["Subject"]="Engineering discussion"
    msg.set_content("The final copy.\n")
    row={"provider_message_id":"<fixture@noetfield.com>","intended_sender":"operations@noetfield.com","recipient_address":"buyer@example.org"}
    proof={"reply_to":"operations@noetfield.com","subject_sha256":_digest("Engineering discussion"),"mime_body_sha256":_digest(_wire_body("The final copy."))}
    assert _sent_mime_matches(msg.as_bytes(),row,proof)["sent_mailbox_state"]=="EXACT_FINAL_CONTENT_OBSERVED"
    msg.replace_header("From","hello@trustfield.ca")
    assert _sent_mime_matches(msg.as_bytes(),row,proof) is None
    msg.replace_header("From","operations@noetfield.com")
    msg.set_content("Altered copy.")
    assert _sent_mime_matches(msg.as_bytes(),row,proof) is None
