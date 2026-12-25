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

# NOETFIELD CLOUD INVENTORY — LOCKED v1

**Status:** LOCKED  
**Date:** 2026-06-26  
**Witnessed:** Phase 6 verify gates green; Phase 8 GEL/API receipt refreshed 2026-06-26

---

## DNS

| Host | Target | Role |
|------|--------|------|
| `www.noetfield.com` | Cloudflare Pages (project `noetfield-www`) | Public www |
| `noetfield.com` | Cloudflare Pages (project `noetfield-www`) apex | Apex redirect/site |
| `platform.noetfield.com` | Railway `9e1kt78m.up.railway.app` | Platform API + Postgres |
| `api.noetfield.com` | Railway `gel-api` | **Live** (2026-06-26) |

---

## Vercel (retired 2026-07-09)

Vercel (team `the-777-foundation`, project `noetfield`) was the prior host for www + apex; it was retired and fully deleted 2026-07-09. Cloudflare Pages (project `noetfield-www`) is now canonical — see `## Cloudflare` below.

---

## Railway

| Project | Services | URL |
|---------|----------|-----|
| `noetfield-platform` | `platform-api`, Postgres | https://platform.noetfield.com |
| `mergepack-api` | SourceA lane (out of scope) | — |

---

## Cloudflare

| Field | Value |
|-------|--------|
| Project | Cloudflare Pages `noetfield-www` |
| Serves | `www.noetfield.com`, `noetfield.com` apex |
| Deploy | `scripts/deploy-www-cloudflare.sh` → builds `www-pages-dist/` via `scripts/build-www-pages-dist.sh`, then `npx wrangler pages deploy` |
| Runbook | `docs/ops/CF_WWW_PROXY_LOCKED_v1.md` |

| Worker | Route | State |
|--------|-------|-------|
| `noetfield-www-proxy` | `www.noetfield.com/*` | Deployed (Vercel retired 2026-07-09; see runbook for current role) |

---

## GitHub repos

| Repo | Visibility | Lane |
|------|------------|------|
| `Noetfield` | Public | www + platform spine |
| `noetfeld-os` | Private | GEL runtime + `api.noetfield.com` port 8001 |
| `noetfield-studio-ide` | Private | Agent IDE port 3005 |
| `SinaaiMonoRepo` | Public | **Legacy** — do not use for live delivery |

---

## Supabase

Not in active Noetfield production path (`SUPABASE_URL=missing_or_local` in ops reports). Optional activation: `docs/ops/UPG_SUPABASE_001_ACTIVATION.md`.

---

## Local-only (never commit)

| Path | Purpose |
|------|---------|
| `~/.noetfield/` | Gate receipts, studio launch log |
| `studio-ide/.noetfield/studio-store.json` | Chat history |
| `studio-ide/macos/Noetfield Studio IDE.app` | Built desktop shell |

---

## Phase 6 verify (2026-06-26)

| Gate | Result |
|------|--------|
| Studio unit | 96 passed |
| Studio E2E | 33 passed |
| GEL pytest | 23 passed |
| www E2E | PASS |
| platform /health | 200 |
| api.noetfield.com | Live on Railway `gel-api`; see Phase 8 receipt |
| `noetfield gate` | PASS |

## Ownership

Detailed lane ownership and anti-duplication rules are locked in `docs/ops/NOETFIELD_OWNERSHIP_SYNC_CHARTER_LOCKED_v1.md`.

**Locked by:** noetfeld-os-cursor-chat


---

## DEMAND TO DEAL CRM — Cloudflare-only lane (2026-12-25)

| Resource | Role | Status |
|---|---|---|
| Cloudflare Pages `demand-to-deal` | Public DTD website, forms and D1-backed intake console | Existing production Pages site; CRM table additions are in the DTD feature branch |
| Cloudflare D1 `demand-to-deal-leads` | One source of truth for leads, attribution, bookings, stage history and `corp_crm_*` entities | Existing D1 database; new corporate CRM tables/migration authored |
| Pages binding `LEADS_DB` | DTD Pages database binding | Existing |
| Worker `noetfield-dtd-crm` binding `CRM_DB` | Same D1 database ID as `LEADS_DB` | Implemented in feature branch; deploy pending |
| Worker hostname `crm.noetfield.com` | Private CRM dashboard/admin API | Awaiting Worker deploy and Cloudflare Access application/policy |
| Worker hostname `crm-ingest.noetfield.com` | HMAC-only inbound lead endpoint | Awaiting Worker deploy |
| Noetfield GitHub Actions | Validate D1 migration, HMAC, Access and Worker tests | Validation workflow active |
| Founder OS GitHub Actions | Deploy Worker, apply D1 migration, provision paired HMAC secrets and publish receipt | Central deployment workflow being commissioned |
| Sina Founder OS | Release DTD Pages/D1 and publish sanitized DTD release receipts | Existing control-plane workflow |

This lane uses Cloudflare as the only infrastructure provider. GitHub is source control/CI/CD. There is no Railway, Supabase, Postgres, D1 clone or parallel CRM in this lane. This does not assert that unrelated Noetfield services have migrated.
