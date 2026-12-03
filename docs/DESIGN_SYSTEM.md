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

# Noetfield design system v7 (www)

**Ground-up rebuild — one CSS, one generator, reference-grade layout.**

## Stack (only these three + optional intake)

```html
<link rel="stylesheet" href="/assets/noetfield-tokens.css" />
<link rel="stylesheet" href="/assets/noetfield-shell.css" />
<link rel="stylesheet" href="/assets/noetfield-www.css?v=7" />
<script src="/assets/noetfield-shell.js?v=7" defer></script>
<body class="nf-www">
```

Intake adds `noetfield-intake.css` only.

**Do not** load components, enterprise, institutional, or sales CSS on public pages.

## Regenerate + migrate everything

```bash
python3 scripts/rebuild-www-v6.py      # 20 GTM hub pages from zero
python3 scripts/migrate-all-public-www.py  # force remaining shell pages to v7
```

## Reference patterns

[DESIGN_REFERENCE_GOALS_LOCKED_v1.md](./DESIGN_REFERENCE_GOALS_LOCKED_v1.md) — receipt hero, honest scope, numbered sections, three SKUs.

## Live preview

`python3 -m http.server 13081` → http://127.0.0.1:13081/

## Founder-directed corporate editorial direction — 2026-12-02

The approved light reference supersedes the previous black/champagne visual direction for the corporate website. Keep the existing runtime, products, APIs, source-owned intake and canonical routes; this is not a new OS or a clone of a competitor.

Shared design layer: `assets/noetfield-cobalt-editorial.css`. Paper #F6F5F2; ink #0C1425; cobalt #173CE9; navy #101D35; white #FFFFFF; border #D9DCE3; Inter / system sans-serif. Technical artifacts may use a dark monospace panel. No serif display font, gold styling, decorative gradients, fictitious company premises, fabricated product screenshots, customer logos, headcount, traction, certifications or funding. Actual product screens and authorized photography outrank generic art. Preserve image provenance.

Page-specific art direction and commercial intent:

| Surface | Distinct composition | Commercial action |
|---|---|---|
| Home | Wide editorial hero, numbered practice index, selected real product and evidence | Discuss project; select a practice |
| Engineering | Technical delivery architecture, scoped offer sheets, commercial terms and engagement models | Request scoped proposal |
| Clinic | Security buyer/risk matrix, technical evidence, specialist practice | Request assessment; AI/MCP; Bank Pilot |
| Company OS | Workflow and authority visualization, real recorded outcome | Commission one workflow |
| Partners | White-label, co-delivery, market access models | Joint opportunity |
| Applications | Actual product-specific visuals and maturity, independent ownership | Open real product |
| Proof | Indexed first-party records, problem/observation/limits, evidence links | Inspect relevant proof |
| Investors | Commercial model, product maturity, actual traction and private diligence | Capital conversation |
| About | Editorial company identity, genuine leadership and ownership | Contact |
| Work With Us | Specialist disciplines and authentic collaboration routes; not commercial sales | Submit expertise |
| Developers | Readable resource index, real API contracts and code, no invented SDK/endpoints | Discover & connect |
| Onchain | Asset lifecycle, real demos, scoped implementation; no custody or funding claim | RWA enquiry |
| Connect | Role-aware existing intake; no added friction | Submit and verify actual receipt |

Competitive learning, not copied claims:
- Markup Designs: transparent capacity, defined deliverables, IP and engagement models; retain actual catalog prices, scope and available capacity, not their staffing numbers.
- EPAM: client problem, delivery mechanism, evidence and business outcome; label first-party records accurately.
- WitnessAI and Noma: distinct agent security, MCP permissions, identity, evaluation, control and financial-sector buyer journeys. No implication of equivalent deployed protection.
- Linear: product-specific interface narratives, integrations and actual security scope.
- Northstar template demo: one workflow and acceptance; not independently verified commercial proof. Never copy example metrics or guarantee no-pass-no-pay absent approved terms.

Existing Founder approval covers the white/ink/cobalt direction, not visual acceptance of a newly rendered implementation. Verify browser at 1440/1280/768/390, mobile navigation, keyboard and contrast, legacy route compatibility, preserved forms and actual CRM receipts. Verify public JSON and page price/scope parity. Do not substitute static checks for production or screenshots for completed customer outcomes.
