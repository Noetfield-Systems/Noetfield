# DEMAND TO DEAL → Native Noetfield Corporate CRM

**Status:** The Cloudflare Worker + Supabase CRM path is implemented on a review branch. Production linkage is not considered commissioned until the paired secrets, Cloudflare Access policy, verified notification sender/owner and live end-to-end acceptance test are confirmed.

**Operating procedure:** the DTD repository's `PRODUCTION-COMMISSIONING-PACK.md` is the cross-system source of truth for environment setup, secret pairing, Calendly, test sequencing and launch acceptance. Never store secret values in this document or in Git.

## 1. System ownership

| Capability | System of record |
|---|---|
| Public website and lead forms | Cloudflare Pages project `demand-to-deal` |
| Durable inbound form record and form-stage history | Cloudflare D1 binding `LEADS_DB` |
| Canonical organizations, contacts, deals and activities | Supabase Postgres project `tkgpapowwplupyekpivy`, schema `noetfield` |
| CRM application/API edge | Cloudflare Worker `noetfield-dtd-crm` |
| Deployment and release evidence | GitHub Actions + Founder OS release receipt |

No parallel CRM is created. DTD D1 is the intake/outbox ledger; the existing `noetfield.corp_crm_*` model is the canonical corporate CRM. The Worker writes to that same model using narrowly-scoped Postgres RPCs.

## 2. Two-host security boundary

### Private operator console
- URL: `https://crm.noetfield.com/`
- Cloudflare Access application: self-hosted application for this exact hostname.
- Worker verifies the Access JWT signature using Cloudflare's published JWKS, issuer, audience, expiry, authenticated email and the `@noetfield.com` domain.
- Static assets and every admin API require successful JWT validation. Missing Access configuration fails closed.
- APIs: `GET /api/summary`, `GET /api/deals`, `POST /api/deals/{id}/stage`, `POST /api/deals/{id}/sync-stage`, `POST /api/notifications/{lead_id}/retry`.
- Public page metadata is `noindex,nofollow`; it is not a substitute for Cloudflare Access.

### Public machine-to-machine ingestion
- URL: `POST https://crm-ingest.noetfield.com/api/corporate-crm/integrations/demand-to-deal/webhook`
- This hostname exposes only `/health` and the single HMAC-protected ingestion route. It does not serve dashboard files or administrative APIs.
- It validates exact raw-body HMAC-SHA256, timestamp within five minutes, event/version headers, stable UUID/idempotency key, body hash, event type, consent and callback URL.
- The two hostnames map to the same Worker but have separate route policies in the Worker. A request to the ingestion path on the private hostname is rejected.

Cloudflare Custom Domains create the DNS records and certificates for attached hostnames when deployed. A separate Access application and allow policy must be configured for `crm.noetfield.com`; no Access login or policy is fabricated by the repository deployment.

## 3. Supabase Postgres data path

Migration: `infrastructure/supabase/migrations/0021_demand_to_deal_cloudflare_runtime.sql`

The additive migration creates or reuses:
- `noetfield.corp_crm_accounts`
- `noetfield.corp_crm_people`
- `noetfield.corp_crm_deals`
- `noetfield.corp_crm_activities`
- `noetfield.corp_crm_dtd_events`

It preserves the existing terminal-disposition triggers. It revokes direct table access for `PUBLIC`, `anon` and `authenticated` only on the five CRM relations touched by this integration; it does not change the permissions of unrelated Noetfield tables.

The Worker has one Supabase `service_role` key. It calls specific `SECURITY DEFINER` RPCs; all of these RPCs are revoked from public and authenticated roles and granted only to `service_role`.

### Inbound record rules

1. Verify HMAC and the event envelope in the Cloudflare Worker.
2. Revalidate the event schema, lead identity, consent and callback URL in Postgres.
3. Acquire an advisory transaction lock for the stable DTD lead UUID.
4. Resolve/create one corporate Account and Contact.
5. Create one Deal with native stage `NEW`, CAD currency, zero estimated value, and human review as the next action.
6. Store the payload hash and event-to-record mapping in the idempotency ledger.

A duplicate identical delivery returns existing IDs. Reuse of the same ID with a different payload hash is rejected. Marketing consent remains false; no customer email, contract, payment, or revenue event is created by lead intake.

## 4. CRM → DTD Stage callback

A human stage change in the private console is written to canonical Postgres using optimistic revision control. Supported, unambiguous mappings are then sent to:

`POST https://demand-to-deal.pages.dev/api/crm/stage`

The callback is signed with HMAC-SHA256 and contains a deterministic event ID. Delivery status is recorded in the DTD event ledger. Unmapped native stages (for example, generic discovery or delivery states) are not inferred as a booking or a sale. Failed callbacks can be retried using the private console's sync action.

