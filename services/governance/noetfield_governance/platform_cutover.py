"""One-time native Platform cutover. Reuse the existing scoped reconciliation.

The source stays intact. A source SHARE lock drains in-flight writes and
prevents new writes through the provider deployment handover. No schema or
role changes are made to the source. Never publish credentials or row data.
"""
from __future__ import annotations

import asyncio
import os
import signal
from urllib.parse import urlsplit

import asyncpg
import httpx

from noetfield_governance.incremental_migration import TABLES, reconcile, HOST
from noetfield_governance.private_migration import database_connection


def accepted(receipt):
    return (
        receipt.get("tables", 0) >= 108
        and receipt.get("all_table_row_fingerprints_match") is True
        and receipt.get("policies_match") is True
        and receipt.get("extension_capability_probe_match") is True
        and receipt.get("acl_differing_tables") == 0
        and receipt.get("sequence_differences") == 0
        and receipt.get("source_writes") == 0
        and receipt.get("blockers") == []
    )


def child_environment(env):
    target = env["PLATFORM_MIGRATION_TARGET_DATABASE_URL"]
    if urlsplit(target).hostname != HOST:
        raise ValueError("wrong destination")
    child = dict(env)
    child["DATABASE_URL"] = target
    child.pop("PLATFORM_FINAL_NEON_CUTOVER", None)
    child.pop("PLATFORM_MIGRATION_RUN_ID", None)
    child.pop("PLATFORM_MIGRATION_WORKFLOW_SHA", None)
    child.pop("PLATFORM_MIGRATION_UNTIL", None)
    child.pop("PLATFORM_MIGRATION_TARGET_DATABASE_URL", None)
    return child


async def main():
    child_env = child_environment(os.environ)
    source, _ = database_connection(os.environ["DATABASE_URL"])
    target = child_env["DATABASE_URL"]
    db = await asyncpg.connect(source, timeout=15, command_timeout=30)
    proc = None
    loop = asyncio.get_running_loop()
    try:
        async with db.transaction():
            await db.execute("SET LOCAL lock_timeout = '15s'")
            await db.execute("SET LOCAL idle_in_transaction_session_timeout = '280s'")
            tables = await db.fetch(TABLES)
            if not 108 <= len(tables) <= 500:
                raise ValueError("source catalog mismatch")
            if not any(t["schema"] == "noetfield" and t["name"] == "public_intakes" for t in tables):
                raise ValueError("source identity mismatch")
            # A second client host may be an unmigrated writer; never move a
            # shared database behind an unidentified consumer.
            hosts = await db.fetchval("SELECT count(DISTINCT client_addr) FROM pg_stat_activity "
                "WHERE datname=current_database() AND pid<>pg_backend_pid() "
                "AND backend_type='client backend' AND application_name<>'railway-audit'")
            if hosts > 1:
                print("PLATFORM_CUTOVER_MULTIPLE_SOURCE_CLIENT_HOSTS", hosts, flush=True)
                raise ValueError("additional source consumers")
            # SHARE conflicts with the ROW EXCLUSIVE locks used by all DML.
            # Existing readers remain available until their old process drains.
            await db.execute("LOCK TABLE " + ", ".join(t["qualified"] for t in tables) + " IN SHARE MODE")
            print("PLATFORM_CUTOVER_SOURCE_FENCED", flush=True)
            receipt = await asyncio.wait_for(reconcile(source, target), 90)
            if not accepted(receipt):
                raise ValueError("final parity failed")
            print("PLATFORM_CUTOVER_FINAL_PARITY", receipt["tables"], receipt["source_rows"], flush=True)
            proc = await asyncio.create_subprocess_exec("/entrypoint.sh", env=child_env)
            for sig in (signal.SIGTERM, signal.SIGINT):
                loop.add_signal_handler(sig, lambda s=sig: proc.send_signal(s) if proc.returncode is None else None)
            # Let Railway health-check and switch its original public route.
            port = os.environ.get("PORT", "8001")
            async with httpx.AsyncClient(timeout=3, trust_env=False) as client:
                for _ in range(100):
                    if proc.returncode is not None:
                        raise RuntimeError("destination process exited")
                    try:
                        response = await client.get("http://127.0.0.1:" + port + "/health")
                        if response.status_code == 200:
                            break
                    except httpx.HTTPError:
                        pass
                    await asyncio.sleep(1)
                else:
                    raise RuntimeError("destination health unavailable")
            print("PLATFORM_CUTOVER_TARGET_HEALTHY", flush=True)
            # Keep the fence until old source clients have actually drained.
            # Do not delete or stop the source if another consumer remains.
            for _ in range(75):
                await db.execute("SELECT pg_stat_clear_snapshot()")
                if proc.returncode is not None:
                    raise RuntimeError("destination exited during handover")
                remaining = await db.fetchval(
                    "SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() "
                    "AND pid<>pg_backend_pid() AND backend_type='client backend' "
                    "AND application_name<>'railway-audit'"
                )
                if remaining == 0:
                    print("PLATFORM_CUTOVER_OLD_CLIENTS_DRAINED", flush=True)
                    break
                await asyncio.sleep(1)
            else:
                print("PLATFORM_CUTOVER_SOURCE_CLIENTS_REMAIN", remaining, flush=True)
        await db.close()
        print("PLATFORM_CUTOVER_SOURCE_RETAINED", flush=True)
        return await proc.wait()
    finally:
        if not db.is_closed():
            await db.close()
        if proc is not None and proc.returncode is None:
            proc.terminate()
            await proc.wait()


if __name__ == "__main__":
    try:
        raise SystemExit(asyncio.run(main()))
    except Exception as exc:
        print("PLATFORM_CUTOVER_FAILED", type(exc).__name__, flush=True)
        raise SystemExit(1)
