"""Bounded source-owned PostgreSQL snapshot, authorized by an exact private CI run."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import struct
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

import asyncpg
import httpx
import jwt
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.background import BackgroundTask

ISSUER = "https://token.actions.githubusercontent.com"
AUDIENCE = "urn:noetfield:platform:postgres-migration:v1"
REPO = "Noetfield-Systems/sina_founder_os"
WORKFLOW = REPO + "/.github/workflows/platform-private-postgres-snapshot.yml@refs/heads/main"
PROJECT = "94ade24c-9b24-4d8d-a443-9ddc5bf6ef54"
ENVIRONMENT = "54692a27-7882-4210-a012-d1260f8340a2"
SERVICE = "b5a1e953-a22d-4dc4-9d1c-3b549d3b4e6a"
MAX_BYTES = 64 * 1024 * 1024
router = APIRouter()
_lock = asyncio.Lock()
_used: set[str] = set()

TABLES_SQL = """
SELECT n.nspname AS schema, c.relname AS name,
       format('%I.%I',n.nspname,c.relname) AS qualified
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE c.relkind IN ('r','p') AND n.nspname NOT IN ('pg_catalog','information_schema')
  AND n.nspname NOT LIKE 'pg_toast%' AND n.nspname NOT LIKE 'pg_temp_%'
