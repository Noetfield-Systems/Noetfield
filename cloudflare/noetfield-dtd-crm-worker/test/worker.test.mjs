import test from "node:test";
import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";
import { readFileSync } from "node:fs";
import { createHmac, createHash, generateKeyPairSync, sign } from "node:crypto";
import worker from "../src/index.js";

const INGEST_SECRET = "dtd-worker-ingest-secret-with-at-least-32-characters";
const STAGE_SECRET = "dtd-worker-stage-secret-with-at-least-32-characters";
const TEAM = "noetfield.cloudflareaccess.com";
const AUD = "access-application-audience-tag";

function makeEvent() {
  const id = "b4af6652-c585-4f88-9f9c-3053e9be10b8";
  return {
    schema: "demand-to-deal.crm-event",
    schema_version: "1.1.0",
    id,
    event_id: id,
    event: "lead.created",
    event_type: "lead.created",
    idempotency_key: id,
    source_system: "demand-to-deal",
    lead: {
      id,
      lead_type: "diagnostic_request",
      name: "Alex Morgan",
      email: "alex@example.org",
      company: "Example Systems",
      industry: "B2B technology / SaaS",
      website: "https://example.org",
      priority: "Improve pipeline",
      crm: "HubSpot",
      opportunity_volume: "10-25",
      budget: "C$5,000-10,000",
      goal: "Improve qualified pipeline and follow-up",
      page: "/b2b-tech.html"
    },
    pipeline: { pipeline_key: "dtd_revenue_pipeline_v1", initial_stage: "diagnostic_requested" },
    attribution: { model: "session_first_last_non_direct_v1", first_touch: {}, last_non_direct_touch: {} },
    consent: { granted: true, marketing_opt_in: false, purpose: "review_and_respond_to_business_inquiry" },
    callbacks: { stage_update_url: "https://demand-to-deal.pages.dev/api/crm/stage" }
  };
}

function fakeD1() {
  const state = { event: null, batchCalls: [], firstCalls: [], runCalls: [] };
  const db = {
    state,
    prepare(sql) {
      const statement = {
        sql,
        values: [],
        bind(...values) { this.values = values; return this; },
        async first() {
          state.firstCalls.push({ sql: this.sql, values: this.values });
          if (this.sql.includes("FROM corp_crm_dtd_events WHERE lead_id")) return state.event;
          if (this.sql.includes("FROM leads WHERE id")) {
            return {
              id: "b4af6652-c585-4f88-9f9c-3053e9be10b8",
              lead_type: "diagnostic_request",
              name: "Alex Morgan",
              email: "alex@example.org",
              company: "Example Systems"
            };
          }
          if (this.sql.includes("FROM corp_crm_deals")) return null;
          return null;
        },
        async all() { return { success: true, results: [] }; },
        async run() { state.runCalls.push({ sql: this.sql, values: this.values }); return { success: true, meta: { changes: 1 } }; }
      };
      return statement;
    },
    async batch(statements) {
      state.batchCalls.push(statements.map((s) => ({ sql: s.sql, values: s.values })));
      const accountId = statements[0].values[0];
      const personId = statements[1].values[0];
      const dealId = statements[2].values[0];
      const eventValues = statements[4].values;
      state.event = {
        event_id: eventValues[0],
        lead_id: eventValues[1],
        payload_sha256: eventValues[2],
        account_id: accountId,
        person_id: personId,
        deal_id: dealId,
        notification_status: "not_configured"
      };
      return statements.map(() => ({ success: true, meta: { changes: 1 } }));
    }
  };
  return db;
}

function makeEnv(db = fakeD1(), extra = {}) {
  return {
    CRM_DB: db,
    DEMAND_TO_DEAL_WEBHOOK_SECRET: INGEST_SECRET,
    DEMAND_TO_DEAL_STAGE_WEBHOOK_SECRET: STAGE_SECRET,
    DTD_PUBLIC_ORIGIN: "https://demand-to-deal.pages.dev",
    CRM_OWNER: "Noetfield Revenue",
    CF_ACCESS_TEAM_DOMAIN: TEAM,
    CF_ACCESS_AUD_TAG: AUD,
    ...extra
  };
}

