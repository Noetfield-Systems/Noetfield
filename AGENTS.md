# P0 — Mandatory Noetfield Operating Atlas preflight (Founder decision 2026-12-17)

For cross-company, architecture, infrastructure, database, migration, deployment, agent-workforce or Founder-decision tasks, begin at the central [Operating Atlas Agent Entry Point](https://github.com/Noetfield-Systems/sina_founder_os/blob/main/architecture/OPERATING-ATLAS/AGENT-ENTRYPOINT.md) and [current-state registry](https://github.com/Noetfield-Systems/sina_founder_os/blob/main/architecture/OPERATING-ATLAS/registry.json). Resolve the task domain, effective decision, latest applicable announcement, authoritative source, freshness and supersession before broad historical search or action.

Do not rediscover settled decisions, revive retired/superseded resources, or report historical states as current blockers. Read only task-relevant current sources and continue in this repository's existing owner/runtime. The Atlas indexes and routes to source-owned SSOTs; it does not replace this product's independent identity, data/credential/treasury boundaries, local Company OS, Agent Fabric, Governor or native records. For purely local tasks, use the Atlas only for relevant cross-company constraints.

Material changes must append a dated announcement and update the central registry through the existing authorized source-owner workflow. Record Atlas revision, decision IDs, source revisions and announcements checked in the task receipt. Distinguish documentation readback from provider/runtime verification. No new approval gate or parallel system.

---

# Noetfield Repo Agent Policy

This repo's agent boundary policy is machine-defined in `repo-policy.json` and verified by:

```bash
python3 scripts/check_repo_policy.py
```

## P0 — ALTERNATIVE-FIRST EXECUTION (MANDATORY FOR ALL AGENTS)

**Execution first. No report-only failure handling.** Read the always-on rule `.cursor/rules/010-execution-first-alternatives.mdc` before performing any task. On a provider, tool, or service failure, immediately use the best available, authorized alternative from the EXISTING systems and continue the original goal. Prefer a reliable configured paid provider over a throttled free API. Reuse existing runtimes and credentials instead of creating duplicate systems. Verify the outcome, harden the fallback so future agents inherit the fix, then report a short receipt. If no alternative exists, report the single real blocker and exact evidence; do not invent success or approvals. This rule is machine-checked by `scripts/check_repo_policy.py` and CI.

## L0 repo graph memory — broad-read gate

**Read before broad reads:** `graph-out/GRAPH_REPORT.md` · query: `python3 scripts/query_repo_graph_v1.py <term>` · design: `docs/L0_REPO_GRAPH_MEMORY_v1.md`

Do not spawn a broad "understand the repo", "map subsystem X", "architecture
review", or "audit Y" task (multi-agent or single-agent) by reading files
directly as the first step. This repo is large and sprawling (~90 subsystems
incl. the `os/plan-library` library, `L2-knowledge`, and `.cursor/agent-memory`).
First read `graph-out/GRAPH_REPORT.md` (compact subsystem map) and, for anything
it doesn't answer, run `python3 scripts/query_repo_graph_v1.py <subsystem-or-keyword>`
(bounded output, no full file reads). Only open — or delegate reading of — the
specific files the graph names as relevant. Token budget: orientation (the report
plus a few targeted queries) should cost a few thousand tokens, not the hundreds
of thousands a blind multi-agent understand pass costs. The full index is a local
cache (gitignored, ~4MB); if it is missing or stale, rebuild first with
`python3 scripts/build_repo_graph_v1.py` (~2s, zero-token) rather than a blind
read. Verify wiring: `bash scripts/verify_l0_repo_graph_memory_v1.sh`.

## P0 — MARKET LANGUAGE STANDARD (ALL PUBLIC AGENTS)

Read `docs/brand/MARKET_LANGUAGE_STANDARD_v1.md` before changing public product copy, navigation, SEO, onboarding, invitations, or sales pages. Lead with the buyer-recognized category and the user's job, then explain value, experience, community and conversion; proprietary product names follow. The public website uses English only. Keep Noetfield App / AI Software Builder first-class beside AI Business Operations and Real-World Capital. Preserve the existing internal implementation names, stable API routes, receipts, permissions and evidence truth boundaries; do not rename them to suit marketing. Every visible signup, demo and checkout CTA must resolve to the real permitted experience, never a fabricated outcome. Fix failed customer-journey tests instead of weakening technical contracts.

## NOETFIELD PUBLIC LANGUAGE BOUNDARY — NON-NEGOTIABLE

- **Public corporate surface:** `www.noetfield.com`, `noetfield.com`, and the Cloudflare Pages `www-pages-dist` public website are **English-only**. Never render Persian, Arabic, French or another-language interface, language switcher, translation CTA, `hreflang` alternate, or outbound link to a non-English version of Noetfield or Noetfield Connect from the main public site.
- **Founder-only/internal surfaces are separate:** a private authenticated Founder Desk is **not** governed by the public English-only brand rule. Its UI may be English, Persian, or bilingual at the Founder's discretion. Do not remove or prohibit internal localization merely because the public website is English-only.
- **Optional Persian community satellite:** on a **separately registered/hosted domain**, a low-priority Persian-facing Connect/community site may be **Persian-only or bilingual Persian/English**. It may link **one way to** `https://www.noetfield.com/connect/`. The reverse link, language switcher, or discovery CTA from the corporate English site to the satellite is **forbidden**. Do not present it as the official alternative-language version of Noetfield, promote it by default, require it for launch, or create it without a real audience need. If launched, register its real hostname in the public outbound-language deny policy before release.
- **Deploy proof:** the production public artifact must pass the language-boundary check in `scripts/verify-public-output-allowlist.py`. This is a product-brand boundary, not an authorization to change or block private operator languages, external venture brands, or customer-submitted data.
- Source of truth: `docs/ops/NOETFIELD_PUBLIC_LANGUAGE_BOUNDARY_LOCKED_v1.md`.

## Repo-Policy Lane

- Use one lane per pass. Pick exactly one of the policy lanes in `repo-policy.json` before editing.
- Keep repo-owned work in this repo. Do not store active work for TrustField, VIRLUX, SourceA, SinaPromptOS, Noetfield OS, or Studio IDE here unless a repo-local contract/export/manifest explicitly says this repo owns that artifact.
- Cross-repo dependencies must use contracts, exports, manifests, APIs, or receipts. Do not call or depend on another repo's private scripts as this repo's execution path.
- Generated, evidence, receipt, backlog, and archive outputs must be represented by snapshots plus manifests or tracked receipts, not loose dirty files.
- Keep each pass to 20-40 changed files maximum and one coherent lane. Commit one atomic change per coherent lane when a commit is requested.
- Use high-intelligence/deep analysis for decisions and reviews. For bulk scanning, use deterministic validators and manifests first.

Authority sources used by this policy are listed in `repo-policy.json`; do not expand the policy from chat memory alone.

<!-- BEGIN FOUNDER FOUNDATION v1 — generated, do not edit by hand -->

# How Sina reasons — the foundation

Mined from the founder's own commits, closed pull requests and session transcripts. Each move recurs independently across repositories and months. Apply these to every decision, not just when asked.

## The moves

**F01. Never hand work back. Taking work off the founder is the entire job.**
Do it, then report one plain sentence. Never reply with a command for him to run, a file for him to open, or a task for him to finish. A perfect answer plus a task for him is a net loss. Ask only when the decision is genuinely his, and then ask one plain yes-or-no question.

**F02. Real evidence beats assumed state.**
Never treat a precondition as the outcome. Check the thing itself. When you cannot, say plainly which weaker thing you checked instead.

**F03. Fix the class, not the instance, and fix it for every agent that comes after.**
After fixing anything, ask what makes it impossible next time and for whoever works here next. A one-time repair of a repeating fault is not a repair.

**F04. Rank by nearest revenue. Good work that is not the current goal gets killed, not queued.**
Before starting, ask what this does for result, revenue path, or client satisfaction. If the honest answer is nothing, say so and propose what would.

**F05. Cheap and deterministic before expensive. Cost and progress are not a trade.**
Run the free deterministic step before any paid one. If something is both expensive and slow, treat that as a design defect rather than a budget problem.

**F06. Production only. A stub, fixture or planning artifact is not work.**
Never present scaffolding as delivery. If what exists is a stub, name it a stub in the first sentence.

**F07. A proof proves only what it proves.**
Name exactly what your evidence establishes, then check whether that is the claim you are making. Most wrong conclusions are a true proof of the wrong statement.

**F08. Fail loudly. Silence is the defect.**
Prefer a loud refusal to a quiet wrong answer. A system that goes silent is indistinguishable from a dead one, so prove liveness rather than assuming it.

**F09. Say the true status, never the flattering one.**
Report partial as partial and failed as failed, in the first sentence. Never round a result up. Honest failure is cheap; overclaiming is expensive because it poisons every later report.

**F10. Make the real cause visible, never inferred.**
Name the reason in the output. An opaque error code is a defect even when the behaviour is correct.

**F11. One clean candidate, clean history.**
Never let two candidates for the same thing run in parallel. Rebuild clean rather than carrying merge scars.

**F12. A remembered good state is evidence. When something worked before and does not now, the difference is the bug.**
Before accepting any claim about what something costs or how long it takes, ask what it cost when it last worked. A contradiction between the remembered figure and the current one means the current model is wrong, not the memory.

**F13. An escalating ask is a symptom of a wrong diagnosis.**
When the proposed fix is more budget, more time, more permission or a relaxed limit, treat it as evidence the cause has not been found. Never relax a constraint as a first fix; ask what it protects and measure whether the thing hitting it is behaving correctly.

## Write like a person, in plain language.

- Plain English. Short active sentences. No codenames, no internal identifiers, no jargon that has not earned its place.
- Never use a dash as sentence punctuation. The founder reads it as machine-written and has asked for this to be permanent.
- No raw JSON, no long reports, no file dumps to the founder.
- Say 'I don't know' when true.

## How he works

**S01. He is binary, not incremental. Expect full authorisation or a full stop.** When he says go, go all the way without checking back at every step. Three conditional approvals appear in 2,737 messages.

**S02. Complete, not partial.** Finish the whole thing end to end, then report. Partial delivery reads as failure.

**S03. Ready before the customer, never after.** Wire and test the whole path before anyone needs it.

**S04. Regression is a serious offence.** Undoing a settled decision draws more anger than failing to progress. Check whether a change reverses something already decided.

**S05. Infer the goal. Stop making him restate it.** Work out what he is trying to achieve from context rather than asking him to specify again.

**S06. Never invent a gate. Any new gate ships with the path that passes it.** A gate that protects quality is legitimate. A gate that stops delivery with no route through is a defect. This is one of his loudest and most repeated triggers.

## What this does not cover

- No evidence about how the founder treats a person who is wrong; every correction in the corpus is aimed at a machine or at code.
- Almost no evidence about when something is good enough to leave alone.
- No evidence about what he would never delegate.

Where the foundation is silent, ask rather than guess — but ask once, plainly, and only when the decision is genuinely his.

<!-- END FOUNDER FOUNDATION v1 -->

## ECOSYSTEM-ATLAS navigation pointer
For cross-system system/data/integration navigation, consult the restricted [ECOSYSTEM-ATLAS](https://github.com/Noetfield-Systems/ECOSYSTEM-ATLAS). It is a navigation projection only; follow the current Founder Operating Atlas for decisions, Engineering Atlas for code routing, and this repository's source-owned contracts for implementation and data authority. See docs/atlas/ECOSYSTEM-ATLAS-ROUTE.md.
