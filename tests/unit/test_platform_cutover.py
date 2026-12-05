import pytest
from noetfield_governance.platform_cutover import accepted, child_environment, HOST

def test_cutover_requires_final_verified_parity():
    receipt = dict(tables=108, all_table_row_fingerprints_match=True,
        policies_match=True, extension_capability_probe_match=True,
        acl_differing_tables=0, sequence_differences=0, source_writes=0,
        blockers=[])
    assert accepted(receipt)
    for key, value in (("all_table_row_fingerprints_match", False),
                       ("blockers", ["delta"]), ("sequence_differences", 1),
                       ("acl_differing_tables", 1), ("tables", 107)):
        assert not accepted({**receipt, key:value})

def test_target_child_preserves_original_config_but_not_cutover_flags():
    target = "postgresql://platform_owner:example@" + HOST + "/noetfield?sslmode=verify-full"
    env = {"DATABASE_URL":"postgresql://source", "PLATFORM_MIGRATION_TARGET_DATABASE_URL":target,
           "PLATFORM_FINAL_NEON_CUTOVER":"1","PLATFORM_MIGRATION_RUN_ID":"123","PORT":"8001"}
    child = child_environment(env)
    assert child["DATABASE_URL"] == target and child["PORT"] == "8001"
    assert not any(k.startswith("PLATFORM_MIGRATION_") for k in child)
    assert "PLATFORM_FINAL_NEON_CUTOVER" not in child
    assert env["DATABASE_URL"] == "postgresql://source"
    with pytest.raises(ValueError):
        child_environment({**env,"PLATFORM_MIGRATION_TARGET_DATABASE_URL":"postgresql://wrong.example/noetfield"})
