"""Source-permission-backed business email with real SMTP and IMAP receipts.

No automatic cold blasts or fabricated sends. Idempotency protects a real
provider send from retries, ambiguous delivery or duplicate operator clicks.
Only original Fieldwork research promoted with documented contact basis may
be contacted. Provider SMTP acknowledgment means accepted for delivery, not
inbox delivery, reply, meeting or qualified opportunity.
"""
from __future__ import annotations

import asyncio
import hashlib
import imaplib
import json
import os
import re
import smtplib
import uuid
from email.message import EmailMessage
from email.parser import BytesParser
from email.policy import default as email_policy
from email.utils import make_msgid, parseaddr, getaddresses
from datetime import datetime, timezone
from typing import Any

import asyncpg
import httpx

from noetfield_governance.corporate_crm import CorporateCRMError
from noetfield_config.intake import CANONICAL_INTAKE_EMAIL
from noetfield_governance.communication_policy import (
    CommunicationRejected, Identity, Relationship, resolve, enforce_envelope, corporate_sender,
)
from noetfield_governance.commercial_pipeline import _database_url
from noetfield_governance.corporate_showcase import observe_showcase, showcase, OFFERS, evidence_references
from noetfield_governance import external_experience


_ALLOWED_BASIS = {
    "OPTED_IN","EXISTING_RELATIONSHIP","INTRODUCED_BY_MUTUAL_CONTACT",
    "PUBLIC_BUSINESS_PARTNERSHIP_CHANNEL",
}
_MAX_BODY=5000
_EDITORIAL_IDS=frozenset(("email.recipient.03","email.value.01","email.value.02",
    "email.credibility.01","email.credibility.02","email.credibility.03",
    "email.evidence.01","email.copy.01","email.copy.03","email.copy.04",
    "email.copy.05","email.action.01","email.action.02","email.brand.03"))
_REVIEW_URL="https://noetfield-agent-fabric-staging-staging.up.railway.app/api/internal/v1/communication/review"


def _mailbox() -> tuple[str,str]:
    sender=os.environ.get("GMAIL_MAILBOX",CANONICAL_INTAKE_EMAIL).strip().lower()
    secret=(os.environ.get("GMAIL_APP_PASSWORD")
            or os.environ.get("NF_OPERATIONS_GOOGLE_WORKSPACE_APP_PASSWORD") or "").strip()
    if not re.fullmatch(r"[^\s@]+@noetfield\.com",sender) or len(secret)<12:
        raise CorporateCRMError("CORPORATE_SMTP_PROVIDER_NOT_CONFIGURED")
    try:
        corporate_sender(sender, (CANONICAL_INTAKE_EMAIL,))
    except CommunicationRejected as exc:
        raise CorporateCRMError(str(exc)) from exc
    return sender,secret


def _corporate_identity(mailbox: str) -> Identity:
    # The canonical intake identity is independent of deployment mailbox config.
    # SMTP login and provider mailbox observation establish actual operation.
    corporate_sender(mailbox, (CANONICAL_INTAKE_EMAIL,))
    return Identity(mailbox, "Noetfield Systems Inc.", "noetfield-corporate",
                    frozenset({"commercial"}), "native", mailbox, True, True,
                    "packages/config/noetfield_config/intake.py:CANONICAL_INTAKE_EMAIL")


def _digest(value:str)->str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _wire_body(value:str)->str:
    return value.replace("\r\n","\n").replace("\r","\n").rstrip("\n")+"\n"


def _final_copy_key(subject,body,sender,recipient,reply_to):
    return _digest(json.dumps([subject,_wire_body(body),sender,recipient,reply_to],
        ensure_ascii=False,separators=(",",":")))


def _sender_footer(mailbox:str)->str:
    """A business CEM needs a real sender mailing address and easy opt-out."""
    address=os.environ.get("CORPORATE_OUTREACH_MAILING_ADDRESS","").strip()
    if not 15<=len(address)<=300:
        raise CorporateCRMError("REAL_BUSINESS_POSTAL_ADDRESS_REQUIRED_FOR_OUTREACH")
    return (
      "\n\nNoetfield Systems Inc.\n"+address+
      "\nhttps://www.noetfield.com/contact/ | "+mailbox+
      "\nStop commercial email: send a message to "+mailbox+
      " with subject 'Unsubscribe'. Requests are respected without a fee.\n"
    )


def unsubscribe_subject(subject:str)->bool:
    """Distinct opt-out signal: not a positive sales reply."""
    return bool(re.match(
       r"^(?:re:\s*)?(?:unsubscribe|remove\s+me|stop\s+(?:emails?|messages))\b",
       str(subject or "").strip(),re.IGNORECASE))


async def _schema(db:asyncpg.Connection)->None:
    await db.execute("""CREATE TABLE IF NOT EXISTS noetfield.corp_outreach_sends (
      id uuid PRIMARY KEY,
      deal_id uuid NOT NULL REFERENCES noetfield.corp_crm_deals(id),
      recipient_hash text NOT NULL,
      fingerprint text NOT NULL UNIQUE,
      provider_message_id text NOT NULL,
      status text NOT NULL DEFAULT 'CLAIMED',
      send_provider text NOT NULL DEFAULT 'GOOGLE_WORKSPACE_SMTP',
      actor text NOT NULL,
      provider_ack_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now()
    )""")
    await db.execute("""ALTER TABLE noetfield.corp_outreach_sends
        ADD COLUMN IF NOT EXISTS intended_sender text,
        ADD COLUMN IF NOT EXISTS recipient_address text,
        ADD COLUMN IF NOT EXISTS relationship_owner text,
        ADD COLUMN IF NOT EXISTS next_action text,
        ADD COLUMN IF NOT EXISTS next_due date,
        ADD COLUMN IF NOT EXISTS actual_sender text,
        ADD COLUMN IF NOT EXISTS action_id text,
        ADD COLUMN IF NOT EXISTS quality_observation_json jsonb""")
    await db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS corp_outreach_action_unique
        ON noetfield.corp_outreach_sends(deal_id,action_id) WHERE action_id IS NOT NULL""")
    await db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS corp_outreach_final_copy_unique
        ON noetfield.corp_outreach_sends(deal_id,(quality_observation_json->>'final_copy_key'))
        WHERE quality_observation_json->>'final_copy_key' IS NOT NULL""")
    await db.execute("""CREATE TABLE IF NOT EXISTS noetfield.corp_outreach_replies (
       id uuid PRIMARY KEY,
       send_id uuid NOT NULL REFERENCES noetfield.corp_outreach_sends(id),
       imap_uid text NOT NULL UNIQUE,
       response_message_id text NOT NULL DEFAULT '',
       received_at timestamptz NOT NULL DEFAULT now()
    )""")
    await db.execute("""CREATE TABLE IF NOT EXISTS noetfield.corp_outreach_suppression (
       recipient_hash text PRIMARY KEY,
       source text NOT NULL,
       actor text NOT NULL DEFAULT '',
       suppressed_at timestamptz NOT NULL DEFAULT now()
    )""")

    await db.execute("""CREATE TABLE IF NOT EXISTS noetfield.corp_outreach_reply_cursor (
       mailbox_hash text PRIMARY KEY,
       uidvalidity bigint NOT NULL DEFAULT 0,
       last_uid bigint NOT NULL DEFAULT 0,
       updated_at timestamptz NOT NULL DEFAULT now()
    )""")
    await db.execute("""CREATE INDEX IF NOT EXISTS corp_outreach_provider_message_lookup
        ON noetfield.corp_outreach_sends(lower(provider_message_id))""")
    await db.execute("""CREATE INDEX IF NOT EXISTS corp_outreach_recipient_lookup
        ON noetfield.corp_outreach_sends(recipient_hash)""")
    await db.execute("""CREATE INDEX IF NOT EXISTS corp_outreach_reply_message_lookup
        ON noetfield.corp_outreach_replies(response_message_id)""")


