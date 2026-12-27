# WWW intake integrity / synthetic acceptance (source review)

This candidate is not deployed. It preserves the existing D1 CRM write authority for real inquiries and removes the ambiguous legacy datastore fallback. A durable receipt requires exact D1 provenance, matching request ID, a real record/readback, and payload hash across idempotent replays. Existing historical lead receipts without a payload hash are intentionally not granted replay authorization.

Synthetic acceptance is a separate receipt-only table in the same D1 database, not a new service or CRM. The known E2E, probe and Connect fixture identities are allowlisted, no raw contact/message fields enter the fixture table, and all synthetic notifications are skipped. A synthetic receipt must never count as a business lead, delivery, payment, or customer acceptance. At most 32 distinct E2E/Connect writes and 256 probe-cron writes per UTC day may enter the table (the existing every-15-minute scheduled probe has its own quota); exact replay does not reserve a slot. Receipt status is scoped to a 30-day replay/readback window. Expired rows are removed only from the synthetic receipt table on a subsequent new valid fixture write; business account/contact/deal/activity records are never touched. No historical business-table cleanup is authorized by this change.

## Commissioning order (owner approval required; no release included)

1. Verify the actual current D1 owner, schema backup and existing Worker release authority. Apply additive migration `0002_www_synthetic_receipts.sql` to the exact existing D1 as a separately authorized migration; no alternative database.
2. Release the matching CRM Worker and verify /health advertises `www_fixture_receipt_contract: isolated-v1`. If the table is absent the marker is null and all synthetic writes fail closed.
3. Release the matching WWW source via the canonical guarded workflow. The changed E2E verifier refuses to POST even with --force unless the isolated fixture contract is available, then verifies exact provenance, same payload replay, independent D1 status, changed payload 409 and unchanged original replay. It verifies zero notification sends. Do not run acceptance before both sources and schema are mapped to the current deployed version.
4. Legacy Connect/cron verification still has old Platform/Postgres preconditions. The Worker accepts its known synthetic identity into the separate table; update the owner's legacy verifier preflight to the canonical D1 target in a later explicitly approved release. Do not call the existing live workflow merely to test this candidate.

This is source and offline test evidence only; the live D1 migration, deployment, synthetic receipt and real customer intake remain unverified.
