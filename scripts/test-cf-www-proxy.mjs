#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

const root = path.resolve(path.dirname(new URL(import.meta.url).pathname), "..");
const source = fs.readFileSync(path.join(root, "infra/cf-www-proxy/src/worker.js"), "utf8");
const wrangler = fs.readFileSync(path.join(root, "infra/cf-www-proxy/wrangler.toml"), "utf8");
if (!wrangler.includes('compatibility_flags = ["cache_option_enabled"]')) {
  throw new Error("cache: no-store requires the cache_option_enabled Worker compatibility flag");
}
const moduleUrl = `data:text/javascript;base64,${Buffer.from(source).toString("base64")}`;
const worker = (await import(moduleUrl)).default;
const releaseSha = "626b9b68512b6c474f759bff134ca251b053960d";
const immutableOrigin = "https://a1b2c3d4.noetfield-www.pages.dev";

const apex = await worker.fetch(
  new Request("https://noetfield.com/about/?nf_rel_002=1"),
  { RELEASE_SHA: releaseSha },
);
if (apex.status !== 308) throw new Error(`apex status ${apex.status}`);
if (apex.headers.get("location") !== "https://www.noetfield.com/about/?nf_rel_002=1") {
  throw new Error(`apex location ${apex.headers.get("location")}`);
}
if (apex.headers.get("cache-control") !== "no-store, max-age=0, must-revalidate") {
  throw new Error(`apex cache policy ${apex.headers.get("cache-control")}`);
}
if (!apex.headers.get("strict-transport-security")?.includes("max-age=31536000")) {
  throw new Error(`apex missing HSTS: ${apex.headers.get("strict-transport-security")}`);
}

if (!wrangler.includes('pattern = "status.noetfield.com/*"')) {
  throw new Error("missing status worker route");
}
if (!wrangler.includes('STATUS_HOST = "status.noetfield.com"')) {
  throw new Error("missing status host binding");
}
const status = await worker.fetch(
  new Request("https://status.noetfield.com/?incident=1"),
  { RELEASE_SHA: releaseSha },
);
if (status.status !== 308) throw new Error(`status subdomain status ${status.status}`);
if (status.headers.get("location") !== "https://www.noetfield.com/status/?incident=1") {
  throw new Error(`status subdomain location ${status.headers.get("location")}`);
}

const originalFetch = globalThis.fetch;
let fetchedUrl = "";
let fetchedCacheMode = "";
globalThis.fetch = async (request, init) => {
  fetchedUrl = String(request);
  fetchedCacheMode = init?.cache || "";
  return new Response("<!doctype html><title>Current release</title>", {
    status: 200,
    headers: {
      "Content-Type": "text/html; charset=utf-8",
      "Cache-Control": "public, max-age=604800",
      Age: "300",
      "Access-Control-Allow-Origin": "*",
    },
  });
};
try {
  const response = await worker.fetch(
    new Request("https://www.noetfield.com/proof/?nf_rel_002=1"),
    { ORIGIN: immutableOrigin, RELEASE_SHA: releaseSha },
  );
  if (response.status !== 200) throw new Error(`proxy status ${response.status}`);
  if (fetchedUrl !== `${immutableOrigin}/proof/?nf_rel_002=1`) {
    throw new Error(`proxy target ${fetchedUrl}`);
  }
  if (fetchedCacheMode !== "no-store") {
    throw new Error(`immutable release origin cache mode ${fetchedCacheMode || "missing"}`);
  }
  if (response.headers.get("x-noetfield-proxy") !== "cf-www-proxy") {
    throw new Error("missing proxy identity header");
  }
  if (response.headers.get("x-noetfield-release") !== releaseSha) {
    throw new Error("missing exact release identity header");
  }
  if (response.headers.get("cache-control") !== "no-store, max-age=0, must-revalidate") {
    throw new Error(`html cache policy ${response.headers.get("cache-control")}`);
  }
  if (response.headers.get("cdn-cache-control") !== "no-store") {
    throw new Error("missing CDN no-store policy");
  }
  if (response.headers.get("cloudflare-cdn-cache-control") !== "no-store") {
    throw new Error("missing Cloudflare CDN no-store policy");
  }
  if (response.headers.has("age")) {
    throw new Error("stale origin age leaked through HTML response");
  }
  if (response.headers.has("x-robots-tag")) {
    throw new Error("public HTML must not inherit provider X-Robots-Tag noindex");
  }
  if (response.headers.has("access-control-allow-origin")) {
    throw new Error("public HTML must not expose wildcard CORS");
  }
  if (!response.headers.get("content-security-policy")?.includes("default-src 'self'")) {
    throw new Error(`missing CSP: ${response.headers.get("content-security-policy")}`);
  }
  const publicCsp = response.headers.get("content-security-policy") || "";
  if (publicCsp.includes("cdn.jsdelivr.net") || publicCsp.includes("supabase.co")) {
    throw new Error("OAuth CSP privileges must not leak to public pages");
  }
  for (const authPath of ["/auth/operator-bridge/", "/auth/customer-bridge/", "/auth/callback/", "/auth/sign-in/"]) {
    const authResponse = await worker.fetch(
      new Request("https://www.noetfield.com" + authPath),
      { ORIGIN: immutableOrigin, RELEASE_SHA: releaseSha },
    );
    const authCsp = authResponse.headers.get("content-security-policy") || "";
    if (!authCsp.includes("https://cdn.jsdelivr.net") ||
        !authCsp.includes("https://ldfruywifqnfpwsfgmdl.supabase.co") ||
        authCsp.includes("script-src 'unsafe-inline'")) {
      throw new Error("Auth route must allow only the needed external Google OAuth dependencies: " + authPath);
    }
  }
  if (response.headers.get("x-frame-options") !== "DENY") {
    throw new Error(`missing X-Frame-Options: ${response.headers.get("x-frame-options")}`);
  }
  if (!response.headers.get("strict-transport-security")?.includes("max-age=31536000")) {
    throw new Error(`missing HSTS: ${response.headers.get("strict-transport-security")}`);
  }
  if (!response.headers.get("permissions-policy")?.includes("camera=()")) {
    throw new Error(`missing Permissions-Policy: ${response.headers.get("permissions-policy")}`);
  }
} finally {
  globalThis.fetch = originalFetch;
}