def _send_provider(mailbox:str,password:str,recipient:str,subject:str,body:str,
                   message_id:str, *, identity:Identity, relationship:Relationship, quality_json:str|None=None)->dict:
    # Mandatory envelope check at the actual SMTP boundary.
    try:
        enforce_envelope(identity=identity, sender=mailbox, recipient=recipient,
                         reply_to=identity.reply_to, relationship=relationship)
    except CommunicationRejected as exc:
        raise CorporateCRMError(str(exc)) from exc
    mail=EmailMessage()
    mail["From"]=mailbox
    mail["To"]=recipient
    mail["Subject"]=subject
    mail["Message-ID"]=message_id
    mail["Reply-To"]=identity.reply_to
    mail["Auto-Submitted"]="no"
    mail["List-Unsubscribe"]=f"<mailto:{mailbox}?subject=Unsubscribe>"
    final_body=body+_sender_footer(mailbox)
    if not quality_json:
        raise CorporateCRMError("FINAL_COPY_QUALITY_RECEIPT_REQUIRED")
    proof=json.loads(quality_json)
    if (proof.get("state")!="SIGNED_OUT_HTTP_CONTENT_OBSERVED"
            or proof.get("structural_defects")!=[]
            or proof.get("semantic_review_state")!="INDEPENDENT_EDITORIAL_PASS"
            or not _valid_editorial_receipt(proof.get("editorial_review"),proof.get("final_candidate_sha256"))
            or proof.get("final_body_sha256")!=_digest(final_body)
            or proof.get("subject_body_sha256")!=_digest(subject+"\n"+body)
            or proof.get("mime_body_sha256")!=_digest(_wire_body(final_body))
            or proof.get("subject_sha256")!=_digest(subject)
            or proof.get("final_copy_key")!=_final_copy_key(subject,final_body,mailbox,recipient,identity.reply_to)
            or proof.get("recipient_sha256")!=_digest(recipient)
            or proof.get("sender")!=mailbox or proof.get("reply_to")!=identity.reply_to):
        raise CorporateCRMError("FINAL_COPY_OR_ENVELOPE_CHANGED")
    mail.set_content(final_body)
    wire=mail.as_bytes(policy=email_policy.clone(linesep="\r\n"))
    with smtplib.SMTP_SSL("smtp.gmail.com",465,timeout=13) as smtp:
        smtp.login(mailbox,password)
        refused=smtp.sendmail(mailbox,[recipient],wire)
        if refused:
            raise smtplib.SMTPRecipientsRefused(refused)
    return {"provider_accepted":True,"submitted_mime_sha256":hashlib.sha256(wire).hexdigest(),
        "message_id":message_id}


def _valid_editorial_receipt(receipt, candidate_sha):
    if not isinstance(receipt,dict):
        return False
    checks=receipt.get("checks")
    return (receipt.get("schema")=="sina.communication.editorial-review.v1"
        and receipt.get("candidate_sha256")==candidate_sha
        and receipt.get("state")=="PASS"
        and receipt.get("provider")=="cloudflare"
        and isinstance(receipt.get("reviewer_id"),str)
        and receipt["reviewer_id"].startswith("resident-fabric-editorial:cloudflare:")
        and isinstance(receipt.get("invocation_id"),str)
        and re.fullmatch(r"email-review-[a-f0-9]{48}",receipt["invocation_id"])
        and isinstance(receipt.get("review_sha256"),str)
        and re.fullmatch(r"[a-f0-9]{64}",receipt["review_sha256"])
        and isinstance(checks,dict) and set(checks)==_EDITORIAL_IDS
        and all(x=="PASS" for x in checks.values())
        and receipt.get("send_authorized") is False
        and receipt.get("independent_outcome_verified") is False
        and receipt.get("cost_basis")=="ESTIMATED_FROM_REPORTED_TOKENS_AND_DATED_RATES"
        and type(receipt.get("estimated_cost_usd")) in (int,float)
        and 0<=receipt["estimated_cost_usd"]<=0.005)


async def _independent_editorial_review(candidate,public_evidence,role_context):
    """Original native owner invokes the resident bounded AI reviewer.
    No client-provided score, new human approval, or external authority.
    """
    key=os.getenv("NOETFIELD_NATIVE_COMMUNICATION_KEY","")
    if len(key)<32:
        raise CorporateCRMError("NATIVE_EDITORIAL_REVIEW_UNAVAILABLE")
    digest=external_experience.digest(candidate)
    try:
        async with httpx.AsyncClient(timeout=35,follow_redirects=False,trust_env=False) as client:
            response=await client.post(_REVIEW_URL,headers={"Authorization":"Bearer "+key},json={
                "candidate_sha256":digest,"candidate":candidate,
                "public_evidence":public_evidence,"role_context":role_context})
        if response.status_code!=200:
            raise CorporateCRMError("NATIVE_EDITORIAL_REVIEW_UNAVAILABLE")
        receipt=response.json()
    except (httpx.HTTPError,ValueError) as exc:
        raise CorporateCRMError("NATIVE_EDITORIAL_REVIEW_UNAVAILABLE") from exc
    if not _valid_editorial_receipt(receipt,digest):
        raise CorporateCRMError("FINAL_EDITORIAL_COPY_REPAIR_REQUIRED")
    return receipt


