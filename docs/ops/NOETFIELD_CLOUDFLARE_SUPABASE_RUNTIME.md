# Noetfield DEMAND TO DEAL CRM — Cloudflare + GitHub + Supabase

Architecture: Cloudflare Pages + D1 → Cloudflare Worker → Supabase Postgres.
Railway dependency for this DTD CRM path: none.

Status: implementation and CI workflow are in the feature branch. Production commissioning is not complete until repository secrets, Supabase migration, Worker deployment, Cloudflare Access and a signed end-to-end acceptance test all pass.

## 1. Scope and ownership

| Component | Responsibility |
|---|---|
| Cloudflare Pages project demand-to-deal | Public marketing website and lead forms |
| Cloudflare D1, LEADS_DB | Durable website inquiry and stage-history ledger |
| Cloudflare Worker noetfield-dtd-crm | CRM API edge and operator dashboard |
| Supabase Postgres project tkgpapowwplupyekpivy | Canonical Noetfield Corporate CRM |
| GitHub Actions | Ordered migrations, Worker deployment and secret provisioning |
| Cloudflare Access | Private operator identity gate |

The existing Noetfield corporate CRM tables remain canonical. This is not a second CRM.

## 2. Hostnames

Private operator console:
- https://crm.noetfield.com/
- Protected by a Cloudflare Access Self-hosted application.
- The Worker independently validates the Access JWT signature, issuer, audience, expiration and Noetfield email identity.
- The dashboard and every administrative API fail closed without a valid Access identity.

Public machine-to-machine ingestion:
- POST https://crm-ingest.noetfield.com/api/corporate-crm/integrations/demand-to-deal/webhook
- HMAC-SHA256 over the exact raw body and timestamp, five-minute replay window.
- Only this single webhook route and the basic health endpoint are exposed on the ingest hostname.
- Do not put Access in front of the ingest hostname.

Cloudflare Worker Custom Domains create DNS records and certificates for attached hostnames on deployment. The Access application itself must be created in Cloudflare Zero Trust.

## 3. Supabase schema and data protection

Migration 0021: infrastructure/supabase/migrations/0021_demand_to_deal_cloudflare_runtime.sql

The migration creates or reuses these canonical relations:
- noetfield.corp_crm_accounts
- noetfield.corp_crm_people
- noetfield.corp_crm_deals
- noetfield.corp_crm_activities
- noetfield.corp_crm_dtd_events

It preserves the terminal-disposition triggers. Direct table access is revoked for PUBLIC, anon and authenticated on these five CRM relations only. It does not revoke access to unrelated Noetfield tables.

The Cloudflare Worker uses the Supabase service_role key only server-side and calls specific SECURITY DEFINER RPCs. Each RPC is revoked from public/authenticated roles and granted only to service_role.

A new inquiry creates or resolves one corporate Account and Contact and one Deal. Initial native stage is NEW, estimated value is zero, currency CAD and the next action requires human review. Marketing consent remains false. No customer email, contract, payment or verified revenue is inferred from a form submission.

Duplicate identical events return the original record IDs. Reusing an event UUID with a different payload hash is rejected.

## 4. GitHub Actions configuration

Workflow: .github/workflows/deploy-noetfield-dtd-crm-worker.yml

Required GitHub repository secrets in Noetfield-Systems/Noetfield:
- CLOUDFLARE_API_TOKEN
- NOETFIELD_SUPABASE_DATABASE_URL
- NOETFIELD_SUPABASE_SERVICE_ROLE_KEY
- RESEND_API_KEY (optional)

Required GitHub repository variables:
- CF_ACCESS_TEAM_DOMAIN
- CF_ACCESS_AUD_TAG

The CI path:
1. Checks Worker syntax and JavaScript tests.
2. Runs migration 0021 against a clean PostgreSQL 16 service.
3. Verifies CRM tables, table access restrictions and RPC grants.
4. Applies migration 0021 a second time to verify idempotency.

The deployment path:
1. Applies the canonical ordered Supabase migration set.
2. Verifies the Supabase health RPC using service_role.
3. Deploys Worker noetfield-dtd-crm.
4. Preserves existing matching HMAC pairs, or generates fresh 256-bit values and writes both pairs atomically:
   - Worker DEMAND_TO_DEAL_WEBHOOK_SECRET equals Pages LEADS_WEBHOOK_SECRET.
   - Worker DEMAND_TO_DEAL_STAGE_WEBHOOK_SECRET equals Pages CRM_STAGE_WEBHOOK_SECRET.
5. Sets Pages LEADS_WEBHOOK to the isolated ingest endpoint.
6. Checks crm-ingest.noetfield.com/health.

Pages secrets are consumed by the next Pages deployment. After the Worker workflow succeeds, trigger the Founder OS DTD Cloudflare release workflow so the DTD Pages Functions use the new secret pair.

## 5. Cloudflare Access setup

In Cloudflare Zero Trust:
1. Create a Self-hosted Access application for crm.noetfield.com only.
2. Create an Allow policy for the approved Noetfield operator group/identities. Prefer a narrow operator group rather than the entire email domain.
3. Set CF_ACCESS_TEAM_DOMAIN in GitHub repository variables.
4. Set the exact application AUD tag in CF_ACCESS_AUD_TAG.
5. Verify anonymous requests are blocked and an authorized operator can sign in.
6. Verify a wrong audience or non-Noetfield identity is rejected.

The Worker independently validates the Access JWT as defence in depth. The code does not create or guess the Access application or policy.

## 6. Internal email notifications

Resend notifications are internal-only and remain disabled until:
- RESEND_API_KEY is configured;
- RESEND_FROM is set to a sender/domain verified in Resend;
- RESEND_TO is the monitored operations inbox.

The current Wrangler configuration leaves RESEND_FROM blank. Until a verified sender is approved, notification status is not_configured. No customer auto-ack or marketing email is sent.

## 7. Live acceptance checklist

Do not call the CRM production-connected until all pass:
- [ ] GitHub secrets and Access variables configured.
- [ ] Migration 0021 and its idempotency test pass.
- [ ] Worker deploy succeeds.
- [ ] crm-ingest.noetfield.com/health confirms Supabase-backed health.
- [ ] Cloudflare Access is configured and crm.noetfield.com requires approved login.
- [ ] DTD Pages secret pair is applied by a new Pages deployment.
- [ ] One synthetic signed event creates exactly one Account, Contact, Deal and event mapping.
- [ ] Replay returns the same IDs with no duplicate Deal.
- [ ] Stage update produces a signed DTD callback and D1 stage-history entry.
- [ ] Internal notification is provider-accepted or honestly shows not_configured.
- [ ] Synthetic CRM records are removed and a sanitized receipt is recorded.

Deployment is not end-to-end acceptance. The private UI remains closed until Access is configured, and the DTD webhook remains disconnected until the Pages release uses the matching HMAC pair.

## 8. Rollback

- DTD Pages and D1 continue to accept and retain inquiry records if CRM ingestion is unavailable; failed deliveries can be replayed when the Worker is restored.
- Disable the Worker custom domain or deployment if the CRM console must be withdrawn.
- Do not delete the Supabase project or CRM tables as a rollback action.
- Rotate both HMAC pairs together if compromise is suspected.
- Keep migration 0021 additive; do not drop canonical records when reverting Worker code.
