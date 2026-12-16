---
agent_tag: founder-directed-growth-transformation
agent_display: "[FOUNDER-DIRECTED-GROWTH-TRANSFORMATION]"
authored_at: "2026-12-16"
doc_id: noetfield-growth-transformation-github-continuity-v1
status: ACTIVE EXECUTION PROTOCOL
owner: Founder, Noetfield Systems Inc.
---

> **Authored by:** [FOUNDER-DIRECTED-GROWTH-TRANSFORMATION] — 2026-12-16

# GitHub-First Agent Continuity Protocol

## 1. The governing rule

**The mission lives in GitHub, not in a chat.**

Claude, ChatGPT, Cursor, Codex, a local coding agent or a future agent must be able to resume the work from the repository and issue history alone. No decision, task state, acceptance criterion or important implementation detail may exist only in a chat transcript.

Every workstream must have:
- one canonical GitHub issue;
- one current owner or claiming agent;
- one current branch;
- a durable list of files and outputs;
- an acceptance checklist;
- linked commits and PRs;
- a current status comment;
- a next action.

The GitHub issue is the workstream's durable execution packet. The mission documents are the shared strategy source.

## 2. First-run boot sequence

At the start of every new agent or model session:

1. Identify the repository: Noetfield-Systems/Noetfield.
2. Fetch the latest main branch and inspect the working tree.
3. Read AGENTS.md, ROUTING_CARD.md, repo-policy.json and PROJECT_BOUNDARIES_LOCKED.md.
4. Read 00_FOUNDER_MISSION.md.
5. Read the exact master prompt referenced by the issue.
6. Fetch the complete GitHub issue body and all comments.
7. Inspect the issue's branch, PRs, commits, changed files and latest CI results.
8. Read all linked artifacts and current owner handoff.
9. Run the smallest relevant status or verification command before editing.
10. Continue from the latest verified state. Never restart an already completed step or repeat an inspection whose receipt is still valid.

Follow the repository's existing lane and authorization process. The mission provides Founder authorization for the defined transformation; it does not bypass actual security, production or regulated-action controls.

## 3. Claiming a workstream

A capable agent may claim an unowned workstream issue.

The agent must:
- confirm the issue is open and not already actively owned;
- comment with the claim statement below;
- assign the issue to its GitHub identity where supported;
- add or update the existing status label if available;
- identify its model/tool and the workstream;
- create or resume the branch specified in the issue.

Claim comment format:

### CLAIM
- Mission: NF-GROWTH-TRANSFORM-2026-12
- Workstream: WS-XX
- Agent: <stable agent identity>
- Model/tool: <Claude / ChatGPT / Cursor / Codex / other>
- Lane: <one repo-policy lane>
- Branch: <branch name>
- Starting commit: <full or short SHA>
- Owned paths: <exact files/directories>
- Excluded paths: <paths owned by other workstreams>
- First deliverable: <specific output>
- Expected next handoff: <issue or dependency>

If another agent has already claimed the work and remains active, do not create a competing branch or duplicate implementation. If the prior agent is unavailable or its context ended, take over the same issue and branch after checking the latest commits and status comment.

## 4. Branch and file ownership

Use one workstream per execution pass and one policy lane per pass. Prefer a branch name such as:

- strategy/nf-growth-ws01-positioning
- docs/nf-growth-ws02-engineering-revenue
- product/nf-growth-ws03-motive
- website/nf-growth-ws06-homepage
- investor/nf-growth-ws07-materials
- release/nf-growth-ws09-integration

Each issue must list exact owned files or directories. Do not edit paths owned by another active issue.

Do not allow two agents to overwrite the same homepage, CSS, generator, offer catalog, strategy SSOT or investor document. Parallelize by independent artifacts first, then integrate through one designated owner.

Keep each pass within the repository policy limit of 40 changed files. Prefer smaller, atomic changes. Do not change repo-policy.json, AGENTS.md, laws, security controls or locked technical contracts as a side effect of marketing work.

## 5. Durable progress updates

Update the GitHub issue before:
- switching models or tools;
- ending a session;
- context compression or token-budget exhaustion;
- handing the work to another agent;
- opening or updating a PR;
- encountering a blocker;
- marking the work complete.

The handoff must be sufficient for an agent with no access to the previous chat.

### STATUS / HANDOFF comment template

- Mission: NF-GROWTH-TRANSFORM-2026-12
- Workstream: WS-XX
- Status: NOT_STARTED / CLAIMED / IN_PROGRESS / BLOCKED / READY_FOR_REVIEW / MERGED / DEPLOYED / VERIFIED
- Current agent: <stable identity and model>
- Current branch: <branch>
- Base commit: <SHA>
- Latest commit: <SHA>
- PR: <URL or none>
- Completed: <specific completed actions>
- In progress: <exact current step>
- Files changed: <paths>
- Evidence: <test outputs, screenshots, links, receipts>
- Decisions made: <decision and reason>
- Decisions not made: <only genuine Founder/authority decisions>
- Known failures: <exact failure and cause>
- Blocker: <single real blocker or none>
- Next action: <one concrete next action>
- Do not repeat: <completed inspections or steps>
- Required dependencies: <issue/PR/contract links>

