const JSON_HEADERS = {
  "content-type": "application/json; charset=utf-8",
  "cache-control": "no-store",
  "x-content-type-options": "nosniff",
  "referrer-policy": "no-referrer",
  "x-frame-options": "DENY"
};
const MAX_BODY_BYTES = 32_768;
const SIGNATURE_WINDOW_SECONDS = 300;
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const NATIVE_STAGES = new Set([
  "NEW", "QUALIFYING", "DISCOVERY", "SCOPE_SENT", "NEGOTIATING",
  "SIGNED", "IN_DELIVERY", "DELIVERED", "RETAINED", "LOST"
]);

const accessJwksCache = new Map();

function json(data, status = 200, headers = {}) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { ...JSON_HEADERS, ...headers }
  });
}

function clean(value, max = 500) {
  if (typeof value !== "string") return "";
  return value.trim().replace(/[\u0000-\u001F\u007F]/g, "").slice(0, max);
}

function constantTimeEqual(left, right) {
  if (typeof left !== "string" || typeof right !== "string" || left.length !== right.length) return false;
  let mismatch = 0;
  for (let i = 0; i < left.length; i += 1) mismatch |= left.charCodeAt(i) ^ right.charCodeAt(i);
  return mismatch === 0;
}

function bytesToHex(bytes) {
  return Array.from(new Uint8Array(bytes), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

function fromBase64Url(value) {
  const padded = value.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - value.length % 4) % 4);
  const raw = atob(padded);
  return Uint8Array.from(raw, (character) => character.charCodeAt(0));
}

function decodeJwtPart(value) {
  return JSON.parse(new TextDecoder().decode(fromBase64Url(value)));
}

async function sha256Hex(value) {
  return bytesToHex(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(value)));
}

async function hmacSha256Hex(secret, message) {
  const key = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"]
  );
  return bytesToHex(await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(message)));
}

async function getAccessJwks(teamDomain) {
  const now = Date.now();
  const cached = accessJwksCache.get(teamDomain);
  if (cached && cached.expiresAt > now && cached.keys.length) return cached.keys;
  const response = await fetch("https://" + teamDomain + "/cdn-cgi/access/certs", {
    headers: { accept: "application/json" },
    cf: { cacheTtl: 300, cacheEverything: false }
  });
  if (!response.ok) throw new Error("ACCESS_JWKS_UNAVAILABLE");
  const payload = await response.json();
  if (!Array.isArray(payload.keys) || payload.keys.length === 0) throw new Error("ACCESS_JWKS_INVALID");
  accessJwksCache.set(teamDomain, { expiresAt: now + 5 * 60_000, keys: payload.keys });
  return payload.keys;
}

