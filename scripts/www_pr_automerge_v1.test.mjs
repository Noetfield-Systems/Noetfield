import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { isAutomergeLane, rollupReady, mergeReceipt, targetFromEvent, eligiblePr,
  staticPaths, exactStaticDiff, runAutomerge } from "./www_pr_automerge_v1.mjs";

const root=dirname(fileURLToPath(import.meta.url));
const workflow=readFileSync(join(root,"../.github/workflows/www-pr-automerge.yml"),"utf8");
const script=readFileSync(join(root,"www_pr_automerge_v1.mjs"),"utf8");
const manifest=JSON.parse(readFileSync(join(root,"../governance/www-public-artifact-v1.json"),"utf8"));
const allowed=staticPaths(manifest),repo="Noetfield-Systems/Noetfield";
const sha="a".repeat(40),newSha="b".repeat(40),beforeSha="c".repeat(40),branch="fix/www-health";
const check=name=>({name,status:"COMPLETED",conclusion:"SUCCESS"});
const green=[check("repo-validate"),check("www-health")];
const currentPr=()=>({
  number:42,state:"open",draft:false,title:"Update existing public homepage",
  changed_files:1,head:{sha,ref:branch,repo:{full_name:repo}},
  base:{ref:"main",repo:{full_name:repo}}
});
const event=()=>({repository:{full_name:repo,id:17},workflow_run:{
  event:"pull_request",status:"completed",conclusion:"success",name:"Noetfield WWW CI",
  path:".github/workflows/noetfield-www-ci.yml",repository:{full_name:repo},
  head_repository:{full_name:repo},head_sha:sha,head_branch:branch,pull_requests:[]
}});
const target=()=>targetFromEvent("workflow_run",event(),"refs/heads/main");

test("existing eligible owner lanes preserved; review, main and bots held",()=>{
 for(const ref of ["feat/www-pr-github-automerge","fix/www-health","repair/ci"])assert.ok(isAutomergeLane(ref));
 for(const ref of ["main","chore/docs","dependabot/npm_and_yarn/foo","review/noetfield-crm","feat/"])assert.ok(!isAutomergeLane(ref));
});

test("exact successful first-party PR event only and commit lookup fallback",()=>{
 assert.deepEqual(target(),{number:null,sha,branch});
 const e=event();e.workflow_run.pull_requests=[{number:42,head:{ref:branch,sha,repo:{id:17}},base:{ref:"main",repo:{id:17}}}];
 assert.deepEqual(targetFromEvent("workflow_run",e,"refs/heads/main"),{number:42,sha,branch});
 for(const change of [
  x=>x.workflow_run.event="push", x=>x.workflow_run.conclusion="failure",
  x=>x.workflow_run.name="Platform CI (deploy-ready)", x=>x.workflow_run.path=".github/workflows/evil.yml",
  x=>x.workflow_run.head_repository.full_name="fork/Noetfield", x=>x.workflow_run.head_sha="unsafe",
  x=>x.workflow_run.pull_requests.push({...x.workflow_run.pull_requests[0]}),
  x=>x.workflow_run.pull_requests[0].head.sha=newSha, x=>x.workflow_run.pull_requests[0].base.ref="other",
  x=>x.workflow_run.pull_requests[0].head.repo.id=999]){
  const copy=structuredClone(e);change(copy);assert.equal(targetFromEvent("workflow_run",copy,"refs/heads/main"),null);
 }
 assert.equal(targetFromEvent("push",e,"refs/heads/main"),null);
});

test("manual dispatch must select one exact main PR and confirm",()=>{
 const e={repository:{full_name:repo},inputs:{pr_number:"42",head_sha:sha,confirm_exact_www_pr:"true"}};
 assert.deepEqual(targetFromEvent("workflow_dispatch",e,"refs/heads/main"),{number:42,sha,branch:null});
 assert.equal(targetFromEvent("workflow_dispatch",e,"refs/heads/feat/anything"),null);
 for(const bad of [{...e.inputs,confirm_exact_www_pr:"false"},{...e.inputs,pr_number:"42,43"},{...e.inputs,head_sha:"main"}])
  assert.equal(targetFromEvent("workflow_dispatch",{...e,inputs:bad},"refs/heads/main"),null);
});

