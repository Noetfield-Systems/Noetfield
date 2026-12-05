from noetfield_governance.incremental_migration import append_difference, ident
from collections import Counter

def test_append_only_multiset():
    assert append_difference(["a","b","b"],["a","b"])==Counter({"b":1})
    assert append_difference(["a","b"],["a","c"]) is None
    assert append_difference(["a"],["a","b"]) is None
    assert append_difference(["a"],["a"])==Counter()

def test_sql_ident():
    assert ident('a"b')=='"a""b"'
