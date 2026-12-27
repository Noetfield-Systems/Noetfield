# Noetfield Corporate CRM — Operational v1

**Purpose:** A dedicated buyer and commercial relationship workspace for Noetfield Systems Inc., separate from the Web3-investor/builder contact database in Fieldwork.

**Access:** [Internal CRM](https://platform.noetfield.com/api/corporate-crm/app) on the existing Platform API. Access requires the existing authenticated Connect Desk operator session or server-side admin key. The HTML shell is non-indexable and contains no records. Source and financial data are fetched only from authenticated endpoints. The browser cookie is HttpOnly, Secure, SameSite=Strict, and session writes require an origin check and CSRF token. Seven-day persistent login is **opt-in**.

**DO NOT TOUCH** the founder-approved homepage V5 / PR #388 or copy Fieldwork's Web3 audience into Noetfield CRM. This implementation lives under the existing `platform.noetfield.com` runtime and PostgreSQL schema, not on `www.noetfield.com`.

## Domain model and commercial focus

| Record | Purpose | Source of truth | Action |
|---|---|---|---|
| Corporate account | Buyer, operator, asset originator, referral/delivery/capital partner, advisor | Dedicated `noetfield.corp_crm_accounts` table | Account profile and qualified owner |
| Corporate contact | Named stakeholder at a corporate account | `noetfield.corp_crm_people` | Contact role, source reference, marketing consent **false by default** |
| Corporate deal | Owned company opportunity in RWA, AI Sales OS, operations, asset administration or commercial partnership | `noetfield.corp_crm_deals` | Next action, deadline, offer, estimated value, stage, revision |
| Engagement evidence | Calls, sent outreach, replies, meetings, accepted scope, referrals and accepted delivery | `noetfield.corp_crm_activities` | Report external outcomes only with evidence URLs |
| Inbound request | Original customer submission | Existing `noetfield.public_intakes` | Import once by `INT-` source; never overwrite source or copy unrelated venture |
| Commercial contract | Scope approval, paid checkout, delivery acceptance | Existing `qualification_json.commercial_ops` and `noetfield.commercial_payment_evidence` | Existing six-stage state machine, no parallel billing |
| Actual money | Signed *live* Stripe paid Checkout bound to accepted scope and exact product | Existing verified Stripe ledger | Show paid Checkout evidence; do **not** conflate with forecast or settled cash |

**UI workspace:** Pipeline, Organizations, Contacts and Partners. Filterable deals, ownership, due follow-ups, deal detail, source-backed activity, directly recorded accepted scope, payment reconciliation, and delivery. The account and contact tables deliberately do not share Fieldwork person IDs, leads or outreach metrics.

## How first leads enter

- Noetfield Capital Intake on `www.noetfield.com/real-world-capital/` with `form_id=nfCapitalIntake` → RWA scope candidate.
- Noetfield Connect `form_id=nfConnectWizard`, `initiative=noetfield` and `category=business` → generic corporate operations lead; **do not automatically label it an AI Sales OS sale.**
- Noetfield Connect `category=partnership` → corporate partnership prospect.
- Explicit operator import by real persisted `INT-` for a verified corporate source.
- Manual research/prospects can be entered as accounts/deals. They are **not** represented as inbound customers or paid conversions.

Other venture `initiative` values and synthetic/E2E records are excluded from inbound import. Auto-import is source-ID idempotent and does not send a message, create a contract or take a payment.

## Customer-to-revenue sequence

1. **Lead and qualification:** account, contact, owner, offer classification and next follow-up. An operator can manually add a corporate prospect before receiving an inbound intake.
2. **Scope:** for an RWA sprint or AI Sales OS pilot, link the deal to a real Noetfield intake and call **Open commercial case**. Record an actual accepted written SOW reference and HTTPS acceptance evidence.
3. **Payment:** only at `SCOPE_ACCEPTED` does the CRM display the approved product-specific Stripe Payment Link. RWA technical sprint is US$950 with US$475 agreed deposit; AI Sales OS pilot is CAD $750. The URL is for operator use after a real accepted scope, not automatic billing.
4. **Reconciliation:** once Stripe sends a **verified signed live paid Checkout event**, link its real `cs_live_...` session through the protected CRM action. The backend checks the right account/payment link, exact amount/currency, source intake, scope evidence, payer identity/authorization and reversal flags.
5. **Delivery:** start a real RWA Clinic or Company OS workpacket via the existing product/runtime. Mark delivery accepted only with actual deliverable and customer acceptance evidence; the CRM does not falsely claim an automatic RWA Clinic execution.
6. **Growth:** record follow-ups, additional requests, referrals and retention work using accountable owners and evidence-backed activity logs.

## API endpoints (private Platform service)

- `GET /api/corporate-crm/app` — private-capable, noindex interface shell (contains no customer data)
- `GET /api/corporate-crm/board` — accounts, people, deals, next actions, global KPI/verified paid Checkout data (requires operator session)
- `POST /api/corporate-crm/accounts` — upsert/de-duplicate corporate organization
- `POST /api/corporate-crm/people` — create company contact with explicit marketing-consent state
- `POST /api/corporate-crm/deals` — record a corporate deal; intake-linked account/contacts must match the canonical source
- `POST /api/corporate-crm/import-intake` — explicitly import eligible source once
- `GET /api/corporate-crm/deals/{id}` — deal, timeline and commercial status
- `PATCH /api/corporate-crm/deals/{id}` — revision-checked stage, owner, dates, scope and forecast changes
- `POST /api/corporate-crm/deals/{id}/activities` — record reported or evidenced activity
- `POST /api/corporate-crm/deals/{id}/commercial` — operate real case via canonical accepted scope and payment ledger

## Separately retained

**Fieldwork:** Web3 community, investors, token/quest ecosystem, contributor/contact research and introductions for independent ventures. No automatic CRM merge, no copied private person records and no rewritten venture identity.

**Noetfield Corporate CRM:** Canadian SMEs, enterprise buyers, private-credit originators, asset sponsors, consultants, integrations and paying corporate clients. Reporting distinguishes operator-entered *estimated pipeline* from genuinely verified Stripe Checkout evidence.

**RWA Clinic:** existing 9+1 readiness and scoped project delivery platform. Corporate CRM is the commercial front-end, not a duplicate asset scoring or tokenization system.

## Operational safeguards and verification

- Real company PII stays in protected API and corporate tables. Never include contacts in public website, JavaScript HTML shell or Fieldwork exports.
- No client or partner message is automatically sent by CRM creation or stage updates.
- Intake records from E2E probes, other ventures or mismatched source organizations cannot become corporate paid leads.
- No automatic customer permission, financing approval, securities offering or invoice is inferred from an intake or portal.
- Paid totals are **global verified Checkout receipts**, independent of UI filters or limit, and never include reversed funds; not settlement/bank revenue.
- Admin session and CSRF guard apply to record modification.
- New partner introductions must be sourced, recorded and legally agreed before compensation.
- A failed read of the database produces an error, not fake empty successes.


## Production database bootstrap

The connected Railway Platform API service sets `NOETFIELD_CORPORATE_CRM_BOOTSTRAP_ENABLED=1` with `skipDeploys` until this code is merged. On application startup, the server initializes the dedicated `corp_crm_*` tables in the existing Postgres namespace and reads back counts. Only non-identifying totals are logged as `noetfield_corporate_crm_schema=READY`. Errors emit `schema=FAILED`, while other Platform APIs remain available.

The separate private `GET /api/corporate-crm/health` endpoint reports `database_ready` and `fieldwork_data_shared=false` to an authenticated operator. A public `/health` 200 is **not** by itself evidence of CRM database readiness.

## Measurable business experiment

Use the existing two bounded commercial offers concurrently:

- **Company OS:** 30 targeted, sourced SME contacts; qualify lead-to-follow-up automation pain and propose CAD $750 scope.
- **RWA:** 30 targeted, sourced asset/private-credit operators; assess ownership/rights/mandate and propose US$950 sprint with the US$475 scope-first deposit.
- Track real sent actions, replies, booked meetings, qualified SOWs, paid Checkout evidence, accepted delivery and second-order work. Never fill these stages with projections or fixtures.

**Release acceptance:** GitHub PR CI PASS; exact commit Railway Platform API deployment SUCCESS; authenticated CRM shell and API load; true DB schema initialization and first real-source import; homepage V5 SHA equal to PR #388 baseline. Live customers, paid orders and outbound messages must be independently evidenced before reporting them.

## Operator login upgrade (November 2026)

The existing Platform service now supports the existing Google/Supabase OAuth identity by opening a trusted www.noetfield.com operator bridge. After verified Google sign-in, the bridge sends a short-lived Supabase access token to its same-window opener at exactly https://platform.noetfield.com via postMessage. The Platform server re-verifies the user via the configured SUPABASE_URL /auth/v1/user endpoint, requires a confirmed email and Google provider identity, checks the explicit NOETFIELD_OPERATOR_GOOGLE_EMAILS allowlist, then issues the existing same-origin, scoped, CSRF-protected HttpOnly session. Neither operator key nor a service-role key is exposed. The Google button is hidden until provider settings and operator allowlist are configured. The original operator key remains available as fallback.

The www callback returns to the operator bridge using a temporary same-tab sessionStorage sentinel (no credentials); the CRM and Opportunity Desk share the same secure operator cookie. Both login fields allow password-manager autofill with autocomplete=current-password. A seven-day session is a cookie issued only after successful authentication, not a permanently saved admin key.

Set NOETFIELD_OPERATOR_GOOGLE_EMAILS to explicitly approved verified Google account emails in the existing Platform API production Railway service; preserve existing SUPABASE_URL, SUPABASE_ANON_KEY, and ADMIN_DASHBOARD_SECRET. Verify the Google identity provider in www deployment matches the Platform API SUPABASE_URL before relying on SSO. Google SSO is only production verified after a real approved Google login and private board readback.

## Commercial operations P0/P1/P2 upgrade — 2026-11-16

All additions are on the existing Platform API, canonical public_intakes and corporate PostgreSQL tables. No duplicate CRM, Fieldwork migration or new billing ledger.

**P0:** `POST /api/corporate-crm/operations/recover-intakes` with `{execute:false,limit:80}` previews source-backed historical imports; `execute:true` imports at most 80 eligible Noetfield RWA/Connect cases per call with canonical INT IDs, duplicate protection and synthetic/cross-venture exclusion. New intakes still auto-import using the existing ingress. No outreach or payments are generated.

**P1:** `GET /api/corporate-crm/operations/plan` reads the existing corporate board and signed Stripe projection to return a documented estimated USD/CAD forecast, all-source paid Checkout totals, stage/source coverage (sampled to 200), prioritized owned next actions and clear payment-reversal or follow-up alerts. Draft sales emails are deterministic copy suggestions with `DRAFT_ONLY_NOT_SENT`, no model/provider or send acknowledgment claim. The private CRM displays this in a dedicated Revenue Intelligence / Priority Work Queue cockpit.

**P2:** The existing Platform runtime starts `CorporateRevenueLoop` only when `CORPORATE_REVENUE_LOOP_ENABLED=1` and CRM bootstrap is enabled. One Vancouver-day cycle is claimed in `noetfield.corp_revenue_cycles` with bounded FAILED retries. It processes up to 80 missing real-source intakes, computes the private priority queue and optionally posts aggregate-only status to the existing private Telegram operations channel. Cycle status is readable through `GET /api/corporate-crm/operations/cycle-status` and an operator may manually request the idempotent `POST /api/corporate-crm/operations/run-cycle` (no double execution). It does not contact customers, book meetings, charge cards or initiate delivery. CI protects the identity boundary, source validation, high-priority reversal logic, no duplicate daily run and no customer sends.

**Activation/runbook:** After GitHub CI and exact Railway deployment pass, set `CORPORATE_REVENUE_LOOP_ENABLED=1` on the existing Platform API Railway service. Check authenticated `cycle-status`, board metrics, and real logs. Do not report recovered leads without `imported` receipt IDs, revenue without Stripe-signed provider evidence, or real agents without provider-specific acknowledgements.

**Remaining commercial expansion:** automated real-world company discovery via Fieldwork with source provenance, provider-backed actual sends/replies and verified booked demos, model-backed personalized drafts, authenticated customer-facing delivery portal, and independent RWA/Company OS workpacket receipts still require connected-provider contracts and separate end-to-end acceptance. The present queue is agent-ready, not a claim those steps already executed.


## Boundary correction — 2026-12-05

This is the **internal company sales/relationship workspace**, not the sellable CRM product, not SINA Gateway, not Founder OS, and not SourceA. Customer engagement portal access is a separate scoped session; the actual tenant CRM product belongs to NOETFIELD-RUNTIME (`sites/company-new/public/app/crm/`, `/v1/crm/*`, company-new D1 identity). No corporate contacts are copied to customer workspaces. Public marketing, customer login, customer tenant workspace, internal operator login and machine execution are different surfaces and must be accepted independently.

Observed incident: Google authorization requested the trailing-slash Noetfield callback at 10:55:53 UTC; the browser returned to SourceA. The existing cross-domain identity contract lists the exact slashless Noetfield callback, and the provider currently uses a shared issuer. The change uses that documented redirect spelling for the two private handoffs, distinct tab-local PKCE storage for each role, and no investor fallback on scoped callback failure. Provider redirect allowlist and actual sign-in must still be verified; do not change the global Site URL or retire existing identities without owner evidence. No auth migration, data transfer, or new service.


## DEMAND TO DEAL — connected B2B venture intake
See [DEMAND-TO-DEAL-CRM-INTEGRATION.md](DEMAND-TO-DEAL-CRM-INTEGRATION.md) for the versioned HMAC contract, event idempotency, native account/contact/deal mapping, notification boundaries, stage callback and private revenue summary. The native CRM remains the system of record; this external intake is a separate B2B source channel and never imports Web3 Fieldwork contacts.

## Meeting lifecycle and outcome event contract — 2026-12-27

Meeting coordination is stored as activity in the existing `noetfield.corp_crm_activities` ledger. No separate meeting database, scheduler, CRM, or approval service is created.

The authenticated operator endpoint remains:

`POST /api/corporate-crm/deals/{deal_id}/activities`

For meeting events, `meeting_event` must use `noetfield.meeting-event.v1` with a stable `meeting_reference`, source system, native `source_event_id`, source status, direction, timezone-aware `occurred_at`, optional/required timezone-aware `scheduled_for`, purpose, and expected output. `MEETING_INVITE_SENT`, `MEETING_BOOKED_REPORTED`, `MEETING_BOOKED_CONFIRMED`, and `MEETING_HELD` require a scheduled time. Booking/invitation events also require purpose and expected output.

The allowed transition path is proposal → clarification → invitation → reported/provider-confirmed booking → held / cancelled / no-show → outcome captured. A held meeting outcome must include factual evidence references, evidence classes, decisions, unresolved issues, commitments, owners, next actions, stop conditions and a controlled commercial-outcome category. A booking is not a held meeting; a held meeting is not a qualified opportunity, partnership, conversion, or revenue.

**Provenance and authorization boundary:**

- EMAIL and LinkedIn messages are `SOURCE_REPORTED`; they can evidence what was proposed or stated, not provider booking or attendance.
- OutboundOS and manual records are `OPERATOR_REPORTED`; they do not establish calendar booking, availability, invitations or attendance.
- A calendar or meeting-platform receipt is only `PROVIDER_CONFIRMED` / `INDEPENDENTLY_VERIFIED` after a trusted server-side provider adapter validates the receipt.
- The public operator request model deliberately has no `provider_receipt_validated` field. A caller cannot self-assert provider confirmation. The internal `activity_create` parameter is reserved for a trusted server-side verifier; no live Google Calendar / Meet adapter is claimed by this PR.
- Event replay uses the unique `external_event_id` on the existing activity ledger. Replaying an identical source event is idempotent; a changed payload or cross-deal replay conflicts.
- Timestamps must be timezone-aware. Conflicting scheduled times raise `MEETING_SCHEDULE_CONFLICT`; a clarification event must be captured before a corrected invitation/booking is accepted.
- The current relationship decision is checked while the deal row is locked. Terminal `ARCHIVE`, `EXCLUDE_PROJECT`, `DO_NOT_REENGAGE`, and `STOP_ADDRESS` decisions block new outbound meeting invitations. Inbound history and existing provider receipts remain recordable.
- This source change and its isolated tests do not run a production schema migration or mutate production CRM records. Runtime adoption requires the existing authorized deployment and authenticated readback path.


## Signed meeting-event source ingress — 2026-12-27

Source adapters ingest through the existing Platform API, without browser/operator cookies:

`POST /api/corporate-crm/integrations/meeting-events/webhook`

The event envelope is `noetfield.meeting-event.ingest` version `1.0.0`; the nested event is the canonical `noetfield.meeting-event.v1`. The receiver accepts only an exact bounded shape and maps it into the existing `corp_crm_activities` ledger through `activity_create`.

### Source-specific secrets

Configure a distinct random secret of at least 32 bytes for each permitted adapter:

- `MEETING_EVENT_WEBHOOK_SECRET_EMAIL`
- `MEETING_EVENT_WEBHOOK_SECRET_LINKEDIN`
- `MEETING_EVENT_WEBHOOK_SECRET_OUTBOUNDOS`
- `MEETING_EVENT_WEBHOOK_SECRET_MANUAL`
- `MEETING_EVENT_WEBHOOK_SECRET_GOOGLE_CALENDAR`
- `MEETING_EVENT_WEBHOOK_SECRET_GOOGLE_MEET`
- `MEETING_EVENT_WEBHOOK_SECRET_OUTLOOK_CALENDAR`
- `MEETING_EVENT_WEBHOOK_SECRET_CALENDLY`
- `MEETING_EVENT_WEBHOOK_SECRET_ZOOM`
- `MEETING_EVENT_WEBHOOK_SECRET_TEAMS`

Do not reuse one global secret across source systems. The signature is HMAC-SHA256 over the exact raw request bytes, prefixed by the 10-digit Unix timestamp and a period. Required headers are `X-Noetfield-Event: meeting.event`, `X-Noetfield-Version: 1.0.0`, `X-Noetfield-Timestamp`, `X-Noetfield-Signature: sha256=<hex>`, `X-Noetfield-Event-Id`, and `Idempotency-Key`. The signature window is five minutes; maximum request body is 32 KiB.

The stable event/idempotency identity is `SOURCE_SYSTEM:source_event_id`. Reusing that ID with an identical event returns an idempotent replay; changed contents or cross-deal reuse are rejected by the native CRM ledger.

**Provider secret custody is a security boundary.** Calendar and meeting-platform secrets must be available only to a trusted server-side adapter that independently validates the native provider receipt before signing. A generic caller cannot set `provider_receipt_validated`; that flag is not in the public request model. Gmail/LinkedIn/OutboundOS source secrets authorize only their declared reported evidence and cannot upgrade it to provider-confirmed/independently verified status.

No source secret is included in Git or exposed to client applications. Production receipt verification remains disabled until the relevant source adapter, secret and authenticated runtime are configured and read back. A personal Google Calendar connection in a ChatGPT client is not a substitute for the Noetfield server-side provider adapter, OAuth credential custody, or the source-specific HMAC secret; those must be provisioned and read back in the service runtime. This source PR adds the receiver and synthetic integration tests; it does not deploy secret values or claim live provider connections.