function signedDtdRequest(event, secret = INGEST_SECRET, host = "crm-ingest.noetfield.com") {
  const body = JSON.stringify(event);
  const timestamp = String(Math.floor(Date.now() / 1000));
  const signature = createHmac("sha256", secret).update(timestamp + "." + body).digest("hex");
  return new Request("https://" + host + "/api/corporate-crm/integrations/demand-to-deal/webhook", {
    method: "POST",
    headers: {
      "content-type": "application/json",
      "x-dtd-event": "lead.created",
      "x-dtd-version": "1.1.0",
      "x-dtd-timestamp": timestamp,
      "x-dtd-event-id": event.id,
      "x-dtd-signature": "sha256=" + signature,
      "idempotency-key": event.id
    },
    body
  });
}

test("accepts signed DTD intake and writes the canonical account/contact/deal/event batch to D1", async () => {
  const db = fakeD1();
  const env = makeEnv(db);
  const response = await worker.fetch(signedDtdRequest(makeEvent()), env);
  const body = await response.json();
  assert.equal(response.status, 200);
  assert.equal(body.ok, true);
  assert.equal(body.duplicate, false);
  assert.equal(body.initial_stage, "NEW");
  assert.equal(body.customer_message_sent, false);
  assert.equal(db.state.batchCalls.length, 1);
  assert.equal(db.state.batchCalls[0].length, 5);
  assert.match(db.state.batchCalls[0][0].sql, /corp_crm_accounts/);
  assert.match(db.state.batchCalls[0][1].sql, /corp_crm_people/);
  assert.match(db.state.batchCalls[0][2].sql, /corp_crm_deals/);
  assert.match(db.state.batchCalls[0][4].sql, /corp_crm_dtd_events/);
});

test("replays the same DTD event idempotently without a second D1 write batch", async () => {
  const db = fakeD1();
  const env = makeEnv(db);
  const event = makeEvent();
  const first = await worker.fetch(signedDtdRequest(event), env);
  const replay = await worker.fetch(signedDtdRequest(event), env);
  assert.equal(first.status, 200);
  assert.equal(replay.status, 200);
  assert.equal((await replay.json()).duplicate, true);
  assert.equal(db.state.batchCalls.length, 1);
});

test("rejects event UUID reuse with a different payload hash", async () => {
  const db = fakeD1();
  const env = makeEnv(db);
  const event = makeEvent();
  assert.equal((await worker.fetch(signedDtdRequest(event), env)).status, 200);
  const changed = { ...event, lead: { ...event.lead, company: "Different Company Ltd" } };
  const replay = await worker.fetch(signedDtdRequest(changed), env);
  assert.equal(replay.status, 409);
  assert.equal((await replay.json()).error, "LEAD_ID_PAYLOAD_CONFLICT");
  assert.equal(db.state.batchCalls.length, 1);
});

test("rejects invalid HMAC, stale timestamp and marketing-consent escalation", async () => {
  const db = fakeD1();
  const env = makeEnv(db);
  const originalFetch = globalThis.fetch;
  const event = makeEvent();
  const valid = signedDtdRequest(event);
  const raw = await valid.clone().text();
  const bad = new Request(valid.url, {
    method: "POST",
    headers: { ...Object.fromEntries(valid.headers), "x-dtd-signature": "sha256=" + "0".repeat(64) },
    body: raw
  });
  try {
    assert.equal((await worker.fetch(bad, env)).status, 401);
    const staleTimestamp = String(Math.floor(Date.now() / 1000) - 600);
    const staleSignature = createHmac("sha256", INGEST_SECRET).update(staleTimestamp + "." + raw).digest("hex");
    const stale = new Request(valid.url, {
      method: "POST",
      headers: { ...Object.fromEntries(valid.headers), "x-dtd-timestamp": staleTimestamp, "x-dtd-signature": "sha256=" + staleSignature },
      body: raw
    });
    assert.equal((await worker.fetch(stale, env)).status, 401);
    const escalated = makeEvent();
    escalated.consent.marketing_opt_in = true;
    assert.equal((await worker.fetch(signedDtdRequest(escalated), env)).status, 422);
    assert.equal(db.state.batchCalls.length, 0);
  } finally { globalThis.fetch = originalFetch; }
});

test("requires matching durable D1 lead record before CRM creation", async () => {
  const db = fakeD1();
  db.prepare = function(sql) {
    return {
      sql, values: [],
      bind(...values) { this.values = values; return this; },
      async first() {
        if (sql.includes("FROM corp_crm_dtd_events WHERE lead_id")) return null;
        if (sql.includes("FROM leads WHERE id")) return null;
        return null;
      }
    };
  };
  const response = await worker.fetch(signedDtdRequest(makeEvent()), makeEnv(db));
  assert.equal(response.status, 409);
  assert.equal((await response.json()).error, "DTD_SOURCE_LEAD_NOT_FOUND_OR_MISMATCHED");
});

