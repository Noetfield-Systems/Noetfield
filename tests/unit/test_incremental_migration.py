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


def test_immediate_foreign_key_order_and_deferred_cycle():
    from noetfield_governance.incremental_migration import delta_insert_order
    tables=["noetfield.a_child","noetfield.z_parent","noetfield.self"]
    edges=[{"child":"noetfield.a_child","parent":"noetfield.z_parent","deferrable":False},
           {"child":"noetfield.z_parent","parent":"noetfield.a_child","deferrable":True},
           {"child":"noetfield.self","parent":"noetfield.self","deferrable":False},
           {"child":"noetfield.a_child","parent":"noetfield.already_present","deferrable":False}]
    ordered=delta_insert_order(tables,edges)
    assert set(ordered)==set(tables)
    assert ordered.index("noetfield.z_parent")<ordered.index("noetfield.a_child")

def test_immediate_foreign_key_cycle_is_not_bypassed():
    import pytest
    from noetfield_governance.incremental_migration import delta_insert_order
    with pytest.raises(ValueError, match="immediate foreign key dependency cycle"):
        delta_insert_order(["a","b"],[{"child":"a","parent":"b","deferrable":False},{"child":"b","parent":"a","deferrable":False}])
