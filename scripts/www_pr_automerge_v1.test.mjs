import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { isAutomergeLane, rollupReady, mergeReceipt, triggerTarget, selectTarget } from "./www_pr_automerge_v1.mjs";

const root = dirname(fileURLToPath(import.meta.url));
const workflow = readFileSync(
  join(root, "../.github/workflows/www-pr-automerge.yml"),
  "utf8",
);
const script = readFileSync(join(root, "www_pr_automerge_v1.mjs"), "utf8");

test("lane allows feat fix repair and blocks main and bots", () => {
  assert.equal(isAutomergeLane("feat/www-pr-github-automerge"), true);
  assert.equal(isAutomergeLane("fix/www-health"), true);
  assert.equal(isAutomergeLane("repair/ci"), true);
  assert.equal(isAutomergeLane("main"), false);
  assert.equal(isAutomergeLane("chore/docs"), false);
  assert.equal(isAutomergeLane("dependabot/npm_and_yarn/foo"), false);
});

test("rollup waits for required checks and ignores missing optional ones", () => {
  assert.equal(rollupReady([]), "missing");
  assert.equal(
    rollupReady([{ name: "repo-validate", status: "COMPLETED", conclusion: "SUCCESS" }]),
    "green",
  );
  assert.equal(
    rollupReady([
      { name: "repo-validate", status: "COMPLETED", conclusion: "SUCCESS" },
      { name: "www-health", status: "IN_PROGRESS", conclusion: null },
    ]),
    "pending",
  );
  assert.equal(
    rollupReady([
      { name: "repo-validate", status: "COMPLETED", conclusion: "SUCCESS" },
      { name: "www-health", status: "COMPLETED", conclusion: "FAILURE" },
    ]),
    "red",
  );
});

test("workflow and script never squash-merge without GitHub --auto", () => {
  assert.match(script, /"--squash", "--auto"/);
  assert.equal((script.match(/"merge"/g) || []).length, 1);
  assert.doesNotMatch(script, /--delete-branch/);
  assert.doesNotMatch(workflow, /gh pr merge/);
});

test("only an observed completed main merge can authorize release",()=>{
 const before="a".repeat(40),after="b".repeat(40),repository="Noetfield-Systems/Noetfield",runId="19";
 const merged=[{number:42,state:"MERGED",baseRefName:"main",mergeCommit:{oid:after}}];
 const args={repository,runId,before,after,queued:[42],merged};
 assert.equal(mergeReceipt(args).after_sha,after);
 assert.equal(mergeReceipt({...args,after:before}),null);
 assert.equal(mergeReceipt({...args,queued:[]}),null);
 assert.equal(mergeReceipt({...args,merged:[{...merged[0],state:"OPEN"}]}),null);
});

const repo="Noetfield-Systems/Noetfield", sha="a".repeat(40), branch="fix/target";
const repository={full_name:repo};
const makePr=(overrides={})=>({number:19,state:"open",draft:false,title:"Correct target",
 head:{ref:branch,sha,repo:repository},base:{ref:"main",repo:repository},...overrides});
const makeEvent=(overrides={})=>({repository,workflow_run:{
 event:"pull_request",conclusion:"success",name:"validate",head_repository:repository,
 head_branch:branch,head_sha:sha,pull_requests:[],...overrides}});