Do not use vague statuses such as "almost done", "looks good" or "needs checking".

## 6. Cross-agent continuation

When a session ends, another model or agent must be able to continue:

1. Open the exact issue.
2. Read the mission and workstream prompt.
3. Read the latest status/handoff comment.
4. Fetch the branch and inspect the actual diff.
5. Check current commits and PR status.
6. Re-run the smallest relevant tests to validate inherited state.
7. Continue at the stated next action.
8. Update the same issue. Do not create a new issue merely because the model changed.

The next agent is not expected to reproduce the earlier reasoning. It is expected to preserve completed work, check its evidence and advance from it.

## 7. Decisions and anti-drift

Record material decisions in the issue or the linked strategy document, not in a private chat.

For each decision, record:
- decision ID;
- date;
- affected workstream;
- decision;
- source or authority;
- rationale;
- alternatives rejected;
- downstream impact;
- whether supersession is required.

If a new agent disagrees with a settled decision, it must first read the source and evidence. It may raise a concrete conflict in the issue, but it must not quietly reverse the decision.

The Founder Mission outranks old positioning language for this transformation. However, corporate ownership, signed rights, regulatory limits, security, user privacy, tenant isolation and stable technical contracts remain binding.

## 8. Completion and proof

An issue may be marked complete only when its own acceptance criteria are met and its closeout contains:
- branch, latest commit and PR;
- changed files;
- completed deliverables;
- relevant test commands and pass/fail output;
- proof link or artifact;
- deployment status where applicable;
- unresolved work, if any;
- exact next action.

For website work, a code build or PR preview is not production proof. Production completion requires the actual production URL to be fetched and checked after deploy. For strategy work, an approved document is the deliverable; do not pretend strategy copy proves customer adoption or revenue.

## 9. Failure handling

Do not stop at "tool unavailable" or "context ended".

Use the existing permitted alternatives:
- GitHub issue and branch history;
- repository files and current commit;
- local repository if available;
- existing PR checks and deployment receipts;
- configured tools and providers;
- a successor agent using the same issue packet.

If a specific provider fails, use an existing authorized alternative. Do not create a duplicate scheduler, registry, memory or coordination engine.

If a genuine permission or legal blocker remains, preserve all completed work, state the exact restriction and identify the smallest lawful action that resolves it.

## 10. Mission-level reporting

The orchestrator maintains a single progress table:

| Workstream | Issue | Owner | Status | Branch / PR | Next action |
|---|---|---|---|---|---|

The orchestrator never reports a workstream as deployed until the release owner has supplied production evidence. The Founder should not need to manually transfer context between Claude, ChatGPT or a coding agent.

## 10. Cross-repository continuity for Investor and GTM work

When a task touches investor strategy, financing, capital connectors, the investor deck, commercial ecosystem, partner candidates or their communications, the successor agent must read the private `Noetfield-Systems/Investor` repository in addition to this company strategy repository.

Minimum source set:
- Investor `AGENTS.md`;
- `governance/FOUNDER_INTENT.md`;
- `governance/FOUNDER_INTENT_SUPPLEMENT_2026-12-16.md`;
- `fundraising/2026-12/INVESTOR_NARRATIVE_CONTINUITY_BRIEF.md`;
- `fundraising/2026-12/INVESTOR_SOURCE_RECONCILIATION_LEDGER_2026-12-16.md`;
- `fundraising/2026-12/INVESTOR_SOURCE_TO_REPO_MAP_2026-12-16.md`;
- `fundraising/2026-12/FOUNDER_SESSION_HANDOFF_2026-12-16.md);
- the relevant Investor OS issue and relationship record only where authorized.

If the internal repository is inaccessible to the agent, report the exact access boundary and ask the authorized orchestrator to provide access or an approved handoff. Do not substitute chat fragments, guess the missing context or continue by building from the last prompt alone.

Keep public and private records separated:
- Public Noetfield issues contain workstream instructions, product/technical progress and non-sensitive handoffs.
- Private Investor OS records contain investor identities, negotiation details, personal candidate notes, direct contact information and draft communications.
- Cross-link the private source by repository/path; do not paste personal dossiers into the public repository.

A written read rule is not proof of runtime ingestion. A system-wide continuity claim requires a real agent read receipt and, where applicable, a database sync receipt tied to exact Git commit provenance.
