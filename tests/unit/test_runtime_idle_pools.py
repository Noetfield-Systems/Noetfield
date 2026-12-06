"""Regression for idle shared runtime PostgreSQL pools."""
import ast
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
PATHS = ["services/events/noetfield_events/store.py","services/ledger/noetfield_ledger/audit.py","services/graph/noetfield_graph/mutation.py","services/signals/noetfield_signals/pipeline.py","services/inspectors/noetfield_inspectors/execution_loop.py","services/copilot-governance/noetfield_copilot_governance/agent_run.py","services/workflow/noetfield_workflow/state_machine.py","services/copilot-governance/noetfield_copilot_governance/demo.py"]

def test_runtime_pools_are_bounded_and_release_idle_connections():
    for path in PATHS:
        tree = ast.parse((ROOT / path).read_text())
        pools = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
                 and isinstance(n.func, ast.Attribute) and n.func.attr == "create_pool"]
        assert pools, path
        for pool in pools:
            kw = {k.arg: k.value for k in pool.keywords}
            assert ast.literal_eval(kw["min_size"]) == 0, path
            assert 1 <= ast.literal_eval(kw["max_size"]) <= 4, path
            assert 0 < ast.literal_eval(kw["max_inactive_connection_lifetime"]) <= 30, path
