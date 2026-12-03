"""Reference engineering measurements; operates on caller-provided evidence.
The native browser and application inspector remain upstream-owned.
"""
import math
import re
from decimal import Decimal, InvalidOperation
from statistics import median
from .craft_reference import reference_coverage

SHA = re.compile(r"^[a-f0-9]{64}$")

def _finite(value):
    if type(value) not in (int,float) or not math.isfinite(value):
        raise ValueError("finite measured number required")
    return value

def _unique(rows, key):
    if not isinstance(rows,list) or len(rows)>1000:
        raise ValueError("invalid measured rows")
    out={}
    for row in rows:
        if not isinstance(row,dict) or not isinstance(row.get(key),str) or not row[key] or row[key] in out:
            raise ValueError("unique observation identifiers required")
        out[row[key]]=row
    return out

def reference_inventory(brief):
    coverage=reference_coverage(brief)
    b=brief["blueprint"]
    return {"coverage":coverage,"layout_records":len(b["layouts"]),
            "outline_count":len(b.get("outline",[])),
            "observed_forms":len(b.get("forms",[])),
            "observed_links":len(b.get("links",[])),
            "design":b.get("design",{}),
            "scope":"observed interface only; internal architecture and implementation unknown"}

def trace_compare(expected,observed):
    a,b=_unique(expected,"id"),_unique(observed,"id")
    if not a: raise ValueError("nonempty acceptance observations required")
    rows=[]
    for name,row in a.items():
        if "value" not in row: raise ValueError("expected value required")
        actual=b.get(name)
        passed=actual is not None and "value" in actual and actual["value"]==row["value"]
        rows.append({"id":name,"passed":passed,"missing":actual is None})
    return {"cases":rows,"passed":sum(x["passed"] for x in rows),"total":len(rows),"coverage":sum(x["passed"] for x in rows)/len(rows),"extra_observations":sorted(set(b)-set(a)),"scope":"supplied trace equivalence, not independent execution"}

def geometry_compare(reference,candidate):
    a,b=_unique(reference,"id"),_unique(candidate,"id")
    if not a: raise ValueError("nonempty reference landmarks required")
    rows=[]
    for name,row in a.items():
        actual=b.get(name)
        if actual is None:
            rows.append({"id":name,"iou":0,"missing":True});continue
        def rect(r):
            x,y,w,h=(_finite(r[k]) for k in ("x","y","w","h"))
            if w<=0 or h<=0: raise ValueError("positive landmark size required")
            return x,y,w,h
        x,y,w,h=rect(row);u,v,p,q=rect(actual)
        intersection=max(0,min(x+w,u+p)-max(x,u))*max(0,min(y+h,v+q)-max(y,v))
        union=w*h+p*q-intersection
        rows.append({"id":name,"iou":intersection/union,"missing":False})
    return {"landmarks":rows,"mean_iou":sum(x["iou"] for x in rows)/len(rows),"scope":"matched rectangle overlap only, not pixel or functional fidelity"}

def dependencies_from_manifest(manifest):
    if not isinstance(manifest,dict): raise ValueError("manifest object required")
    rows=[]
    for group in ("dependencies","devDependencies","peerDependencies","optionalDependencies"):
        values=manifest.get(group,{})
        if not isinstance(values,dict) or len(values)>1000: raise ValueError("invalid dependency map")
        for name,spec in values.items():
            if not isinstance(name,str) or not isinstance(spec,str) or not name or not spec: raise ValueError("invalid dependency")
            rows.append({"name":name,"specifier":spec,"group":group,"exact_semver":bool(re.fullmatch(r"\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+)?",spec))})
    return {"declared":rows,"scope":"declared dependencies only; no transitive or license inference"}

def feature_coverage(required,observed):
    a,b=_unique(required,"id"),_unique(observed,"id")
    if not a: raise ValueError("required features missing")
    rows=[]
    for name in a:
        item=b.get(name,{})
        proved=item.get("passed") is True and isinstance(item.get("evidence_ref"),str) and bool(item["evidence_ref"])
        rows.append({"id":name,"evidenced":proved,"evidence_ref":item.get("evidence_ref")})
    return {"features":rows,"coverage":sum(r["evidenced"] for r in rows)/len(rows),"missing":[r["id"] for r in rows if not r["evidenced"]],"scope":"caller-reported evidence, not independent verification"}

def benchmark_compare(rows):
    if not isinstance(rows,list) or not rows or len(rows)>1000: raise ValueError("benchmark observations required")
    by={}
    for r in rows:
        if not isinstance(r,dict) or not SHA.fullmatch(str(r.get("workload_sha",""))) or not isinstance(r.get("receipt_ref"),str) or not r["receipt_ref"]:
            raise ValueError("workload and receipt binding required")
        if not isinstance(r.get("engine"),str) or not r["engine"] or type(r.get("passed")) is not bool:
            raise ValueError("engine and boolean result required")
        latency=_finite(r["elapsed_ms"])
        if latency<0:raise ValueError("negative latency")
        cost=r.get("cost_usd")
        if cost is not None:
            try: cost=Decimal(str(cost))
            except InvalidOperation:raise ValueError("invalid cost")
            if not cost.is_finite() or cost<0 or r.get("cost_basis") not in ("actual","estimated"):raise ValueError("invalid cost basis")
        key=(r["workload_sha"],r["engine"])
        group=by.setdefault(key,[])
        if any(x["receipt_ref"]==r["receipt_ref"] for x in group):raise ValueError("duplicate receipt")
        group.append({**r,"cost":cost,"elapsed_ms":latency})
    out=[]
    for (workload,engine),group in sorted(by.items()):
        actual=all(x["cost"] is not None and x.get("cost_basis")=="actual" for x in group)
        known=all(x["cost"] is not None for x in group)
        passed=sum(x["passed"] for x in group)
        out.append({"workload_sha":workload,"engine":engine,"attempts":len(group),"passed":passed,"success_rate":passed/len(group),"median_ms":median(x["elapsed_ms"] for x in group),"cost_basis":"actual" if actual else "estimated" if known else "unknown","cost_per_success_usd":str(sum(x["cost"] for x in group)/passed) if known and passed else None})
    return {"groups":out,"scope":"equivalent workload hashes grouped; failed costs included; no unobserved cost savings inferred"}