ORDER BY n.nspname,c.relname
"""


def configuration(env: Any = os.environ, now: float | None = None) -> dict[str, Any] | None:
    now = time.time() if now is None else now
    sha = env.get("PLATFORM_MIGRATION_WORKFLOW_SHA", "")
    run = env.get("PLATFORM_MIGRATION_RUN_ID", "")
    try:
        until = int(env.get("PLATFORM_MIGRATION_UNTIL", "0"))
    except ValueError:
        return None
    if (
        env.get("RAILWAY_PROJECT_ID") != PROJECT
        or env.get("RAILWAY_ENVIRONMENT_ID") != ENVIRONMENT
        or env.get("RAILWAY_SERVICE_ID") != SERVICE
        or not re.fullmatch(r"[0-9a-f]{40}", sha)
        or not re.fullmatch(r"[0-9]{1,24}", run)
        or not now < until <= now + 7200
    ):
        return None
    return {"sha": sha, "run": run, "until": until}


def verify_claims(claims: dict[str, Any], config: dict[str, Any], now: float) -> str:
    if not (
        claims.get("repository") == REPO
        and str(claims.get("repository_id")) == "1449180560"
        and claims.get("repository_owner") == "Noetfield-Systems"
        and str(claims.get("repository_owner_id")) == "299319023"
        and claims.get("repository_visibility") == "private"
        and claims.get("ref") == "refs/heads/main"
        and claims.get("workflow_ref") == WORKFLOW
        and claims.get("sha") == config["sha"]
        and claims.get("workflow_sha") == config["sha"]
        and str(claims.get("run_id")) == config["run"]
        and claims.get("event_name") in {"push", "workflow_dispatch"}
        and type(claims.get("iat")) is int
        and type(claims.get("exp")) is int
        and type(claims.get("nbf")) is int
        and now - 600 <= claims["iat"] <= now + 30
        and now < claims["exp"]
        and claims["nbf"] <= now + 30
        and claims["exp"] - claims["iat"] <= 600
        and now < config["until"]
        and isinstance(claims.get("jti"), str)
        and 1 <= len(claims["jti"]) <= 250
    ):
        raise ValueError("workflow identity invalid")
    return claims["jti"]


async def authenticate(bearer: str, config: dict[str, Any]) -> str:
    if not bearer.startswith("Bearer ") or not 100 <= len(bearer) <= 14000:
        raise ValueError("authorization required")
    token = bearer[7:]
    header = jwt.get_unverified_header(token)
    kid = header.get("kid")
    if header.get("alg") != "RS256" or not isinstance(kid, str) or not 1 <= len(kid) <= 250:
        raise ValueError("invalid header")
    async with httpx.AsyncClient(timeout=8, follow_redirects=False) as client:
        response = await client.get(ISSUER + "/.well-known/jwks")
        response.raise_for_status()
        if len(response.content) > 1000000:
            raise ValueError("keys too large")
        keys = response.json()["keys"]
    matches = [
        k for k in keys
        if k.get("kid") == kid and k.get("kty") == "RSA"
        and k.get("alg", "RS256") == "RS256" and k.get("use", "sig") == "sig"
    ]
    if len(matches) != 1:
        raise ValueError("signing key mismatch")
    key = jwt.PyJWK.from_dict(matches[0], algorithm="RS256").key
    claims = jwt.decode(
        token, key, algorithms=["RS256"], audience=AUDIENCE, issuer=ISSUER,
        options={"require": ["exp", "iat", "nbf", "iss", "aud", "sub", "jti"]}, leeway=30,
    )
    return verify_claims(claims, config, time.time())


def database_connection(value: str) -> tuple[str, dict[str, str]]:
    dsn = value.replace("postgresql+asyncpg://", "postgresql://", 1)
    u = urlsplit(dsn)
    if (
        u.scheme not in {"postgres", "postgresql"}
        or not u.hostname
        or not u.hostname.endswith(".railway.internal")
        or not u.username or not u.password or not u.path.strip("/")
    ):
        raise ValueError("source database scope mismatch")
    query = parse_qs(u.query)
    if set(query) - {"sslmode", "connect_timeout", "application_name"}:
        raise ValueError("unsupported database options")
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "PGHOST": u.hostname,
        "PGPORT": str(u.port or 5432),
        "PGDATABASE": unquote(u.path.lstrip("/")),
        "PGUSER": unquote(u.username),
        "PGPASSWORD": unquote(u.password),
        "PGSSLMODE": query.get("sslmode", ["prefer"])[0],
        "PGCONNECT_TIMEOUT": "10",
    }
    return dsn, env


async def capture(archive: Path) -> dict[str, Any]:
    dsn, env = database_connection(os.environ["DATABASE_URL"])
    db = await asyncpg.connect(dsn, timeout=10, command_timeout=25)
    try:
        async with db.transaction(isolation="repeatable_read", readonly=True):
            version = int(await db.fetchval("SHOW server_version_num"))
            if version // 10000 != 18:
                raise ValueError("unexpected PostgreSQL major")
            size = int(await db.fetchval("SELECT pg_database_size(current_database())"))
            if size > 160 * 1024 * 1024:
                raise ValueError("source exceeds bounded capture")
            snapshot = await db.fetchval("SELECT pg_export_snapshot()")
            if not re.fullmatch(r"[A-Fa-f0-9-]{1,100}", snapshot):
                raise ValueError("invalid snapshot")
            tables = []
            for r in await db.fetch(TABLES_SQL):
                count = await db.fetchval("SELECT count(*) FROM ONLY " + r["qualified"])
                tables.append({"schema": r["schema"], "name": r["name"], "rows": int(count)})
            if not any(r["schema"] == "noetfield" and r["name"] == "public_intakes" for r in tables):
                raise ValueError("original platform schema not observed")
            proc = await asyncio.create_subprocess_exec(
                "/usr/bin/pg_dump", "--format=custom", "--no-password",
                "--lock-wait-timeout=5s", "--snapshot=" + snapshot, "--file=" + str(archive),
                env=env, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                await asyncio.wait_for(proc.wait(), 85)
            except BaseException:
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()
                raise
            if proc.returncode != 0 or not archive.is_file():
                raise ValueError("native snapshot failed")
    finally:
        await db.close()
    n = archive.stat().st_size
    if not 0 < n <= MAX_BYTES:
        raise ValueError("snapshot size invalid")
    with archive.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    return {
        "schema": "noetfield.platform.postgres-snapshot.v1",
        "source_project": PROJECT, "source_environment": ENVIRONMENT,
        "source_service": SERVICE, "server_version": version,
        "database_bytes": size, "archive_bytes": n, "sha256": digest,
        "tables": tables,
    }


@router.post("/api/internal/migration/postgres-snapshot", include_in_schema=False)
async def export_snapshot(request: Request) -> Any:
    headers = {"Cache-Control": "no-store, private", "X-Content-Type-Options": "nosniff"}
    config = configuration()
    if config is None:
        return JSONResponse({"error": "not found"}, status_code=404, headers=headers)
    try:
        jti = await authenticate(request.headers.get("Authorization", ""), config)
    except Exception:
        return JSONResponse({"error": "unauthorized"}, status_code=401, headers=headers)
    if _lock.locked() or jti in _used or len(_used) >= 8:
        return JSONResponse({"error": "snapshot unavailable"}, status_code=409, headers=headers)
    async with _lock:
        if jti in _used:
            return JSONResponse({"error": "replay"}, status_code=409, headers=headers)
        _used.add(jti)
        temp = tempfile.TemporaryDirectory(prefix="nf-platform-migration-")
        archive = Path(temp.name) / "platform.dump"
        try:
            manifest = await asyncio.wait_for(capture(archive), 120)
            encoded = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
            if len(encoded) > 1024 * 1024:
                raise ValueError("manifest too large")
        except BaseException as exc:
            temp.cleanup()
            if isinstance(exc, asyncio.CancelledError):
                raise
            return JSONResponse({"error": "capture unavailable"}, status_code=503, headers=headers)

        def stream():
            yield struct.pack(">I", len(encoded))
            yield encoded
            with archive.open("rb") as f:
                while chunk := f.read(256 * 1024):
                    yield chunk

        return StreamingResponse(
            stream(), media_type="application/octet-stream", headers=headers,
            background=BackgroundTask(temp.cleanup),
        )
