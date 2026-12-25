<!-- ADVISOR_ARCHITECT_CHECKLIST_STUB (auto-inserted) -->
Advisor / Architect Minimal Checklist (AUTO-STUB)
-----------------------------------------------

- protects: Which founder goal does this protect? (pick one)
- sina_workload: reduces / increases + short rationale
- permission_loop: yes / no + explanation
- sandbox_autonomy: yes / no + where/how (sandbox lane path)
- target_to_blocker: yes / no + mitigation
- canon_version: (string)
- sandbox_evidence: link(s) to sandbox receipt(s)

# UPG-SUPABASE-001 — Noetfield Systems Supabase activation

**Project:** Noetfield Systems · ref `tkgpapowwplupyekpivy` · org `Noetfield-Systems's Org`  
**Dashboard:** https://supabase.com/dashboard/project/tkgpapowwplupyekpivy  
**Trigger:** Supabase inactivity email (2026-06-26) — auto-pause if no activity continues.

## Current state

| Layer | Where it runs today |
|-------|---------------------|
| **www** | Cloudflare Pages (`www.noetfield.com`) — Vercel retired 2026-07-09 |
| **platform API** | Railway `noetfield-platform` / `platform-api` |
| **Postgres (live)** | Railway managed Postgres (`DATABASE_URL=${{Postgres.DATABASE_URL}}`) |
| **Supabase cloud** | **Provisioned but idle** — migrations live in repo only |

Migrations are authored under `infrastructure/supabase/migrations/` (0001–0008) and applied on **Railway** at deploy. The **Supabase project** has not received queries → inactivity warning.

## Priority plan (do in order)

### P0 — Unblock pause (today, ~15 min)

1. Open [Supabase dashboard → Noetfield Systems](https://supabase.com/dashboard/project/tkgpapowwplupyekpivy).
2. **Settings → Database** — copy **Connection string** (URI, pooler port 6543 recommended for Railway).
3. **Settings → API** — copy `URL` + **service_role** key (server-side only).
4. **Noetfield project secrets (main-lane loader):** live keys live in `~/.sourcea-secrets/noetfield.env` — scaffolded from `~/Desktop/SourceA/infra/supabase/noetfield/config.example.env`. SourceA keeps the registry authority, but Noetfield-owned data stays on the `noetfield` Supabase project.

Optional DB password file (migrations):

```bash
cp ~/Desktop/SourceA/infra/supabase/noetfield/config.db.example.env ~/.sourcea-secrets/noetfield-db.env
# paste postgres password → then: ./scripts/supabase_activate_noetfield.sh --all
```

Or load in shell:

```bash
source ~/Desktop/SourceA/infra/scripts/load-supabase-secrets-v1.sh noetfield
```

5. Run:

```bash
./scripts/supabase_activate_noetfield.sh --migrations --heartbeat
```

### P1 — Schema parity (same day)

Apply all migrations to Supabase so cloud DB matches Railway:

| Migration | Purpose |
|-----------|---------|
| 0001 | v3.1 foundation schema |
| 0002 | Phase 3 runtime activation |
| 0003 | Backend core |
| 0004 | Source-of-truth registry |
| 0005 | Public intake + ecosystem |
| 0006–0007 | Trust ledger TLE |
| 0008 | Observability tables |

Verify: script prints `applied` / `skipped` for each file; no errors.

### P2 — Wire platform to Supabase Postgres (recommended, ~30 min)

Point live platform at Supabase for **continuous activity** (best anti-pause):

```bash
./scripts/supabase_activate_noetfield.sh --wire-railway
```

This sets Railway `platform-api` `DATABASE_URL` to `NOETFIELD_SUPABASE_DATABASE_URL` and redeploys. Intake + event store then live on Supabase.

**Rollback:** restore Railway Postgres reference:  
`railway variable set --service platform-api 'DATABASE_URL=${{Postgres.DATABASE_URL}}'`

### P3 — Ongoing heartbeat (automation)

- **Option A (free):** GitHub Action `.github/workflows/supabase-heartbeat.yml` — weekly `SELECT 1` + REST ping (add repo secrets).
- **Option B:** Supabase **Pro** ($25/mo) — no auto-pause; use when pilot revenue justifies.

### P4 — Planned upgrades (from master plan)

| Track | Steps | When |
|-------|-------|------|
| TLE receipt store | MCP plan T08 · migrations 0006–0007 production use | Phase 3 evidence |
| Edge functions | Public webhooks / intake fan-out | After P2 stable |
| pgvector / RAG | Ambient intelligence SOT (future) | Post-pilot |
| Auth + RLS policies | Tenant isolation | First design partner |

Maps to upgrade plan **UPG-0101+** (Phase 3 evidence) and **UPG-0151+** (tenant production).

## What NOT to do

- Do **not** pause/delete the project — 90-day unpause window only.
- Do **not** expose `service_role` key to www or browsers.
- Do **not** merge Supabase into SinaaiRuntime `:8000` (port law).

## Verification

```bash
# After P0–P1
./scripts/supabase_activate_noetfield.sh --heartbeat

# Platform still healthy
PLATFORM_HEALTH_BASE=https://platform.noetfield.com python3 scripts/verify_platform_health.py
python3 scripts/check_noetfield_com_e2e.py
```

## Related docs

- `DEPLOYMENT_ARCHITECTURE.md` — Postgres as system of record
- `docs/INTAKE_BACKUP_RETENTION.md` — `public_intakes` table (0005)
- `UPG-WWW-001` — platform spine (Railway; separate from Supabase ref)


---

## 2026-12-25 architecture update — DEMAND TO DEAL CRM path

The previous status table above describes the historic Noetfield Platform spine. It is not the infrastructure plan for the DEMAND TO DEAL CRM integration.

**DEMAND TO DEAL CRM target:** Cloudflare Workers + GitHub Actions + this Supabase Postgres project. No Railway service or Railway database is used in this specific path.

- Cloudflare Worker: `noetfield-dtd-crm`
- Private hostname: `crm.noetfield.com` (Cloudflare Access + Worker-side JWT verification)
- HMAC ingestion hostname: `crm-ingest.noetfield.com`
- Canonical DB project: `tkgpapowwplupyekpivy`
- Migration: `infrastructure/supabase/migrations/0021_demand_to_deal_cloudflare_runtime.sql`
- Deployment: `.github/workflows/deploy-noetfield-dtd-crm-worker.yml`
- Runbook: `docs/ops/NOETFIELD_CLOUDFLARE_SUPABASE_RUNTIME.md`

**Important boundary:** this migrates/hosts the DEMAND TO DEAL CRM edge path only. It does not silently move the separate legacy FastAPI Platform/GEL services off their existing hosts. Those services require a separate infrastructure decision and migration.

Supabase is now the chosen canonical Postgres target for this DTD CRM path. It is not considered active until the GitHub deployment workflow applies migration 0021 and verifies the service-role health RPC.
