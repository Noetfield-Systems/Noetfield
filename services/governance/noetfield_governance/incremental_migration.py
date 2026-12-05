"""Source-owned, bounded append-only reconciliation for the existing Platform target.

No source mutation, destructive target replacement, credential disclosure, or
pretence that a snapshot comparison constitutes a production writer fence.
"""
from __future__ import annotations
from collections import Counter
import ssl
from urllib.parse import urlsplit, unquote, parse_qs
import asyncpg

HOST="ep-autumn-cake-bfu61c7g.c-5.us-west-2.aws.neon.tech"
MAX_ROWS=250000
MAX_CHANGED=10000
MAX_BYTES=32*1024*1024
HASH="encode(sha256(convert_to(to_jsonb(t)::text,'UTF8')),'hex')"
TABLES="""
SELECT n.nspname AS schema,c.relname AS name,format('%I.%I',n.nspname,c.relname) AS qualified,
c.relrowsecurity AS rls,c.relforcerowsecurity AS force_rls,
EXISTS(SELECT 1 FROM pg_index i WHERE i.indrelid=c.oid AND i.indisprimary AND i.indisvalid) AS pk,
EXISTS(SELECT 1 FROM pg_trigger g WHERE g.tgrelid=c.oid AND NOT g.tgisinternal AND g.tgenabled<>'D' AND (g.tgtype::int & 4)<>0) AS user_trigger
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE c.relkind IN ('r','p') AND n.nspname NOT IN ('pg_catalog','information_schema')
AND n.nspname NOT LIKE 'pg_toast%' AND n.nspname NOT LIKE 'pg_temp_%'
ORDER BY 1,2
"""
COLS="""
SELECT a.attname AS name,format_type(a.atttypid,a.atttypmod) AS typ,
a.attnotnull AS not_null,a.attidentity::text AS identity,a.attgenerated::text AS generated,
pg_get_expr(d.adbin,d.adrelid) AS default_value
FROM pg_attribute a LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum
WHERE a.attrelid=$1::text::regclass AND a.attnum>0 AND NOT a.attisdropped ORDER BY a.attnum
"""
CONSTRAINTS="""
SELECT conname,contype,pg_get_constraintdef(oid,true) AS definition,convalidated
FROM pg_constraint WHERE conrelid=$1::text::regclass ORDER BY conname
"""
FOREIGN_KEYS="""
SELECT format('%I.%I',cn.nspname,cc.relname) AS child,
       format('%I.%I',pn.nspname,pc.relname) AS parent,
       f.condeferrable AS deferrable
FROM pg_constraint f
JOIN pg_class cc ON cc.oid=f.conrelid JOIN pg_namespace cn ON cn.oid=cc.relnamespace
JOIN pg_class pc ON pc.oid=f.confrelid JOIN pg_namespace pn ON pn.oid=pc.relnamespace
WHERE f.contype='f' ORDER BY 1,2,3
"""
POLICIES="""
SELECT schemaname,tablename,policyname,permissive,roles::text,cmd,qual,with_check
FROM pg_policies WHERE schemaname NOT IN ('pg_catalog','information_schema')
ORDER BY 1,2,3
"""
ACL="""
SELECT CASE WHEN x.grantee=0 THEN 'PUBLIC'
 WHEN x.grantee=(SELECT oid FROM pg_roles WHERE rolname=current_user) THEN '$runtime'
 ELSE pg_get_userbyid(x.grantee) END AS grantee,x.privilege_type,x.is_grantable
FROM pg_class c CROSS JOIN LATERAL aclexplode(coalesce(c.relacl,acldefault(CASE WHEN c.relkind='S' THEN 's'::"char" ELSE 'r'::"char" END,c.relowner))) x
WHERE c.oid=$1::text::regclass ORDER BY 1,2,3
"""
def ident(s):
    return '"'+s.replace('"','""')+'"'

def insertable_columns(columns):
    # pg_attribute.attgenerated has PostgreSQL internal type char, whose
    # wire value can be bytes (including a truthy NUL). SQL casts it to text
    # before deciding whether a column is computed rather than writable.
    names=[ident(c["name"]) for c in columns if c["generated"]==""]
    if not names:raise ValueError("no writable columns in delta table")
    return ",".join(names)