test("both exact named WWW and repository checks must be completed green",()=>{
 assert.equal(rollupReady([]),"missing");
 assert.equal(rollupReady([check("repo-validate")]),"missing");
 assert.equal(rollupReady(green),"green");
 assert.equal(rollupReady([check("repo-validate"),{...check("www-health"),status:"IN_PROGRESS",conclusion:null}]),"pending");
 assert.equal(rollupReady([check("repo-validate"),{...check("www-health"),conclusion:"FAILURE"}]),"red");
 assert.equal(rollupReady([...green,{...check("backend-runtime"),conclusion:"FAILURE"}]),"red");
 assert.equal(rollupReady([...green,check("www-health")]),"ambiguous");
});

test("only existing manifest static WWW artifact, exact bounded list; private HTML and runtime held",()=>{
 assert.ok(allowed.has("index.html"));
 assert.ok(allowed.has("founder/index.html"));
 assert.ok(!allowed.has("services/governance/noetfield_governance/private_corporate_crm.html"));
 assert.ok(!allowed.has("functions/health.js"));
 assert.ok(!allowed.has("version.json"));
 assert.ok(exactStaticDiff([{filename:"index.html",status:"modified"}],1,allowed));
 for(const filename of ["services/governance/noetfield_governance/private_corporate_crm.html",
  "governance/www-public-artifact-v1.json","scripts/www_pr_automerge_v1.mjs","functions/health.js","new-route/index.html"]){
  assert.ok(!exactStaticDiff([{filename,status:"modified"}],1,allowed));
 }
 for(const bad of [
  [{filename:"index.html",status:"removed"}],
  [{filename:"index.html",status:"renamed",previous_filename:"private.html"}],
  [{filename:"index.html",status:"modified"},{filename:"index.html",status:"modified"}]]){
  assert.ok(!exactStaticDiff(bad,bad.length,allowed));
 }
 assert.ok(!exactStaticDiff([{filename:"index.html",status:"modified"}],2,allowed));
 assert.ok(!exactStaticDiff([],201,allowed));
});

function fixture(opts={}){
 const calls=[],writes=[];let reads=0;
 const pr=opts.pr||currentPr(),t=opts.target||target();
 const runner={
  target:t,allowed,repository:repo,runId:"19",
  read(args){
   calls.push(args);
   const endpoint=args[1];
   if(args[0]==="api"&&endpoint.includes("/commits/"))return opts.associated||[pr];
   if(args[0]==="api"&&endpoint.includes("/files?"))return opts.files||[{filename:"index.html",status:"modified"}];
   if(args[0]==="api"&&endpoint.endsWith("/pulls/42"))return ++reads===2&&opts.changed?opts.changed:pr;
   if(args[0]==="pr"&&args[args.length-1].includes("mergeStateStatus"))
    return opts.view||{headRefOid:sha,baseRefName:"main",mergeable:"MERGEABLE",mergeStateStatus:"CLEAN",autoMergeRequest:null,statusCheckRollup:green};
   if(args[0]==="pr"&&args[args.length-1].includes("mergeCommit"))
    return opts.final||{state:"MERGED",baseRefName:"main",headRefOid:sha,mergeCommit:{oid:newSha}};
   assert.fail("unexpected lookup "+JSON.stringify(args));
  },
  write(args){writes.push(args)},
  readMain(){return writes.length?(opts.after||newSha):beforeSha}
 };
 const result=runAutomerge(runner);return {result,calls,writes};
}

test("actual orchestration selects only commit-associated exact PR, queues pinned SHA and real receipt",()=>{
 const unrelated={...currentPr(),number:43,head:{...currentPr().head,ref:"fix/unrelated"}};
 const {result,writes,calls}=fixture({associated:[unrelated,currentPr()]});
 assert.equal(result.status,"EXACT_MAIN_MERGED");
 assert.deepEqual(writes,[["pr","merge","42","--repo",repo,"--squash","--auto","--match-head-commit",sha]]);
 assert.equal(result.receipt.pr,42);assert.equal(result.receipt.after_sha,newSha);
 assert.ok(calls.every(x=>!x.includes("list")));
 assert.ok(calls.some(x=>x[1].includes("/commits/"+sha+"/pulls")));
 assert.ok(calls.every(x=>!x.includes("43")));
});

