# Ecosystem Atlas Route — Noetfield Corporate Source

- System ID: sys.noetfield.corporate-crm
- Domain owner: Noetfield Systems Inc. corporate source.
- Code owner: this repository.
- Corporate CRM source: services/governance/noetfield_governance/corporate_crm.py.
- CRM authority: dedicated Noetfield corporate PostgreSQL accounts, people, deals and activities.
- Public Connect raw intake: Platform PostgreSQL public_intakes with canonical intake_id.
- Corporate relationship identity and deal disposition remain in this repository's CRM; public intake and Opportunity OS are linked projections, not alternate CRM authorities.

## External system map
- LinkedIn repo: channel policy and authorized source adapter specifications only; not the CRM.
- EMAIL repo: email operating policy and message-quality rules; provider remains mailbox truth.
- ArchiveOS: intended archive artifact store only after verified ingest/readback; not yet production commissioned.
- Opportunity OS: thin workspace/proxy over canonical Platform intake and Company OS routing; no second lead database.
- OutboundOS: campaign execution workspace; it does not replace Corporate CRM relationship identity or terminal disposition.
- Fieldwork: public-source research; not Corporate CRM and no bulk person export.

## Data boundary
No raw private correspondence, partner dossiers, customer exports, credentials or private contact details in this public repository. Use CRM records and scoped evidence references. Venture-owned records remain in each original venture system.

## Navigation
- Cross-system map (restricted): https://github.com/Noetfield-Systems/ECOSYSTEM-ATLAS
- Founder current-state/decision authority: https://github.com/Noetfield-Systems/sina_founder_os/tree/main/architecture/OPERATING-ATLAS
- Engineering code-owner routing: https://github.com/Noetfield-Systems/ENGINEERING-ATLAS/blob/main/docs/REPOSITORY-OWNERSHIP-AND-WORK-ROUTING.md
