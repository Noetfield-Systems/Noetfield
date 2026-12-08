"""Read-only quality accounting from the original CRM and Gmail Sent mailbox.
Unknown or unattributed sends are never counted as reviewed. No parallel queue.
"""
import asyncio
import imaplib
import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from email.parser import BytesParser
from email.policy import default
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

TZ=ZoneInfo("America/Vancouver")

def _proof(row,validate):
    p=row.get("quality_observation_json")
    try:
        if isinstance(p,str): p=json.loads(p)
        if not isinstance(p,dict): return False
        return (p.get("state")=="SIGNED_OUT_HTTP_CONTENT_OBSERVED"
            and p.get("structural_defects")==[]
            and p.get("semantic_review_state")=="INDEPENDENT_EDITORIAL_PASS"
            and bool(validate(p.get("editorial_review"),p.get("final_candidate_sha256")))
            and all(re.fullmatch(r"[a-f0-9]{64}",str(p.get(k,""))) for k in
                ("final_candidate_sha256","final_copy_key","mime_body_sha256","recipient_sha256","subject_sha256"))
            and p.get("sender")==row.get("intended_sender"))
    except (ValueError,TypeError,AttributeError):
        return False

def summarize(rows,repairs,validate):
    counts=Counter(); owners=defaultdict(Counter)
    for row in rows:
        owner=str(row.get("relationship_owner") or row.get("actor") or "UNASSIGNED")
        status=row.get("status")
        outcome="provider_accepted" if status in {"PROVIDER_ACCEPTED","MAILBOX_SENT_OBSERVED"} else "not_confirmed"
        counts[outcome]+=1
        owners[owner][outcome]+=1
        if outcome=="provider_accepted":
            quality="accepted_with_receipt" if _proof(row,validate) else "accepted_without_valid_receipt"
            counts[quality]+=1;owners[owner][quality]+=1
    for row in repairs:
        owner=str(row.get("owner") or row.get("actor") or "UNASSIGNED")
        counts["quality_rejected_before_provider"]+=1
        owners[owner]["quality_rejected_before_provider"]+=1
    fields=("provider_accepted","not_confirmed","accepted_with_receipt","accepted_without_valid_receipt","quality_rejected_before_provider")
    return {**{k:counts[k] for k in fields},"by_owner":[{"owner":owner,**{k:c[k] for k in fields}} for owner,c in sorted(owners.items())],
        "native_ledger_scope_only":True,"all_mailbox_sends_covered":False}

def scan_sent_ids(mailbox,password,day,*,limit=500):
    """Day-filtered read-only provider metadata; missing IDs and truncated scans
    remain explicit. Never reads recipient, body, or subject into the report."""
    start=day-timedelta(days=1);end=day+timedelta(days=2)
    ids=[];unknown=0;complete=True
    with imaplib.IMAP4_SSL("imap.gmail.com",993,timeout=12) as conn:
        conn.login(mailbox,password)
        typ,_=conn.select('"[Gmail]/Sent Mail"',readonly=True)
        if typ!="OK": raise ValueError("SENT_FOLDER_UNAVAILABLE")
        typ,data=conn.uid("SEARCH",None,"SINCE",start.strftime("%d-%b-%Y"),"BEFORE",end.strftime("%d-%b-%Y"))
        if typ!="OK" or not data: raise ValueError("SENT_SEARCH_FAILED")
        uids=(data[0] or b"").split()
        if len(uids)>limit: complete=False
        selected=uids[-limit:]
        for offset in range(0,len(selected),50):
            batch=selected[offset:offset+50]
            typ,parts=conn.uid("FETCH",b",".join(batch).decode("ascii"),"(UID INTERNALDATE BODY.PEEK[HEADER.FIELDS (MESSAGE-ID)])")
            if typ!="OK" or not parts: complete=False;continue
            records=[p for p in parts if isinstance(p,tuple) and isinstance(p[0],bytes) and isinstance(p[1],bytes)]
            if len(records)!=len(batch): complete=False
            seen=set()
            for part in records:
                uid_match=re.search(rb"\\bUID (\\d+)",part[0])
                if not uid_match or uid_match.group(1) not in batch or uid_match.group(1) in seen:
                    complete=False;continue
                seen.add(uid_match.group(1))
                m=re.search(rb'INTERNALDATE "([^"]+)"',part[0])
                try:
                    when=parsedate_to_datetime(m.group(1).decode("ascii")) if m else None
                    if when is None or when.tzinfo is None: raise ValueError()
                except (ValueError,TypeError,UnicodeError): complete=False;continue
                if when.astimezone(TZ).date()!=day: continue
                msg=BytesParser(policy=default).parsebytes(part[1])
                mid=str(msg.get("Message-ID") or "").strip().lower()
                if len(msg.get_all("Message-ID",[]))!=1 or not re.fullmatch(r"<[^<>\s]+>",mid):
                    unknown+=1;continue
                ids.append(mid)
    return {"ids":ids,"missing_message_ids":unknown,"scan_complete":complete}

