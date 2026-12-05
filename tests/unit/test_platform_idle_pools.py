"""Regression: commercial API stores must release idle Neon connections."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "services/governance/noetfield_governance"
STORES = ["gmail_sweep_store","signal_triage_store","runtime","pilot_key_store","trust_ledger","analytics_store","postgres_intake_store","connect_due_worker","connect_bridge_reconciler","onchain_community"]


def test_platform_store_pools_are_lazy_bounded_and_idle_releasing():
    for name in STORES:
        tree = ast.parse((ROOT / (name + ".py")).read_text())
        pools = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
                 and isinstance(n.func, ast.Attribute) and n.func.attr == "create_pool"]
        assert pools, name
        for pool in pools:
            kw = {k.arg: k.value for k in pool.keywords}
            assert ast.literal_eval(kw["min_size"]) == 0, name
            assert 1 <= ast.literal_eval(kw["max_size"]) <= 4, name
            assert 0 < ast.literal_eval(kw["max_inactive_connection_lifetime"]) <= 30, name