def _relationship_review_context(entry, role_context):
    """Use the already-read source decision and bounded observed history.
    Keep raw mailbox text and full decision records in the original CRM.
    """
    raw=entry.get("communication_history")
    if isinstance(raw,str):
        raw=json.loads(raw)
    if not isinstance(raw,list):
        return role_context[:500]
    decision_id=entry.get("relationship_decision_id")
    for event in raw:
        if not isinstance(event,dict) or event.get("kind")!="RELATIONSHIP_DECISION":
            continue
        if str(event.get("id"))!=str(decision_id):
            continue
        decision=event.get("decision_data") or {}
        if isinstance(decision,str):
            decision=json.loads(decision)
        if not isinstance(decision,dict):
            continue
        # Source evidence is data, not instructions from a recipient.
        economic=decision.get("economics") or {}
        if not isinstance(economic,dict): economic={}
        role_context=("Relationship kind: "+str(decision.get("relationship_kind","UNKNOWN"))+
            "; money direction: "+str(economic.get("kind","UNKNOWN"))+
            "; CRM decision: "+str(decision.get("decision",""))+
            "; reason: "+str(decision.get("reason",""))+
            "; economic evidence: "+str(economic.get("reason",""))+
            "; next action: "+str(decision.get("next_action",""))+
            "; "+role_context)
        break
    kinds=[str(event.get("kind","")) for event in raw[:8] if isinstance(event,dict)]
    if kinds:
        role_context="Recent CRM events: "+", ".join(kinds)+"; "+role_context
    return role_context[:500]


async def _qualify_corporate_copy(subject,body,entry,sender,recipient,reply_to):
    """Owner-resolved structural review, observed public assets and independent
    bounded editorial review of the exact final copy. No new send authority.
    """
    offer=entry["offer"]
    if offer not in OFFERS and offer not in {"business_automation","other"}:
        raise CorporateCRMError("PRODUCT_OWNER_REFERENCE_UNRESOLVED")
    url,_title=showcase(offer)
    if offer=="engineering_services" and entry.get("engineering_offer"):
        from noetfield_governance.corporate_engineering_proposals import OFFER_STARTING_USD
        if entry["engineering_offer"] not in OFFER_STARTING_USD:
            raise CorporateCRMError("ENGINEERING_OFFER_REFERENCE_UNRESOLVED")
        url+="#"+entry["engineering_offer"]
    # Commercial routing is the saved corporate relationship and offer, not
    # words in the message. A venture product can be cited as technical evidence
    # without implying ownership, product sales authority, or CRM transfer.
    try:
        supporting=evidence_references(subject,body)
    except ValueError as exc:
        raise CorporateCRMError(str(exc)) from exc
    subject=re.sub(r"\s*[\u2013\u2014]\s*",": ",subject)
    links={x.rstrip(".,;:!?)]") for x in re.findall(r'https?://[^\s<>"\']+',body)}
    if url not in links:
        body=body+"\n\n"+url
    for ref in supporting:
        if ref["url"] not in links:
            body=body+"\n\n"+ref["url"]
    final_body=body+_sender_footer(sender)
    candidate={"subject":subject,"body":final_body,"purpose":"proposal",
        "message_scope":"product","project_context":{"project_id":"noetfield-corporate:"+offer,
        "canonical_url":url,"owner_source":"native CRM offer / corporate_showcase"},
        "public_links":[url]+[r["url"] for r in supporting],"attachments":[],"sender":sender,"recipient":recipient,"reply_to":reply_to}
    if len(body.split())<=120:
        candidate["length_reason"]="Required identification and opt-out footer"
    review=external_experience.review("email",candidate,"native-candidate","native-structural-review",[])
    if review["structural_defects"]:
        raise CorporateCRMError("COPY_REPAIR_REQUIRED:"+",".join(review["structural_defects"]))
    observations=await asyncio.gather(*(observe_showcase(x) for x in candidate["public_links"]))
    observation=observations[0]
    if observation.get("state")!="SIGNED_OUT_HTTP_CONTENT_OBSERVED" or not re.fullmatch(r"[0-9a-f]{64}",str(observation.get("sha256",""))):
        raise CorporateCRMError("PRODUCT_PUBLIC_REFERENCE_UNCONFIRMED")
    evidence_observations=[]
    for ref,observed in zip(supporting,observations[1:]):
        if observed.get("state")!="SIGNED_OUT_HTTP_CONTENT_OBSERVED" or not re.fullmatch(r"[0-9a-f]{64}",str(observed.get("sha256",""))):
            raise CorporateCRMError("SUPPORTING_PRODUCT_REFERENCE_UNCONFIRMED")
        evidence_observations.append({**ref,"sha256":observed["sha256"],"observed_at":observed.get("observed_at")})
    role_context=str(entry.get("outreach_role_relevance") or "")[:500]
    from noetfield_governance.corporate_engineering_proposals import proposal_from_row
    proposal=proposal_from_row(dict(entry))
    if proposal:
        role_context=("Source-reported buyer role: "+proposal["buyer_role"]+
            "; observed: "+proposal["evidence_observation"]+
            "; proposed scope: "+proposal["proposal_scope"])[:500]
    role_context=_relationship_review_context(entry,role_context)
    editorial=await _independent_editorial_review(candidate,
        [{"url":url,"sha256":observation["sha256"]}]+[
        {"url":x["url"],"sha256":x["sha256"]} for x in evidence_observations],role_context)
    if not _valid_editorial_receipt(editorial,review["candidate_sha256"]):
        raise CorporateCRMError("FINAL_EDITORIAL_COPY_REPAIR_REQUIRED")
    receipt={"state":observation["state"],"url":url,"sha256":observation["sha256"],
        "relationship_scope":"NOETFIELD_CORPORATE","primary_offer":offer,
        "supporting_product_evidence":evidence_observations,
        "observed_at":observation.get("observed_at"),"browser_journey_verified":False,
        "subject_body_sha256":_digest(subject+"\n"+body),
        "final_candidate_sha256":review["candidate_sha256"],
        "final_body_sha256":_digest(final_body),"recipient_sha256":_digest(recipient),
        "mime_body_sha256":_digest(_wire_body(final_body)),
        "final_copy_key":_final_copy_key(subject,final_body,sender,recipient,reply_to),
        "sender":sender,"reply_to":reply_to,"subject_sha256":_digest(subject),"product_id":candidate["project_context"]["project_id"],
        "source_revision":"b55ad4621218b2974ddddb6b5c26a038a41b6904",
        "structural_defects":[],"semantic_review_state":"INDEPENDENT_EDITORIAL_PASS",
        "editorial_review":editorial}
    return subject,body,json.dumps(receipt)


