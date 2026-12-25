import test from "node:test";
import assert from "node:assert/strict";
import { createHmac, generateKeyPairSync, sign } from "node:crypto";
import worker from "../src/index.js";

const ORIGIN = "https://crm.noetfield.com";
const INGEST_SECRET = "dtd-worker-ingest-secret-with-at-least-32-characters";
const STAGE_SECRET = "dtd-worker-stage-secret-with-at-least-32-characters";
const TEAM = "noetfield.cloudflareaccess.com";
const AUD = "access-application-audience-tag";

function makeEvent(overrides = {}) {
  const id = "b4af6652-c585-4f88-9f9c-3053e9be10b8";
  const lead = {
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
    status: "new",
    page: "/b2b-tech.html"
  };
  const event = {
    schema: "demand-to-deal.crm-event",
    schema_version: "1.1.0",
    id,
    event_id: id,
    event: "lead.created",
    event_type: "lead.created",
    idempotency_key: id,
    source_system: "demand-to-deal",
    lead,
    pipeline: { pipeline_key: "dtd_revenue_pipeline_v1", initial_stage: "diagnostic_requested" },
    attribution: { model: "session_first_last_non_direct_v1", first_touch: {}, last_non_direct_touch: {} },
    consent: { granted: true, marketing_opt_in: false, purpose: "review_and_respond_to_business_inquiry" },
    callbacks: { stage_update_url: "https://demand-to-deal.pages.dev/api/crm/stage" }
  };
  return { ...event, ...overrides };
}