def mailbox_coverage(scan,rows,validate):
    by_id=defaultdict(list)
    for row in rows:
        by_id[str(row.get("provider_message_id") or "").lower()].append(row)
    counts=Counter()
    duplicate_ids=Counter(scan["ids"])
    for mid in scan["ids"]:
        matched=by_id[mid]
        if duplicate_ids[mid]!=1 or len(matched)!=1:
            counts["unattributed_or_ambiguous"]+=1;continue
        row=matched[0]
        if _proof(row,validate):
            counts["matched_review_receipt"]+=1
            p=row.get("quality_observation_json")
            if isinstance(p,str): p=json.loads(p)
            if p.get("sent_mailbox_state")=="EXACT_FINAL_CONTENT_OBSERVED":
                counts["exact_mime_readback"]+=1
        else:
            counts["matched_without_valid_receipt"]+=1
    total=len(scan["ids"])+scan["missing_message_ids"]
    return {"state":"OBSERVED" if scan["scan_complete"] else "PARTIAL",
        "sent_messages_observed":total,"matched_review_receipt":counts["matched_review_receipt"],
        "exact_mime_readback":counts["exact_mime_readback"],
        "matched_without_valid_receipt":counts["matched_without_valid_receipt"],
        "unattributed_or_ambiguous":counts["unattributed_or_ambiguous"]+scan["missing_message_ids"],
        "all_mailbox_sends_covered":bool(scan["scan_complete"] and counts["matched_review_receipt"]==total and counts["exact_mime_readback"]==total),
        "unattributed_does_not_prove_agent_bypass":True}

async def daily_coverage(db,validate,*,mailbox_credentials=None):
    day=datetime.now(TZ).date()
    rows=await db.fetch("""SELECT provider_message_id,status,relationship_owner,actor,intended_sender,quality_observation_json
        FROM noetfield.corp_outreach_sends
        WHERE created_at >= ($1::date::timestamp AT TIME ZONE 'America/Vancouver')
          AND created_at < (($1::date+1)::timestamp AT TIME ZONE 'America/Vancouver')""",day)
    repairs=await db.fetch("""SELECT actor,decision_data->>'owner' AS owner
        FROM noetfield.corp_crm_activities WHERE kind='OUTREACH_QUALITY_REPAIR'
        AND created_at >= ($1::date::timestamp AT TIME ZONE 'America/Vancouver')
        AND created_at < (($1::date+1)::timestamp AT TIME ZONE 'America/Vancouver')""",day)
    result={"date_vancouver":day.isoformat(),**summarize(rows,repairs,validate),
        "mailbox":{"state":"NOT_OBSERVED","all_mailbox_sends_covered":False}}
    if mailbox_credentials:
        try:
            scan=await asyncio.to_thread(scan_sent_ids,*mailbox_credentials,day)
            matched=await db.fetch("""SELECT provider_message_id,status,relationship_owner,actor,intended_sender,quality_observation_json
                FROM noetfield.corp_outreach_sends WHERE lower(provider_message_id)=ANY($1::text[])""",list(set(scan["ids"])))
            result["mailbox"]=mailbox_coverage(scan,matched,validate)
        except (OSError,ValueError,imaplib.IMAP4.error):
            result["mailbox"]={"state":"UNAVAILABLE","all_mailbox_sends_covered":False}
    return result