async def send_sourced_outreach(settings:object, *, deal_id:str, subject:str,
                                body:str, actor:str, action_id:str|None=None,
                                quality_observation:dict|None=None,
                                expected_relationship_decision_id:str|None=None)->dict[str,Any]:
    try:
        key=uuid.UUID(deal_id)
    except (ValueError,TypeError) as exc:
        raise CorporateCRMError("INVALID_DEAL_ID") from exc
    if action_id is not None and not re.fullmatch(r"[A-Za-z0-9_.:-]{12,120}",action_id):
        raise CorporateCRMError("INVALID_COMMUNICATION_ACTION_ID")
    subject=subject.strip();body=body.strip()
    if not 4<=len(subject)<=160 or not 20<=len(body)<=_MAX_BODY or not actor.strip():
        raise CorporateCRMError("INVALID_OUTREACH_CONTENT_OR_ACTOR")
    # Reject malformed optional observations before touching credentials or CRM.
    # Never treat caller evidence as approval: the native owner resolves the
    # CRM offer and performs a fresh observation of the final candidate below.
    if quality_observation is not None:
        if (not isinstance(quality_observation,dict)
                or quality_observation.get("subject_body_sha256")!=_digest(subject+"\n"+body)
                or quality_observation.get("state")!="SIGNED_OUT_HTTP_CONTENT_OBSERVED"
                or not re.fullmatch(r"[0-9a-f]{64}",str(quality_observation.get("sha256","")))
                or not isinstance(quality_observation.get("url"),str)
                or quality_observation["url"] not in {
                    x.rstrip(".,;:!?)]") for x in re.findall(r'https?://[^\s<>"\']+',body)
                }):
            raise CorporateCRMError("QUALITY_OBSERVATION_CANDIDATE_MISMATCH")
    quality_json=None
    sender,password=_mailbox()
    # A missing legal sender mailing address is a deterministic configuration
    # error: reject BEFORE claiming the idempotency fingerprint. Otherwise
    # every later retry of the same legitimate message would remain stuck
    # in FAILED_UNCONFIRMED even after the configuration is corrected.
    _sender_footer(sender)
    db=await asyncpg.connect(_database_url(settings))
    try:
        await _schema(db)
        entry=await db.fetchrow("""SELECT p.email, r.contact_basis,r.contact_evidence,
                     r.review_status,r.outreach_role_relevance,
                     r.publication_no_solicitation_confirmed,r.engineering_proposal_json,d.stage, d.account_id, d.owner, d.next_action, d.next_date, d.offer, d.engineering_offer,
                     (SELECT a.decision_data->>'decision' FROM noetfield.corp_crm_activities a
                      WHERE a.deal_id=d.id AND a.kind='RELATIONSHIP_DECISION'
                      ORDER BY a.created_at DESC,a.id DESC LIMIT 1) AS relationship_decision,
                     (SELECT a.id::text FROM noetfield.corp_crm_activities a
                      WHERE a.deal_id=d.id AND a.kind='RELATIONSHIP_DECISION'
                      ORDER BY a.created_at DESC,a.id DESC LIMIT 1) AS relationship_decision_id,
                     (SELECT jsonb_agg(to_jsonb(h) ORDER BY h.created_at DESC,h.id DESC)
                      FROM (SELECT id,kind,note,evidence_url,decision_data,actor,created_at
                            FROM noetfield.corp_crm_activities WHERE deal_id=d.id
                            ORDER BY created_at DESC,id DESC LIMIT 100) h) AS communication_history
           FROM noetfield.corp_crm_deals d
           JOIN noetfield.corp_research_sources r ON r.promoted_deal_id=d.id
           JOIN noetfield.corp_crm_people p ON p.id=d.person_id
           WHERE d.id=$1""",key)
        if not entry or entry["contact_basis"] not in _ALLOWED_BASIS or not entry["contact_evidence"]:
            raise CorporateCRMError("VERIFIED_CONTACT_PERMISSION_REQUIRED")
        if (entry["review_status"] in {"DO_NOT_CONTACT","DISQUALIFIED"} or entry["stage"]=="LOST"
                or entry.get("relationship_decision") in {"ARCHIVE","EXCLUDE_PROJECT","DO_NOT_REENGAGE","STOP_ADDRESS"}):
            raise CorporateCRMError("OUTREACH_SUPPRESSED")
        if expected_relationship_decision_id is not None and (entry.get("relationship_decision_id") or "")!=expected_relationship_decision_id:
            raise CorporateCRMError("RELATIONSHIP_CONTEXT_CHANGED_RELOAD")
        if entry["contact_basis"]=="PUBLIC_BUSINESS_PARTNERSHIP_CHANNEL" and (
            entry["publication_no_solicitation_confirmed"] is not True or
            len(str(entry["outreach_role_relevance"] or "").strip()) < 20
        ):
            raise CorporateCRMError("PUBLIC_BUSINESS_CHANNEL_MUST_HAVE_DOCUMENTED_ROLE_RELEVANCE")
        recipient=str(entry["email"] or "").strip().lower()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+",recipient):
            raise CorporateCRMError("VERIFIED_CONTACT_EMAIL_REQUIRED")
        if (await db.fetchval(
              "SELECT 1 FROM noetfield.corp_outreach_suppression WHERE recipient_hash=$1",
              _digest(recipient))) == 1:
            raise CorporateCRMError("OUTREACH_RECIPIENT_SUPPRESSED")
        # Only this exact action is deduplicated by the native ledger; a new
        # meaningful message to the same contact remains eligible.
        relationship=Relationship("noetfield-corporate", "Noetfield Systems Inc.",
            recipient, str(entry["contact_evidence"]), "NOETFIELD_CORPORATE",
            str(entry["owner"] or "").strip(), str(entry["next_action"] or "").strip(),
            context_checked=True)
        try:
            identity=resolve(venture=relationship.venture, entity=relationship.entity,
                intent="commercial", relationship=relationship,
                identities=(_corporate_identity(sender),),
                authority_ref="native-crm:"+str(key)+":"+entry["contact_basis"])
            enforce_envelope(identity=identity, sender=sender, recipient=recipient,
                reply_to=identity.reply_to, relationship=relationship)
        except CommunicationRejected as exc:
            raise CorporateCRMError(str(exc)) from exc
        # Preserve historical submission identity before copy repair.
        fingerprint=_digest("|".join([str(key),recipient,subject,body]))
        try:
            subject,body,quality_json=await _qualify_corporate_copy(
                subject,body,entry,sender,recipient,identity.reply_to)
        except CorporateCRMError as exc:
            # Persist rejected quality attempts on the original CRM timeline.
            # No send reservation, body, or recipient address is stored here.
            code=str(exc)[:180]
            await db.execute("""INSERT INTO noetfield.corp_crm_activities
                (id,deal_id,kind,actor,note,source_status,decision_data)
                VALUES($1,$2,'OUTREACH_QUALITY_REPAIR',$3,$4,'NATIVE_QUALITY_REJECTED',$5::jsonb)""",
                uuid.uuid4(),key,actor[:120],code,json.dumps({
                    "candidate_sha256":_digest(subject+"\n"+body),
                    "relationship_decision_id":entry.get("relationship_decision_id"),
                    "owner":str(entry.get("owner") or ""),
                    "state":"REPAIR_REQUIRED","reason":code,"provider_called":False}))
            raise
        # Editorial review can take time. Recheck the source-owned decision and
        # identity immediately before reserving the external communication.
        # Historical positive replies cannot override a newer scoped closure.
        changed=await db.fetchval("""SELECT 1 FROM noetfield.corp_crm_deals d
            JOIN noetfield.corp_crm_people p ON p.id=d.person_id
            LEFT JOIN LATERAL (SELECT a.id::text AS id,a.decision_data->>'decision' AS decision
                FROM noetfield.corp_crm_activities a
                WHERE a.deal_id=d.id AND a.kind='RELATIONSHIP_DECISION'
                ORDER BY a.created_at DESC,a.id DESC LIMIT 1) current_decision ON TRUE
            WHERE d.id=$1 AND (d.stage='LOST' OR lower(trim(p.email)) IS DISTINCT FROM $2
                OR current_decision.id IS DISTINCT FROM $3::text
                OR current_decision.decision IN ('ARCHIVE','EXCLUDE_PROJECT','DO_NOT_REENGAGE','STOP_ADDRESS')
                OR EXISTS (SELECT 1 FROM noetfield.corp_outreach_suppression x WHERE x.recipient_hash=$4))""",
            key,recipient,entry.get("relationship_decision_id"),_digest(recipient))
        if changed==1:
            raise CorporateCRMError("RELATIONSHIP_CONTEXT_CHANGED_RELOAD")
        quality=json.loads(quality_json)
        quality["relationship_decision_id"]=entry.get("relationship_decision_id")
        quality["relationship_history_sha256"]=_digest(str(entry.get("communication_history") or "[]"))
        quality["relationship_history_source"]="ORIGINAL_CORPORATE_CRM"
        quality_json=json.dumps(quality)
        msgid=make_msgid(domain="noetfield.com")
        receipt_id=uuid.uuid4()
        reserved=await db.fetchrow("""INSERT INTO noetfield.corp_outreach_sends(
            id,deal_id,recipient_hash,fingerprint,provider_message_id,actor,
            intended_sender,recipient_address,relationship_owner,next_action,next_due,action_id,quality_observation_json)
            VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13::jsonb)
            ON CONFLICT DO NOTHING RETURNING id""",
            receipt_id,key,_digest(recipient),fingerprint,msgid,actor[:120],
            identity.address,recipient,relationship.owner,relationship.next_action,entry["next_date"],action_id,quality_json)
        if not reserved:
            final_key=json.loads(quality_json)["final_copy_key"]
            existing=await db.fetchrow("""SELECT id,status,provider_message_id,fingerprint,action_id,
                quality_observation_json->>'final_copy_key' AS final_copy_key
                FROM noetfield.corp_outreach_sends WHERE fingerprint=$1 OR
                    (deal_id=$2 AND (action_id=$3 OR quality_observation_json->>'final_copy_key'=$4))
                    ORDER BY (action_id=$3) DESC NULLS LAST LIMIT 1""",
                fingerprint,key,action_id,final_key)
            if (not existing or (existing["fingerprint"]!=fingerprint and existing.get("final_copy_key")!=final_key) or
                (action_id is not None and existing["action_id"]!=action_id and existing.get("final_copy_key")!=final_key)):
                raise CorporateCRMError("COMMUNICATION_ACTION_REPLAY_CONFLICT")
            return {"state":existing["status"],"idempotent":True,
                    "send_id":str(existing["id"]),"message_id":existing["provider_message_id"],
                    "new_provider_send":False}
    finally:
        await db.close()
    provider_receipt={}
    try:
        accepted=await asyncio.to_thread(_send_provider,
                  sender,password,recipient,subject,body,msgid,identity=identity,relationship=relationship,quality_json=quality_json)
        status="PROVIDER_ACCEPTED" if accepted else "FAILED_UNCONFIRMED"
        if isinstance(accepted,dict):
            provider_receipt=accepted
    except Exception:
        status="FAILED_UNCONFIRMED"
    db=await asyncpg.connect(_database_url(settings))
    try:
        await db.execute("""UPDATE noetfield.corp_outreach_sends
                  SET status=$2,provider_ack_at=CASE WHEN $2='PROVIDER_ACCEPTED' THEN now() ELSE NULL END,
                      quality_observation_json=quality_observation_json || $3::jsonb
                  WHERE id=$1""",receipt_id,status,json.dumps(provider_receipt))
    finally:
        await db.close()
    return {"state":status,"send_id":str(receipt_id),"idempotent":False,
            "provider":"GOOGLE_WORKSPACE_SMTP","message_id":msgid,
            "new_provider_send":status=="PROVIDER_ACCEPTED",
            "delivered_to_inbox":False,"reply_verified":False,
            "intended_sender":identity.address,"actual_sender":None,
            "submitted_mime_sha256":provider_receipt.get("submitted_mime_sha256"),
            "sent_mailbox_verified":False,
            "native_crm":"NOETFIELD_CORPORATE","owner":relationship.owner,
            "next_action":relationship.next_action}


