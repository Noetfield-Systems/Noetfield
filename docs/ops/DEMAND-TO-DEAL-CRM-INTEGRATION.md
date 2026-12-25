# DEMAND TO DEAL → Native Noetfield Corporate CRM

**Status:** Integration code and tests are on the default branch. Production linkage is not considered commissioned until the paired secrets, named owner, internal notification route and live end-to-end acceptance test are confirmed.

**Operating procedure:** the DTD repository's `PRODUCTION-COMMISSIONING-PACK.md` is the cross-system source of truth for environment setup, secret pairing, Calendly, test sequencing and launch acceptance. Never store secret values in this document or in Git.

## 1. System ownership

- Website and durable inquiry intake: Cloudflare Pages + D1 in `Noetfield-Systems/DEMAND-TO-DEAL`.
- Canonical accounts, contacts and opportunities: native Noetfield Corporate CRM in `noetfield.corp_crm_*`.
- Deployment control plane and sanitized release receipts: Founder OS.
- No parallel CRM is created in DTD or Founder OS.

DTD D1 preserves the submitted inquiry and downstream delivery status. Noetfield owns the canonical corporate account, person, deal and sales timeline. Every accepted event carries a stable UUID used for idempotency.

## 2. Inbound endpoint

`POST https://platform.noetfield.com/api/corporate-crm/integrations/demand-to-deal/webhook`

The endpoint is deliberately not protected by the browser operator cookie; it is a machine-to-machine route that requires a timestamped HMAC signature. It does not bypass or weaken the operator authentication used by human CRM routes.

### DTD Cloudflare Pages configuration

| Variable / secret | Value |
|---|---|
| `LEADS_WEBHOOK` | Exact endpoint above |
| `LEADS_WEBHOOK_SECRET` | High-entropy shared secret, 32+ characters |
| `CRM_STAGE_WEBHOOK_SECRET` | Separate high-entropy shared secret for CRM → DTD callbacks |

### Noetfield platform environment

| Variable / secret | Value |
|---|---|
| `DEMAND_TO_DEAL_WEBHOOK_SECRET` | Same value as DTD `LEADS_WEBHOOK_SECRET` |
| `DEMAND_TO_DEAL_STAGE_WEBHOOK_SECRET` | Same value as DTD `CRM_STAGE_WEBHOOK_SECRET` |
| `DEMAND_TO_DEAL_PUBLIC_ORIGIN` | `https://demand-to-deal.pages.dev` until the approved custom domain is attached |
| `DEMAND_TO_DEAL_CRM_OWNER` | Named accountable CRM owner; current code default is `Noetfield Revenue` |

Generate the two high-entropy secrets independently and set each pair to the same value on the two services. Never place values in source files, GitHub workflow YAML, browser code, documentation, release receipts or chat. Use the hosting platform's encrypted secret manager.

## 3. Signature and payload validation

The event schema is `demand-to-deal.crm-event`, version `1.1.0`.

The receiver verifies:
- exact raw JSON body HMAC-SHA256 over `<x-dtd-timestamp>.<raw-body>`;
- five-minute timestamp window;
- `x-dtd-event=lead.created` and `x-dtd-version=1.1.0`;
- signature, stable event ID and idempotency key all match the lead UUID;
- supported lead type, required company/contact fields and valid email;
- inquiry-response consent is true and marketing consent is false;
- callback URL matches the configured DTD origin exactly;
- initial stage corresponds to the request type.

The receiver rejects stale signatures, unsupported schema, altered payloads, invalid callback URLs and conflicting reuse of an event ID.

## 4. CRM records and conservative initial stage

Within a Postgres transaction, the adapter:
1. Acquires an advisory lock for the stable DTD Lead ID.
2. Checks the unique DTD event ledger and payload hash.
3. Creates or resolves the corporate account.
4. Creates or resolves the contact with `consent_marketing=false`.
5. Creates one native deal with source channel `demand-to-deal`, currency CAD, estimated value zero, and a human review next action.
6. Writes the DTD event → account/person/deal mapping.

Initial native CRM stage is always `NEW`. An inquiry is not automatically classified as QUALIFYING, SIGNED or PAID.