def append_difference(source,target):
    """Return the exact positive multiset delta or reject changed/deleted target rows."""
    s,t=Counter(source),Counter(target)
    if t-s:
        return None
    return s-t

def delta_insert_order(tables,foreign_keys):
    """Order only changed tables by actual immediate FK dependencies.

    Deferred FK edges are checked at commit. Self references are checked by
    one multi-row INSERT statement per table, not row-wise executemany.
    Refuse an unresolved immediate cycle rather than disabling constraints.
    """
    remaining=set(tables)
    prerequisites={t:set() for t in remaining}
    for row in foreign_keys:
        child,parent=row["child"],row["parent"]
        if child in remaining and parent in remaining and child!=parent and not row["deferrable"]:
            prerequisites[child].add(parent)
    result=[]
    while remaining:
        ready=sorted(t for t in remaining if not (prerequisites[t]&remaining))
        if not ready:raise ValueError("immediate foreign key dependency cycle")
        result.extend(ready)
        remaining.difference_update(ready)
    return result

async def destination(value):
    u=urlsplit(value)
    if (u.scheme not in {"postgres","postgresql"} or u.hostname!=HOST
        or unquote(u.path.lstrip("/"))!="noetfield" or unquote(u.username or "")!="platform_owner"
        or not u.password or u.port not in (None,5432)
        or parse_qs(u.query).get("sslmode")!=["verify-full"]):
        raise ValueError("target scope")
    return await asyncpg.connect(host=HOST,port=5432,database="noetfield",user="platform_owner",
        password=unquote(u.password),ssl=ssl.create_default_context(),timeout=20,command_timeout=40)

async def sequences(db):
    result={}
    for r in await db.fetch("SELECT schemaname,sequencename FROM pg_sequences WHERE schemaname NOT IN ('pg_catalog','information_schema') ORDER BY 1,2"):
        q=ident(r["schemaname"])+"."+ident(r["sequencename"])
        result[q]=tuple(await db.fetchrow("SELECT last_value,is_called FROM "+q))
    return result

async def fingerprint(db,q):
    # Sort on the server only when needed; Counter preserves duplicate rows.
    rows=await db.fetch("SELECT "+HASH+" AS h FROM ONLY "+q+" t")
    return [r["h"] for r in rows]

