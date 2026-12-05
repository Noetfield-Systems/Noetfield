"""Structured, evidence-linked relationship decisions in the original CRM.

This module validates reported operator observations, not personal motives.
A recorded decision does not authorize a send, contract, or payment.
"""
from __future__ import annotations
from urllib.parse import urlsplit

RELATIONSHIPS = frozenset({"COFOUNDER","PROJECT_TEAM","STRATEGIC_PARTNER","REVIEWER","BUYER","CHANNEL","CONSORTIUM","INVESTOR","SUPPLIER","ADVISOR"})
DECISIONS = frozenset({"CONTINUE","QUALIFY","REWRITE","ARCHIVE","EXCLUDE_PROJECT","DO_NOT_REENGAGE","STOP_ADDRESS"})
REASONS = frozenset({"STRATEGIC_FIT","SHARED_SUCCESS","CONDITIONAL_WILLINGNESS","FEE_MENTION","PREAWARD_PAID_OFFER","RETAINER_REQUEST","SUBSCRIPTION_REQUEST","COMPETING_EXCLUSIVITY","SCOPE_MISMATCH","CAPACITY_UNAVAILABLE","NO_RESPONSE","INVALID_EMAIL","DUPLICATE_DRAFT","WRONG_SENDER","MISSING_PRODUCT_LINK","NO_BUYING_TRIGGER","FOUNDER_EXCLUSION","FOUNDER_DIRECTION","EVIDENCE_NEEDED","OTHER"})
CRITERIA = ("scope_fit","credentials","shared_success","award_contingent","naming_consent","fee_mentioned","strategic_recruitment","no_exploration_fee","conflict_clearance","availability","economic_fit","independence","contact_verified","sender_correct","product_link","deduplicated","independent_review","receipt_verified")
STATES = frozenset({"YES","NO","UNKNOWN","NOT_APPLICABLE"})
RULE = "SG-184/EMAIL-4"
ECONOMIC_KINDS = frozenset({"UNKNOWN","INCOMING_REVENUE","INCOMING_AWARD","INCOMING_CAPITAL","OUTGOING_COST","NON_MONETARY"})
AMOUNT_BASES = frozenset({"UNKNOWN","ESTIMATE","QUOTE","AWARD_CONTINGENT","ACCEPTED_SCOPE","NOT_APPLICABLE"})

def validate_economics(value):
    """Classify the existing deal estimate; never authorize costs or infer cash."""
    if value is None:
        value={}
    if not isinstance(value,dict) or set(value)-{"kind","amount_basis","reason","evidence_url"}:
        raise ValueError("INVALID_RELATIONSHIP_ECONOMICS")
    kind=value.get("kind","UNKNOWN")
    basis=value.get("amount_basis","UNKNOWN")
    if not isinstance(kind,str) or kind not in ECONOMIC_KINDS or not isinstance(basis,str) or basis not in AMOUNT_BASES:
        raise ValueError("INVALID_RELATIONSHIP_ECONOMICS")
    reason,url=value.get("reason",""),value.get("evidence_url","")
    if not isinstance(reason,str) or len(reason)>500 or not isinstance(url,str) or len(url)>1000:
        raise ValueError("INVALID_RELATIONSHIP_ECONOMICS")
    if url:
        parsed=urlsplit(url)
        if parsed.scheme!="https" or not parsed.hostname or parsed.username or parsed.password or any(c.isspace() for c in url):
            raise ValueError("INVALID_ECONOMIC_EVIDENCE_URL")
    if kind!="UNKNOWN" and not (reason.strip() and url.strip()):
        raise ValueError("ECONOMIC_CLASSIFICATION_NEEDS_EVIDENCE")
    if kind=="NON_MONETARY" and basis not in {"NOT_APPLICABLE","UNKNOWN"}:
        raise ValueError("NON_MONETARY_AMOUNT_BASIS")
    return {"kind":kind,"amount_basis":basis,"reason":reason.strip(),"evidence_url":url.strip()}

