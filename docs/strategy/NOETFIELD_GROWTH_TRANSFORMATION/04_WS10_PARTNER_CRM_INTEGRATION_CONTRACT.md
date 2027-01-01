---
agent_tag: noetfield-founder-directed
agent_display: "[FOUNDER-DIRECTED-COMPANY-STRATEGY]"
authored_at: "2026-12-16"
doc_id: ws10-partner-corporate-crm-adapter-contract-v1
classification: internal
status: active-contract
lane: cross-repo-contract
---

# WS-10 Partner Ecosystem — Existing Corporate CRM Integration Contract

**Owner:** Noetfield Company Strategy / WS-10  
**Canonical CRM:** Existing Noetfield Corporate CRM on Platform API  
**No new CRM/table/registry:** This contract maps partner operations into the already-owned Corporate CRM. It does not create a parallel partner database.

## 1. Purpose

Connect the WS-10 Partner Ecosystem & GTM operating model to the existing authenticated Noetfield Corporate CRM. Preserve the separate Investor OS for capital investors, the CRM's separation from Fieldwork's Web3 contacts, and the existing Company OS work-allocation path.

The current CRM already has:
- a private **Partners** view;
- account kinds `referral_partner`, `delivery_partner`, `capital_partner` and `advisor`;
- corporate people and accounts;
- deals with `referrer_account_id`;
- activity types `REFERRAL_PROPOSED`, `REFERRAL_ACCEPTED`, `DELIVERY_ACCEPTED`, meeting, outreach and follow-up records;
- an authenticated private API with evidence URL validation;
- a customer-side commercial state machine and verified customer payment evidence.

Therefore WS-10 must extend and coordinate these records rather than duplicate them.

## 2. Authoritative existing endpoints

Base interface: `https://platform.noetfield.com/api/corporate-crm` (private operator session).

| Action | Existing API | WS-10 use |
|---|---|---|
| Read partner/account board | `GET /board` | View partner accounts and attributed deal pipeline |
| Create/upsert partner organization | `POST /accounts` | Use account kind mapped below |
| Create/upsert partner contact | `POST /people` | Consent false unless explicitly documented |
| Register a customer opportunity | `POST /deals` | Set customer `account_id`, source partner `referrer_account_id`, and `source_channel=PARTNER_REFERRAL` |
| Update opportunity | `PATCH /deals/{id}` | Revision-checked stage/owner/next action |
| Read deal and timeline | `GET /deals/{id}` | Partner attribution + activity evidence |
| Record partner/referral activity | `POST /deals/{id}/activities` | Proposed/accepted referral, call, reply, meeting, delivery and follow-up evidence |
| Scope / payment / delivery for customer contract | `POST /deals/{id}/commercial` | Use existing six-stage customer commercial lifecycle only |

Authentication and write requirements remain those of Corporate CRM: operator session, origin/CSRF protection and server-side validation. Do not expose the API or partner records publicly.

## 3. Canonical partner-to-CRM mapping

| Partner role | Corporate CRM account `kind` | Person role | Engagement deal |
|---|---|---|---|
| GTM / SDR / referral source | `referral_partner` | `GTM Pipeline Partner` / `Sales Development` | `strategic_partnership` or customer offer deal with `referrer_account_id` |
| Channel / distribution partner | `referral_partner` | `Channel / Distribution` | `strategic_partnership`; customer deals reference this account as referrer |
| Implementation / co-delivery | `delivery_partner` | `Implementation / Delivery` | `strategic_partnership` or customer offer deal |
| Product discovery / market researcher | `advisor` | `Product Discovery / Research` | `strategic_partnership` (no dedicated product-discovery offer enum currently exists) |
| Domain expert | `advisor` | Specific domain role | `strategic_partnership` |
| Corporate asset / capital-market operator | `capital_partner` | Institutional / Asset Operations | `strategic_partnership` or financial-workflow customer offer |
| Paying customer / design partner | `buyer` | Buyer / Budget Owner / User | Actual applicable offer such as `engineering_services`, `ai_sales_os_pilot` or `asset_administration` |

**Important separation:** Seed investors, VCs, Family Offices, angels, lead/anchor candidates and securities-introduction discussions remain in the internal `Noetfield-Systems/Investor` repository. Do not classify them as Corporate CRM `capital_partner` records merely because they invest or introduce capital. That CRM kind is for corporate/asset/institutional counterparties in a commercial workflow, not the company's securities financing funnel.

## 4. Opportunity attribution

