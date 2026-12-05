"""Structured, evidence-linked relationship decisions in the original CRM.

This module validates reported operator observations, not personal motives.
A recorded decision does not authorize a send, contract, or payment.
"""
from __future__ import annotations

RELATIONSHIPS = frozenset({"COFOUNDER","PROJECT_TEAM","REVIEWER","BUYER","CHANNEL","CONSORTIUM","INVESTOR","SUPPLIER","ADVISOR"})
DECISIONS = frozenset({"CONTINUE","QUALIFY","REWRITE","ARCHIVE","EXCLUDE_PROJECT","DO_NOT_REENGAGE","STOP_ADDRESS"})
REASONS = frozenset({"STRATEGIC_FIT","SHARED_SUCCESS","CONDITIONAL_WILLINGNESS","PREAWARD_PAID_OFFER","RETAINER_REQUEST","SUBSCRIPTION_REQUEST","COMPETING_EXCLUSIVITY","SCOPE_MISMATCH","NO_RESPONSE","INVALID_EMAIL","DUPLICATE_DRAFT","WRONG_SENDER","MISSING_PRODUCT_LINK","NO_BUYING_TRIGGER","FOUNDER_EXCLUSION","FOUNDER_DIRECTION","EVIDENCE_NEEDED","OTHER"})
CRITERIA = ("scope_fit","credentials","shared_success","award_contingent","naming_consent","no_exploration_fee","conflict_clearance","availability","economic_fit","independence","contact_verified","sender_correct","product_link","deduplicated","independent_review","receipt_verified")
STATES = frozenset({"YES","NO","UNKNOWN","NOT_APPLICABLE"})
RULE = "SG-184/EMAIL-4"

def validate_decision(data, previous=None):
    if not isinstance(data,dict):
        raise ValueError("DECISION_OBJECT_REQUIRED")
    if set(data)-{"relationship_kind","mission","decision","reason_codes","reason","criteria","next_action","counterevidence","expected_decision_id"}:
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
    previous=previous or {}
    if data.get("expected_decision_id") != previous.get("id"):
        raise ValueError("STALE_RELATIONSHIP_DECISION")
    if previous.get("decision")=="DO_NOT_REENGAGE" and decision!="DO_NOT_REENGAGE":
        raise ValueError("FOUNDER_REVERSAL_REQUIRES_SEPARATE_AUTHORITY")
    partnership=kind in {"COFOUNDER","PROJECT_TEAM","CHANNEL","CONSORTIUM"}
    if partnership and set(codes)&{"PREAWARD_PAID_OFFER","RETAINER_REQUEST","SUBSCRIPTION_REQUEST"} and decision!="DO_NOT_REENGAGE":
        raise ValueError("FOUNDER_ALIGNMENT_EXCLUSION_REQUIRED")
    return {"schema":"noetfield.crm.relationship-decision.v1","rule":RULE,"relationship_kind":kind,
            "mission":bounded("mission",120,True),"decision":decision,"reason_codes":list(dict.fromkeys(codes)),
            "reason":bounded("reason",1000,True),"counterevidence":bounded("counterevidence",1000),
            "next_action":bounded("next_action",350,True),
            "criteria":{k:states.get(k,"UNKNOWN") for k in CRITERIA},
            "supersedes":previous.get("id")}