globalThis.fetch = async (request) => {
  fetchedUrl = String(request);
  return new Response("<!doctype html><title>Workspace</title>", {
    status: 200,
    headers: {
      "Content-Type": "text/html; charset=utf-8",
      "X-Robots-Tag": "noindex",
    },
  });
};
try {
  const privatePage = await worker.fetch(
    new Request("https://www.noetfield.com/deterministic-api/workspace/"),
    { ORIGIN: immutableOrigin, RELEASE_SHA: releaseSha },
  );
  if (privatePage.headers.get("x-robots-tag") !== "noindex, nofollow") {
    throw new Error(`workspace must force noindex, got ${privatePage.headers.get("x-robots-tag")}`);
  }
  const publicApi = await worker.fetch(
    new Request("https://www.noetfield.com/deterministic-api/"),
    { ORIGIN: immutableOrigin, RELEASE_SHA: releaseSha },
  );
  if (publicApi.headers.has("x-robots-tag")) {
    throw new Error("product API landing must not send X-Robots-Tag");
  }
} finally {
  globalThis.fetch = originalFetch;
}

// Bing exact-host GET/HEAD must not follow the apex marketing redirect.
const verificationXml=fs.readFileSync(path.join(root,"BingSiteAuth.xml"),"utf8");
globalThis.fetch=async (target,init)=>{
  if(String(target)!==immutableOrigin+"/BingSiteAuth.xml")throw new Error("Unexpected verification target "+target);
  return new Response(init.method==="HEAD"?null:verificationXml,{status:200,headers:{"Content-Type":"application/xml","Cache-Control":"public, max-age=3600","Age":"300"}});
};
try {
  for(const host of ["noetfield.com","www.noetfield.com"]){
    for(const method of ["GET","HEAD"]){
      const res=await worker.fetch(new Request("https://"+host+"/BingSiteAuth.xml",{method}),{ORIGIN:immutableOrigin,RELEASE_SHA:releaseSha});
      if(res.status!==200||res.headers.has("location")||res.headers.get("cache-control")!=="no-store, max-age=0, must-revalidate")throw new Error("Bing direct verification failed "+host+" "+method);
      if(method==="GET"&&(await res.text())!==verificationXml)throw new Error("Bing XML changed");
    }
  }
} finally {globalThis.fetch=originalFetch;}

const missingRelease = await worker.fetch(
  new Request("https://www.noetfield.com/"),
  { ORIGIN: immutableOrigin },
);
if (missingRelease.status !== 503) {
  throw new Error(`missing release must fail closed, received ${missingRelease.status}`);
}

const mutableAlias = await worker.fetch(
  new Request("https://www.noetfield.com/"),
  { ORIGIN: "https://noetfield-www.pages.dev", RELEASE_SHA: releaseSha },
);
if (mutableAlias.status !== 503) {
  throw new Error(`mutable Pages alias must fail closed, received ${mutableAlias.status}`);
}

if (wrangler.includes('ORIGIN = "https://noetfield-www.pages.dev"')) {
  throw new Error("wrangler config must not default to the mutable Pages alias");
}
if (!wrangler.includes('RELEASE_SHA = "UNSET"')) {
  throw new Error("wrangler config missing fail-closed release placeholder");
}

console.log("test-cf-www-proxy: PASS");

// Explicit corporate namespace prevents delivery by the separate app route.
if (!wrangler.includes('pattern = "www.noetfield.com/solutions/offers/*"')) throw new Error("missing commercial offer route");
if (!wrangler.includes('pattern = "www.noetfield.com/api/health*"')) throw new Error("missing explicit canonical health route");
if (!wrangler.includes('pattern = "www.noetfield.com/solutions/*"')) throw new Error("missing explicit query-safe solutions route");
if (!wrangler.includes('pattern = "www.noetfield.com/onchain/*"')) throw new Error("missing explicit query-safe onchain route");
globalThis.fetch = async (target) => { fetchedUrl=String(target); return new Response('<title>Agent-Ready API / MCP Integration</title>',{status:200,headers:{"Content-Type":"text/html"}}); };
try {
 const path="/solutions/offers/agent-ready-api/";
 const res=await worker.fetch(new Request("https://www.noetfield.com"+path+"?source=partner"),{ORIGIN:immutableOrigin,RELEASE_SHA:releaseSha});
 if(res.status!==200||fetchedUrl!==immutableOrigin+path+"?source=partner"||!(await res.text()).includes("Agent-Ready API"))throw new Error("offer path routing drift");
}finally{globalThis.fetch=originalFetch;}
