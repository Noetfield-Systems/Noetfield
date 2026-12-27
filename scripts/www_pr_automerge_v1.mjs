#!/usr/bin/env node
/**
 * Queue GitHub auto-merge on green Noetfield PRs.
 * Never squash-merges without --auto. The GitHub merge queue is the merger.
 */
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { readFileSync, writeFileSync } from "node:fs";

const BLOCKED_EXACT = new Set(["main", "master"]);
const BLOCKED_PREFIXES = ["factory/", "dependabot/"];
const ACTIVE_PREFIXES = ["repair/", "feat/", "fix/"];
const SHA=/^[a-f0-9]{40}$/;
const PR_NUMBER=/^[1-9][0-9]*$/;
const TRIGGER_WORKFLOWS = new Set(["validate", "Noetfield WWW CI", "Phase 3 Runtime Verification", "Platform CI (deploy-ready)"]);
const sameRepo=(a,b)=>typeof a==="string"&&typeof b==="string"&&a.toLowerCase()===b.toLowerCase();
const MUST_BE_GREEN_IF_PRESENT = [
  "repo-validate",
  "www-health",
  "backend-runtime",
  "platform-deploy-smoke",
];

export function isAutomergeLane(branch) {
  const name = String(branch || "").trim();
  if (!name || !/^[A-Za-z0-9][A-Za-z0-9._/-]*$/.test(name) || name.includes("..")) return false;
  if (BLOCKED_EXACT.has(name)) return false;
  if (BLOCKED_PREFIXES.some((prefix) => name.startsWith(prefix))) return false;
  return ACTIVE_PREFIXES.some((prefix) => name.startsWith(prefix));
}

export function rollupReady(checks) {
  const rows = Array.isArray(checks) ? checks : [];
  const named = [];
  for (const row of rows) {
    const name = String(row?.name || "");
    if (!MUST_BE_GREEN_IF_PRESENT.includes(name)) continue;
    named.push(row);
  }
  if (!named.some(row=>row.name==="repo-validate")) return "missing";
  for (const row of named) {
    const status = String(row.status || "");
    const conclusion = String(row.conclusion || "");
    if (status && status !== "COMPLETED") return "pending";
    if (["FAILURE", "CANCELLED", "TIMED_OUT", "STARTUP_FAILURE"].includes(conclusion)) {
      return "red";
    }
    if (conclusion !== "SUCCESS") return "pending";
  }
  return "green";
}

function gh(args) {
  return execFileSync("gh", args, { encoding: "utf8", env: process.env }).trim();
}

function ghJson(args) {
  const out = gh(args);
  return out ? JSON.parse(out) : null;
}

/** Bind a trusted GitHub event to a single current, same-repository PR head.
 * A PR workflow may omit associated pull_requests. In that case lookup is
 * limited to its exact source branch, and must resolve to exactly one PR.
 * Push, manual validation and unrelated workflow runs carry no merge authority.
 */
export function triggerTarget(eventName, event, repository, ref) {
  if (!sameRepo(event?.repository?.full_name, repository)) return null;
  if (eventName === "workflow_dispatch") {
    if (ref !== "refs/heads/main") return null;
    const number = String(event.inputs?.pr_number || "");
    const sha = String(event.inputs?.head_sha || "");
    if (!PR_NUMBER.test(number) || !Number.isSafeInteger(Number(number)) || !SHA.test(sha)) return null;
    return { number: Number(number), sha, branch: null };
  }
  if (eventName !== "workflow_run") return null;
  const run = event.workflow_run;
  if (run?.event !== "pull_request" || run.conclusion !== "success" ||
      !TRIGGER_WORKFLOWS.has(run.name) ||
      !sameRepo(run.head_repository?.full_name, repository) ||
      !isAutomergeLane(run.head_branch) || !SHA.test(run.head_sha || "")) return null;
  const pulls = run.pull_requests;
  if (!Array.isArray(pulls) || pulls.length > 1) return null;
  if (pulls.length === 1) {
    const pr = pulls[0];
    if (!Number.isSafeInteger(pr.number) || pr.number <= 0 ||
        pr.base?.ref !== "main" || pr.head?.ref !== run.head_branch ||
        pr.head?.sha !== run.head_sha) return null;
    return { number: pr.number, sha: run.head_sha, branch: run.head_branch };
  }
  return { number: null, sha: run.head_sha, branch: run.head_branch };
}
export function selectTarget(rows, target, repository) {
  if (!target || !Array.isArray(rows) || rows.length !== 1) return null;
  const pr=rows[0];
  if (!pr || !Number.isSafeInteger(pr.number) || pr.number <= 0 ||
      (target.number !== null && pr.number !== target.number) ||
      (target.branch !== null && pr.head?.ref !== target.branch) ||
      pr.head?.sha !== target.sha ||
      !sameRepo(pr.head?.repo?.full_name, repository) ||
      !sameRepo(pr.base?.repo?.full_name, repository) ||
      pr.base?.ref !== "main" || pr.state !== "open" || pr.draft !== false ||
      !isAutomergeLane(pr.head?.ref) ||
      /do not merge|\bdraft\b|\[wip\]/i.test(pr.title || "")) return null;
  return { number: pr.number, sha: target.sha, branch: pr.head.ref };
}

