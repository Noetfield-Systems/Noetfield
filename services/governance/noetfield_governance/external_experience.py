"""Bounded external experience review. No sending, browser, model or approval authority.
Source: SG standing law PR #176; reviewer observations are supplied evidence, not verified facts.
"""
import hashlib
import json
import re
from urllib.parse import urlsplit

RUBRICS = {
  "email": [
    {
      "id": "email.strategy.01",
      "family": "strategy",
      "question": "Long-term brand and trust fit"
    },
    {
      "id": "email.strategy.02",
      "family": "strategy",
      "question": "Medium-term adoption or relationship objective"
    },
    {
      "id": "email.strategy.03",
      "family": "strategy",
      "question": "Immediate outcome and decision objective"
    },
    {
      "id": "email.strategy.04",
      "family": "strategy",
      "question": "Correct venture and source owner"
    },
    {
      "id": "email.strategy.05",
      "family": "strategy",
      "question": "Correct relationship type"
    },
    {
      "id": "email.strategy.06",
      "family": "strategy",
      "question": "Existing conversation continuity"
    },
    {
      "id": "email.strategy.07",
      "family": "strategy",
      "question": "Fit with current Founder priorities"
    },
    {
      "id": "email.strategy.08",
      "family": "strategy",
      "question": "Opportunity cost of outreach"
    },
    {
      "id": "email.strategy.09",
      "family": "strategy",
      "question": "Truthful differentiation"
    },
    {
      "id": "email.strategy.10",
      "family": "strategy",
      "question": "Appropriate channel and timing"
    },
    {
      "id": "email.recipient.01",
      "family": "recipient",
      "question": "Recipient role verified"
    },
    {
      "id": "email.recipient.02",
      "family": "recipient",
      "question": "Organization verified"
    },
    {
      "id": "email.recipient.03",
      "family": "recipient",
      "question": "Specific relevance to role"
    },
    {
      "id": "email.recipient.04",
      "family": "recipient",
      "question": "Specific trigger or opportunity"
    },
    {
      "id": "email.recipient.05",
      "family": "recipient",
      "question": "Current pain distinguished from hypothesis"
    },
    {
      "id": "email.recipient.06",
      "family": "recipient",
      "question": "Decision authority not assumed"
    },
    {
      "id": "email.recipient.07",
      "family": "recipient",
      "question": "Existing relationship and history considered"
    },
    {
      "id": "email.recipient.08",
      "family": "recipient",
      "question": "Recipient constraints and language respected"
    },
    {
      "id": "email.recipient.09",
      "family": "recipient",
      "question": "Prior negative signals checked"
    },
    {
      "id": "email.recipient.10",
      "family": "recipient",
      "question": "Recipient would understand why contacted"
    },
    {
      "id": "email.value.01",
      "family": "value",
      "question": "Clear benefit to recipient"
    },
    {
      "id": "email.value.02",
      "family": "value",
      "question": "Concrete outcome rather than features alone"
    },
    {
      "id": "email.value.03",
      "family": "value",
      "question": "Problem-to-offer fit"
    },
    {
      "id": "email.value.04",
      "family": "value",
      "question": "Specific scope"
    },
    {
      "id": "email.value.05",
      "family": "value",
      "question": "Feasible delivery promise"
    },
    {
      "id": "email.value.06",
      "family": "value",
      "question": "Appropriate offer for relationship stage"
    },
    {
      "id": "email.value.07",
      "family": "value",
      "question": "Time or cost implications considered"
    },
    {
      "id": "email.value.08",
      "family": "value",
      "question": "Mutual value in partnership"
    },
    {
      "id": "email.value.09",
      "family": "value",
      "question": "Price or commercial terms accurate if included"
    },
    {
      "id": "email.value.10",
      "family": "value",
      "question": "No pressure or manufactured urgency"
    },
    {
      "id": "email.credibility.01",
      "family": "credibility",
      "question": "Correct corporate or venture identity"
    },
    {
      "id": "email.credibility.02",
      "family": "credibility",
      "question": "Claims supported by source evidence"
    },
    {
      "id": "email.credibility.03",
      "family": "credibility",
      "question": "Product maturity accurately represented"
    },
    {
      "id": "email.credibility.04",
      "family": "credibility",
      "question": "No invented customer or partner"
    },
    {
      "id": "email.credibility.05",
      "family": "credibility",
      "question": "No unsupported results or ROI"
    },
    {
      "id": "email.credibility.06",
      "family": "credibility",
      "question": "No false regulatory or funding endorsement"
    },
    {
      "id": "email.credibility.07",
      "family": "credibility",
      "question": "No misleading comparisons"
    },
    {
      "id": "email.credibility.08",
      "family": "credibility",
      "question": "Case study permission and accuracy"
    },
    {
      "id": "email.credibility.09",
      "family": "credibility",
      "question": "Limitations proportionately disclosed"
    },
    {
      "id": "email.credibility.10",
      "family": "credibility",
      "question": "Actual contact route credible"
    },
    {
      "id": "email.evidence.01",
      "family": "evidence",
      "question": "Canonical product or company reference"
    },
    {
      "id": "email.evidence.02",
      "family": "evidence",
      "question": "Most relevant demo or proof artifact"
    },
    {
      "id": "email.evidence.03",
      "family": "evidence",
      "question": "Links verified signed-out and content matched"
    },
    {
      "id": "email.evidence.04",
      "family": "evidence",
      "question": "Redirect destination appropriate"
    },
    {
      "id": "email.evidence.05",
      "family": "evidence",
      "question": "No internal PR or admin link as showcase"
    },
    {
      "id": "email.evidence.06",
      "family": "evidence",
      "question": "Attachments actually present when promised"
    },
    {
      "id": "email.evidence.07",
      "family": "evidence",
      "question": "Document contents and version correct"
    },
    {
      "id": "email.evidence.08",
      "family": "evidence",
      "question": "Attachment permission and confidentiality"
    },
    {
      "id": "email.evidence.09",
      "family": "evidence",
      "question": "Professional rendered asset quality"
    },
    {
      "id": "email.evidence.10",
      "family": "evidence",
      "question": "Evidence available to intended recipient"
    },
    {
      "id": "email.copy.01",
      "family": "copy",
      "question": "Subject accurately reflects content"
    },
    {
      "id": "email.copy.02",
      "family": "copy",
      "question": "Opening establishes relevance quickly"
    },
    {
      "id": "email.copy.03",
      "family": "copy",
      "question": "Plain natural professional language"
    },
    {
      "id": "email.copy.04",
      "family": "copy",
      "question": "Concise appropriate length"
    },
    {
      "id": "email.copy.05",
      "family": "copy",
      "question": "No generic flattery or filler"
    },
    {
      "id": "email.copy.06",
      "family": "copy",
      "question": "No repetitive claims"
    },
    {
      "id": "email.copy.07",
      "family": "copy",
      "question": "Specific terminology used correctly"
    },
    {
      "id": "email.copy.08",
      "family": "copy",
      "question": "Grammar and spelling reviewed"
    },
    {
      "id": "email.copy.09",
      "family": "copy",
      "question": "Readable mobile email structure"
    },
    {
      "id": "email.copy.10",
      "family": "copy",
      "question": "Consistent tone and signature"
    },
    {
      "id": "email.action.01",
      "family": "action",
      "question": "One primary next action"
    },
    {
      "id": "email.action.02",
      "family": "action",
      "question": "CTA matches relationship stage"
    },
    {
      "id": "email.action.03",
      "family": "action",
      "question": "Clear requested response"
    },
    {
      "id": "email.action.04",
      "family": "action",
      "question": "Low-friction path to act"
    },
    {
      "id": "email.action.05",
      "family": "action",
      "question": "Meeting scope or duration accurate"
    },
    {
      "id": "email.action.06",
      "family": "action",
      "question": "Working booking or reply path"
    },
    {
      "id": "email.action.07",
      "family": "action",
      "question": "No unapproved commitment"
    },
    {
      "id": "email.action.08",
      "family": "action",
      "question": "Next action ownership"
    },
    {
      "id": "email.action.09",
      "family": "action",
      "question": "Follow-up timing appropriate"
    },
    {
      "id": "email.action.10",
      "family": "action",
      "question": "No duplicate solicitation"
    },
    {
      "id": "email.brand.01",
      "family": "brand",
      "question": "Original venture voice"
    },
    {
      "id": "email.brand.02",
      "family": "brand",
      "question": "Authorized sender and signature"
    },
    {
      "id": "email.brand.03",
      "family": "brand",
      "question": "Public links use correct brand"
    },
    {
      "id": "email.brand.04",
      "family": "brand",
      "question": "No cross-venture ownership implication"
    },
    {
      "id": "email.brand.05",
      "family": "brand",
      "question": "Correct legal contracting entity where relevant"
    },
    {
      "id": "email.brand.06",
      "family": "brand",
      "question": "Professional visual treatment"
    },
    {
      "id": "email.brand.07",
      "family": "brand",
      "question": "Consistent naming"
    },
    {
      "id": "email.brand.08",
      "family": "brand",
      "question": "No confidential strategy disclosed"
    },
    {
      "id": "email.brand.09",
      "family": "brand",
      "question": "Recipient-facing trust maintained"
    },
    {
      "id": "email.brand.10",
      "family": "brand",
      "question": "Long-term relationship preserved"
    },
    {
      "id": "email.delivery.01",
      "family": "delivery",
      "question": "Recipient address sourced"
    },
    {
      "id": "email.delivery.02",
      "family": "delivery",
      "question": "From and Reply-To verified"
    },
    {
      "id": "email.delivery.03",
      "family": "delivery",
      "question": "Applicable sender authentication considered"
    },
    {
      "id": "email.delivery.04",
      "family": "delivery",
      "question": "Provider limits respected"
    },
    {
      "id": "email.delivery.05",
      "family": "delivery",
      "question": "Duplicate thread or draft reconciled"
    },
    {
      "id": "email.delivery.06",
      "family": "delivery",
      "question": "Unsubscribe suppression checked"
    },
    {
      "id": "email.delivery.07",
      "family": "delivery",
      "question": "Bounce history checked"
    },
    {
      "id": "email.delivery.08",
      "family": "delivery",
      "question": "Attachment size and format appropriate"
    },
    {
      "id": "email.delivery.09",
      "family": "delivery",
      "question": "Exact final candidate readback"
    },
    {
      "id": "email.delivery.10",
      "family": "delivery",
      "question": "Provider send outcome tracked separately"
    },
    {
      "id": "email.risk.01",
      "family": "risk",
      "question": "Applicable contact basis documented"
    },
    {
      "id": "email.risk.02",
      "family": "risk",
      "question": "Identification and address where required"
    },
    {
      "id": "email.risk.03",
      "family": "risk",
      "question": "Working opt-out where required"
    },
    {
      "id": "email.risk.04",
      "family": "risk",
      "question": "No deceptive subject or identity"
    },
    {
      "id": "email.risk.05",
      "family": "risk",
      "question": "No sensitive data leakage"
    },
    {
      "id": "email.risk.06",
      "family": "risk",
      "question": "No fabricated testimonial or endorsement"
    },
    {
      "id": "email.risk.07",
      "family": "risk",
      "question": "No disallowed tracking or manipulation"
    },
    {
      "id": "email.risk.08",
      "family": "risk",
      "question": "Authority for exact action checked"
    },
    {
      "id": "email.risk.09",
      "family": "risk",
      "question": "Negative evidence and objections reviewed"
    },
    {
      "id": "email.risk.10",
      "family": "risk",
      "question": "Independent reviewer examines final candidate"
    }
  ],
  "ui": [
    {
      "id": "ui.identity.01",
      "family": "identity",
      "question": "Original venture brand and benchmark"
    },
    {
      "id": "ui.identity.02",
      "family": "identity",
      "question": "Correct visual language and typography"
    },
    {
      "id": "ui.identity.03",
      "family": "identity",
      "question": "Consistent components and tokens"
    },
    {
      "id": "ui.identity.04",
      "family": "identity",
      "question": "Correct locale and text direction"
    },
    {
      "id": "ui.identity.05",
      "family": "identity",
      "question": "No generic or copied aesthetic"
    },
    {
      "id": "ui.journey.01",
      "family": "journey",
      "question": "Public entry works"
    },
    {
      "id": "ui.journey.02",
      "family": "journey",
      "question": "Critical subpages work"
    },
    {
      "id": "ui.journey.03",
      "family": "journey",
      "question": "Authenticated workspace works where in scope"
    },
    {
      "id": "ui.journey.04",
      "family": "journey",
      "question": "Primary conversion action works"
    },
    {
      "id": "ui.journey.05",
      "family": "journey",
      "question": "Existing data and routes preserved"
    },
    {
      "id": "ui.journey.06",
      "family": "journey",
      "question": "Loading state truthful"
    },
    {
      "id": "ui.journey.07",
      "family": "journey",
      "question": "Empty state useful"
    },
    {
      "id": "ui.journey.08",
      "family": "journey",
      "question": "Error recovery actionable"
    },
    {
      "id": "ui.journey.09",
      "family": "journey",
      "question": "Success state evidence-backed"
    },
    {
      "id": "ui.journey.10",
      "family": "journey",
      "question": "No placeholder claims"
    },
    {
      "id": "ui.accessibility.01",
      "family": "accessibility",
      "question": "WCAG AA text contrast measured"
    },
    {
      "id": "ui.accessibility.02",
      "family": "accessibility",
      "question": "Keyboard path works"
    },
    {
      "id": "ui.accessibility.03",
      "family": "accessibility",
      "question": "Focus visible and not obscured"
    },
    {
      "id": "ui.accessibility.04",
      "family": "accessibility",
      "question": "Controls labeled"
    },
    {
      "id": "ui.accessibility.05",
      "family": "accessibility",
      "question": "Target sizes and reflow checked"
    },
    {
      "id": "ui.accessibility.06",
      "family": "accessibility",
      "question": "Reduced motion respected where relevant"
    },
    {
      "id": "ui.rendering.01",
      "family": "rendering",
      "question": "Mobile narrow viewport"
    },
    {
      "id": "ui.rendering.02",
      "family": "rendering",
      "question": "Tablet viewport"
    },
    {
      "id": "ui.rendering.03",
      "family": "rendering",
      "question": "Desktop viewport"
    },
    {
      "id": "ui.rendering.04",
      "family": "rendering",
      "question": "Light theme where applicable"
    },
    {
      "id": "ui.rendering.05",
      "family": "rendering",
      "question": "Dark theme where applicable"
    },
    {
      "id": "ui.rendering.06",
      "family": "rendering",
      "question": "No clipping or overflow"
    },
    {
      "id": "ui.rendering.07",
      "family": "rendering",
      "question": "No broken assets"
    },
    {
      "id": "ui.rendering.08",
      "family": "rendering",
      "question": "Real browser network and console checked"
    },
    {
      "id": "ui.release.01",
      "family": "release",
      "question": "Original source SHA recorded"
    },
    {
      "id": "ui.release.02",
      "family": "release",
      "question": "Before-after same journey compared"
    },
    {
      "id": "ui.release.03",
      "family": "release",
      "question": "Independent review of changed surface"
    },
    {
      "id": "ui.release.04",
      "family": "release",
      "question": "Regression suite and actual action receipts"
    },
    {
      "id": "ui.release.05",
      "family": "release",
      "question": "Deployed readback rather than build alone"
    },
    {
      "id": "ui.release.06",
      "family": "release",
      "question": "Remaining defects and exceptions recorded"
    },
    {
      "id": "ui.release.07",
      "family": "release",
      "question": "Customer feedback and next repair recorded"
    }
  ]
}

