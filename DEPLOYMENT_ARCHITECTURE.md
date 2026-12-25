# Noetfield Deployment Architecture — FINAL LOCK

## Domain split (mandatory)

| Host | Purpose | Content |
|------|---------|---------|
| **`https://www.noetfield.com`** | Institutional surface | GCIP v4 narrative, Trust Brief, Copilot Readiness, Gate **engagement intake**, legal pages. **No** agent-loop demos, **no** treasury UI, **no** payment product. |
| **`https://platform.noetfield.com`** (preferred) or **`https://console.noetfield.com`** | Technical / pilot surface | FastAPI Golden Edge v3 (`/v3/evaluate`, `/v3/agent-loop`), governance console, event replay, bank pilot dashboards. |
| **`https://api.noetfield.com`** | GEL runtime | noetfeld-os decision API, health/readiness, TLE/runtime evidence. |

### Hard rules

1. Never embed demo runtime widgets on the institutional homepage.
2. Never serve cross-border payment / FX calculator / payment intent UI on `noetfield.com`.
3. CORS and cookies: demo subdomain may use separate cookie namespace from marketing site.
4. Card checkout links on institutional pages include commercial-licensing disclaimer only.

## Static site (institutional)

- **Source:** repository root HTML — gate pages at `/`, `/motors/`, `/investors/`, etc.; enterprise frozen at `/enterprise/`
- **Agent SSOT:** `docs/www/WWW_IMPLEMENTATION_STATUS_v1.md` (canonical: `noetfeld-OS/noetfield-org/WWW_IMPLEMENTATION_STATUS_v1.md`)
- **Deploy:** Cloudflare Pages project `noetfield-www` (via `scripts/deploy-www-cloudflare.sh`) → `www.noetfield.com`
- **Branch:** `main`
- **Runbook:** `docs/ops/CF_WWW_PROXY_LOCKED_v1.md`

## Backend runtime

- **Service:** `noetfield_governance.api:app`
- **Port:** `8001` via `make api-v3` (Golden Edge v3)
- **Persistence:** `RUNTIME_EVENT_STORE=postgres` (required production)
- **Deploy target:** `platform.noetfield.com` (container or VM behind TLS)

### Governance Simulation Interface (only product UI)

Product demo served by the API — **no mock data**, no Next.js product, no developer jargon in UI:

| Route | Purpose |
|-------|---------|
| `GET /console` or `GET /` | Submit intent · decision · audit trail (sales / pilot demo) |
| `POST /v3/evaluate` | Policy decision (backend) |
| `GET /v3/ledger` | Immutable audit log entries |

Local: http://127.0.0.1:8001/console

```bash
docker compose -f infrastructure/docker/docker-compose.yml up -d
make apply-migrations
RUNTIME_EVENT_STORE=postgres make api-v3
```

## PostgreSQL (system of record)

- Migrations: `infrastructure/supabase/migrations/`
- Event store + audit ledger projections
- Replay: `GET /events/replay`
- Integrity: Golden Edge v3 REJECT before forbidden financial actions; immutable audit subscriber on event bus

## Environment

See `.env.example` — `RUNTIME_EVENT_STORE=postgres` is the production default.

## Verification

```bash
python3 scripts/final_semantic_lock_public.py   # after copy changes
python3 scripts/audit_final_system_lock.py    # must exit 0
pytest tests
```

Report: `docs/PRODUCTION_READINESS_REPORT.md`


## DEMAND TO DEAL — Cloudflare-only CRM runtime

The DEMAND TO DEAL CRM is a dedicated Cloudflare lane and must not inherit the legacy hosting decisions of unrelated Noetfield services.

- Public DTD site: Cloudflare Pages project `demand-to-deal`.
- Database: existing Cloudflare D1 `demand-to-deal-leads`, bound as `LEADS_DB` in Pages and `CRM_DB` in the Noetfield Worker.
- Private CRM API/dashboard: Cloudflare Worker `noetfield-dtd-crm` on `crm.noetfield.com`, protected by Cloudflare Access and Worker-side JWT validation.
- Signed server-to-server lead intake: same Worker on `crm-ingest.noetfield.com`, exposing one HMAC-only endpoint.
- Source and validation: Noetfield GitHub. Cloudflare deployment and release receipt: Founder OS GitHub Actions.

**Infrastructure rule for this CRM lane:** Cloudflare only. GitHub is source control/CI/CD, not runtime. No Railway, Supabase, Postgres or separate database is used for DEMAND TO DEAL CRM. Other Noetfield service lanes remain outside this scope.
