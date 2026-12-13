const EDGE_NAME = "noetfield-platform-api-edge-canary";

function json(payload, status = 200) {
  return new Response(JSON.stringify(payload), {
    status,
    headers: {
      "content-type": "application/json; charset=utf-8",
      "cache-control": "no-store",
      "x-content-type-options": "nosniff",
    },
  });
}

function originUrl(origin, pathname, search) {
  const base = new URL(origin);
  if (base.protocol !== "https:" || base.username || base.password) {
    throw new Error("INVALID_ORIGIN");
  }
  base.pathname = pathname;
  base.search = search;
  base.hash = "";
  return base;
}

async function health(origin) {
  let upstream;
  try {
    const url = originUrl(origin, "/health", "");
    upstream = await fetch(new Request(url.toString(), {
      method: "GET",
      headers: { accept: "application/json", "cache-control": "no-cache" },
      redirect: "manual",
    }), { cf: { cacheTtl: 0, cacheEverything: false } });
  } catch {
    return json({ ok: false, edge: EDGE_NAME, code: "ORIGIN_UNAVAILABLE" }, 502);
  }

  let payload;
  try {
    payload = await upstream.json();
  } catch {
    return json({ ok: false, edge: EDGE_NAME, code: "ORIGIN_HEALTH_INVALID" }, 502);
  }

  const healthy = upstream.status === 200 &&
    payload?.status === "ok" &&
    payload?.service === "noetfield-platform";

  if (!healthy) {
    return json({
      ok: false,
      edge: EDGE_NAME,
      code: "ORIGIN_HEALTH_NOT_ACCEPTED",
      origin_status: upstream.status,
    }, 502);
  }

  return json({
    ok: true,
    edge: EDGE_NAME,
    service: "noetfield-platform",
    origin_status: upstream.status,
    origin_health: "PASS",
  });
}

export default {
  async fetch(request, env) {
    const configuredOrigin = env.ORIGIN;
    const incoming = new URL(request.url);

    if (!configuredOrigin) {
      return json({ ok: false, edge: EDGE_NAME, code: "ORIGIN_NOT_CONFIGURED" }, 500);
    }

    if (incoming.pathname === "/__edge/health") {
      if (request.method !== "GET" && request.method !== "HEAD") {
        return json({ ok: false, code: "METHOD_NOT_ALLOWED" }, 405);
      }
      return health(configuredOrigin);
    }

    let target;
    try {
      target = originUrl(configuredOrigin, incoming.pathname, incoming.search);
    } catch {
      return json({ ok: false, edge: EDGE_NAME, code: "INVALID_ORIGIN" }, 500);
    }

    try {
      const original = new Request(target.toString(), request);
      const headers = new Headers(original.headers);
      headers.set("x-forwarded-host", incoming.host);
      headers.set("x-forwarded-proto", incoming.protocol.slice(0, -1));
      headers.set("x-forwarded-port", incoming.protocol === "https:" ? "443" : "80");
      headers.set("x-noetfield-edge", EDGE_NAME);

      const upstreamRequest = new Request(original, {
        headers,
        redirect: "manual",
      });
      const upstream = await fetch(upstreamRequest, {
        cf: { cacheTtl: 0, cacheEverything: false },
      });

      const response = new Response(upstream.body, upstream);
      response.headers.set("x-noetfield-edge-canary", EDGE_NAME);
      response.headers.set("cache-control", "no-store");
      return response;
    } catch {
      return json({ ok: false, edge: EDGE_NAME, code: "ORIGIN_UNAVAILABLE" }, 502);
    }
  },
};