For a referred customer opportunity:
- `deals.account_id` = the customer/buyer account;
- `deals.person_id` = the buyer stakeholder, when known;
- `deals.referrer_account_id` = the existing Corporate CRM account for the partner who sourced the opportunity;
- `deals.source_channel` = `PARTNER_REFERRAL` (or a more specific bounded source agreed by the CRM owner);
- `deals.offer` = the actual customer offer, not a partner's role;
- `deals.owner`, `next_action`, `next_date` remain mandatory operating controls;
- create `REFERRAL_PROPOSED` when an introduction is proposed and `REFERRAL_ACCEPTED` only after an authorized, evidence-backed introduction is accepted;
- use `source_intake_id` only for an actual canonical `INT-` source. Do not invent intake IDs for manual/LinkedIn introductions.

Never create a customer deal against the partner's own account just because the partner introduced the buyer. Never treat a LinkedIn connection, list entry or proposed introduction as an accepted referral.

## 5. Activity/evidence lifecycle

Use the existing activity enum. Do not invent new database activity values without a code migration and tests.

| Event | Existing activity kind | Evidence rule |
|---|---|---|
| Partner research / note | `NOTE` | Internal source note; not a verified performance result |
| First contact attempt | `CALL_ATTEMPT` | Internal record; does not claim successful contact |
| Message sent | `EMAIL_SENT_REPORTED` | HTTPS evidence URL required; only record after provider send receipt |
| Reply received | `REPLY_REPORTED` | HTTPS source evidence required |
| Meeting booked | `MEETING_BOOKED_REPORTED` | Calendar/provider evidence required |
| Meeting held | `MEETING_HELD` | Evidence URL required |
| Referral proposed | `REFERRAL_PROPOSED` | Record named customer/opportunity ID and source |
| Referral accepted | `REFERRAL_ACCEPTED` | HTTPS evidence URL required |
| Delivery accepted | `DELIVERY_ACCEPTED` | Evidence URL required |
| Follow-up completed | `FOLLOWUP_COMPLETED` | Evidence/notes according to actual action |

The API requires an evidence URL for externally reportable activity types. Use truthful state transitions: draft is not sent; message sent is not replied; meeting proposed is not booked; pipeline is not revenue.

## 6. Compensation boundary

The existing Corporate CRM verifies **customer-side** scope, payments and delivery. It does not currently expose a partner-commission ledger, partner payout endpoint or payout receipt.

Therefore:
- no partner commission or revenue share is auto-calculated or paid by this adapter contract;
- no customer Stripe receipt is a partner payout receipt;
- never store a commission as paid merely because the related customer deal is paid;
- partner terms must be agreed in a separate written engagement record before work;
- calculation needs attributable cleared customer cash or agreed realized gross profit, refunds/credits/taxes/pass-through costs, contribution type, term/window and a signed attribution record;
- any future partner-payout implementation must integrate with the existing finance/payment source of truth, have its own authorization and payout receipt, and must not create a second billing engine;
- securities-related investor-introduction compensation remains completely separate and requires a jurisdiction/activity-specific review before a transaction-based fee is offered.

## 7. Candidate record handling

Madhu Natarajan and Keefer Elliott remain exploratory candidates, not approved partners, employees or investors. Their profile references, supplied messages, qualification gaps and draft replies remain in the private Investor OS relationship records.

Do not copy their direct profile details into public Noetfield GitHub issues. Do not create Corporate CRM partner accounts until an authorized operator decides the business contact record is appropriate and the data is lawfully obtained for that purpose. Replies remain drafts until a real send receipt exists.

## 8. Existing system boundaries

- Investor OS owns capital-investor identity, mandate, financing terms and securities negotiations.
- Corporate CRM owns Noetfield customer and commercial partner organizations, people, deals and evidenced activities.
- Fieldwork remains a separate Web3/contact research and outreach system; no automatic cross-database copy.
- Company OS coordinates assigned partner missions, milestone work and handoffs; it is not a second CRM.
- GitHub owns contracts, source, policy and receipts; it is not the live contact database.

## 9. Implementation status and acceptance

**Existing component support verified in main at commit `4d0fde694ee9a2c9b9d94dc5c1cfa55a5ee49d72`:**
- CRM partners view and account-kind filters;
- partner account types in `CorporateAccountRequest`;
- `referrer_account_id` on deal creation;
- existing referral and delivery activity types;
- evidence URL validation;
- existing company-side commercial/payment lifecycle.

**Still not implemented/verified:**
- CRM authorization session from this execution context;
- actual creation/readback of Madhu/Keefer partner records (not appropriate without approved CRM insert and their data-purpose permission);
- partner-specific signed terms and commission/payout ledger;
- automatic Company OS engagement/task sync and partner outcome readback;
- external runtime read receipts.

WS-10 is complete only when the existing CRM route is authenticated, mapped partner records round-trip, attributed customer deals preserve partner source, activity evidence is accepted/rejected correctly, and Company OS handoffs have durable readback receipts. Partner payout automation is a later bounded extension, not a reason to create a duplicate CRM or payment system.