async function verifyCloudflareAccess(request, env) {
  const teamDomain = clean(env.CF_ACCESS_TEAM_DOMAIN, 180).replace(/^https?:\/\//i, "").replace(/\/$/, "").toLowerCase();
  const audience = clean(env.CF_ACCESS_AUD_TAG, 200);
  if (!teamDomain || !audience) return { ok: false, status: 503, error: "CRM_ADMIN_ACCESS_NOT_CONFIGURED" };

  const token = clean(request.headers.get("cf-access-jwt-assertion") || "", 16_384);
  const headerEmail = clean(request.headers.get("cf-access-authenticated-user-email") || "", 254).toLowerCase();
  if (!token || !headerEmail) return { ok: false, status: 401, error: "CLOUDFLARE_ACCESS_REQUIRED" };

  try {
    const parts = token.split(".");
    if (parts.length !== 3) throw new Error("JWT_FORMAT");
    const header = decodeJwtPart(parts[0]);
    const claims = decodeJwtPart(parts[1]);
    if (header.alg !== "RS256" || typeof header.kid !== "string") throw new Error("JWT_ALGORITHM");
    const keys = await getAccessJwks(teamDomain);
    const jwk = keys.find((key) => key.kid === header.kid && key.kty === "RSA");
    if (!jwk) throw new Error("JWT_KEY_NOT_FOUND");
    const publicKey = await crypto.subtle.importKey(
      "jwk",
      jwk,
      { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" },
      false,
      ["verify"]
    );
    const signedContent = new TextEncoder().encode(parts[0] + "." + parts[1]);
    const signature = fromBase64Url(parts[2]);
    const valid = await crypto.subtle.verify("RSASSA-PKCS1-v1_5", publicKey, signature, signedContent);
    if (!valid) throw new Error("JWT_SIGNATURE");

    const issuer = "https://" + teamDomain;
    const audiences = Array.isArray(claims.aud) ? claims.aud : [claims.aud];
    const email = clean(claims.email || "", 254).toLowerCase();
    const now = Math.floor(Date.now() / 1000);
    const acceptedIssuers = new Set([issuer, issuer + "/"]);
    if (!acceptedIssuers.has(claims.iss) || !audiences.includes(audience)
        || !Number.isFinite(claims.exp) || claims.exp <= now
        || (claims.nbf && Number(claims.nbf) > now + 30)
        || (claims.iat && Number(claims.iat) > now + 30)
        || !email || email !== headerEmail
        || !email.endsWith("@noetfield.com")) {
      throw new Error("JWT_CLAIMS");
    }
    return { ok: true, email };
  } catch {
    return { ok: false, status: 401, error: "CLOUDFLARE_ACCESS_INVALID" };
  }
}

async function requireAdmin(request, env) {
  const auth = await verifyCloudflareAccess(request, env);
  if (!auth.ok) return json({ error: auth.error }, auth.status);
  return auth;
}

function requireSameOrigin(request) {
  const origin = request.headers.get("origin");
  if (!origin) return false;
  try {
    return new URL(origin).origin === new URL(request.url).origin;
  } catch {
    return false;
  }
}

async function readJson(request, maximum = 8192) {
  const type = request.headers.get("content-type") || "";
  if (!type.toLowerCase().startsWith("application/json")) {
    return { ok: false, response: json({ error: "CONTENT_TYPE_JSON_REQUIRED" }, 415) };
  }
  const declaredLength = Number(request.headers.get("content-length") || 0);
  if (declaredLength > maximum) return { ok: false, response: json({ error: "BODY_TOO_LARGE" }, 413) };
  const raw = await request.text();
  if (new TextEncoder().encode(raw).byteLength > maximum) {
    return { ok: false, response: json({ error: "BODY_TOO_LARGE" }, 413) };
  }
  try {
    const value = JSON.parse(raw);
    if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("INVALID_JSON_OBJECT");
    return { ok: true, value, raw };
  } catch {
    return { ok: false, response: json({ error: "INVALID_JSON" }, 400) };
  }
}

async function supabaseRpc(env, name, args = {}) {
  const baseUrl = clean(env.SUPABASE_URL, 300).replace(/\/$/, "");
  const serviceKey = String(env.SUPABASE_SERVICE_ROLE_KEY || "");
  if (!baseUrl || !serviceKey) throw new Error("SUPABASE_RUNTIME_NOT_CONFIGURED");
  const response = await fetch(baseUrl + "/rest/v1/rpc/" + encodeURIComponent(name), {
    method: "POST",
    headers: {
      apikey: serviceKey,
      authorization: "Bearer " + serviceKey,
      "content-type": "application/json",
      accept: "application/json",
      "content-profile": "public",
      "accept-profile": "public"
    },
    body: JSON.stringify(args),
    cf: { cacheTtl: 0, cacheEverything: false }
  });
  const text = await response.text();
  let body = null;
  try { body = text ? JSON.parse(text) : null; } catch { body = null; }
  if (!response.ok) {
    const code = body && typeof body === "object" ? clean(body.code || body.message || "", 100) : "";
    throw new Error("SUPABASE_RPC_" + response.status + (code ? "_" + code : ""));
  }
  return body;
}

function safePublicCallback(env) {
  const origin = clean(env.DTD_PUBLIC_ORIGIN || "https://demand-to-deal.pages.dev", 300).replace(/\/$/, "");
  const parsed = new URL(origin);
  if (parsed.protocol !== "https:" || parsed.username || parsed.password || parsed.pathname !== "/") {
    throw new Error("DTD_PUBLIC_ORIGIN_INVALID");
  }
  return new URL("/api/crm/stage", parsed.origin).toString();
}

function validateDtdEvent(event, headers, expectedCallbackUrl) {
  const lead = event.lead;
  if (!lead || typeof lead !== "object" || Array.isArray(lead)) throw new Error("DTD_LEAD_REQUIRED");
  const leadId = clean(event.id, 80);
  if (!UUID_RE.test(leadId)
      || event.event_id !== leadId
      || event.idempotency_key !== leadId
      || clean(lead.id, 80) !== leadId
      || clean(headers.get("x-dtd-event-id") || "", 80) !== leadId) {
    throw new Error("DTD_EVENT_ID_MISMATCH");
  }
  if (event.schema !== "demand-to-deal.crm-event" || event.schema_version !== "1.1.0"
      || event.event !== "lead.created" || event.event_type !== "lead.created"
      || headers.get("x-dtd-event") !== "lead.created"
      || headers.get("x-dtd-version") !== "1.1.0"
      || event.source_system !== "demand-to-deal") {
    throw new Error("DTD_EVENT_SCHEMA_UNSUPPORTED");
  }
  const expectedStage = lead.lead_type === "discovery_call" ? "discovery_requested"
    : lead.lead_type === "diagnostic_request" ? "diagnostic_requested" : "";
  if (!expectedStage || event.pipeline?.initial_stage !== expectedStage) throw new Error("DTD_INITIAL_STAGE_INVALID");
  if (!clean(lead.name, 100) || !clean(lead.company, 200) || !clean(lead.industry, 100)
      || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(clean(lead.email, 254))) {
    throw new Error("DTD_REQUIRED_FIELDS_MISSING");
  }
  if (event.consent?.granted !== true || event.consent?.marketing_opt_in !== false) {
    throw new Error("DTD_CONSENT_INVALID");
  }
  if (!event.attribution || typeof event.attribution !== "object" || Array.isArray(event.attribution)) {
    throw new Error("DTD_ATTRIBUTION_REQUIRED");
  }
  if (event.callbacks?.stage_update_url !== expectedCallbackUrl) throw new Error("DTD_CALLBACK_URL_INVALID");
}

async function postStageCallback(callback, env) {
  const url = new URL(callback.callback_url);
  const expectedCallback = safePublicCallback(env);
  if (url.toString() !== expectedCallback) return { status: "failed", http_status: 0, stage: callback.stage };
  const secret = String(env.DEMAND_TO_DEAL_STAGE_WEBHOOK_SECRET || "");
  if (secret.length < 32) return { status: "failed", http_status: 0, stage: callback.stage };

  const deterministic = await sha256Hex(callback.lead_id + ":" + String(callback.revision));
  const uuidBytes = deterministic.match(/.{2}/g).map((value) => parseInt(value, 16));
  uuidBytes[6] = (uuidBytes[6] & 0x0f) | 0x50;
  uuidBytes[8] = (uuidBytes[8] & 0x3f) | 0x80;
  const hex = uuidBytes.slice(0, 16).map((value) => value.toString(16).padStart(2, "0")).join("");
  const eventId = [
    hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20, 32)
  ].join("-");
  const event = {
    event_id: eventId,
    lead_id: callback.lead_id,
    previous_stage: callback.previous_stage,
    stage: callback.stage,
    occurred_at: callback.occurred_at || new Date().toISOString(),
    actor: "Noetfield Corporate CRM",
    source: "noetfield_corporate_crm"
  };
  const body = JSON.stringify(event);
  const timestamp = String(Math.floor(Date.now() / 1000));
  const signature = await hmacSha256Hex(secret, timestamp + "." + body);
  try {
    const response = await fetch(expectedCallback, {
      method: "POST",
      redirect: "manual",
      headers: {
        "content-type": "application/json",
        accept: "application/json",
        "x-dtd-timestamp": timestamp,
        "x-dtd-signature": "sha256=" + signature,
        "x-dtd-event-id": eventId
      },
      body,
      signal: AbortSignal.timeout(10_000)
    });
    return { status: response.ok ? "delivered" : "failed", http_status: response.status, stage: callback.stage };
  } catch {
    return { status: "failed", http_status: 0, stage: callback.stage };
  }
}

async function recordCallbackResult(env, leadId, result) {
  await supabaseRpc(env, "demand_to_deal_set_callback_status", {
    p_lead_id: leadId,
    p_status: result.status,
    p_http_status: result.http_status || null,
    p_new_stage: result.status === "delivered" ? result.stage : null
  });
}

async function sendOpsNotification(env, details, eventId) {
  const apiKey = String(env.RESEND_API_KEY || "");
  const sender = clean(env.RESEND_FROM || "", 254);
  const recipient = clean(env.RESEND_TO || "", 254);
  if (!apiKey || !sender || !recipient) return { status: "not_configured", message_id: "", error: "" };

  const payload = {
    from: sender,
    to: [recipient],
    subject: "[DEMAND TO DEAL] New inbound — " + clean(details.account_name, 120),
    text: [
      "New inbound request recorded in the native Noetfield Corporate CRM.",
      "",
      "Company: " + clean(details.account_name, 200),
      "Contact: " + clean(details.contact_name, 100) + " <" + clean(details.contact_email, 254) + ">",
      "Offer: " + clean(details.offer, 80),
      "Deal ID: " + clean(String(details.deal_id || ""), 80),
      "Initial CRM stage: NEW",
      "DTD event ID: " + clean(eventId, 80),
      "",
      "Next action: review fit, assign an accountable owner, and confirm the next step.",
      "Internal operations notice only. No customer email was sent."
    ].join("\n")
  };
  try {
    const response = await fetch("https://api.resend.com/emails", {
      method: "POST",
      headers: {
        authorization: "Bearer " + apiKey,
        "content-type": "application/json",
        "idempotency-key": "demand-to-deal-lead-" + eventId
      },
      body: JSON.stringify(payload),
      signal: AbortSignal.timeout(15_000)
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok || !result.id) {
      return { status: "failed", message_id: "", error: "RESEND_HTTP_" + response.status };
    }
    return { status: "provider_accepted", message_id: clean(result.id, 160), error: "" };
  } catch {
    return { status: "failed", message_id: "", error: "RESEND_TRANSPORT_FAILED" };
  }
}

async function handleDtdWebhook(request, env) {
  const secret = String(env.DEMAND_TO_DEAL_WEBHOOK_SECRET || "");
  if (secret.length < 32) return json({ error: "DTD_WEBHOOK_NOT_CONFIGURED" }, 503);
  if (!env.SUPABASE_SERVICE_ROLE_KEY) return json({ error: "CRM_DATABASE_NOT_CONFIGURED" }, 503);
  const type = request.headers.get("content-type") || "";
  if (!type.toLowerCase().startsWith("application/json")) return json({ error: "CONTENT_TYPE_JSON_REQUIRED" }, 415);
  const declared = Number(request.headers.get("content-length") || 0);
  if (declared > MAX_BODY_BYTES) return json({ error: "BODY_TOO_LARGE" }, 413);
  const raw = await request.text();
  if (new TextEncoder().encode(raw).byteLength > MAX_BODY_BYTES) return json({ error: "BODY_TOO_LARGE" }, 413);

  const timestamp = clean(request.headers.get("x-dtd-timestamp") || "", 20);
  const signature = clean(request.headers.get("x-dtd-signature") || "", 80).toLowerCase();
  if (!/^\d{10}$/.test(timestamp) || !/^sha256=[a-f0-9]{64}$/.test(signature)) {
    return json({ error: "DTD_SIGNATURE_ENVELOPE_INVALID" }, 401);
  }
  if (Math.abs(Math.floor(Date.now() / 1000) - Number(timestamp)) > SIGNATURE_WINDOW_SECONDS) {
    return json({ error: "DTD_SIGNATURE_EXPIRED" }, 401);
  }
  const expected = "sha256=" + await hmacSha256Hex(secret, timestamp + "." + raw);
  if (!constantTimeEqual(signature, expected)) return json({ error: "DTD_SIGNATURE_INVALID" }, 401);

  let event;
  try { event = JSON.parse(raw); } catch { return json({ error: "DTD_JSON_INVALID" }, 400); }
  let callbackUrl;
  try {
    callbackUrl = safePublicCallback(env);
    validateDtdEvent(event, request.headers, callbackUrl);
  } catch (error) {
    return json({ error: clean(error.message || "DTD_EVENT_INVALID", 100) }, 422);
  }

  try {
    const inserted = await supabaseRpc(env, "demand_to_deal_ingest", {
      p_event: event,
      p_payload_sha256: await sha256Hex(raw),
      p_expected_callback_url: callbackUrl
    });
    if (!inserted || !inserted.event_id || !inserted.deal_id) throw new Error("CRM_INSERT_RESULT_INVALID");

    let notification = { status: inserted.notification_status || "not_configured", message_id: "" };
    if (!inserted.duplicate) {
      const details = {
        account_name: event.lead.company,
        contact_name: event.lead.name,
        contact_email: event.lead.email,
        offer: event.lead.lead_type === "diagnostic_request"
          ? "revenue_system_diagnostic" : "revenue_growth_consultation",
        deal_id: inserted.deal_id
      };
      notification = await sendOpsNotification(env, details, inserted.event_id);
      try {
        await supabaseRpc(env, "demand_to_deal_set_notification_status", {
          p_lead_id: inserted.event_id,
          p_status: notification.status,
          p_message_id: notification.message_id,
          p_error: notification.error || ""
        });
      } catch {
        console.error("DTD notification status could not be recorded");
      }
    }

    return json({
      ok: true,
      duplicate: inserted.duplicate === true,
      event_id: inserted.event_id,
      account_id: inserted.account_id,
      person_id: inserted.person_id,
      deal_id: inserted.deal_id,
      initial_stage: "NEW",
      notification_status: notification.status,
      customer_message_sent: false,
      payment_created: false,
      marketing_consent: false
    }, 200);
  } catch (error) {
    console.error("DTD CRM ingest failed:", clean(error.message || "INGEST_FAILED", 140));
    return json({ error: "CRM_INGEST_TEMPORARILY_UNAVAILABLE" }, 503);
  }
}

async function handleHealth(env) {
  try {
    const health = await supabaseRpc(env, "demand_to_deal_health", {});
    if (health?.ok !== true || health?.crm_schema !== true) {
      return json({ ok: false, service: "noetfield-dtd-crm", database: "not_ready" }, 503);
    }
    return json({ ok: true, service: "noetfield-dtd-crm", database: "supabase-postgres" });
  } catch {
    return json({ ok: false, service: "noetfield-dtd-crm", database: "unavailable" }, 503);
  }
}

async function handleAdminApi(request, env, url, user) {
  if (request.method === "GET" && url.pathname === "/api/summary") {
    const days = Number(url.searchParams.get("days") || 90);
    try {
      return json(await supabaseRpc(env, "demand_to_deal_summary", { p_days: days }));
    } catch {
      return json({ error: "REVENUE_SUMMARY_UNAVAILABLE" }, 503);
    }
  }

  if (request.method === "GET" && url.pathname === "/api/deals") {
    const limit = Math.min(200, Math.max(1, Number(url.searchParams.get("limit") || 100)));
    try {
      return json(await supabaseRpc(env, "demand_to_deal_deals", { p_limit: limit }));
    } catch {
      return json({ error: "CRM_DEALS_UNAVAILABLE" }, 503);
    }
  }

  const stageMatch = url.pathname.match(/^\/api\/deals\/([0-9a-f-]{36})\/stage$/i);
  if (request.method === "POST" && stageMatch) {
    if (!UUID_RE.test(stageMatch[1])) return json({ error: "DEAL_ID_INVALID" }, 422);
    if (!requireSameOrigin(request)) return json({ error: "SAME_ORIGIN_REQUIRED" }, 403);
    const body = await readJson(request);
    if (!body.ok) return body.response;
    const value = body.value;
    if (!NATIVE_STAGES.has(value.stage)) return json({ error: "DEAL_STAGE_INVALID" }, 422);
    try {
      const result = await supabaseRpc(env, "demand_to_deal_update_stage", {
        p_deal_id: stageMatch[1],
        p_expected_revision: Number(value.expected_revision),
        p_stage: value.stage,
        p_owner: clean(value.owner || user.email, 120),
        p_next_action: clean(value.next_action || "", 400),
        p_next_date: value.next_date || null,
        p_estimated_minor: Number(value.estimated_minor || 0),
        p_summary: clean(value.summary || "", 2200),
        p_accepted_scope_url: clean(value.accepted_scope_url || "", 1000)
      });
      const callback = result?.callback;
      let callbackResult = { status: "no_equivalent_stage" };
      if (callback) {
        const sent = await postStageCallback({
          ...callback,
          callback_url: callback.callback_url,
          lead_id: callback.lead_id
        }, env);
        callbackResult = sent;
        try {
          await recordCallbackResult(env, callback.lead_id, sent);
        } catch {
          console.error("CRM stage callback status update failed");
        }
      }
      return json({ ok: true, result, callback: callbackResult });
    } catch (error) {
      const message = clean(error.message || "DEAL_UPDATE_FAILED", 140);
      const status = /REVISION_CONFLICT/.test(message) ? 409
        : /SCOPE_EVIDENCE_REQUIRED|INVALID_DEAL_UPDATE/.test(message) ? 422
        : /NOT_FOUND/.test(message) ? 404 : 503;
      return json({ error: message }, status);
    }
  }

  const syncMatch = url.pathname.match(/^\/api\/deals\/([0-9a-f-]{36})\/sync-stage$/i);
  if (request.method === "POST" && syncMatch) {
    if (!UUID_RE.test(syncMatch[1])) return json({ error: "DEAL_ID_INVALID" }, 422);
    if (!requireSameOrigin(request)) return json({ error: "SAME_ORIGIN_REQUIRED" }, 403);
    try {
      const callback = await supabaseRpc(env, "demand_to_deal_stage_callback_for_deal", {
        p_deal_id: syncMatch[1]
      });
      if (!callback) return json({ ok: true, status: "no_equivalent_stage" });
      const sent = await postStageCallback(callback, env);
      await recordCallbackResult(env, callback.lead_id, sent);
      return json({ ok: sent.status === "delivered", callback: sent }, sent.status === "delivered" ? 200 : 502);
    } catch {
      return json({ error: "STAGE_CALLBACK_RETRY_FAILED" }, 503);
    }
  }

  const notificationMatch = url.pathname.match(/^\/api\/notifications\/([0-9a-f-]{36})\/retry$/i);
  if (request.method === "POST" && notificationMatch) {
    if (!UUID_RE.test(notificationMatch[1])) return json({ error: "LEAD_ID_INVALID" }, 422);
    if (!requireSameOrigin(request)) return json({ error: "SAME_ORIGIN_REQUIRED" }, 403);
    try {
      const details = await supabaseRpc(env, "demand_to_deal_notification_details", {
        p_lead_id: notificationMatch[1]
      });
      if (!details?.lead_id) return json({ error: "DTD_EVENT_NOT_FOUND" }, 404);
      const result = await sendOpsNotification(env, details, details.event_id);
      await supabaseRpc(env, "demand_to_deal_set_notification_status", {
        p_lead_id: details.lead_id,
        p_status: result.status,
        p_message_id: result.message_id,
        p_error: result.error || ""
      });
      return json({ ok: result.status === "provider_accepted", notification: result });
    } catch {
      return json({ error: "NOTIFICATION_RETRY_FAILED" }, 503);
    }
  }

  return json({ error: "NOT_FOUND" }, 404);
}

async function withSecureAssetHeaders(request, env) {
  if (!env.ASSETS) return json({ error: "ASSETS_NOT_CONFIGURED" }, 404);
  const assetResponse = await env.ASSETS.fetch(request);
  const response = new Response(assetResponse.body, assetResponse);
  response.headers.set("x-content-type-options", "nosniff");
  response.headers.set("referrer-policy", "no-referrer");
  response.headers.set("x-frame-options", "DENY");
  response.headers.set("content-security-policy", "default-src 'self'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'; object-src 'none'; img-src 'self' data:; style-src 'self'; script-src 'self'; connect-src 'self'; upgrade-insecure-requests");
  if (new URL(request.url).pathname === "/" || new URL(request.url).pathname.endsWith(".html")) {
    response.headers.set("cache-control", "no-store");
  }
  return response;
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method === "GET" && url.pathname === "/health") return handleHealth(env);

    // The ingestion hostname has exactly one public HMAC-authenticated route and no UI.
    if (url.hostname === "crm-ingest.noetfield.com") {
      if (url.pathname === "/api/corporate-crm/integrations/demand-to-deal/webhook") {
        if (request.method !== "POST") return json({ error: "METHOD_NOT_ALLOWED" }, 405);
        return handleDtdWebhook(request, env);
      }
      return json({ error: "NOT_FOUND" }, 404);
    }

    // The operator hostname is protected independently by Cloudflare Access JWT validation.
    if (url.hostname !== "crm.noetfield.com") return json({ error: "HOST_NOT_ALLOWED" }, 404);
    if (url.pathname === "/api/corporate-crm/integrations/demand-to-deal/webhook") {
      return json({ error: "INGEST_HOST_REQUIRED" }, 404);
    }
    if (url.pathname.startsWith("/api/")) {
      const user = await requireAdmin(request, env);
      if (user instanceof Response) return user;
      return handleAdminApi(request, env, url, user);
    }
    if (request.method !== "GET" && request.method !== "HEAD") {
      return json({ error: "METHOD_NOT_ALLOWED" }, 405);
    }
    const user = await requireAdmin(request, env);
    if (user instanceof Response) return user;
    return withSecureAssetHeaders(request, env);
  }
};

export {
  constantTimeEqual,
  hmacSha256Hex,
  verifyCloudflareAccess,
  validateDtdEvent,
  safePublicCallback
};