function signedDtdRequest(event, secret = INGEST_SECRET) {
  const body = JSON.stringify(event);
  const timestamp = String(Math.floor(Date.now() / 1000));
  const signature = createHmac("sha256", secret).update(timestamp + "." + body).digest("hex");
  return new Request("https://crm-ingest.noetfield.com/api/corporate-crm/integrations/demand-to-deal/webhook", {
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

function fakeEnv({ duplicate = false, notification = false } = {}) {
  const rpcCalls = [];
  const env = {
    SUPABASE_URL: "https://project.supabase.co",
    SUPABASE_SERVICE_ROLE_KEY: "supabase-service-role-secret",
    DEMAND_TO_DEAL_WEBHOOK_SECRET: INGEST_SECRET,
    DEMAND_TO_DEAL_STAGE_WEBHOOK_SECRET: STAGE_SECRET,
    DTD_PUBLIC_ORIGIN: "https://demand-to-deal.pages.dev",
    RESEND_API_KEY: notification ? "resend-key" : "",
    RESEND_FROM: "Noetfield Intake <notifications@noetfield.com>",
    RESEND_TO: "operations@noetfield.com",
    CF_ACCESS_TEAM_DOMAIN: TEAM,
    CF_ACCESS_AUD_TAG: AUD,
    async rpc(name, args) { rpcCalls.push({ name, args }); }
  };
  return { env, rpcCalls, duplicate };
}

test("accepts a valid timestamped HMAC DTD event and calls canonical Supabase CRM RPC", async () => {
  const { env, rpcCalls } = fakeEnv();
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (url, init = {}) => {
    if (String(url).includes("/rest/v1/rpc/demand_to_deal_ingest")) {
      const args = JSON.parse(init.body);
      rpcCalls.push({ name: "demand_to_deal_ingest", args });
      return Response.json({
        duplicate: false, event_id: args.p_event.id,
        account_id: "00000000-0000-0000-0000-000000000001",
        person_id: "00000000-0000-0000-0000-000000000002",
        deal_id: "00000000-0000-0000-0000-000000000003",
        initial_stage: "NEW", notification_status: "not_configured"
      });
    }
    if (String(url).includes("/rest/v1/rpc/demand_to_deal_set_notification_status")) {
      rpcCalls.push({ name: "demand_to_deal_set_notification_status", args: JSON.parse(init.body) });
      return Response.json({ ok: true });
    }
    throw new Error("unexpected_fetch");
  };
  try {
    const response = await worker.fetch(signedDtdRequest(makeEvent()), env);
    const body = await response.json();
    assert.equal(response.status, 200);
    assert.equal(body.ok, true);
    assert.equal(body.initial_stage, "NEW");
    assert.equal(body.customer_message_sent, false);
    const ingest = rpcCalls.find((call) => call.name === "demand_to_deal_ingest");
    assert.ok(ingest);
    assert.equal(ingest.args.p_event.lead.lead_type, "diagnostic_request");
    assert.match(ingest.args.p_payload_sha256, /^[a-f0-9]{64}$/);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("rejects invalid signatures, stale signatures and marketing consent", async () => {
  const { env } = fakeEnv();
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => { throw new Error("must_not_reach_database"); };
  try {
    const invalid = signedDtdRequest(makeEvent());
    const bad = new Request(invalid.url, {
      method: "POST",
      headers: { ...Object.fromEntries(invalid.headers), "x-dtd-signature": "sha256=" + "0".repeat(64) },
      body: await invalid.clone().text()
    });
    assert.equal((await worker.fetch(bad, env)).status, 401);

    const event = makeEvent();
    event.consent.marketing_opt_in = true;
    assert.equal((await worker.fetch(signedDtdRequest(event), env)).status, 422);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("ingest hostname exposes only the signed inbound webhook", async () => {
  const { env } = fakeEnv();
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => Response.json({
    duplicate: false, event_id: "b4af6652-c585-4f88-9f9c-3053e9be10b8",
    account_id: "00000000-0000-0000-0000-000000000001",
    person_id: "00000000-0000-0000-0000-000000000002",
    deal_id: "00000000-0000-0000-0000-000000000003",
    initial_stage: "NEW", notification_status: "not_configured"
  });
  try {
    const admin = await worker.fetch(new Request("https://crm-ingest.noetfield.com/api/summary"), env);
    assert.equal(admin.status, 404);
    const root = await worker.fetch(new Request("https://crm-ingest.noetfield.com/"), env);
    assert.equal(root.status, 404);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("admin hostname refuses the public HMAC webhook route", async () => {
  const { env } = fakeEnv();
  const ingestRequest = signedDtdRequest(makeEvent());
  const adminRequest = new Request(
    "https://crm.noetfield.com/api/corporate-crm/integrations/demand-to-deal/webhook",
    {
      method: "POST",
      headers: Object.fromEntries(ingestRequest.headers),
      body: await ingestRequest.text()
    }
  );
  const response = await worker.fetch(
    adminRequest,
    { ...env, CF_ACCESS_TEAM_DOMAIN: TEAM, CF_ACCESS_AUD_TAG: AUD }
  );
  assert.equal(response.status, 404);
});

test("refuses admin APIs without a signed Cloudflare Access JWT", async () => {
  const { env } = fakeEnv();
  const response = await worker.fetch(new Request(ORIGIN + "/api/summary"), env);
  assert.equal(response.status, 401);
  assert.equal((await response.json()).error, "CLOUDFLARE_ACCESS_REQUIRED");
});

test("verifies the Cloudflare Access issuer, audience, signature and Noetfield email domain", async () => {
  const { publicKey, privateKey } = generateKeyPairSync("rsa", { modulusLength: 2048 });
  const jwk = publicKey.export({ format: "jwk" });
  const now = Math.floor(Date.now() / 1000);
  const header = Buffer.from(JSON.stringify({ alg: "RS256", typ: "JWT", kid: "test-kid" })).toString("base64url");
  const payload = Buffer.from(JSON.stringify({
    iss: "https://" + TEAM,
    aud: [AUD],
    email: "operator@noetfield.com",
    sub: "access-subject",
    iat: now,
    exp: now + 300
  })).toString("base64url");
  const message = header + "." + payload;
  const signature = sign("RSA-SHA256", Buffer.from(message), privateKey).toString("base64url");
  const token = message + "." + signature;
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => Response.json({ keys: [{ ...jwk, kid: "test-kid", kty: "RSA", alg: "RS256" }] });
  try {
    const { verifyCloudflareAccess } = await import("../src/index.js");
    const result = await verifyCloudflareAccess(new Request(ORIGIN + "/api/summary", {
      headers: {
        "cf-access-jwt-assertion": token,
        "cf-access-authenticated-user-email": "operator@noetfield.com"
      }
    }), { CF_ACCESS_TEAM_DOMAIN: TEAM, CF_ACCESS_AUD_TAG: AUD });
    assert.equal(result.ok, true);
    assert.equal(result.email, "operator@noetfield.com");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("rejects a validly signed Access identity outside the Noetfield domain", async () => {
  const { publicKey, privateKey } = generateKeyPairSync("rsa", { modulusLength: 2048 });
  const jwk = publicKey.export({ format: "jwk" });
  const now = Math.floor(Date.now() / 1000);
  const header = Buffer.from(JSON.stringify({ alg: "RS256", typ: "JWT", kid: "test-kid-2" })).toString("base64url");
  const payload = Buffer.from(JSON.stringify({
    iss: "https://" + "restricted.cloudflareaccess.com", aud: [AUD], email: "intruder@example.org",
    iat: now, exp: now + 300
  })).toString("base64url");
  const message = header + "." + payload;
  const signature = sign("RSA-SHA256", Buffer.from(message), privateKey).toString("base64url");
  const token = message + "." + signature;
  const originalFetch = globalThis.fetch;
  const otherTeam = "restricted.cloudflareaccess.com";
  globalThis.fetch = async () => Response.json({ keys: [{ ...jwk, kid: "test-kid-2", kty: "RSA", alg: "RS256" }] });
  try {
    const { verifyCloudflareAccess } = await import("../src/index.js");
    const result = await verifyCloudflareAccess(new Request(ORIGIN + "/api/summary", {
      headers: {
        "cf-access-jwt-assertion": token,
        "cf-access-authenticated-user-email": "intruder@example.org"
      }
    }), { CF_ACCESS_TEAM_DOMAIN: otherTeam, CF_ACCESS_AUD_TAG: AUD });
    assert.equal(result.ok, false);
    assert.equal(result.status, 401);
  } finally {
    globalThis.fetch = originalFetch;
  }
});
