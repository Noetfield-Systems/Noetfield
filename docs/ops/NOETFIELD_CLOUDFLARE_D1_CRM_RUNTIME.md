# DEMAND TO DEAL — Cloudflare-only CRM runtime

**Infrastructure rule:** Cloudflare is the only infrastructure and runtime provider for this CRM. GitHub is source control and CI/CD only. No Railway, Supabase or external database is used.

**Status:** the Worker, D1 migration, dashboard and deployment workflow are in the feature branch. Production-connected status is withheld until CI, Cloudflare deployment, Access configuration and signed end-to-end acceptance pass.

## 1. Single database, multiple bindings

The existing DTD D1 database is the only database:

- Database name: `demand-to-deal-leads`
- Existing Pages binding: `LEADS_DB`
- CRM Worker binding: `CRM_DB`
- Cloudflare account: `0d0b967b77e2e5535455d39ff3dae72c`

Both bindings point to the exact same D1 database ID. The deployment workflow retrieves that ID from Cloudflare by the exact database name. It refuses to create a new database or proceed if the match is missing or ambiguous.

### Canonical data ownership

| Data | Canonical storage |
|---|---|
| DTD leads and form submissions | `leads` in D1 |
| Attribution, booking and rate-limit history | Existing D1 tables |
| DTD pipeline and signed callback history | `lead_stage_history` and `crm_webhook_events` in D1 |
| Corporate accounts | `corp_crm_accounts` in the same D1 |
| Corporate contacts | `corp_crm_people` in the same D1 |
| Commercial opportunities | `corp_crm_deals` in the same D1 |
| Append-only CRM activities | `corp_crm_activities` in the same D1 |
| DTD ↔ CRM idempotency and integration state | `corp_crm_dtd_events` in the same D1 |

This is one CRM and one source of truth. There is no Supabase/Postgres mirror and no separate CRM database.

## 2. Cloudflare Worker and host boundaries

Worker name: `noetfield-dtd-crm`

### Private operator console

- URL: `https://crm.noetfield.com/`
- Serves the CRM dashboard and administrative API.
- Must be protected by a Cloudflare Access Self-hosted application with an explicit Allow policy for approved operators.
- The Worker independently validates the Access JWT signature using Cloudflare JWKS, issuer, audience, expiration, and the authenticated `@noetfield.com` identity.
- Missing Access issuer/audience returns 503; missing or invalid JWT returns 401.
- Administrative routes: `GET /api/summary`, `GET /api/deals`, `POST /api/deals/{id}/stage`, `POST /api/deals/{id}/sync-stage`, `POST /api/notifications/{lead_id}/retry`.

### HMAC-only machine ingress

- URL: `POST https://crm-ingest.noetfield.com/api/corporate-crm/integrations/demand-to-deal/webhook`
- The ingress hostname exposes only `/health` and the single HMAC-protected webhook route.
- No dashboard, summary, contacts, deals or operator API is exposed on this hostname.
- Do not place Cloudflare Access in front of this machine-to-machine hostname.

Cloudflare Custom Domains create the DNS records and certificates when the Worker is deployed. The Access application and policy are a separate one-time Zero Trust setup.

## 3. D1 schema and migration

Base schema remains in DTD `schema.sql`, so normal Founder OS Pages releases create/read back the same CRM tables. The Worker repository also includes an idempotent D1 migration:

`cloudflare/noetfield-dtd-crm-worker/migrations/0001_corporate_crm.sql`

The migration adds the native `corp_crm_*` tables, indexes and terminal-disposition triggers. The Noetfield Worker deployment applies it to the existing D1 database before deploying the Worker. It is safe to run again.

### Inbound event rules

1. Validate exact raw-body HMAC-SHA256 and a five-minute timestamp window.
2. Validate event schema/version, headers, event UUID/idempotency key, callback URL, consent and attribution shape.
3. Confirm the source lead already exists in DTD's `leads` table and its name, company, email and request type match the signed event.
4. Use one D1 `batch()` to resolve/create Account and Contact, create/upsert the Deal, append an Activity and write the event ledger.
5. Create the Deal in native stage `NEW`, CAD currency and zero estimated value.
6. Leave marketing consent false. Do not create a contract, payment, customer email or verified-revenue event.

The event ledger stores the stable DTD lead UUID and SHA-256 payload hash. An identical replay returns the same canonical IDs and does not duplicate the records. Reuse of the UUID with a different payload hash is rejected. The activity table has a unique external event ID to prevent duplicate intake notes.

### Terminal-disposition protection

The D1 migration includes triggers for terminal relationship decisions. A terminal decision moves an eligible non-customer deal to `LOST`, and a later attempt to reopen the relationship is rejected unless an explicit founder reversal mechanism is used. Existing accepted customer commitments are not cancelled by this rule.

## 4. CRM dashboard and data exposure

The dashboard uses the Worker and D1 binding:
- Summary shows inquiries, accounts, contacts, deals, stage/offer mix, notification status and callback delivery status.
- The deal register includes company and commercial fields only; it deliberately excludes contact email and phone.
- Contact PII is used only server-side for the internal operations notification retry.
- The UI and every administrative endpoint require a valid Cloudflare Access identity.
- Estimated pipeline is labelled as estimated. Revenue and cash are never inferred from inquiries or estimates.

No customer email, marketing message or payment action is created by intake.

## 5. Signed CRM → DTD stage callbacks

After a human updates a deal stage, the Worker sends a signed callback to:

`POST https://demand-to-deal.pages.dev/api/crm/stage`

The callback uses the existing DTD stage secret, exact raw-body HMAC-SHA256 and a deterministic event UUID. Successful callbacks update D1 `leads.pipeline_stage` and `lead_stage_history`.

