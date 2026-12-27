from pathlib import Path
import runpy
from unittest.mock import patch
from types import SimpleNamespace
MODULE=runpy.run_path(str(Path(__file__).parent/"noetfield-www-release-control-review.py"))
def fake(mode, main, tree, before, active=[]):
    f=MODULE["main"];g=f.__globals__;calls=[];current=[before]
    def mutate(path, method="GET"):
        calls.append((path,method))
        current[0]="disabled_manually" if path.endswith("/disable") else "active"
    request={"schema":"noetfield.www-release-control.v1","operation":mode,"expected_main":main,"approval_receipt":"EXACT_OWNER_RELEASE_CONTROL_APPROVAL"}
    import json
    with patch.dict(g,{"main_identity":lambda:(main,tree),"state":lambda:current[0],"active_runs":lambda:active,"api":mutate}),patch.object(Path,"read_text",return_value=json.dumps(request)),patch.dict("os.environ",{"GITHUB_REPOSITORY":g["REPO"],"GITHUB_REF":g["REF"],"GITHUB_EVENT_NAME":"push"}):
        try:f()
        except SystemExit:return calls,False
    return calls,True
def checks():
    m,t,g=MODULE["ORIGINAL_MAIN"],MODULE["ORIGINAL_TREE"],MODULE["REVIEWED_GUARD_TREE"]
    assert fake("dry",m,t,"active")==([],True)
    assert fake("pause",m,t,"active",active=[1])==([],False)
    assert fake("pause",m,t,"disabled_manually")==([],False)
    calls,ok=fake("pause",m,t,"active");assert ok and calls==[(MODULE["BASE"]+"/disable","PUT")]
    assert fake("restore",m,t,"disabled_manually")==([],False)
    calls,ok=fake("restore","b"*40,g,"disabled_manually");assert ok and calls==[(MODULE["BASE"]+"/enable","PUT")]
    calls,ok=fake("rollback",m,t,"disabled_manually");assert ok and calls==[(MODULE["BASE"]+"/enable","PUT")]
    print("7 control states checked; mock API only")
if __name__=="__main__":checks()
