import test from "node:test";
import assert from "node:assert/strict";
import worker from "../src/index.js";

test("health accepts only the canonical Noetfield Platform health identity", async () => {
  const originalFetch = globalThis.fetch;
  let calledUrl = "";
  try {
    globalThis.fetch = async (request) => {
      calledUrl = request.url;
      return Response.json({ status: "ok", service: "noetfield-platform" }, { status: 200 });
    };

    const response = await worker.fetch(
      new Request("https://canary.workers.dev/__edge/health"),
      { ORIGIN: "https://origin.example.test" },
    );
    const body = await response.json();

    assert.equal(calledUrl, "https://origin.example.test/health");
    assert.equal(response.status, 200);
    assert.equal(body.ok, true);
    assert.equal(body.service, "noetfield-platform");
    assert.equal(body.origin_health, "PASS");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("API forwarding preserves method, path, query, authorization and request body", async () => {
  const originalFetch = globalThis.fetch;
  let observed;
  try {
    globalThis.fetch = async (request) => {
      observed = {
        url: request.url,
        method: request.method,
        authorization: request.headers.get("authorization"),
        forwardedHost: request.headers.get("x-forwarded-host"),
        forwardedProto: request.headers.get("x-forwarded-proto"),
        body: await request.text(),
      };
      return Response.json({ accepted: true }, { status: 202 });
    };

    const response = await worker.fetch(
      new Request("https://canary.workers.dev/api/public/intake?source=edge", {
        method: "POST",
        headers: {
          authorization: "Bearer example-token",
          "content-type": "application/json",
        },
        body: JSON.stringify({ intent: "test" }),
      }),
      { ORIGIN: "https://origin.example.test" },
    );

    assert.equal(response.status, 202);
    assert.equal(observed.url, "https://origin.example.test/api/public/intake?source=edge");
    assert.equal(observed.method, "POST");
    assert.equal(observed.authorization, "Bearer example-token");
    assert.equal(observed.forwardedHost, "canary.workers.dev");
    assert.equal(observed.forwardedProto, "https");
    assert.deepEqual(JSON.parse(observed.body), { intent: "test" });
    assert.equal(response.headers.get("x-noetfield-edge-canary"), "noetfield-platform-api-edge-canary");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("health fails closed when the origin identity is not accepted", async () => {
  const originalFetch = globalThis.fetch;
  try {
    globalThis.fetch = async () =>
      Response.json({ status: "ok", service: "different-service" }, { status: 200 });

    const response = await worker.fetch(
      new Request("https://canary.workers.dev/__edge/health"),
      { ORIGIN: "https://origin.example.test" },
    );
    const body = await response.json();

    assert.equal(response.status, 502);
    assert.equal(body.code, "ORIGIN_HEALTH_NOT_ACCEPTED");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("missing origin transport returns a bounded 502", async () => {
  const originalFetch = globalThis.fetch;
  try {
    globalThis.fetch = async () => {
      throw new Error("origin down");
    };

    const response = await worker.fetch(
      new Request("https://canary.workers.dev/health"),
      { ORIGIN: "https://origin.example.test" },
    );
    assert.equal(response.status, 502);
    assert.equal((await response.json()).code, "ORIGIN_UNAVAILABLE");
  } finally {
    globalThis.fetch = originalFetch;
  }
});