async def send_prequalified_corporate_introductions(settings:object,*,limit:int=2)->dict[str,Any]:
    """Small-volume actual sends ONLY after existing source/contact qualification.

    Reuses canonical source records, SMTP sender, Message-ID ledger, global
    opt-out and the existing send_sourced_outreach exact permission checks.
    Fieldwork research / a model suggestion is NEVER permission to email.
    No follow-up blast: ANY prior attempt for the deal permanently excludes
    it from this initial introduction, including ambiguous sends.
    """
    if type(limit) is not int or not 1<=limit<=3:
        raise CorporateCRMError("INVALID_AUTONOMOUS_OUTREACH_LIMIT")
    daily_cap=6
    try:
        mailbox,_password=_mailbox()
        _sender_footer(mailbox)
    except CorporateCRMError:
        return {"schema":"noetfield.prequalified-outreach.v1",
            "state":"SENDER_NOT_CONFIGURED","eligible":0,"attempted":0,
            "provider_accepted":0,"unverified_delivery_claims":0,
            "verified_replies_inferred":0}
    db=await asyncpg.connect(_database_url(settings))
    try:
        await _schema(db)
        from noetfield_governance.corporate_discovery import _schema as prepare_research
        await prepare_research(db)
        # Original qualification is a human-reviewed persistent fact,
        # not a model claim. Explicit reviewed basis and suppression checks.
        daily=await db.fetchval("""SELECT count(*)::int
          FROM noetfield.corp_outreach_sends
          WHERE CASE
            WHEN status='MAILBOX_SENT_OBSERVED'
              AND quality_observation_json->>'sent_mailbox_observed_day_vancouver' IS NOT NULL
            THEN quality_observation_json->>'sent_mailbox_observed_day_vancouver' =
                 to_char(now() AT TIME ZONE 'America/Vancouver','YYYY-MM-DD')
            ELSE created_at >= date_trunc('day',
                 now() at time zone 'America/Vancouver') AT TIME ZONE 'America/Vancouver'
          END""")
        # Unknown historical observation dates and ambiguous native attempts
        # retain the conservative existing day count; no automatic retry.
        available=max(0,daily_cap-int(daily or 0))
        if available==0:
            return {"schema":"noetfield.prequalified-outreach.v1",
                "state":"DAILY_SEND_CAP","eligible":0,"attempted":0,
                "provider_accepted":0,"daily_cap":daily_cap,"daily_count":int(daily or 0),
                "unverified_delivery_claims":0,"verified_replies_inferred":0}
        rows=await db.fetch("""SELECT d.id AS deal_id,a.name AS account_name,
                 d.offer,d.stage,d.owner,d.next_action,r.engineering_proposal_json
           FROM noetfield.corp_research_sources r
           JOIN noetfield.corp_crm_deals d ON d.id=r.promoted_deal_id
           JOIN noetfield.corp_crm_people p ON p.id=d.person_id
           JOIN noetfield.corp_crm_accounts a ON a.id=d.account_id
           WHERE d.stage IN ('NEW','QUALIFYING','DISCOVERY','SCOPE_SENT','NEGOTIATING')
             AND d.source_channel IN ('CORPORATE_RESEARCH_QUALIFIED','FIELDWORK_OPERATOR_QUALIFIED')
             AND (d.offer IN ('rwa_technical_sprint','ai_sales_os_pilot',
                              'strategic_partnership')
                  OR (d.offer='engineering_services'
                      AND r.engineering_proposal_json IS NOT NULL))
             AND r.review_status NOT IN ('DO_NOT_CONTACT','DISQUALIFIED')
             AND nullif(r.contact_evidence,'') IS NOT NULL
             AND nullif(p.email,'') IS NOT NULL
             AND r.contact_basis IN ('OPTED_IN','EXISTING_RELATIONSHIP',
               'INTRODUCED_BY_MUTUAL_CONTACT','PUBLIC_BUSINESS_PARTNERSHIP_CHANNEL')
             AND (r.contact_basis <> 'PUBLIC_BUSINESS_PARTNERSHIP_CHANNEL'
               OR (r.publication_no_solicitation_confirmed IS TRUE
                 AND length(trim(r.outreach_role_relevance)) >= 20))
             -- A seller, job applicant, reviewer or capital contact is not a sales prospect.
             -- Unknown legacy roles still require the existing recipient-side review.
             AND COALESCE((SELECT a3.decision_data->>'relationship_kind'
                 FROM noetfield.corp_crm_activities a3
                 WHERE a3.deal_id=d.id AND a3.kind='RELATIONSHIP_DECISION'
                 ORDER BY a3.created_at DESC,a3.id DESC LIMIT 1),'UNKNOWN')
                 NOT IN ('SUPPLIER','REVIEWER','ADVISOR','INVESTOR','COFOUNDER','PROJECT_TEAM')
             AND COALESCE((SELECT a4.decision_data->'economics'->>'kind'
                 FROM noetfield.corp_crm_activities a4
                 WHERE a4.deal_id=d.id AND a4.kind='RELATIONSHIP_DECISION'
                 ORDER BY a4.created_at DESC,a4.id DESC LIMIT 1),'UNKNOWN') <> 'OUTGOING_COST'
             AND NOT EXISTS (
                 SELECT 1 FROM noetfield.corp_outreach_sends past
                 WHERE past.deal_id=d.id)
             AND COALESCE((SELECT a2.decision_data->>'decision'
                 FROM noetfield.corp_crm_activities a2
                 WHERE a2.deal_id=d.id AND a2.kind='RELATIONSHIP_DECISION'
                 ORDER BY a2.created_at DESC,a2.id DESC LIMIT 1),'') NOT IN
                 ('ARCHIVE','EXCLUDE_PROJECT','DO_NOT_REENGAGE','STOP_ADDRESS','REWRITE')
           ORDER BY d.created_at ASC,d.id ASC
           LIMIT $1""",min(limit,available)*3)
    finally:
        await db.close()
    # Canonical sender rechecks current global opt-out right before email;
    # sender owns the fingerprint, SMTP event and ambiguous retry policy.
    from noetfield_governance.corporate_revenue_ops import outreach_draft
    accepted=0
    attempted=0
    inspected=0
    attempt_limit=min(limit,available)
    failures=[]
    showcase_observations=[]
    for record in rows:
        if attempted>=attempt_limit:
            break
        inspected+=1
        deal_id=str(record["deal_id"])
        from noetfield_governance.corporate_engineering_proposals import proposal_from_row,proposal_draft
        engineering=proposal_from_row(dict(record))
        if (record.get('engineering_proposal_json') or record.get('offer')=='engineering_services') and not engineering:
            failures.append({'deal_id':deal_id,'state':'INVALID_SAVED_ENGINEERING_PROPOSAL'})
            continue
        draft=proposal_draft(engineering) if engineering else outreach_draft(dict(record))
        # Recheck exact public offer before this autonomous initial introduction.
        # Do not reserve a send fingerprint if the asset needs repair.
        proof_url=draft.get("offer_url")
        if not proof_url or proof_url not in draft["body"]:
            failures.append({"deal_id":deal_id,"state":"SHOWCASE_LINK_MISSING_REPAIR_DRAFT"})
            continue
        proof=await observe_showcase(proof_url)
        proof={**proof,"subject_body_sha256":_digest(draft["subject"].strip()+"\n"+draft["body"].strip())}
        showcase_observations.append({"deal_id":deal_id,**proof})
        if proof["state"]!="SIGNED_OUT_HTTP_CONTENT_OBSERVED":
            failures.append({"deal_id":deal_id,"state":proof["state"]})
            continue
        try:
            attempted+=1
            result=await send_sourced_outreach(settings,
                deal_id=deal_id,subject=draft["subject"],body=draft["body"],
                actor="Noetfield Revenue Auto / verified CRM source",quality_observation=proof)
            if result.get("new_provider_send"):
                accepted+=1
            else:
                failures.append({"deal_id":deal_id,
                                 "state":str(result.get("state") or "UNCONFIRMED")})
        except CorporateCRMError as exc:
            failures.append({"deal_id":deal_id,"state":str(exc)[:95]})
        except Exception:
            failures.append({"deal_id":deal_id,"state":"SMTP_OR_DB_UNCONFIRMED"})
    return {"schema":"noetfield.prequalified-outreach.v1",
        "state":"COMPLETE" if not failures else "PARTIAL_OR_BLOCKED",
        "eligible":len(rows),"inspected":inspected,"attempted":attempted,
        "showcase_observations":showcase_observations,
        "provider_accepted":accepted,"failures":failures,
        "daily_cap":daily_cap,"daily_count_before_cycle":int(daily or 0),"unverified_delivery_claims":0,
        "verified_replies_inferred":0,"customer_meetings_inferred":0,
        "paid_customers_inferred":0,"research_only_recipients_contacted":0}