test("manual exact target never enumerates other PR or commit associations",()=>{
 const {result,writes,calls}=fixture({target:{number:42,sha,branch:null}});
 assert.equal(result.status,"EXACT_MAIN_MERGED");assert.equal(writes.length,1);
 assert.ok(!calls.some(x=>x[1].includes("/commits/")));
});

test("ambiguous association, fork, changed head/base, draft, backend path and incomplete checks cause no writes",()=>{
 const pr=currentPr(),view={headRefOid:sha,baseRefName:"main",mergeable:"MERGEABLE",mergeStateStatus:"CLEAN",autoMergeRequest:null,statusCheckRollup:green};
 for(const opts of [
  {associated:[pr,{...pr,number:43}]}, {associated:[]}, {associated:Array(100).fill(pr)},
  {pr:{...pr,head:{...pr.head,repo:{full_name:"fork/Noetfield"}}}},
  {pr:{...pr,draft:true}}, {pr:{...pr,base:{...pr.base,ref:"other"}}},
  {files:[{filename:"services/governance/noetfield_governance/private_corporate_crm.html",status:"modified"}]},
  {changed:{...pr,head:{...pr.head,sha:newSha}}},{changed:{...pr,base:{...pr.base,ref:"other"}}},
  {changed:{...pr,changed_files:2}},
  {view:{...view,statusCheckRollup:[check("repo-validate")]}},
  {view:{...view,autoMergeRequest:{enabledAt:"fixture"}}},
  {view:{...view,mergeStateStatus:"BEHIND"}},
  {view:{...view,headRefOid:newSha}},
 ]){
  const v=fixture(opts);assert.equal(v.writes.length,0,JSON.stringify(opts));assert.equal(v.result.receipt,null);
 }
});

test("queued but not observed exact source merge cannot authorize release",()=>{
 for(const opts of [
  {after:beforeSha},{final:{state:"OPEN",baseRefName:"main",headRefOid:sha,mergeCommit:null}},
  {final:{state:"MERGED",baseRefName:"main",headRefOid:"d".repeat(40),mergeCommit:{oid:newSha}}},
 ]){
  const {result,writes}=fixture(opts);assert.equal(writes.length,1);
  assert.equal(result.status,"EXACT_HEAD_QUEUED_NO_RELEASE");assert.equal(result.receipt,null);
 }
});

test("workflow never auto-merges via pushed branch, backend CI, or arbitrary untrusted code",()=>{
 assert.match(script,/"--squash","--auto","--match-head-commit"/);
 assert.equal((script.match(/"merge"/g)||[]).length,1);
 assert.doesNotMatch(script,/"pr",\s*"list"|--delete-branch/);
 assert.doesNotMatch(workflow,/Phase 3 Runtime Verification|Platform CI \(deploy-ready\)|gh pr merge/);
 assert.match(workflow,/ref: refs\/heads\/main/);
 assert.match(workflow,/persist-credentials: false/);
 assert.match(workflow,/github.event.workflow_run.event == 'pull_request'/);
 assert.match(workflow,/inputs.confirm_exact_www_pr/);
});

test("only observed exact completed main merge can authorize release",()=>{
 const merged=[{number:42,state:"MERGED",baseRefName:"main",headRefOid:sha,mergeCommit:{oid:newSha}}];
 const args={repository:repo,runId:"19",before:beforeSha,after:newSha,queued:[42],merged,expectedHead:sha};
 assert.equal(mergeReceipt(args).after_sha,newSha);
 assert.equal(mergeReceipt({...args,after:beforeSha}),null);
 assert.equal(mergeReceipt({...args,queued:[]}),null);
 assert.equal(mergeReceipt({...args,expectedHead:beforeSha}),null);
 assert.equal(mergeReceipt({...args,merged:[{...merged[0],state:"OPEN"}]}),null);
});
