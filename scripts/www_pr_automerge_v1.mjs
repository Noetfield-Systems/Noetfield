#!/usr/bin/env node
/**
 * Queue only the exact first-party WWW PR and immutable head whose checks
 * triggered this run. Never enumerate unrelated open PRs.
 * Never squash-merges without --auto. The GitHub merge queue is the merger.
 */
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { readFileSync, writeFileSync } from "node:fs";

const OWNER_REPO = "Noetfield-Systems/Noetfield";
const SHA = /^[a-f0-9]{40}$/;
const PR_MAX = 200; // bounded manifest diff inspection
const ACTIVE_PREFIXES = ["repair/", "feat/", "fix/"];
const REQUIRED = ["repo-validate", "www-health"];
const OPTIONAL = ["backend-runtime", "platform-deploy-smoke"];
const RUN_PATHS = {
  "validate": ".github/workflows/validate.yml",
  "Noetfield WWW CI": ".github/workflows/noetfield-www-ci.yml",
};

const repoMatches = value => String(value || "").toLowerCase() === OWNER_REPO.toLowerCase();
const prNumber = value => {
  const s=String(value ?? "");
  return /^[1-9]\d{0,8}$/.test(s) ? Number(s) : null;
};
export function isAutomergeLane(branch) {
  const name = String(branch || "").trim();
  return ACTIVE_PREFIXES.some(prefix => name.startsWith(prefix) && name.length > prefix.length);
}

export function rollupReady(checks) {
  const named = new Map();
  for (const row of Array.isArray(checks) ? checks : []) {
    const name = String(row?.name || "");
    if (![...REQUIRED,...OPTIONAL].includes(name)) continue;
    if (named.has(name)) return "ambiguous";
    named.set(name, row);
  }
  if (REQUIRED.some(name => !named.has(name))) return "missing";
  for (const row of named.values()) {
    if (["FAILURE", "CANCELLED", "TIMED_OUT", "STARTUP_FAILURE", "ACTION_REQUIRED"].includes(row.conclusion)) return "red";
    if (row.status !== "COMPLETED" || row.conclusion !== "SUCCESS") return "pending";
  }
  return "green";
}

// Only a successful exact first-party PR check event or an explicit
// exact-main manual dispatch can select a candidate. No push/schedule scans.
export function targetFromEvent(eventName, event, ref) {
  if (!repoMatches(event?.repository?.full_name)) return null;
  if (eventName === "workflow_dispatch") {
    const n=prNumber(event.inputs?.pr_number), sha=event.inputs?.head_sha;
    if (ref !== "refs/heads/main" || event.inputs?.confirm_exact_www_pr !== "true" || !n || !SHA.test(sha || "")) return null;
    return {number:n,sha,branch:null};
  }
  if (eventName !== "workflow_run") return null;
  const run=event.workflow_run;
  if (!run || run.event !== "pull_request" || run.status !== "completed" || run.conclusion !== "success" ||
      !repoMatches(run.repository?.full_name) || !repoMatches(run.head_repository?.full_name) ||
      !Object.hasOwn(RUN_PATHS,run.name) || RUN_PATHS[run.name] !== run.path ||
      !SHA.test(run.head_sha || "") || !isAutomergeLane(run.head_branch) ||
      !Array.isArray(run.pull_requests) || run.pull_requests.length > 1) return null;
  // Some legitimate first-party runs have an empty associated PR array.
  // Their fallback is one commit-scoped lookup, never a repository PR scan.
  if (!run.pull_requests.length) return {number:null,sha:run.head_sha,branch:run.head_branch};
  const pr=run.pull_requests[0], n=prNumber(pr.number);
  if (!n || pr.head?.sha !== run.head_sha || pr.head?.ref !== run.head_branch ||
      pr.base?.ref !== "main" || pr.head?.repo?.id !== event.repository.id ||
      pr.base?.repo?.id !== event.repository.id) return null;
  return {number:n,sha:run.head_sha,branch:run.head_branch};
}

export function eligiblePr(pr,target) {
  return !!(pr && prNumber(pr.number) && (!target.number || pr.number===target.number) &&
    pr.state==="open" && pr.draft===false && !/do not merge|\bdraft\b|\[wip\]/i.test(pr.title || "") &&
    repoMatches(pr.head?.repo?.full_name) && repoMatches(pr.base?.repo?.full_name) &&
    pr.base?.ref==="main" && pr.head?.sha===target.sha &&
    isAutomergeLane(pr.head?.ref) && (!target.branch || pr.head.ref===target.branch));
}