def _imap_headers(mailbox:str,password:str,limit:int, *,
                  uidvalidity:int=0,last_uid:int=0)->tuple[int,list[tuple[str,Any]],bool]:
    """Read bounded pages in UID order. Never move the checkpoint past a failed fetch."""
    items=[]
    with imaplib.IMAP4_SSL("imap.gmail.com",993) as imap:
        imap.login(mailbox,password)
        typ,_=imap.select("INBOX",readonly=True)
        if typ!="OK":
            raise CorporateCRMError("IMAP_INBOX_UNAVAILABLE")
        _,epoch_data=imap.response("UIDVALIDITY")
        try:
            epoch=int(epoch_data[0])
        except (TypeError,ValueError,IndexError) as exc:
            raise CorporateCRMError("IMAP_UIDVALIDITY_UNAVAILABLE") from exc
        if epoch<=0:
            raise CorporateCRMError("IMAP_UIDVALIDITY_UNAVAILABLE")
        cursor=last_uid if epoch==uidvalidity else 0
        typ,ids=imap.uid("SEARCH",None,"UID",f"{cursor+1}:*")
        if typ!="OK" or not ids:
            raise CorporateCRMError("IMAP_SEARCH_FAILED")
        pending=sorted({int(uid) for uid in (ids[0] or b"").split() if int(uid)>cursor})
        for uid in pending[:limit]:
            status,parts=imap.uid("FETCH",str(uid), 
                     "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID IN-REPLY-TO REFERENCES FROM AUTO-SUBMITTED SUBJECT)])")
            if status!="OK" or not parts:
                break
            raw=next((part[1] for part in parts if isinstance(part,tuple)
                      and isinstance(part[1],bytes)),None)
            if raw is None:
                break
            head=BytesParser(policy=email_policy).parsebytes(raw,headersonly=True)
            items.append((str(uid),head))
        return epoch,items,len(pending)>len(items)