test("the ingest hostname exposes no admin API or dashboard", async () => {
  const env = makeEnv();
  const admin = await worker.fetch(new Request("https://crm-ingest.noetfield.com/api/summary"), env);
  const root = await worker.fetch(new Request("https://crm-ingest.noetfield.com/"), env);
  assert.equal(admin.status, 404);
  assert.equal(root.status, 404);
});

test("the admin hostname rejects the public HMAC webhook route", async () => {
  const env = makeEnv();
  const incoming = signedDtdRequest(makeEvent());
  const response = await worker.fetch(new Request(
    "https://crm.noetfield.com/api/corporate-crm/integrations/demand-to-deal/webhook",
    { method: "POST", headers: Object.fromEntries(incoming.headers), body: await incoming.text() }
  ), env);
  assert.equal(response.status, 404);
});

test("refuses admin APIs without a signed Cloudflare Access JWT", async () => {
  const response = await worker.fetch(new Request("https://crm.noetfield.com/api/summary"), makeEnv());
  assert.equal(response.status, 401);
  assert.equal((await response.json()).error, "CLOUDFLARE_ACCESS_REQUIRED");
});

test("verifies Cloudflare Access issuer, audience, signature and the Noetfield email domain", async () => {
  const { publicKey, privateKey } = generateKeyPairSync("rsa", { modulusLength: 2048 });
  const jwk = publicKey.export({ format: "jwk" });
  const now = Math.floor(Date.now() / 1000);
  const header = Buffer.from(JSON.stringify({ alg: "RS256", typ: "JWT", kid: "test-kid" })).toString("base64url");
  const payload = Buffer.from(JSON.stringify({ iss: "https://" + TEAM, aud: [AUD], email: "operator@noetfield.com", iat: now, exp: now + 300 })).toString("base64url");
  const message = header + "." + payload;
  const token = message + "." + sign("RSA-SHA256", Buffer.from(message), privateKey).toString("base64url");
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => Response.json({ keys: [{ ...jwk, kid: "test-kid", kty: "RSA", alg: "RS256" }] });
  try {
    const { verifyCloudflareAccess } = await import("../src/index.js");
    const result = await verifyCloudflareAccess(new Request("https://crm.noetfield.com/api/summary", {
      headers: { "cf-access-jwt-assertion": token, "cf-access-authenticated-user-email": "operator@noetfield.com" }
    }), { CF_ACCESS_TEAM_DOMAIN: TEAM, CF_ACCESS_AUD_TAG: AUD });
    assert.equal(result.ok, true);
    assert.equal(result.email, "operator@noetfield.com");
  } finally { globalThis.fetch = originalFetch; }
});

test("rejects a validly signed Access token for an outside Noetfield identity", async () => {
  const { publicKey, privateKey } = generateKeyPairSync("rsa", { modulusLength: 2048 });
  const jwk = publicKey.export({ format: "jwk" });
  const team = "different-noetfield.cloudflareaccess.com";
  const now = Math.floor(Date.now() / 1000);
  const header = Buffer.from(JSON.stringify({ alg: "RS256", typ: "JWT", kid: "outside-kid" })).toString("base64url");
  const payload = Buffer.from(JSON.stringify({ iss: "https://" + team, aud: [AUD], email: "intruder@example.org", iat: now, exp: now + 300 })).toString("base64url");
  const message = header + "." + payload;
  const token = message + "." + sign("RSA-SHA256", Buffer.from(message), privateKey).toString("base64url");
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => Response.json({ keys: [{ ...jwk, kid: "outside-kid", kty: "RSA", alg: "RS256" }] });
  try {
    const { verifyCloudflareAccess } = await import("../src/index.js");
    const result = await verifyCloudflareAccess(new Request("https://crm.noetfield.com/api/summary", {
      headers: { "cf-access-jwt-assertion": token, "cf-access-authenticated-user-email": "intruder@example.org" }
    }), { CF_ACCESS_TEAM_DOMAIN: team, CF_ACCESS_AUD_TAG: AUD });
    assert.equal(result.ok, false);
    assert.equal(result.status, 401);
  } finally { globalThis.fetch = originalFetch; }
});

