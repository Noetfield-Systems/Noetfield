from datetime import date
from unittest.mock import AsyncMock,MagicMock,patch

from noetfield_governance.outreach_quality_coverage import summarize,mailbox_coverage,scan_sent_ids,daily_coverage
import asyncio

def row(mid,owner="Sales",state="PROVIDER_ACCEPTED",valid=True,exact=False):
    digest="a"*64
    proof={"state":"SIGNED_OUT_HTTP_CONTENT_OBSERVED","structural_defects":[],
        "semantic_review_state":"INDEPENDENT_EDITORIAL_PASS",
        "editorial_review":{"valid":valid},"final_candidate_sha256":digest,"final_copy_key":digest,
        "mime_body_sha256":digest,"recipient_sha256":digest,"subject_sha256":digest,
        "sender":"operations@noetfield.com"}
    if exact: proof["sent_mailbox_state"]="EXACT_FINAL_CONTENT_OBSERVED"
    return {"provider_message_id":mid,"status":state,"relationship_owner":owner,
        "intended_sender":"operations@noetfield.com","quality_observation_json":proof}

def validate(receipt,digest):
    return bool(receipt and receipt.get("valid") and digest=="a"*64)

def test_daily_denominator_and_owner():
    result=summarize([row("<1>"),row("<2>",valid=False),row("<3>",state="CLAIMED")],
        [{"owner":"Sales"},{"owner":"Research"}],validate)
    assert result["provider_accepted"]==2
    assert result["accepted_with_receipt"]==1
    assert result["accepted_without_valid_receipt"]==1
    assert result["not_confirmed"]==1
    assert result["quality_rejected_before_provider"]==2
    assert result["by_owner"][0]["owner"]=="Research"
    assert result["by_owner"][1]["quality_rejected_before_provider"]==1

def test_mailbox_missing_receipt_unknown_and_exact_are_separate():
    r=mailbox_coverage({"ids":["<1>","<2>","<3>","<4>"],"missing_message_ids":1,"scan_complete":True},
        [row("<1>",exact=True),row("<2>"),row("<3>",valid=False)],validate)
    assert r["sent_messages_observed"]==5
    assert r["matched_review_receipt"]==2
    assert r["exact_mime_readback"]==1
    assert r["matched_without_valid_receipt"]==1
    assert r["unattributed_or_ambiguous"]==2
    assert not r["all_mailbox_sends_covered"]

def test_duplicate_ids_and_partial_scan_do_not_pass():
    r=mailbox_coverage({"ids":["<1>","<1>"],"missing_message_ids":0,"scan_complete":True},[row("<1>",exact=True)],validate)
    assert r["unattributed_or_ambiguous"]==2
    assert not r["all_mailbox_sends_covered"]
    assert not mailbox_coverage({"ids":["<1>"],"missing_message_ids":0,"scan_complete":False},[row("<1>",exact=True)],validate)["all_mailbox_sends_covered"]
    assert mailbox_coverage({"ids":["<1>"],"missing_message_ids":0,"scan_complete":True},[row("<1>",exact=True)],validate)["all_mailbox_sends_covered"]

def test_provider_scan_is_read_only_and_day_scoped():
    conn=MagicMock()
    conn.__enter__.return_value=conn
    conn.select.return_value=("OK",[b"2"])
    conn.uid.side_effect=[("OK",[b"1 2"]),("OK",[
        (b'1 (UID 1 INTERNALDATE "08-Dec-2026 20:00:00 +0000" BODY[HEADER.FIELDS (MESSAGE-ID)] {22}',b'Message-ID: <today>\r\n\r\n'),
        (b'2 (UID 2 INTERNALDATE "08-Dec-2026 02:00:00 +0000" BODY[HEADER.FIELDS (MESSAGE-ID)] {22}',b'Message-ID: <prior>\r\n\r\n'),
        b')'])]
    with patch("noetfield_governance.outreach_quality_coverage.imaplib.IMAP4_SSL",return_value=conn):
        r=scan_sent_ids("operations@noetfield.com","fixture",date(2026,12,8))
    assert r=={"ids":["<today>"],"missing_message_ids":0,"scan_complete":True}
    conn.select.assert_called_once_with('"[Gmail]/Sent Mail"',readonly=True)
    assert "BODY.PEEK" in conn.uid.call_args.args[2]

def test_unavailable_mailbox_cannot_be_reported_as_complete():
    db=AsyncMock()
    db.fetch.side_effect=[[row("<1>")],[]]
    with patch("noetfield_governance.outreach_quality_coverage.scan_sent_ids",side_effect=OSError("fixture")):
        r=asyncio.run(daily_coverage(db,validate,mailbox_credentials=("test","fixture")))
    assert r["accepted_with_receipt"]==1
    assert r["mailbox"]["state"]=="UNAVAILABLE"
    assert not r["mailbox"]["all_mailbox_sends_covered"]