async def reconcile(source_dsn,target_dsn):
    phase="connect_source"
    src=await asyncpg.connect(source_dsn,timeout=15,command_timeout=40)
    try:
        phase="connect_target"
        dst=await destination(target_dsn)
        try:
            async with src.transaction(isolation="repeatable_read",readonly=True),dst.transaction(isolation="repeatable_read"):
                phase="session_configuration"
                for db in (src,dst):
                    await db.execute("SET LOCAL TIME ZONE 'UTC'")
                    await db.execute("SET LOCAL search_path TO pg_catalog,public")
                    if int(await db.fetchval("SHOW server_version_num"))//10000!=18:
                        raise ValueError("major mismatch")
                    if int(await db.fetchval("SELECT pg_database_size(current_database())"))>160*1024*1024:
                        raise ValueError("database size exceeds boundary")
                if not await dst.fetchval("SELECT pg_try_advisory_xact_lock(349786)"):
                    raise ValueError("destination busy")
                phase="table_catalog"
                s,d=await src.fetch(TABLES),await dst.fetch(TABLES)
                if not s or len(s)>500 or [tuple(r) for r in s]!=[tuple(r) for r in d]:
                    raise ValueError("table identity mismatch")
                if not any(r["schema"]=="noetfield" and r["name"]=="public_intakes" for r in s):
                    raise ValueError("platform identity missing")
                ext=[]
                for db in (src,dst):
                    ext.append({r["extname"]:r["extversion"] for r in await db.fetch("SELECT extname,extversion FROM pg_extension")})
                required={"pgcrypto","uuid-ossp","vector"}
                if not required.issubset(ext[0]) or not required.issubset(ext[1]):
                    raise ValueError("extensions missing")
                phase="policies_sequences"
                policies_match=[tuple(r) for r in await src.fetch(POLICIES)]==[tuple(r) for r in await dst.fetch(POLICIES)]
                sequence_source,sequence_target=await sequences(src),await sequences(dst)
                seq_diff=sum(sequence_source.get(k)!=sequence_target.get(k) for k in set(sequence_source)|set(sequence_target))
                changed=[]; blockers=[]; acl_diffs=0; acl_details=[]; total=0; missing_total=0; cursor_update=None
                source_fingerprints={}
                for r in s:
                    q=r["qualified"]
                    phase="column_constraint_comparison"
                    sc,dc=await src.fetch(COLS,q),await dst.fetch(COLS,q)
                    if [tuple(x) for x in sc]!=[tuple(x) for x in dc] or [tuple(x) for x in await src.fetch(CONSTRAINTS,q)]!=[tuple(x) for x in await dst.fetch(CONSTRAINTS,q)]:
                        blockers.append({"table":q,"reason":"schema_mismatch"})
                    phase="acl_comparison"
                    source_acl=[tuple(x) for x in await src.fetch(ACL,q)]
                    target_acl=[tuple(x) for x in await dst.fetch(ACL,q)]
                    if source_acl!=target_acl:
                        acl_diffs+=1
                        acl_details.append({"table":q,"source_only":[list(x) for x in sorted(set(source_acl)-set(target_acl))],"destination_only":[list(x) for x in sorted(set(target_acl)-set(source_acl))]})
                    phase="privilege_check"
                    privileges=await dst.fetchval("SELECT (SELECT bool_and(has_table_privilege(current_user,$1,p)) FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) p) AND has_schema_privilege(current_user,$2,'USAGE')",q,r["schema"])
                    if not privileges: blockers.append({"table":q,"reason":"runtime_privileges"})
                    phase="row_fingerprint"
                    a,b=await fingerprint(src,q),await fingerprint(dst,q)
                    total+=len(a)+len(b)
                    if total>MAX_ROWS:raise ValueError("row boundary exceeded")
                    source_fingerprints[q]=Counter(a)
                    if Counter(a)==Counter(b):continue
                    delta=append_difference(a,b)
                    if delta is None:
                        if r["schema"]=="noetfield" and r["name"]=="corp_outreach_reply_cursor" and len(a)==len(b)==1 and r["pk"] and not r["user_trigger"]:
                            phase="cursor_read"
                            sa=await src.fetchrow("SELECT mailbox_hash,uidvalidity,last_uid,updated_at FROM "+q)
                            da=await dst.fetchrow("SELECT mailbox_hash,uidvalidity,last_uid,updated_at FROM "+q)
                            if sa["mailbox_hash"]==da["mailbox_hash"] and sa["uidvalidity"]==da["uidvalidity"] and sa["last_uid"]>=da["last_uid"] and sa["updated_at"]>=da["updated_at"]:
                                cursor_update=(q,sa,da)
                                continue
                        blockers.append({"table":q,"reason":"modified_or_deleted_or_target_only_rows","source_rows":len(a),"target_rows":len(b)});continue
                    if not r["pk"] or r["user_trigger"]: blockers.append({"table":q,"reason":"no_primary_key_or_enabled_user_trigger"});continue
                    missing_total+=sum(delta.values())
                    if missing_total>MAX_CHANGED:raise ValueError("delta exceeds boundary")
                    changed.append((q,sc,delta))
                # No ACL changes or sequence writes here: independent cutover checks remain.
                phase="extension_probe"
                probe_sql="""SELECT encode(digest('cf349','sha256'),'hex'),uuid_generate_v5('00000000-0000-0000-0000-000000000000'::uuid,'cf349')::text,('[1,2,3]'::vector <-> '[1,2,3]'::vector)::text"""
                # Extension objects can be installed in the source application schema.
                # Use an explicit, identical search path for the capability checks.
                for db in (src,dst):await db.execute("SET LOCAL search_path TO pg_catalog,noetfield,public")
                probe_match=tuple(await src.fetchrow(probe_sql))==tuple(await dst.fetchrow(probe_sql))
                for db in (src,dst):await db.execute("SET LOCAL search_path TO pg_catalog,public")
                result={"schema":"noetfield.platform.incremental-reconciliation.v1","tables":len(s),
                    "source_rows":sum(sum(v.values()) for v in source_fingerprints.values()),
                    "append_rows_detected":missing_total,"changed_tables":[{"table":q,"rows":sum(delta.values())} for q,_,delta in changed],
                    "blockers":blockers,"acl_differing_tables":acl_diffs,"policies_match":policies_match,
                    "sequence_differences":seq_diff,"required_extensions_match":all(ext[0][x]==ext[1][x] for x in required),"extension_versions":[{x:v[x] for x in sorted(required)} for v in ext],"extension_capability_probe_match":probe_match,"acl_differences":acl_details,"cursor_updates":0,
                    "source_writes":0,"inserted_rows":0,"cutover":False,"source_writer_fenced":False}
                if blockers or not policies_match or not probe_match:
                    return result
                # Defer only constraints that are already declared deferrable. All
                # other native constraints remain enforced; an error rolls back all rows.
                phase="defer_constraints"
                await dst.execute("SET CONSTRAINTS ALL DEFERRED")
                phase="foreign_key_order"
                source_fk=await src.fetch(FOREIGN_KEYS)
                target_fk=await dst.fetch(FOREIGN_KEYS)
                if [tuple(x) for x in source_fk]!=[tuple(x) for x in target_fk]:
                    raise ValueError("foreign key catalog mismatch")
                by_table={q:(columns,delta) for q,columns,delta in changed}
                insertion_order=delta_insert_order(by_table,source_fk)
                result["delta_insert_order"]=insertion_order
                written_bytes=0
                for q in insertion_order:
                    columns,delta=by_table[q]
                    cols=insertable_columns(columns)
                    phase="delta_read"
                    payload=await src.fetch("SELECT to_jsonb(t)::text AS row FROM ONLY "+q+" t WHERE "+HASH+"=ANY($1::text[])",list(delta))
                    if len(payload)!=sum(delta.values()):raise ValueError("delta identity mismatch")
                    values=[x["row"] for x in payload]
                    written_bytes+=sum(len(v.encode()) for v in values)
                    if written_bytes>MAX_BYTES:raise ValueError("delta payload bound")
                    statement="INSERT INTO "+q+" ("+cols+") OVERRIDING SYSTEM VALUE SELECT "+cols+" FROM jsonb_populate_recordset(NULL::"+q+",$1::jsonb)"
                    phase="delta_insert"
                    # Build one JSON array from source JSON objects without
                    # round-tripping numeric or timestamp data through Python.
                    batch="["+(",".join(values))+"]"
                    if len(batch.encode())>MAX_BYTES:raise ValueError("delta batch bound")
                    await dst.execute(statement,batch)
                if cursor_update:
                    q,sa,da=cursor_update
                    phase="cursor_cas"
                    status=await dst.execute("UPDATE "+q+" SET last_uid=$1,updated_at=$2 WHERE mailbox_hash=$3 AND uidvalidity=$4 AND last_uid=$5 AND updated_at=$6",sa["last_uid"],sa["updated_at"],da["mailbox_hash"],da["uidvalidity"],da["last_uid"],da["updated_at"])
                    if status!="UPDATE 1":raise ValueError("cursor compare and swap failed")
                    result["cursor_updates"]=1
                phase="post_sync_verify"
                for q,expected in source_fingerprints.items():
                    if Counter(await fingerprint(dst,q))!=expected:raise ValueError("post-sync fingerprint mismatch")
                result["inserted_rows"]=missing_total
                result["all_table_row_fingerprints_match"]=True
                # Returning from transaction scope commits atomically.
                return result
        except asyncpg.PostgresError as exc:
            # SQLSTATE and a bounded numeric parser position are diagnostic metadata,
            # not query text, credentials, or row contents.
            position=str(getattr(exc,"position","") or "")
            state=str(getattr(exc,"sqlstate","") or "")
            print("PLATFORM_INCREMENTAL_SQL_ERROR phase="+phase+" state="+(state if len(state)==5 and state.isalnum() else "unknown")+" position="+(position if position.isdigit() and len(position)<=6 else "unknown"),flush=True)
            raise
        finally:await dst.close()
    finally:await src.close()
