import os, sys, asyncio, subprocess, time
import asyncpg
from noetfield_governance.private_migration import database_connection
from noetfield_governance.incremental_migration import destination, reconcile, TABLES, ident

MARK="cf349-platform-20261205"
SOURCE=os.environ["DATABASE_URL"]
TARGET=os.environ["PLATFORM_MIGRATION_TARGET_DATABASE_URL"]
MAINT="""from fastapi import FastAPI,Request
from fastapi.responses import JSONResponse
import os,uvicorn
app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
@app.middleware('http')
async def gate(req:Request,call_next):
    if req.url.path!='/health':
        return JSONResponse({'status':'temporary_database_cutover','retry':True},status_code=503,headers={'Retry-After':'5','Cache-Control':'no-store'})
    return await call_next(req)
@app.get('/health')
async def health():
    return {'status':'maintenance','service':'noetfield-platform','cutover':'draining_source'}
uvicorn.run(app,host='0.0.0.0',port=int(os.environ.get('PORT','8001')),access_log=False)
"""
def say(x): print("PLATFORM_CUTOVER "+x,flush=True)
async def marker():
    db=await destination(TARGET)
    try:
        # Neon restricts database-wide custom GUC changes even for the owner.
        # Record the actual one-time database migration in the existing native migration ledger.
        return bool(await db.fetchval("SELECT EXISTS(SELECT 1 FROM noetfield.schema_migrations WHERE version=$1)",MARK))
    finally: await db.close()
async def main():
    if os.environ.get("RAILWAY_PROJECT_ID")!="94ade24c-9b24-4d8d-a443-9ddc5bf6ef54" or os.environ.get("RAILWAY_SERVICE_ID")!="b5a1e953-a22d-4dc4-9d1c-3b549d3b4e6a":
        raise RuntimeError("incorrect service identity")
    try:
        if await marker():
            say("NEON_ALREADY_AUTHORITATIVE")
            return TARGET
    except Exception as exc:
        say("TARGET_PREFLIGHT_FAILED "+type(exc).__name__)
        raise
    dsn,_=database_connection(SOURCE)
    src=await asyncpg.connect(dsn,timeout=15,command_timeout=30)
    maintenance=None
    fence=False
    marker_started=False
    name=None
    try:
        name=ident(await src.fetchval("SELECT current_database()"))
        previous=await src.fetchval("SELECT current_setting('noetfield.platform_cutover',true)")
        read_only=await src.fetchval("SHOW default_transaction_read_only")
        if previous not in (None,"",MARK) or (read_only=="on" and previous!=MARK):
            raise RuntimeError("source has an unrelated read-only setting")
        fence=previous==MARK
        if fence: await src.execute("SET default_transaction_read_only=off")
        tables=await src.fetch(TABLES)
        if len(tables)!=108 or not any(t["schema"]=="noetfield" and t["name"]=="public_intakes" for t in tables):
            raise RuntimeError("source table scope changed")
        maintenance=subprocess.Popen([sys.executable,"-c",MAINT])
        say("SOURCE_DRAIN_STARTED")
        # Railway's health probe promotes maintenance and retires the preceding
        # deployment. Wait for all other clients of this exact database to leave.
        zero=0
        for _ in range(100):
            if maintenance.poll() is not None: raise RuntimeError("maintenance exited")
            count=await src.fetchval("""SELECT count(*) FROM pg_stat_activity
              WHERE datname=current_database() AND backend_type='client backend'
              AND pid<>pg_backend_pid()""")
            zero=zero+1 if count==0 else 0
            if zero>=4: break
            await asyncio.sleep(1)
        else: raise RuntimeError("source clients did not drain")
        say("SOURCE_CLIENTS_DRAINED")
        async with src.transaction():
            await src.execute("SET LOCAL lock_timeout='8s'")
            await src.execute("LOCK TABLE "+",".join(t["qualified"] for t in tables)+" IN SHARE ROW EXCLUSIVE MODE")
            result=await asyncio.wait_for(reconcile(dsn,TARGET),timeout=200)
            if not(result.get("all_table_row_fingerprints_match") and result.get("tables")==108 and not result.get("blockers") and result.get("policies_match") and result.get("extension_capability_probe_match") and result.get("acl_differing_tables")==0 and result.get("sequence_differences")==0):
                raise RuntimeError("final reconciliation did not pass")
            other=await src.fetchval("""SELECT count(*) FROM pg_stat_activity
              WHERE datname=current_database() AND backend_type='client backend'
              AND pid<>pg_backend_pid()""")
            if other: raise RuntimeError("unexpected source client during final sync")
            # Preserve the original database; new legacy sessions default read-only.
            await src.execute("ALTER DATABASE "+name+" SET default_transaction_read_only TO on")
            await src.execute("ALTER DATABASE "+name+" SET noetfield.platform_cutover TO '"+MARK+"'")
        fence=True
        say("FINAL_DELTA_PASS tables=108 rows="+str(result["source_rows"])+" inserted="+str(result["inserted_rows"])+" SOURCE_READ_ONLY")
        dst=await destination(TARGET)
        try:
            marker_started=True
            await dst.execute("INSERT INTO noetfield.schema_migrations(version) VALUES($1) ON CONFLICT(version) DO NOTHING",MARK)
        finally: await dst.close()
        if not await marker(): raise RuntimeError("target marker readback failed")
        say("NEON_AUTHORITATIVE")
        return TARGET
    except Exception as exc:
        say("CUTOVER_FAILED "+type(exc).__name__)
        if marker_started:
            # Never reopen the source if destination authority has been committed.
            try:
                if await marker():
                    say("NEON_AUTHORITY_READBACK")
                    return TARGET
            except Exception:
                say("AUTHORITY_UNCERTAIN_SOURCE_RETAINED_READ_ONLY")
                raise
        if fence:
            await src.execute("SET default_transaction_read_only=off")
            async with src.transaction():
                await src.execute("ALTER DATABASE "+name+" RESET default_transaction_read_only")
                await src.execute("ALTER DATABASE "+name+" RESET noetfield.platform_cutover")
        say("ROLLBACK_SOURCE_RESUMED")
        return SOURCE
    finally:
        await src.close()
        if maintenance is not None:
            maintenance.terminate()
            try: maintenance.wait(timeout=8)
            except subprocess.TimeoutExpired:
                maintenance.kill()
                maintenance.wait()
selected=asyncio.run(main())
os.environ.pop("PLATFORM_CUTOVER_TO_NEON",None)
os.environ["DATABASE_URL"]=selected
say("START_NATIVE_NEON" if selected==TARGET else "START_NATIVE_SOURCE")
os.execv("/entrypoint.sh",["/entrypoint.sh"])
