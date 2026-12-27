#!/usr/bin/env python3
"""Single-workflow commissioning control. No deploy, secrets, or CRM traffic."""
import json
import os
import subprocess
from pathlib import Path

REPO="Noetfield-Systems/Noetfield"
REF="refs/heads/review/noetfield-www-release-control-dry"
WORKFLOW=314712200
WORKFLOW_PATH=".github/workflows/noetfield-www-production.yml"
ORIGINAL_MAIN="a8a55bdf3e2ef727afd3741e9d0e53b7a0c8f565"
ORIGINAL_TREE="ac5be3d149b962da8d738d3a0c2e84f06648156d"
REVIEWED_GUARD_TREE="6336fe3b8ae783fd2a352dad505c22b843166fcd"
BASE=f"repos/{REPO}/actions/workflows/{WORKFLOW}"
BUSY=("queued","in_progress","waiting","requested","pending")

def require(ok,message):
    if not ok: raise SystemExit(message)

def api(path,method="GET"):
    return subprocess.run(["gh","api","--method",method,path],check=True,
                          capture_output=True,text=True).stdout

def obj(path):
    return json.loads(api(path))

def state():
    w=obj(BASE)
    require(w.get("id")==WORKFLOW and w.get("path")==WORKFLOW_PATH,"workflow identity mismatch")
    return w.get("state")

def main_identity():
    head=obj(f"repos/{REPO}/git/ref/heads/main")["object"]["sha"]
    tree=obj(f"repos/{REPO}/git/commits/{head}")["tree"]["sha"]
    return head,tree

def active_runs():
    ids=[]
    for status in BUSY:
        data=obj(f"{BASE}/runs?status={status}&per_page=100")
        if data.get("total_count",0)>100: raise SystemExit("too many active runs; stop")
        ids.extend(r["id"] for r in data.get("workflow_runs",[]))
    return sorted(set(ids))

def main():
    require(os.environ.get("GITHUB_REPOSITORY")==REPO and os.environ.get("GITHUB_REF")==REF
            and os.environ.get("GITHUB_EVENT_NAME")=="push","not the exact review branch")
    request=json.loads(Path(".github/release-control/noetfield-www.json").read_text())
    require(request.get("schema")=="noetfield.www-release-control.v1","invalid request schema")
    mode=request.get("operation");expected=request.get("expected_main")
    require(mode in {"dry","pause","restore","rollback"},"unknown operation")
    main_sha,tree=main_identity()
    before=state();busy=active_runs()
    require(main_sha==expected,"main moved: stop without changing workflow state")
    print(json.dumps({"mode":mode,"workflow_id":WORKFLOW,"workflow_state":before,
                      "main":main_sha,"tree":tree,"active_run_ids":busy}))
    if mode=="dry":
        print("DRY_READBACK_ONLY: no mutation")
        return
    require(request.get("approval_receipt")=="EXACT_OWNER_RELEASE_CONTROL_APPROVAL","explicit approval receipt missing")
    require(not busy,"canonical workflow already running; do not cancel or mutate")
    if mode=="pause":
        require(main_sha==ORIGINAL_MAIN and tree==ORIGINAL_TREE and before=="active","unexpected original state")
        api(f"{BASE}/disable","PUT")
        require(state()=="disabled_manually","pause readback failed")
        require(not active_runs(),"production started during pause; stop; do not cancel")
        print("PAUSE_CONFIRMED: exact workflow disabled; no deployment requested")
        return
    if mode=="restore":
        require(tree==REVIEWED_GUARD_TREE and main_sha!=ORIGINAL_MAIN,"approved guard tree not on exact main")
    else:
        require(main_sha==ORIGINAL_MAIN and tree==ORIGINAL_TREE,"rollback only before guard merge")
    require(before=="disabled_manually","only restore this manually paused workflow")
    api(f"{BASE}/enable","PUT")
    require(state()=="active","restore readback failed")
    print("RESTORE_CONFIRMED: exact workflow enabled; no deployment requested")

if __name__=="__main__": main()
