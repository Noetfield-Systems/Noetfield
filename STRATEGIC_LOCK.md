# Strategic lock

> **Corporate scope V2 — Founder-directed update:** [Corporate Blueprint V2](docs/strategy/NOETFIELD_CORPORATE_BLUEPRINT_V2.md) defines the parent company's eight practices. This document's historical governance restrictions, existing commercial checkout identifiers and real financial-effect controls continue to apply to that product family. They are not a prohibition on lawful scoped software engineering, AI infrastructure, investor systems or RWA technical services through appropriate providers. Existing checkout SKUs remain unchanged; additional services use custom SOW and general corporate intake. No custody, payment routing or regulated authority is granted.


**Status:** Binding for product, engineering, public copy, and partner materials.  
**Supremacy:** GCIP v4 (L0) on conflict with any other document.

---

## System boundaries

1. **No payments or custody logic** exists in the Noetfield product surface or runtime positioning.
2. The system is a **strictly pre-execution governance layer** — policy and audit before external execution.
3. **Noetfield never executes financial value movement** — no initiation, authorization, routing, or settlement of funds.
4. The platform **only produces** decisions (allow / reject / review), audits, and compliance traces.

---

## Product surface lock

| Surface | Role |
|---------|------|
| **Institutional site** (`noetfield.com`) | Sales narrative · three offerings · governance brief CTA |
| **Governance Simulation** (`/console` on platform host) | Contract demo — submit intent · view decision · audit trail |
| **Golden Edge runtime** | Source of truth for evaluation and immutable ledger (not marketed as architecture on public pages) |

---

## Narrative lock

- **Governance product line:** Governance Execution & AI Policy Enforcement Infrastructure  
- **One sentence:** See [PRODUCT_TRUTH.md](PRODUCT_TRUTH.md)  
- **Three existing governance checkout/contract offerings:** See [OFFERINGS_LOCKED.md](OFFERINGS_LOCKED.md)  

---

## Brand palettes

| Mode | Use |
|------|-----|
| **Digital shell** | Gold + dark (`noetfield-shell.css`) — public site, simulation UI |
| **Institutional print** | White / navy / charcoal (`noetfield-print.css`) — Trust Brief PDFs, board packs, audit exports |

---

## Operational intake (locked)

| Vector | Rule |
|--------|------|
| **Canonical inbox** | `operations@noetfield.com` — sole user-facing intake for Trust Brief purchases, validation brief kickoffs, Copilot/Bank Pilot, and partner engagement |
| **Retired public aliases** | `contact@`, `procurement@`, `sales@` — replaced in all public `mailto:` and intake copy; legacy SMTP aliases may remain for deliverability only |
| **Gateway** | `/gate/intake/?vector=<lane>` forwards metadata to unified intake; alert destination remains `operations@noetfield.com` |
| **Runtime anomalies** | Governance evaluation `REJECT` / review-required paths log remediation tip referencing `operations@noetfield.com` |

---

## Verification

```bash
python3 scripts/audit_intake_email.py
make verify-final-lock
```

Report: [docs/PRODUCTION_READINESS_REPORT.md](docs/PRODUCTION_READINESS_REPORT.md)