test("the CRM Worker health route declares Cloudflare D1 as its database", async () => {
  const db = fakeD1();
  db.prepare = (sql) => ({ sql, first: async () => ({ ok: 1 }) });
  const response = await worker.fetch(new Request("https://crm-ingest.noetfield.com/health"), makeEnv(db));
  const body = await response.json();
  assert.equal(response.status, 200);
  assert.equal(body.database, "cloudflare-d1");
});

test("www intake persists one durable SQLite-backed CRM record, handles races and rejects changed replays", async () => {
  const database = new DatabaseSync(":memory:");
  database.exec("PRAGMA foreign_keys=ON; CREATE TABLE leads(id TEXT PRIMARY KEY);");
  database.exec(readFileSync(new URL("../migrations/0001_corporate_crm.sql", import.meta.url), "utf8"));
  let batchCount=0;
  const db={
    prepare(sql) {
      return {sql,values:[],bind(...v){this.values=v;return this;},
        async first(){return database.prepare(this.sql).get(...this.values)||null;}};
    },
    async batch(statements){
      batchCount++;
      database.exec("BEGIN");
      try {for(const st of statements)database.prepare(st.sql).run(...st.values);database.exec("COMMIT");}
      catch(error){database.exec("ROLLBACK");throw error;}
      return statements.map(()=>({success:true}));
    }
  };
  const payload={organization:"Synthetic Example",contact_name:"Synthetic Contact",contact_email:"e2e@example.invalid",
    message:"Automated offline intake fixture",request_id:"RID-E2E-123456789",sku:"general",vector:"contact",
    metadata:{form_id:"nf_intake_e2e",topic:"e2e",intake_kind:"test"}};
  const make=(body=payload)=>new Request("https://crm-ingest.noetfield.com/api/intake",
    {method:"POST",headers:{"content-type":"application/json"},body:JSON.stringify(body)});
  const env=makeEnv(db);
  const [first,second]=await Promise.all([worker.fetch(make(),env),worker.fetch(make(),env)]);
  const receipts=await Promise.all([first.json(),second.json()]);
  assert.equal(first.status,200);assert.equal(second.status,200);
  assert.equal(receipts.filter(r=>r.deduped===false).length,1);
  assert.equal(receipts.filter(r=>r.deduped===true).length,1);
  assert.equal(receipts[0].intake_id,receipts[1].intake_id);
  for(const receipt of receipts){
    assert.match(receipt.intake_id,/^INT-[A-F0-9]{12}$/);
    assert.equal(receipt.intake_persisted,true);assert.equal(receipt.intake_kind,"test");
    for(const field of ["account_id","person_id","deal_id","stage"])assert.equal(Object.hasOwn(receipt,field),false);
  }
  for(const table of ["corp_crm_accounts","corp_crm_people","corp_crm_deals","corp_crm_activities"])
    assert.equal(database.prepare("SELECT count(*) AS n FROM "+table).get().n,1);
  const conflicts=await Promise.all([
    worker.fetch(make({...payload,message:"Different content"}),env),
    worker.fetch(make({...payload,contact_email:"other@example.invalid"}),env),
    worker.fetch(make({...payload,metadata:{...payload.metadata,role:"changed"}}),env)
  ]);
  for(const response of conflicts){assert.equal(response.status,409);assert.equal((await response.json()).intake_persisted,false);}
  const replay=await worker.fetch(make({...payload,metadata:{intake_kind:"test",topic:"e2e",form_id:"nf_intake_e2e"}}),env);
  assert.equal(replay.status,200);assert.equal((await replay.json()).deduped,true);
  const status=await worker.fetch(new Request("https://crm-ingest.noetfield.com/api/intake/status?request_id=RID-E2E-123456789"),env);
  const statusBody=await status.json();assert.equal(status.status,200);assert.equal(statusBody.intake_id,receipts[0].intake_id);
  for(const field of ["account_id","person_id","deal_id","stage","created_at"])assert.equal(Object.hasOwn(statusBody,field),false);
  const priorBatches=batchCount;
  const invalid=await worker.fetch(make({...payload,request_id:"bad"}),env);
  assert.equal(invalid.status,422);assert.equal(batchCount,priorBatches);
  database.close();
});

test("www intake rejects missing required fields without persisting", async () => {
  const response = await worker.fetch(new Request("https://crm-ingest.noetfield.com/api/intake", {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ organization: "X" }) }), makeEnv());
  assert.equal(response.status, 422);
  assert.equal((await response.json()).intake_persisted, false);
});