def validate_decision(data, previous=None):
    if not isinstance(data,dict):
        raise ValueError("DECISION_OBJECT_REQUIRED")
    if set(data)-{"relationship_kind","mission","decision","reason_codes","reason","criteria","criterion_details","next_action","counterevidence","expected_decision_id","economics"}:
        raise ValueError("UNKNOWN_DECISION_FIELD")
    kind,decision=data.get("relationship_kind"),data.get("decision")
    if kind not in RELATIONSHIPS or decision not in DECISIONS:
        raise ValueError("INVALID_RELATIONSHIP_DECISION")
    codes=data.get("reason_codes")
    if not isinstance(codes,list) or not codes or any(not isinstance(c,str) or c not in REASONS for c in codes):
        raise ValueError("DECISION_REASON_CODE_REQUIRED")
    def bounded(key,limit,required=False):
        value=data.get(key,"")
        if not isinstance(value,str) or len(value)>limit or (required and not value.strip()):
            raise ValueError("INVALID_"+key.upper())
        return value.strip()
    states=data.get("criteria",{})
    if not isinstance(states,dict) or any(k not in CRITERIA or not isinstance(v,str) or v not in STATES for k,v in states.items()):
        raise ValueError("INVALID_DECISION_CRITERIA")
    details=data.get("criterion_details",{})
    if not isinstance(details,dict) or set(details)-set(CRITERIA):
        raise ValueError("INVALID_CRITERION_DETAILS")
    clean={}
    for key,item in details.items():
        if not isinstance(item,dict) or set(item)-{"reason","evidence_url"}:
            raise ValueError("INVALID_CRITERION_DETAILS")
        reason,url=item.get("reason",""),item.get("evidence_url","")
        if not isinstance(reason,str) or len(reason)>500 or not isinstance(url,str) or len(url)>1000:
            raise ValueError("INVALID_CRITERION_DETAILS")
        if url:
            parsed=urlsplit(url)
            if parsed.scheme!="https" or not parsed.hostname or parsed.username or parsed.password or any(c.isspace() for c in url):
                raise ValueError("INVALID_CRITERION_EVIDENCE_URL")
        clean[key]={"reason":reason.strip(),"evidence_url":url.strip()}
    for key,state in states.items():
        if state in {"YES","NO"} and not (clean.get(key,{}).get("reason") and clean.get(key,{}).get("evidence_url")):
            raise ValueError("OBSERVED_CRITERION_NEEDS_REASON_AND_EVIDENCE")
    previous=previous or {}
    if data.get("expected_decision_id") != previous.get("id"):
        raise ValueError("STALE_RELATIONSHIP_DECISION")
    terminal={"ARCHIVE","EXCLUDE_PROJECT","DO_NOT_REENGAGE","STOP_ADDRESS"}
    prior=previous.get("decision")
    if prior in terminal and (decision not in terminal or (prior!="ARCHIVE" and decision!=prior)):
        raise ValueError("FOUNDER_REVERSAL_REQUIRES_SEPARATE_AUTHORITY")
    # Core recruitment remains subject to the Founder preference. Channel or
    # consortium economics are commercial unless actual recruitment is evidenced.
    partnership=(kind in {"COFOUNDER","PROJECT_TEAM","STRATEGIC_PARTNER"} or
        (kind in {"CHANNEL","CONSORTIUM"} and states.get("strategic_recruitment")=="YES"))
    # One observed mention suffices within the applicable recruitment scope.
    fee_signal=states.get("fee_mentioned")=="YES" or bool(set(codes)&{"FEE_MENTION","PREAWARD_PAID_OFFER","RETAINER_REQUEST","SUBSCRIPTION_REQUEST"})
    if partnership and fee_signal and decision!="DO_NOT_REENGAGE":
        raise ValueError("FOUNDER_ALIGNMENT_EXCLUSION_REQUIRED")
    return {"schema":"noetfield.crm.relationship-decision.v1","rule":RULE,"relationship_kind":kind,
            "mission":bounded("mission",120,True),"decision":decision,"reason_codes":list(dict.fromkeys(codes)),
            "reason":bounded("reason",1000,True),"counterevidence":bounded("counterevidence",1000),
            "next_action":bounded("next_action",350,True),
            "criteria":{k:states.get(k,"UNKNOWN") for k in CRITERIA},
            "criterion_details":clean,"economics":validate_economics(data.get("economics",previous.get("economics"))),"supersedes":previous.get("id")}