Only explicit mappings are sent:
- `QUALIFYING` → `triage`
- `SCOPE_SENT` → `diagnostic_proposed` or `build_proposed`, based on offer
- `SIGNED` → the matching won state, based on offer
- `RETAINED` → `operating_partnership`
- `LOST` → `closed_lost`

The internal `NEW` stage is not mapped back to `new_inquiry`; the original `diagnostic_requested` or `discovery_requested` DTD stage must not be erased. Discovery/negotiation/delivery stages without an exact DTD equivalent are not inferred. Failed callbacks remain visible and can be retried.

## 6. GitHub Actions and deployment configuration

Validation workflow: `.github/workflows/deploy-noetfield-dtd-crm-worker.yml`.
Production deployment: Founder OS workflow `.github/workflows/demand-to-deal-crm-cloudflare-release.yml` in `Noetfield-Systems/sina_founder_os`.

The validation job runs:
- Worker and dashboard JavaScript syntax checks;
- Node tests for HMAC, idempotency, D1 batch writes, source-lead matching, Access JWT and host isolation;
- a local SQLite run of the D1 migration;
- table/index/trigger checks, terminal-disposition behaviour and migration idempotency.

The deploy job:
1. uses the existing Cloudflare API token;
2. resolves the existing D1 database ID by the exact name `demand-to-deal-leads`;
3. applies the D1 migration to that database;
4. deploys the Worker with `CRM_DB` bound to the same database ID;
5. provisions matching HMAC secret pairs on the Worker and DTD Pages;
6. sets Pages `LEADS_WEBHOOK` to the isolated ingest endpoint;
7. checks `https://crm-ingest.noetfield.com/health` for `database=cloudflare-d1`.

### GitHub repository secrets in `Noetfield-Systems/Noetfield`

- `CLOUDFLARE_API_TOKEN`
- `RESEND_API_KEY` (optional)

### GitHub repository variables

- `CF_ACCESS_TEAM_DOMAIN`
- `CF_ACCESS_AUD_TAG`
- `DEMAND_TO_DEAL_CRM_OWNER` (set the real accountable owner)
- `DEMAND_TO_DEAL_RESEND_FROM` (verified sender, optional)
- `DEMAND_TO_DEAL_RESEND_TO` (monitored inbox, optional)

The workflow generates matching HMAC pairs without exposing values:
- Worker `DEMAND_TO_DEAL_WEBHOOK_SECRET` = DTD Pages `LEADS_WEBHOOK_SECRET`
- Worker `DEMAND_TO_DEAL_STAGE_WEBHOOK_SECRET` = DTD Pages `CRM_STAGE_WEBHOOK_SECRET`

If all four already exist, the workflow preserves them. If any are missing, it generates a fresh pair and provisions both sides. Pages environment changes are activated by the next DTD Pages release; after Worker deployment, trigger the Founder OS DTD Cloudflare release workflow to publish the Pages changes.

## 7. One-time Cloudflare Access setup

In Cloudflare Zero Trust:
1. Create a Self-hosted application for `crm.noetfield.com` only.
2. Create an Allow policy restricted to the approved Noetfield operator group/identities; use a narrow group rather than the entire email domain where possible.
3. Set the team domain in GitHub variable `CF_ACCESS_TEAM_DOMAIN`.
4. Set the exact app audience tag in `CF_ACCESS_AUD_TAG`.
5. Test anonymous rejection, approved operator login, wrong-audience rejection and rejection of an identity outside the approved Noetfield domain.
6. Leave `crm-ingest.noetfield.com` outside Access. It authenticates with the shared HMAC pair.

## 8. Notifications

Resend is optional and internal-only. It remains disabled until all are set:
- GitHub secret `RESEND_API_KEY`;
- GitHub variable `DEMAND_TO_DEAL_RESEND_FROM` with a sender verified in Resend;
- GitHub variable `DEMAND_TO_DEAL_RESEND_TO` with a monitored operations inbox.

Provider acceptance is not proof of human acknowledgement. No customer auto-ack or marketing email is sent.

## 9. Production acceptance checklist

Do not call the CRM production-connected until all pass:
- [ ] DTD `schema.sql` creates and reads back all five `corp_crm_*` tables in the existing D1 database.
- [ ] Worker migration 0001 and its idempotency/terminal-trigger tests pass.
- [ ] Worker deploy succeeds with `CRM_DB` bound to the exact same D1 ID as Pages `LEADS_DB`.
- [ ] `crm-ingest.noetfield.com/health` reports `database=cloudflare-d1`.
- [ ] Cloudflare Access protects `crm.noetfield.com`; anonymous and wrong-audience requests fail.
- [ ] DTD Pages uses the matching HMAC pair and a new Pages release is complete.
- [ ] One signed synthetic event creates exactly one Account, Contact, Deal, Activity and event mapping in D1.
- [ ] Replaying the exact event returns the same IDs without duplicate records; a changed payload hash is rejected.
- [ ] A human stage update produces a signed DTD callback and a D1 stage-history entry.
- [ ] Notifications report `provider_accepted` only if the verified sender and monitored recipient are configured.
- [ ] Synthetic records are removed and a sanitized acceptance receipt is stored in Founder OS.

Deployment is not end-to-end acceptance. The CRM remains closed until Access and the HMAC round-trip are proven.

## 10. Rollback

- DTD Pages and D1 continue to accept and retain inquiries if the CRM Worker is unavailable; failed downstream delivery can be replayed after recovery.
- Disable the Worker custom domains/routes if the private console must be withdrawn.
- Do not create or switch to a second database as a rollback shortcut.
- Rotate both HMAC pairs together if compromise is suspected.
- Do not drop CRM tables or D1 records during Worker rollback. The migration is additive.