function readExactPr(repository, number) {
  return ghJson(["api", "repos/"+repository+"/pulls/"+number]);
}
function resolveTarget(target, repository) {
  if (!target) return null;
  if (target.number !== null)
    return selectTarget([readExactPr(repository,target.number)],target,repository);
  const owner=repository.split("/")[0];
  const rows=ghJson(["api","--method","GET","repos/"+repository+"/pulls",
    "-f","state=open","-f","base=main","-f","head="+owner+":"+target.branch,"-f","per_page=100"]);
  return selectTarget(rows,target,repository);
}
function queueAutoMerge(pr, repository) {
  const n = pr.number;
  const branch = pr.branch;
  const viewed = ghJson([
    "pr", "view", String(n), "--repo", repository,
    "--json", "mergeable,autoMergeRequest,statusCheckRollup,headRefOid,reviewDecision",
  ]);
  if (!viewed || viewed.headRefOid !== pr.sha ||
      viewed.mergeable !== "MERGEABLE" || viewed.reviewDecision === "CHANGES_REQUESTED") {
    console.log(`SKIP_VIEW_OR_CONFLICT pr=${n}`);
    return false;
  }
  if (viewed.autoMergeRequest) {
    console.log(`ALREADY_QUEUED pr=${n}`);
    return false;
  }
  const ready = rollupReady(viewed.statusCheckRollup);
  if (ready !== "green") {
    console.log(`SKIP_CHECKS ready=${ready} pr=${n} branch=${branch}`);
    return false;
  }
  // Refresh the exact PR after reading checks; the CLI also pins its head.
  if (!selectTarget([readExactPr(repository,n)],pr,repository)) {
    console.log(`SKIP_STALE_OR_DRAFT pr=${n}`);
    return false;
  }
  gh(["pr", "merge", String(n), "--repo", repository, "--squash", "--auto", "--match-head-commit", pr.sha]);
  console.log(`QUEUED_GITHUB_AUTOMERGE pr=${n} branch=${branch}`);
  return true;
}

export function mergeReceipt({repository,runId,before,after,queued,merged}) {
  const SHA=/^[a-f0-9]{40}$/;
  if(!SHA.test(before)||!SHA.test(after)||before===after)return null;
  const final=merged.find(item=>queued.includes(item.number)&&item.state==="MERGED"&&item.baseRefName==="main"&&item.mergeCommit?.oid===after);
  if(!final)return null;
  return {schema:"noetfield.www-automerge-receipt.v1",repository,run_id:String(runId),before_sha:before,after_sha:after,pr:final.number};
}
function mainSha() {
  return gh(["api","repos/"+process.env.GITHUB_REPOSITORY+"/git/ref/heads/main","--jq",".object.sha"]);
}
function main() {
  const repository=process.env.GITHUB_REPOSITORY;
  if (!repository || !process.env.GITHUB_EVENT_PATH) throw new Error("trusted event context required");
  const event=JSON.parse(readFileSync(process.env.GITHUB_EVENT_PATH,"utf8"));
  const target=triggerTarget(process.env.GITHUB_EVENT_NAME,event,repository,process.env.GITHUB_REF);
  if (!target) {
    console.log("NO_EXACT_PR_TRIGGER; no merge authorization");
    return;
  }
  const pr=resolveTarget(target,repository);
  if (!pr) {
    console.log("NO_EXACT_ELIGIBLE_PR; no merge authorization");
    return;
  }
  const before=mainSha();
  if (!queueAutoMerge(pr,repository)) return;
  const after=mainSha();
  const queued=[pr.number];
  const merged=[{number:pr.number,...ghJson(["pr","view",String(pr.number),"--repo",repository,"--json","state,baseRefName,mergeCommit"])}];
  const receipt=mergeReceipt({repository,runId:process.env.GITHUB_RUN_ID,before,after,queued,merged});
  if(receipt)writeFileSync("www-automerge-receipt.json",JSON.stringify(receipt)+"\n");
  else console.log("NO_VERIFIED_ACTUAL_MAIN_MERGE; no release authorization");
}
if (process.argv[1] && import.meta.url.startsWith("file:") && process.argv[1] === fileURLToPath(import.meta.url)) {
  main();
}