// Keep existing explicitly declared public static artifact changes automatic.
// New routes/manifest changes, backend, credentials, CI, private HTML, Functions
// and deletions or renames require the normal explicit owner review path.
export function staticPaths(manifest) {
  if (manifest?.schema !== "noetfield-www-public-artifact-allowlist-v1" ||
      !Array.isArray(manifest.static_files) || !Array.isArray(manifest.build_generated_static_files)) return new Set();
  const generated = new Set(manifest.build_generated_static_files);
  return new Set(manifest.static_files.filter(p =>
    typeof p === "string" && !!p && !generated.has(p) &&
    !p.startsWith("/") && !p.split("/").some(part => !part || part===".." || part===".") &&
    !/^(?:services|packages|infrastructure|infra|functions|api|cloudflare|scripts|tests|\.github)\//.test(p)));
}
export function exactStaticDiff(files,expectedCount,allowed) {
  if (!Number.isSafeInteger(expectedCount) || expectedCount < 1 || expectedCount > PR_MAX ||
      !Array.isArray(files) || files.length !== expectedCount) return false;
  const seen=new Set();
  return files.every(f => {
    if (!f || !["modified","added"].includes(f.status) || f.previous_filename ||
        typeof f.filename!=="string" || !allowed.has(f.filename) || seen.has(f.filename)) return false;
    seen.add(f.filename);return true;
  });
}

function gh(args) {
  return execFileSync("gh",args,{encoding:"utf8",env:process.env}).trim();
}
function ghJson(args) {
  const out=gh(args);return out?JSON.parse(out):null;
}
function mainSha() {
  return gh(["api","repos/"+OWNER_REPO+"/git/ref/heads/main","--jq",".object.sha"]);
}

export function mergeReceipt({repository,runId,before,after,queued,merged,expectedHead}) {
  if(!SHA.test(before)||!SHA.test(after)||before===after)return null;
  const final=merged.find(item=>queued.includes(item.number)&&item.state==="MERGED"&&item.baseRefName==="main"&&item.mergeCommit?.oid===after&&
    (!expectedHead||item.headRefOid===expectedHead));
  if(!final)return null;
  return {schema:"noetfield.www-automerge-receipt.v1",repository,run_id:String(runId),before_sha:before,after_sha:after,pr:final.number};
}

export function runAutomerge({target,allowed,read,write,readMain,repository,runId}) {
  if (!target || !repoMatches(repository) || !SHA.test(target.sha || "") || !allowed.size)
    return {status:"NO_EXACT_TARGET",receipt:null};
  let number=target.number;
  if (number===null) {
    const list=read(["api","repos/"+OWNER_REPO+"/commits/"+target.sha+"/pulls?per_page=100"]);
    // Refuse a potentially truncated or ambiguous result. Exact commit
    // association is the only fallback, and still an independent PR read.
    if (!Array.isArray(list) || list.length>=100) return {status:"UNRESOLVED_COMMIT_ASSOCIATION",receipt:null};
    const candidates=list.filter(pr=>eligiblePr(pr,target));
    if(candidates.length!==1)return {status:"UNRESOLVED_COMMIT_ASSOCIATION",receipt:null};
    number=candidates[0].number;
  }
  if (!prNumber(number)) return {status:"NO_EXACT_TARGET",receipt:null};
  target={...target,number};
  const endpoint="repos/"+OWNER_REPO+"/pulls/"+number;
  const pr=read(["api",endpoint]);
  if(!eligiblePr(pr,target))return {status:"PR_SCOPE_OR_HEAD_CHANGED",receipt:null};
  const count=pr.changed_files;
  if(!Number.isSafeInteger(count)||count<1||count>PR_MAX)return {status:"WWW_DIFF_OUT_OF_SCOPE",receipt:null};
  const files=[];
  for(let page=1;page<=Math.ceil(count/100);page++){
    const rows=read(["api",endpoint+"/files?per_page=100&page="+page]);
    if(!Array.isArray(rows))return {status:"WWW_DIFF_OUT_OF_SCOPE",receipt:null};
    files.push(...rows);
  }
  if(!exactStaticDiff(files,count,allowed))return {status:"WWW_DIFF_OUT_OF_SCOPE",receipt:null};
  const viewArgs=["pr","view",String(number),"--repo",OWNER_REPO,"--json",
    "headRefOid,baseRefName,mergeable,mergeStateStatus,autoMergeRequest,statusCheckRollup"];
  const viewed=read(viewArgs);
  if(!viewed||viewed.headRefOid!==target.sha||viewed.baseRefName!=="main"||
      viewed.mergeable!=="MERGEABLE"||viewed.mergeStateStatus!=="CLEAN")
    return {status:"PR_NOT_CLEAN_AT_EXACT_HEAD",receipt:null};
  if(viewed.autoMergeRequest)return {status:"ALREADY_QUEUED_NO_NEW_ACTION",receipt:null};
  const ready=rollupReady(viewed.statusCheckRollup);
  if(ready!=="green")return {status:"CHECKS_"+ready.toUpperCase(),receipt:null};
  // Refuse changed/draft/retargeted PR after list/check read. The merge
  // command itself also enforces the immutable reviewed head at admission.
  const fresh=read(["api",endpoint]);
  if(!eligiblePr(fresh,target)||fresh.changed_files!==count)
    return {status:"PR_SCOPE_OR_HEAD_CHANGED",receipt:null};
  const before=readMain();
  if(!SHA.test(before || ""))return {status:"UNKNOWN_MAIN",receipt:null};
  write(["pr","merge",String(number),"--repo",OWNER_REPO,"--squash","--auto","--match-head-commit",target.sha]);
  const after=readMain();
  const merged=[{number,...read(["pr","view",String(number),"--repo",OWNER_REPO,"--json","state,baseRefName,headRefOid,mergeCommit"])}];
  const receipt=mergeReceipt({repository,runId,before,after,queued:[number],merged,expectedHead:target.sha});
  return {status:receipt?"EXACT_MAIN_MERGED":"EXACT_HEAD_QUEUED_NO_RELEASE",receipt};
}

function main() {
  const event=JSON.parse(readFileSync(process.env.GITHUB_EVENT_PATH,"utf8"));
  const target=targetFromEvent(process.env.GITHUB_EVENT_NAME,event,process.env.GITHUB_REF);
  const allowed=staticPaths(JSON.parse(readFileSync("governance/www-public-artifact-v1.json","utf8")));
  const result=runAutomerge({target,allowed,read:ghJson,write:gh,readMain:mainSha,
    repository:process.env.GITHUB_REPOSITORY,runId:process.env.GITHUB_RUN_ID});
  console.log("WWW_PR_AUTOMERGE_RESULT="+result.status);
  if(result.receipt)writeFileSync("www-automerge-receipt.json",JSON.stringify(result.receipt)+"\n");
  else console.log("NO_VERIFIED_ACTUAL_MAIN_MERGE; no release authorization");
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  main();
}