def rubric(surface):
    if surface not in RUBRICS:
        raise ValueError("unknown surface")
    return {"surface":surface,"criteria":RUBRICS[surface],"count":len(RUBRICS[surface]),
            "independent_review_performed":False}

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False,
                                     allow_nan=False).encode()).hexdigest()

def _email_editorial_defects(candidate, provided):
    """Deterministic checks of actual copy; owner URL and scope are caller evidence.
    Semantic accuracy, source ownership and delivery permission require existing independent review.
    """
    defects=[]
    purpose=candidate.get("purpose")
    scope=candidate.get("message_scope")
    material=purpose in ("introduction","proposal") or scope=="product"
    if purpose in ("reply","followup","other","support","transactional") and scope not in ("product","routine"):
        defects.append("EMAIL_SCOPE_UNCLASSIFIED")
    if scope=="routine" and (purpose in ("introduction","proposal") or not str(candidate.get("scope_reason","")).strip()):
        defects.append("ROUTINE_SCOPE_NOT_JUSTIFIED")
    body=candidate.get("body")
    subject=candidate.get("subject")
    if not isinstance(body,str) or not isinstance(subject,str):
        return defects
    if material:
        context=candidate.get("project_context")
        if not isinstance(context,dict) or not all(isinstance(context.get(k),str) and context[k].strip() for k in ("project_id","canonical_url","owner_source")):
            defects.append("PRODUCT_IDENTITY_CONTEXT_MISSING")
        else:
            url=context["canonical_url"]
            actual_links={x.rstrip(".,;:!?)]") for x in re.findall(r'https?://[^\s<>"\']+',body)}
            try:
                u=urlsplit(url)
                host=(u.hostname or "").lower()
                valid=(u.scheme=="https" and bool(host) and not u.username and not u.password
                    and host not in {"github.com","www.github.com","raw.githubusercontent.com","api.github.com"}
                    and not host.endswith(".up.railway.app"))
            except ValueError:
                valid=False
            if not valid:
                defects.append("CANONICAL_PRODUCT_URL_INVALID")
            declared=candidate.get("public_links",[])
            if url not in actual_links or not isinstance(declared,list) or url not in declared:
                defects.append("EXACT_PRODUCT_URL_MISSING")
        for cid in ("email.evidence.01","email.evidence.02","email.evidence.03","email.evidence.10",
                    "email.copy.03","email.copy.04","email.copy.05","email.copy.10","email.brand.03"):
            if cid in provided and provided[cid]["state"]=="NOT_APPLICABLE":
                defects.append("MATERIAL_EMAIL_CRITERION_SKIPPED:"+cid)
    prose=re.sub(r'https?://[^\s<>"\']+',"",subject+"\n"+body)
    if re.search(r"[\u2013\u2014]|(?:^|\s)-{1,}(?:\s|$)",prose):
        defects.append("DECORATIVE_DASH_IN_EMAIL")
    if material:
        words=len(re.findall(r"\b[\w]+(?:['’-][\w]+)*\b",prose))
        if words>150 and not str(candidate.get("length_reason","")).strip():
            defects.append("COMMERCIAL_COPY_TOO_LONG")
        if re.search(r"\b(?:delve into|in today.s rapidly evolving landscape|unlock the power of|revolutionize your|game.changing synergy|leverage cutting.edge solutions)\b",prose,re.I):
            defects.append("GENERIC_AI_STYLE_COPY")
    return defects