## 5. Notifications

The Worker sends only an internal operations notice via Resend, and only when all three are configured:
- `RESEND_API_KEY` secret;
- `RESEND_FROM` verified sender variable;
- `RESEND_TO` operations recipient variable.

The current code has `RESEND_FROM` intentionally blank until a verified sender is approved; `RESEND_TO` is `operations@noetfield.com`. Until a valid sender is set, notification state remains `not_configured`. Resend provider acceptance is not proof that a person read the email. No customer auto-ack or marketing is sent.

## 6. Revenue Intelligence

The private console reads aggregate and redacted views from Supabase:
- inquiry/account/contact/deal counts;
- native stage and offer mix;
- estimated pipeline by stage, explicitly labelled estimated;
- notification and callback health states.

The deals list intentionally excludes contact email and phone. Contact PII is returned only by the dedicated internal-notification retry RPC, and only the service-role Worker can execute that function. Revenue and paid-cash evidence are not inferred from lead counts or estimate values; existing financial evidence remains authoritative.

## 7. GitHub Actions and required configuration

Workflow: `.github/workflows/deploy-noetfield-dtd-crm-worker.yml`

The validation path runs:
- Worker JavaScript syntax checks and Node tests;
- migration 0021 against a clean PostgreSQL 16 service;
- checks that the DTD tables/RPCs exist;
- checks that `anon` and `authenticated` cannot directly access CRM relations or execute private RPCs;
- a second migration application to verify idempotency.

The main-branch deployment path then:
1. applies the canonical ordered Supabase migrations using `NOETFIELD_SUPABASE_DATABASE_URL`;
2. verifies the Supabase health RPC using the service-role key;
3. deploys the Worker using Wrangler;
4. preserves existing matching HMAC key pairs, or generates new 256-bit values and writes each pair to both sides;
5. sets DTD Pages `LEADS_WEBHOOK` to the isolated ingest hostname;
6. checks the public ingest health endpoint.

GitHub repository secrets:
- `CLOUDFLARE_API_TOKEN`
- `NOETFIELD_SUPABASE_DATABASE_URL`
- `NOETFIELD_SUPABASE_SERVICE_ROLE_KEY`
- `RESEND_API_KEY` (optional)

GitHub repository variables:
- `CF_ACCESS_TEAM_DOMAIN`
- `CF_ACCESS_AUD_TAG`

The workflow generates these matched secret pairs without exposing their values in logs:
- Worker `DEMAND_TO_DEAL_WEBHOOK_SECRET` = Pages `LEADS_WEBHOOK_SECRET`
- Worker `DEMAND_TO_DEAL_STAGE_WEBHOOK_SECRET` = Pages `CRM_STAGE_WEBHOOK_SECRET`

The Pages secrets take effect on the next DTD Pages deployment. After the Worker workflow completes, trigger the Founder OS DTD Cloudflare release workflow to apply the new Pages configuration.

## 8. One-time Cloudflare Access setup

In Cloudflare Zero Trust:
1. Create a Self-hosted Access application for `crm.noetfield.com` only.
2. Create an Allow policy for the approved Noetfield operator identity/group (email domain alone should not be the only control if a narrower operator group is available).
3. Copy the Access team domain into GitHub variable `CF_ACCESS_TEAM_DOMAIN`.
4. Copy the exact application AUD tag into `CF_ACCESS_AUD_TAG`.
5. Test that no Access token receives 401, an authorized `@noetfield.com` identity can read the console, and a valid token for a different audience or email domain is rejected.
6. Do not put Access in front of `crm-ingest.noetfield.com`; that host is authenticated by HMAC, not browser login.

## 9. Production commissioning acceptance

Do not label the CRM production-connected until all are true:
- [ ] GitHub deployment secrets and Access variables are configured.
- [ ] Migration 0021 and migration idempotency test pass.
- [ ] Cloudflare Worker deployment succeeds and `crm-ingest.noetfield.com/health` returns Supabase-backed health.
- [ ] Cloudflare Access application is set up and protects `crm.noetfield.com`.
- [ ] DTD Pages secret pair is provisioned and a new Pages release applies it.
- [ ] A signed synthetic event creates exactly one native Account, Contact, Deal and event mapping.
- [ ] Replaying the same event returns the same IDs and does not duplicate records.
- [ ] A native stage update produces a signed DTD callback and appears in D1 stage history.
- [ ] Notification is either provider-accepted or honestly shown as not configured; no customer email is sent.
- [ ] Test data is removed and a sanitized release/acceptance receipt is recorded.

**Deployment is not the same as end-to-end acceptance.** The CRM UI stays closed until Cloudflare Access is configured, and the DTD webhook remains disconnected until a successful Pages release uses the matching secret pair.
