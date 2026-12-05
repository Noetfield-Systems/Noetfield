"""Source migration access contract (no production connection)."""

import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from noetfield_governance.private_migration import (
    ENVIRONMENT,
    PROJECT,
    REPO,
    SERVICE,
    WORKFLOW,
    configuration,
    database_connection,
    router,
    verify_claims,
)


def test_source_exact_scope_and_expiry():
    now = int(time.time())
    sha = "a" * 40
    env = {
        "RAILWAY_PROJECT_ID": PROJECT,
        "RAILWAY_ENVIRONMENT_ID": ENVIRONMENT,
        "RAILWAY_SERVICE_ID": SERVICE,
        "PLATFORM_MIGRATION_WORKFLOW_SHA": sha,
        "PLATFORM_MIGRATION_RUN_ID": "123",
        "PLATFORM_MIGRATION_UNTIL": str(now + 600),
    }
    cfg = configuration(env, now)
    assert cfg == {"sha": sha, "run": "123", "until": now + 600}
    assert configuration({}, now) is None
    assert configuration({**env, "RAILWAY_SERVICE_ID": "other"}, now) is None
    assert configuration({**env, "PLATFORM_MIGRATION_UNTIL": str(now)}, now) is None
    claims = {
        "repository": REPO,
        "repository_id": "1449180560",
        "repository_owner": "Noetfield-Systems",
        "repository_owner_id": "299319023",
        "repository_visibility": "private",
        "ref": "refs/heads/main",
        "workflow_ref": WORKFLOW,
        "sha": sha,
        "workflow_sha": sha,
        "run_id": "123",
        "event_name": "push",
        "iat": now - 10,
        "nbf": now - 10,
        "exp": now + 100,
        "jti": "synthetic",
    }
    assert verify_claims(claims, cfg, now) == "synthetic"
    for field, value in [
        ("repository_id", "different"),
        ("run_id", "456"),
        ("workflow_sha", "b" * 40),
        ("ref", "refs/heads/other"),
        ("event_name", "pull_request"),
        ("exp", now - 1),
    ]:
        with pytest.raises(ValueError):
            verify_claims({**claims, field: value}, cfg, now)


def test_private_database_scope_and_disabled_route(monkeypatch):
    monkeypatch.delenv("PLATFORM_MIGRATION_UNTIL", raising=False)
    app = FastAPI()
    app.include_router(router)
    assert TestClient(app).post("/api/internal/migration/postgres-snapshot").status_code == 404
    dsn, env = database_connection("postgresql+asyncpg://test:fixture@postgres.railway.internal:5432/db")
    assert dsn.startswith("postgresql://")
    assert env["PGHOST"] == "postgres.railway.internal"
    assert env["PGDATABASE"] == "db"
    with pytest.raises(ValueError):
        database_connection("postgresql://test:fixture@example.com/db")
