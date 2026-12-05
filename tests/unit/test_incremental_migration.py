from noetfield_governance.incremental_migration import append_difference, ident
from collections import Counter

def test_append_only_multiset():
    assert append_difference(["a","b","b"],["a","b"])==Counter({"b":1})
    assert append_difference(["a","b"],["a","c"]) is None
    assert append_difference(["a"],["a","b"]) is None
    assert append_difference(["a"],["a"])==Counter()

def test_sql_ident():
    assert ident('a"b')=='"a""b"'


def test_delta_writable_columns_use_normalized_pg_catalog_flags():
    from noetfield_governance.incremental_migration import COLS, insertable_columns
    assert 'a.attgenerated::text AS generated' in COLS
    assert 'a.attidentity::text AS identity' in COLS
    assert insertable_columns([{'name':'id','generated':''},{'name':'calculated','generated':'s'},{'name':'payload','generated':''}]) == '\"id\",\"payload\"'


def test_delta_rejects_empty_insert_column_list():
    import pytest
    from noetfield_governance.incremental_migration import insertable_columns
    with pytest.raises(ValueError, match='no writable columns'):
        insertable_columns([{'name':'computed','generated':'s'}])