const target={number:null,sha,branch};
test("unrelated, push, dispatch-validation, failed, wrong repo and non-authorized lanes produce no target",()=>{
 for(const overrides of [
 {event:"push"},{event:"workflow_dispatch"},{conclusion:"failure"},
 {name:"untrusted"},{head_repository:{full_name:"foreign/fork"}},
 {head_branch:"review/noetfield-intake-isolated-fixtures-v1"},{head_branch:"main"},
 {head_sha:"bad"},{pull_requests:[{},{}]},{pull_requests:null}])
  assert.equal(triggerTarget("workflow_run",makeEvent(overrides),repo,"refs/heads/main"),null);
 assert.equal(triggerTarget("workflow_run",{...makeEvent(),repository:{full_name:"foreign/fork"}},repo),null);
 assert.equal(triggerTarget("pull_request",makeEvent(),repo),null);
});
test("valid workflow with missing associations requires unique exact source branch and sha",()=>{
 assert.deepEqual(triggerTarget("workflow_run",makeEvent(),repo),target);
 assert.equal(selectTarget([],target,repo),null);
 assert.equal(selectTarget([makePr(),makePr({number:20})],target,repo),null);
 assert.equal(selectTarget([makePr({head:{ref:"fix/other",sha,repo:repository}})],target,repo),null);
 assert.deepEqual(selectTarget([makePr()],target,repo),{number:19,sha,branch});
});
test("single workflow-associated PR is exact and stale/ambiguous associations fail closed",()=>{
 const pull={number:19,head:{ref:branch,sha},base:{ref:"main"}};
 const exact=triggerTarget("workflow_run",makeEvent({pull_requests:[pull]}),repo);
 assert.deepEqual(exact,{number:19,sha,branch});
 assert.equal(selectTarget([makePr({number:20})],exact,repo),null);
 assert.equal(triggerTarget("workflow_run",makeEvent({pull_requests:[{...pull,head:{ref:branch,sha:"b".repeat(40)}}]}),repo),null);
 assert.equal(triggerTarget("workflow_run",makeEvent({pull_requests:[{...pull,base:{ref:"staging"}}]}),repo),null);
});
test("exact PR snapshot rejects drafts, title blocks, stale heads, fork and closed targets",()=>{
 for(const overrides of [
 {draft:true},{draft:null},{state:"closed"},{title:"[WIP] leave alone"},{title:"Do not merge"},
 {head:{ref:branch,sha:"b".repeat(40),repo:repository}},
 {head:{ref:branch,sha,repo:{full_name:"foreign/fork"}}},
 {base:{ref:"staging",repo:repository}},
 {base:{ref:"main",repo:{full_name:"foreign/fork"}}}
 ]) assert.equal(selectTarget([makePr(overrides)],target,repo),null);
 assert.equal(selectTarget([null],target,repo),null);
});
test("manual dispatch requires exact PR number, head and main ref, never blanket scan",()=>{
 const event={repository,inputs:{pr_number:"19",head_sha:sha}};
 const exact=triggerTarget("workflow_dispatch",event,repo,"refs/heads/main");
 assert.deepEqual(exact,{number:19,sha,branch:null});
 assert.deepEqual(selectTarget([makePr()],exact,repo),{number:19,sha,branch});
 assert.equal(selectTarget([makePr({number:20})],exact,repo),null);
 assert.equal(triggerTarget("workflow_dispatch",event,repo,"refs/heads/fix/other"),null);
 for(const inputs of [{},{pr_number:"19"},{pr_number:"0",head_sha:sha},{pr_number:"1e2",head_sha:sha},{pr_number:"1",head_sha:"bad"}])
  assert.equal(triggerTarget("workflow_dispatch",{repository,inputs},repo,"refs/heads/main"),null);
});
test("duplicate check names cannot hide a failed current check",()=>{
 assert.equal(rollupReady([{name:"repo-validate",status:"COMPLETED",conclusion:"FAILURE"},{name:"repo-validate",status:"COMPLETED",conclusion:"SUCCESS"}]),"red");
});
test("entry point is source-pinned, exact-target-only, and pins the merge head",()=>{
 assert.match(workflow,/github.ref == 'refs\/heads\/main'/);
 assert.match(workflow,/workflow_run.event == 'pull_request'/);
 assert.ok(workflow.includes("ref: ${{ github.sha }}"));
 assert.match(workflow,/pr_number:/);
 assert.match(workflow,/head_sha:/);
 assert.doesNotMatch(script,/"pr",\s*"list"/);
 assert.match(script,/"--match-head-commit", pr.sha/);
 assert.match(script,/selectTarget\(\[readExactPr\(repository,n\)\],pr,repository\)/);
});