def review(surface,candidate,writer_id,reviewer_id,observations):
    if surface not in RUBRICS or not isinstance(candidate,dict) or not candidate:
        raise ValueError("invalid candidate")
    if not all(isinstance(x,str) and 0<len(x)<=200 for x in (writer_id,reviewer_id)):
        raise ValueError("invalid reviewer identity")
    if not isinstance(observations,list):
        raise ValueError("observations must be list")
    expected={x["id"]:x for x in RUBRICS[surface]}
    provided={}
    content_hash=digest(candidate)
    for r in observations:
        if not isinstance(r,dict) or set(r)!={"criterion_id","state","evidence_ref","reason","candidate_sha256"}:
            raise ValueError("invalid observation fields")
        cid=r["criterion_id"]
        if cid not in expected or cid in provided:
            raise ValueError("unknown or duplicate criterion")
        if r["candidate_sha256"]!=content_hash:
            raise ValueError("observation does not bind exact candidate")
        if r["state"] not in ("PASS","FAIL","UNKNOWN","NOT_APPLICABLE"):
            raise ValueError("invalid observation state")
        if not isinstance(r["reason"],str) or not r["reason"].strip() or len(r["reason"])>1500:
            raise ValueError("reason required")
        if not isinstance(r["evidence_ref"],str) or len(r["evidence_ref"])>1000:
            raise ValueError("invalid evidence reference")
        if r["state"]=="PASS" and not r["evidence_ref"].strip():
            raise ValueError("PASS requires evidence reference")
        provided[cid]=r
    gaps=[k for k in expected if k not in provided]
    failures=[k for k,r in provided.items() if r["state"]=="FAIL"]
    unknown=[k for k,r in provided.items() if r["state"]=="UNKNOWN"]
    defects=[]
    if writer_id==reviewer_id:
        defects.append("WRITER_SELF_REVIEW")
    if surface=="email":
        subject=candidate.get("subject")
        body=candidate.get("body")
        purpose=candidate.get("purpose")
        if not isinstance(subject,str) or not subject.strip() or not isinstance(body,str) or not body.strip():
            defects.append("MISSING_SUBJECT_OR_BODY")
        if purpose not in ("introduction","proposal","followup","reply","transactional","support","other"):
            defects.append("UNCLASSIFIED_PURPOSE")
        if purpose in ("introduction","proposal"):
            links=candidate.get("public_links",[])
            if not isinstance(links,list) or not links:
                defects.append("MISSING_PUBLIC_PRODUCT_OR_PROOF_LINK")
            else:
                for link in links:
                    if not isinstance(link,str):
                        defects.append("INVALID_PUBLIC_LINK"); continue
                    u=urlsplit(link)
                    if u.scheme!="https" or not u.hostname or u.username or u.password:
                        defects.append("INVALID_PUBLIC_LINK")
                    if u.hostname and (u.hostname.endswith(".up.railway.app") or u.hostname=="github.com"):
                        defects.append("INTERNAL_OR_RAW_PRIMARY_LINK")
                    if isinstance(body,str) and link not in body:
                        defects.append("DECLARED_LINK_ABSENT_FROM_BODY")
            # Content/availability must be separately observed by caller.
            for cid in ("email.evidence.01","email.evidence.02","email.evidence.03","email.evidence.10"):
                if cid in provided and provided[cid]["state"]=="NOT_APPLICABLE":
                    defects.append("REQUIRED_INTRODUCTION_EVIDENCE_SKIPPED:"+cid)
        defects.extend(_email_editorial_defects(candidate,provided))
        if isinstance(body,str) and re.search(r"\battach(?:ed|ment|ments)\b",body,re.I) and not candidate.get("attachments"):
            defects.append("ATTACHMENT_PROMISED_BUT_NOT_LISTED")
    if surface=="ui" and not candidate.get("source_sha"):
        defects.append("MISSING_UI_SOURCE_SHA")
    counts={s:sum(r["state"]==s for r in provided.values()) for s in ("PASS","FAIL","UNKNOWN","NOT_APPLICABLE")}
    state=("REPAIR_REQUIRED" if defects or failures else
           "REVIEW_INCOMPLETE" if gaps or unknown else "REVIEW_RECORDED")
    return {"schema":"noetfield.external-experience.review.v1","surface":surface,
            "candidate_sha256":content_hash,"criteria_total":len(expected),"criteria_recorded":len(provided),
            "counts":counts,"missing":gaps,"failed":failures,"unknown":unknown,"structural_defects":defects,
            "state":state,"writer_id":writer_id,"reviewer_id":reviewer_id,
            "reviewer_identity_verified":False,"independent_verification":False,
            "send_authorized":False,"release_authorized":False,
            "next_action":"Repair exact candidate and repeat applicable review" if state!="REVIEW_RECORDED" else
            "Use original authorized delivery/release workflow and independent readback"}


