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

## DEMAND TO DEAL CRM — Cloudflare / Supabase plan (2026-12-25)

| Host / resource | Intended role | State |
|---|---|---|
| `crm.noetfield.com` | Private CRM dashboard + admin API, Worker `noetfield-dtd-crm`, Access | Implemented in feature branch; awaiting CI/deploy and Access setup |
| `crm-ingest.noetfield.com` | HMAC-only DTD webhook ingress, same Worker | Implemented in feature branch; awaiting CI/deploy |
| Cloudflare Worker `noetfield-dtd-crm` | Application/API edge, static admin console | Implemented in feature branch; not yet claimed live |
| Supabase project `tkgpapowwplupyekpivy` | Canonical Postgres for DTD's existing native `noetfield.corp_crm_*` tables | Migration 0021 authored; deployment/health check pending |
| Cloudflare Pages project `demand-to-deal` + D1 | Public DTD website, form intake and local event history | Existing site deployed and verified; CRM HMAC secret update requires next Pages release |
| GitHub Actions | Apply migrations, deploy Worker, provision paired secrets and verify runtime | Workflow authored; CI/deploy pending |

This is a dedicated DTD CRM path and **does not use Railway**. The pre-existing `platform.noetfield.com` and `api.noetfield.com` entries above remain separate legacy service lanes, not part of this DTD runtime.