| DTD request | Native CRM offer | Initial native stage |
|---|---|---|
| `discovery_call` | `revenue_growth_consultation` | `NEW` |
| `diagnostic_request` | `revenue_system_diagnostic` | `NEW` |

No payment, contract signature, customer message or marketing subscription is created by this integration.

## 5. Idempotency and recovery

- Event ID and idempotency key are the same stable DTD Lead UUID.
- No duplicate account/person/deal event is created for a duplicate identical payload.
- Reuse of the same ID with a different body hash returns a conflict.
- DTD retries transient transport errors and retryable HTTP statuses up to three attempts.
- DTD keeps the D1 inquiry even if the native CRM destination is unavailable.
- Protected replay is available at the DTD `POST /api/webhook/replay` endpoint; it skips records already marked delivered.
- A durable queue, autonomous dead-letter processor and scheduled alerting are not claimed by this adapter. The receiver should be monitored and failures should be replayed through the approved operator procedure.

## 6. Internal notification behavior

After the CRM transaction is committed, the adapter attempts an internal operations email only if existing Noetfield intake email notifications and Resend configuration are enabled.

Expected settings:
- `intake_email_notify_enabled=true`
- `resend_api_key`
- `intake_email_from`
- `intake_email_to` or the canonical operations inbox

The notification uses the DTD event ID as the Resend idempotency key. It identifies company, contact, request type, native deal ID and the required human next action. No email is sent to the submitting contact, and no marketing consent is created. A provider-accepted notification means the email API accepted the request; it is not proof that a human read it.

## 7. CRM → DTD stage callback

When an operator updates a deal in the native CRM, the integration attempts a signed callback to:

`POST https://demand-to-deal.pages.dev/api/crm/stage`

The callback uses the shared stage secret, HMAC-SHA256, current timestamp, event ID and previous-stage check. DTD records the updated stage and stage history. Supported mappings are intentionally conservative:

| Native CRM stage | DTD stage |
|---|---|
| NEW | `new_inquiry` |
| QUALIFYING | `triage` |
| SCOPE_SENT | `diagnostic_proposed` or `build_proposed` based on offer |
| SIGNED | `diagnostic_won`, `build_won` or `operating_partnership` based on offer |
| RETAINED | `operating_partnership` |
| LOST | `closed_lost` |
| DISCOVERY / NEGOTIATING / IN_DELIVERY / DELIVERED | No automatic equivalent; no stage is inferred |

Failed callbacks do not roll back the canonical CRM change. A subsequent operator stage action can retry synchronization; callback status remains visible in the integration ledger.

## 8. Private Revenue Intelligence view

The existing authenticated Corporate CRM interface includes a DEMAND TO DEAL source panel backed by:

`GET /api/corporate-crm/integrations/demand-to-deal/summary?days=90`

Allowed windows: 7, 30, 90, 180 and 365 days. The endpoint requires the normal Connect Desk operator session and returns aggregate-only metrics:
- accepted website inquiries, unique accounts/contacts and native deals;
- deal counts and zero/approved estimate values by CRM stage and offer;
- internal notification states;
- stage callback delivery states.

It includes no contact names, emails or other customer PII. It explicitly distinguishes inquiries and estimated pipeline from verified revenue. Paid status is never inferred from this source summary; verified cash remains the existing signed payment ledger.

## 9. Production acceptance checklist

- [ ] Merge the Noetfield code and run Platform CI.
- [ ] Deploy the updated Platform API to the real production runtime.
- [ ] Configure both shared secret pairs in their respective secret managers.
- [ ] Configure the CRM owner and confirm the service identity.
- [ ] Verify internal operations mail configuration and recipient.
- [ ] Submit a synthetic DTD growth-call lead and a synthetic Diagnostic lead.
- [ ] Confirm each creates exactly one native account/person/deal with stage NEW and zero estimated value.
- [ ] Replay each event and verify no duplicate CRM records or duplicate notifications.
- [ ] Update one deal stage and verify the signed DTD callback and stage-history readback.
- [ ] Simulate a receiver outage, replay one failed DTD event, and verify idempotency.
- [ ] Confirm the private dashboard counts the event without showing PII.
- [ ] Remove synthetic test records after verification.
- [ ] Record an auditable production acceptance receipt.

**Do not call the integration live until the deployed Platform API, matching secrets, named owner, internal notification and round-trip test all pass.**