def evidence_review(surface, candidate, writer_id, reviewer_id, observations, assets, as_of):
    """Reconcile exact candidate with caller-supplied asset observations.
    No network, identity verification, permission or release authority.
    """
    from datetime import datetime, timezone, timedelta
    from collections import Counter
    def timestamp(value):
        if not isinstance(value,str):
            raise ValueError("timestamp required")
        t=datetime.fromisoformat(value.replace("Z","+00:00"))
        if t.tzinfo is None:
            raise ValueError("timezone required")
        return t.astimezone(timezone.utc)
    now=timestamp(as_of)
    base=review(surface,candidate,writer_id,reviewer_id,observations)
    if not isinstance(assets,list) or len(assets)>50:
        raise ValueError("bounded asset observations required")
    defects=[]
    seen={}
    for a in assets:
        if not isinstance(a,dict) or set(a)!={"kind","locator","observed_at","source_ref","sha256","state","observer_id","candidate_sha256"}:
            raise ValueError("invalid asset observation")
        k=a["kind"]; loc=a["locator"]
        if k not in ("public_link","attachment","browser_journey") or not isinstance(loc,str) or not loc.strip() or len(loc)>2000:
            raise ValueError("invalid asset locator")
        key=(k,loc)
        if key in seen:
            raise ValueError("duplicate asset observation")
        seen[key]=a
        if a["candidate_sha256"]!=base["candidate_sha256"]:
            raise ValueError("asset observation does not bind exact candidate")
        if not isinstance(a["source_ref"],str) or not a["source_ref"].strip() or not isinstance(a["observer_id"],str) or not a["observer_id"].strip():
            raise ValueError("observation provenance required")
        if a["state"] not in ("PASS","FAIL","UNKNOWN"):
            raise ValueError("invalid asset state")
        t=timestamp(a["observed_at"])
        if t>now or now-t>timedelta(hours=24):
            defects.append("ASSET_OBSERVATION_STALE_OR_FUTURE:"+loc)
        if a["state"]!="PASS":
            defects.append("ASSET_NOT_READ_BACK:"+loc)
        if a["state"]=="PASS" and not re.fullmatch(r"[0-9a-f]{64}",str(a["sha256"])):
            defects.append("ASSET_CONTENT_DIGEST_MISSING:"+loc)
        if a["observer_id"]==writer_id:
            defects.append("ASSET_WRITER_SELF_OBSERVATION:"+loc)
    required=set()
    if surface=="email":
        for loc in candidate.get("public_links",[]):
            if isinstance(loc,str):
                required.add(("public_link",loc))
        attachments=candidate.get("attachments",[])
        if not isinstance(attachments,list):
            raise ValueError("attachments must be list")
        for item in attachments:
            if not isinstance(item,dict) or set(item)!={"filename","sha256"} or not isinstance(item["filename"],str) or not re.fullmatch(r"[0-9a-f]{64}",str(item["sha256"])):
                raise ValueError("attachment requires exact filename and byte hash")
            key=("attachment",item["filename"])
            required.add(key)
            if key in seen and seen[key]["sha256"]!=item["sha256"]:
                defects.append("ATTACHMENT_BYTE_MISMATCH:"+item["filename"])
    else:
        journeys=candidate.get("critical_journeys",[])
        if not isinstance(journeys,list) or not journeys or any(not isinstance(j,str) or not j for j in journeys):
            defects.append("UI_CRITICAL_JOURNEYS_MISSING")
        else:
            required.update(("browser_journey",j) for j in journeys)
        if not re.fullmatch(r"[0-9a-f]{40}",str(candidate.get("source_sha",""))):
            defects.append("UI_SOURCE_SHA_INVALID")
    missing=sorted(required-set(seen))
    # Repeated references are allowed, but flag them for scrutiny, not as a verdict.
    ref_counts=Counter(r["evidence_ref"] for r in observations if r["state"]=="PASS")
    reused=[{"evidence_ref":ref,"criteria":n} for ref,n in ref_counts.items() if n>=10]
    state="REPAIR_REQUIRED" if defects or base["state"]=="REPAIR_REQUIRED" else (
        "REVIEW_INCOMPLETE" if missing or base["state"]=="REVIEW_INCOMPLETE" else "EVIDENCE_RECORDED_NOT_VERIFIED")
    return {**base,"schema":"noetfield.external-experience.evidence-review.v2",
            "state":state,"asset_defects":defects,
            "missing_assets":[{"kind":k,"locator":loc} for k,loc in missing],
            "asset_observations":len(seen),"reused_evidence_for_scrutiny":reused,
            "as_of":now.isoformat(),"freshness_hours":24,
            "actual_network_readback_performed":False,
            "next_action":"Repair or acquire missing evidence in original workflow" if state!="EVIDENCE_RECORDED_NOT_VERIFIED" else "Independently authenticate source observations and use existing authorized delivery"}