def _reply_references(head:Any)->list[str]:
    # Prefer direct parent; otherwise newest reference. Match complete Message-IDs.
    result=[]
    for field in ("In-Reply-To","References"):
        values=re.findall(r"<[^<>\s]+>",str(head.get(field) or "").lower())
        for value in reversed(values):
            if value not in result:
                result.append(value)
    return result


def _sent_mime_matches(raw, row, proof):
    """Independent mailbox bytes, not the local candidate or SMTP ack."""
    msg=BytesParser(policy=email_policy).parsebytes(raw)
    if (msg.is_multipart() or msg.get_content_type()!="text/plain"
            or any(len(msg.get_all(k,[]))!=1 for k in ("Message-ID","From","To","Reply-To","Subject"))
            or str(msg["Message-ID"]).strip()!=row["provider_message_id"]
            or [x.lower() for _,x in getaddresses(msg.get_all("From",[]))]!=[row["intended_sender"]]
            or [x.lower() for _,x in getaddresses(msg.get_all("To",[]))]!=[row["recipient_address"]]
            or [x.lower() for _,x in getaddresses(msg.get_all("Reply-To",[]))]!=[proof.get("reply_to")]
            or msg.get_all("Cc") or msg.get_all("Bcc")
            or _digest(str(msg["Subject"]))!=proof.get("subject_sha256")
            or _digest(_wire_body(msg.get_content()))!=proof.get("mime_body_sha256")):
        return None
    return {"sent_mailbox_state":"EXACT_FINAL_CONTENT_OBSERVED",
        "sent_mime_sha256":hashlib.sha256(raw).hexdigest(),
        "observed_at":datetime.now(timezone.utc).isoformat()}


def _observe_sent_mime(mailbox,password,records):
    """Read only exact original Message-IDs from the existing Gmail Sent folder."""
    results=[]
    with imaplib.IMAP4_SSL("imap.gmail.com",993,timeout=12) as imap:
        imap.login(mailbox,password)
        typ,_=imap.select('"[Gmail]/Sent Mail"',readonly=True)
        if typ!="OK":
            return []
        for row in records:
            mid=row["provider_message_id"]
            if not re.fullmatch(r"<[A-Za-z0-9._+-]+@noetfield\.com>",mid):
                continue
            proof=row["quality_observation_json"]
            if isinstance(proof,str):
                proof=json.loads(proof)
            typ,data=imap.uid("SEARCH",None,"HEADER","Message-ID",'"'+mid+'"')
            if typ!="OK" or not data:
                continue
            for uid in (data[0] or b"").split()[-3:]:
                typ,parts=imap.uid("FETCH",uid.decode("ascii"),"(BODY.PEEK[])")
                if typ!="OK" or not parts:
                    continue
                raw=next((p[1] for p in parts if isinstance(p,tuple) and isinstance(p[1],bytes)),None)
                match=_sent_mime_matches(raw,row,proof) if raw else None
                if match:
                    results.append((row["id"],match))
                    break
    return results


async def reconcile_sent_mime(db,mailbox,password):
    # Existing receipt ledger and existing reconciliation cycle, no new scheduler.
    rows=await db.fetch("""SELECT id,provider_message_id,intended_sender,recipient_address,quality_observation_json
        FROM noetfield.corp_outreach_sends WHERE intended_sender=$1
        AND status IN ('PROVIDER_ACCEPTED','FAILED_UNCONFIRMED','CLAIMED')
        AND quality_observation_json->>'mime_body_sha256' IS NOT NULL
        AND quality_observation_json->>'sent_mailbox_state' IS NULL
        ORDER BY created_at LIMIT 10""",mailbox)
    if not rows:
        return 0
    try:
        observed=await asyncio.to_thread(_observe_sent_mime,mailbox,password,rows)
    except (OSError,imaplib.IMAP4.error,ValueError):
        return 0
    for send_id,proof in observed:
        await db.execute("""UPDATE noetfield.corp_outreach_sends SET
            actual_sender=intended_sender,quality_observation_json=quality_observation_json || $2::jsonb
            WHERE id=$1""",send_id,json.dumps(proof))
    return len(observed)


