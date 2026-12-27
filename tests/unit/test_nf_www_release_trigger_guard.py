from scripts.nf_www_release_trigger_guard import release_allowed
R="Noetfield-Systems/Noetfield"
OLD="a"*40
NEW="b"*40
DRIFT="c"*40
BASE={"ref":"main","repo":{"full_name":R}}
def allowed(name,event=None,**kw):
    return release_allowed(name=name,event=event or {},repository=R,main=NEW,published=kw.pop("published",OLD),**kw)

def auto():
    return {"workflow_run":{"id":19,"name":"WWW PR GitHub auto-merge","head_branch":"main","head_repository":{"full_name":R},"conclusion":"success"}}
def receipt():
    return {"schema":"noetfield.www-automerge-receipt.v1","repository":R,"run_id":"19","before_sha":OLD,"after_sha":NEW,"pr":42}
def pr():
    return {"number":42,"merged":True,"merge_commit_sha":NEW,"base":BASE}

def test_green_skip_draft_is_not_a_release():
    assert not allowed("workflow_run",auto())
    assert not allowed("workflow_run",auto(),receipt=receipt())
    assert not allowed("workflow_run",auto(),receipt={**receipt(),"before_sha":NEW},pr=pr())

def test_actual_same_repository_exact_main_merge_allows_once():
    assert allowed("workflow_run",auto(),receipt=receipt(),pr=pr())
    assert not allowed("workflow_run",auto(),receipt=receipt(),pr=pr(),published=NEW)
    assert not allowed("workflow_run",auto(),receipt=receipt(),pr=pr(),published="")
    assert not allowed("workflow_run",auto(),receipt={**receipt(),"run_id":"20"},pr=pr())
    assert not allowed("workflow_run",auto(),receipt=receipt(),pr={**pr(),"merge_commit_sha":DRIFT})
    assert not allowed("workflow_run",auto(),receipt=receipt(),pr={**pr(),"merged":False})
    assert not allowed("workflow_run",auto(),receipt=receipt(),pr={**pr(),"base":{"ref":"main","repo":{"full_name":"other/repo"}}})

def test_native_events_and_schedule_stay_exact():
    assert allowed("push",{"ref":"refs/heads/main","after":NEW,"before":OLD})
    assert not allowed("push",{"ref":"refs/heads/main","after":DRIFT,"before":OLD})
    assert allowed("pull_request",{"action":"closed","pull_request":pr()})
    assert not allowed("pull_request",{"action":"closed","pull_request":{**pr(),"merged":False}})
    assert allowed("schedule")
    assert not allowed("schedule",relevant=False)
    assert not allowed("schedule",published="")
    assert not allowed("schedule",published=NEW)

def test_manual_exact_authorization_required_for_unknown_release():
    assert allowed("workflow_dispatch",published="",authorized=NEW)
    assert not allowed("workflow_dispatch",published="",authorized=DRIFT)
    assert not allowed("workflow_dispatch",published=NEW,authorized=NEW)

def test_exact_codeql_main_not_pr_check():
    run=auto()["workflow_run"]
    run.update(name="validate",head_sha=NEW)
    assert allowed("workflow_run",{"workflow_run":run})
    assert not allowed("workflow_run",{"workflow_run":{**run,"head_sha":DRIFT}})
    assert not allowed("workflow_run",{"workflow_run":{**run,"head_branch":"review/draft"}})
