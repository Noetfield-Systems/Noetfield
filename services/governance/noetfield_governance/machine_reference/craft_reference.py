"""One specialist operation: measure portable reference evidence coverage.
Native capture is owned by the existing Execution Engine/Runway, not reimplemented.
"""
import re
from urllib.parse import urlsplit

def reference_coverage(brief):
    if not isinstance(brief,dict) or brief.get("schema")!="noetfield.reference-brief.v1":
        raise ValueError("invalid reference brief")
    if not re.fullmatch(r"[a-f0-9]{64}",str(brief.get("sourceDigest",""))):
        raise ValueError("invalid source digest")
    target=urlsplit(brief.get("target",""))
    if target.scheme!="https" or not target.hostname or target.username or target.password or target.query or target.fragment:
        raise ValueError("invalid target")
    widths=brief.get("widths")
    if not isinstance(widths,list) or not 1<=len(widths)<=4 or any(type(w) is not int or not 320<=w<=3840 for w in widths) or len(set(widths))!=len(widths):
        raise ValueError("invalid widths")
    blueprint=brief.get("blueprint")
    if not isinstance(blueprint,dict) or blueprint.get("signed_in") is not False or blueprint.get("own_browser") is True:
        raise ValueError("non-public capture")
    layouts=blueprint.get("layouts")
    if not isinstance(layouts,list):
        raise ValueError("missing layouts")
    observed={row.get("width") for row in layouts if isinstance(row,dict) and type(row.get("width")) is int}
    found=[w for w in widths if w in observed]
    return {"source_digest":brief["sourceDigest"],"target":brief["target"],"expected_widths":widths,"observed_widths":found,"missing_widths":[w for w in widths if w not in observed],"coverage":len(found)/len(widths),"scope":"layout record coverage, not capture authenticity or product fidelity"}