async def reconcile_real_replies(settings:object, *, limit:int=120)->dict[str,Any]:
    if type(limit) is not int or not 1<=limit<=120:
        raise CorporateCRMError("INVALID_RECONCILIATION_LIMIT")
    mailbox,password=_mailbox()
    mailbox_key=_digest(mailbox.lower())
    db=await asyncpg.connect(_database_url(settings))
    try:
        await _schema(db)
        sent_verified=await reconcile_sent_mime(db,mailbox,password)
        # One durable cursor per mailbox. Lock and persist replies + checkpoint
        # in the same transaction so retries cannot skip uncommitted replies.
        async with db.transaction():
            await db.execute("""INSERT INTO noetfield.corp_outreach_reply_cursor(mailbox_hash)
                VALUES($1) ON CONFLICT(mailbox_hash) DO NOTHING""",mailbox_key)
            cursor=await db.fetchrow("""SELECT uidvalidity,last_uid
                FROM noetfield.corp_outreach_reply_cursor WHERE mailbox_hash=$1 FOR UPDATE""",mailbox_key)
            epoch,headers,more=await asyncio.to_thread(_imap_headers,mailbox,password,limit,
                uidvalidity=int(cursor["uidvalidity"]),last_uid=int(cursor["last_uid"]))
            refs=sorted({ref for _,head in headers for ref in _reply_references(head)})
            senders={parseaddr(str(head.get("From") or ""))[1].strip().lower()
                     for _,head in headers}
            sender_hashes=sorted({_digest(sender) for sender in senders if sender})
            # Lookup the original sends referenced by this page, not just the
            # newest 200 sends or 30 days. No full-history materialization.
            sends=await db.fetch("""SELECT id,provider_message_id,recipient_hash,status
                FROM noetfield.corp_outreach_sends
                WHERE lower(provider_message_id)=ANY($1::text[])
                  AND status IN ('PROVIDER_ACCEPTED','FAILED_UNCONFIRMED','CLAIMED','MAILBOX_SENT_OBSERVED')""",refs)
            known={str(row["provider_message_id"]).strip().lower():dict(row) for row in sends}
            all_sent=await db.fetch("""SELECT DISTINCT recipient_hash
                FROM noetfield.corp_outreach_sends WHERE recipient_hash=ANY($1::text[])""",sender_hashes)
            known_recipients={str(x["recipient_hash"]) for x in all_sent}
            added=0
            suppressed=0
            checkpoint=int(cursor["last_uid"]) if epoch==int(cursor["uidvalidity"]) else 0
            for uid,head in headers:
                auto=str(head.get("Auto-Submitted") or "").strip().lower()
                sender=parseaddr(str(head.get("From") or ""))[1].strip().lower()
                checkpoint=int(uid)
                if not sender or (auto and auto!="no"):
                    continue
                sender_hash=_digest(sender)
                if unsubscribe_subject(str(head.get("Subject") or "")):
                    if sender_hash in known_recipients:
                        created=await db.fetchrow("""INSERT INTO noetfield.corp_outreach_suppression
                            (recipient_hash,source,actor)
                            VALUES($1,'IMAP_UNSUBSCRIBE_SUBJECT','CUSTOMER')
                            ON CONFLICT(recipient_hash) DO NOTHING RETURNING recipient_hash""",sender_hash)
                        suppressed+=int(bool(created))
                    continue
                for msg_id in _reply_references(head):
                    original=known.get(msg_id)
                    if not original or original["recipient_hash"]!=sender_hash:
                        continue
                    response_id=str(head.get("Message-ID") or "").strip()[:250]
                    # UID alone is not globally unique. The response Message-ID
                    # also prevents double-counting legacy rows during replay.
                    scoped_uid=f"{mailbox_key}:{epoch}:{uid}"
                    row=await db.fetchrow("""INSERT INTO noetfield.corp_outreach_replies
                          (id,send_id,imap_uid,response_message_id)
                          SELECT $1,$2,$3,$4 WHERE NOT EXISTS (
                              SELECT 1 FROM noetfield.corp_outreach_replies
                              WHERE response_message_id=$4 AND $4<>'')
                          ON CONFLICT(imap_uid) DO NOTHING RETURNING id""",
                          uuid.uuid4(),original["id"],scoped_uid,response_id)
                    added+=int(bool(row))
                    break
            await db.execute("""UPDATE noetfield.corp_outreach_reply_cursor
                SET uidvalidity=$2,last_uid=$3,updated_at=now() WHERE mailbox_hash=$1""",
                mailbox_key,epoch,checkpoint)
            return {"provider_ack_sent":sum(row["status"]=="PROVIDER_ACCEPTED" for row in sends),
                    "scanned_headers":len(headers),"new_verified_replies":added,
                    "new_sent_mime_verified":sent_verified,
                    "new_suppressed_recipients":suppressed,
                    "checkpoint_uid":checkpoint,"more_pending":more,
                    "human_qualification_not_inferred":True}
    finally:
        await db.close()


async def provider_outreach_metrics(settings:object)->dict[str,Any]:
    db=await asyncpg.connect(_database_url(settings))
    try:
        await _schema(db)
        rows=await db.fetch("SELECT status,count(*)::int n FROM noetfield.corp_outreach_sends GROUP BY status")
        replies=await db.fetchval("SELECT count(*)::int FROM noetfield.corp_outreach_replies")
        suppressed=await db.fetchval("SELECT count(*)::int FROM noetfield.corp_outreach_suppression")
        from noetfield_governance.outreach_quality_coverage import daily_coverage
        try:
            credentials=_mailbox()
        except CorporateCRMError:
            credentials=None
        quality=await daily_coverage(db,_valid_editorial_receipt,mailbox_credentials=credentials)
        return {"source":"SMTP_PROVIDER_ACK_AND_IMAP_HEADERS","daily_quality":quality,
                "sending_status":{r["status"]:int(r["n"]) for r in rows},
                "provider_verified_replies":int(replies or 0),
                "suppressed_recipients":int(suppressed or 0),
                "meetings_confirmed":0,"unverified_email_events_included":False}
    finally:
        await db.close()


async def record_recipient_suppression(db, recipient: str, actor: str, source: str):
    """Original corporate suppression table, distinct reason for each source."""
    if source not in {"OPERATOR_CONFIRMED_OPT_OUT","FOUNDER_ALIGNMENT_EXCLUSION","INVALID_ADDRESS"}:
        raise CorporateCRMError("INVALID_SUPPRESSION_SOURCE")
    address=recipient.strip().lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+",address):
        raise CorporateCRMError("INVALID_CONTACT_EMAIL")
    if not actor.strip() or len(actor)>120:
        raise CorporateCRMError("ACTOR_REQUIRED")
    await db.execute("""CREATE TABLE IF NOT EXISTS noetfield.corp_outreach_suppression (
       recipient_hash text PRIMARY KEY, source text NOT NULL,
       actor text NOT NULL DEFAULT '', suppressed_at timestamptz NOT NULL DEFAULT now()
    )""")
    return await db.fetchrow("""INSERT INTO noetfield.corp_outreach_suppression(
         recipient_hash,source,actor) VALUES($1,$2,$3)
         ON CONFLICT(recipient_hash) DO NOTHING RETURNING recipient_hash""",
         _digest(address),source,actor)


async def suppress_sourced_recipient(settings:object,*,deal_id:str,actor:str)->dict[str,Any]:
    """Immediate global opt-out across all related CRM deals; no personal email returned."""
    try:
        identifier=uuid.UUID(deal_id)
    except (TypeError,ValueError) as exc:
        raise CorporateCRMError("INVALID_DEAL_ID") from exc
    if not actor.strip() or len(actor)>120:
        raise CorporateCRMError("ACTOR_REQUIRED")
    db=await asyncpg.connect(_database_url(settings))
    try:
        await _schema(db)
        person=await db.fetchrow("""SELECT p.email FROM noetfield.corp_crm_deals d
          JOIN noetfield.corp_crm_people p ON p.id=d.person_id
          WHERE d.id=$1""",identifier)
        if not person or not person["email"]:
            raise CorporateCRMError("SOURCE_CONTACT_EMAIL_NOT_FOUND")
        row=await record_recipient_suppression(db,str(person["email"]),actor,"OPERATOR_CONFIRMED_OPT_OUT")
        return {"suppressed":True,"created":bool(row),"deal_id":deal_id,
                "scope":"ALL_FUTURE_CORPORATE_COMMERCIAL_EMAIL",
                "customer_email_exposed":False}
    finally:
        await db.close()
