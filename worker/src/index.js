// Cloudflare Worker that serves the signed classroom policy.
//
//   GET /v1/policy   -> the current envelope {"payload": "<base64 JSON>", "sig": "<base64>"}
//   PUT /v1/policy   -> replace it (Authorization: Bearer <ADMIN_TOKEN>)
//
// Envelopes are signed offline with tools/sign_policy.py; the agent verifies the
// signature itself, so this Worker never holds the private key.

const KEY = "envelope";
const MAX_BODY_BYTES = 64 * 1024;

function json(body, status = 200, extra = {}) {
  return new Response(typeof body === "string" ? body : JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json", ...extra },
  });
}

function timingSafeEqual(a, b) {
  const enc = new TextEncoder();
  const x = enc.encode(a);
  const y = enc.encode(b);
  if (x.length !== y.length) return false;
  let diff = 0;
  for (let i = 0; i < x.length; i++) diff |= x[i] ^ y[i];
  return diff === 0;
}

function looksLikeEnvelope(value) {
  const b64 = /^[A-Za-z0-9+/]+={0,2}$/;
  return (
    value && typeof value === "object" &&
    typeof value.payload === "string" && b64.test(value.payload) &&
    typeof value.sig === "string" && b64.test(value.sig)
  );
}

export default {
  async fetch(request, env) {
    const { pathname } = new URL(request.url);
    if (pathname !== "/v1/policy") return json({ error: "not found" }, 404);

    if (request.method === "GET") {
      const envelope = await env.POLICY_KV.get(KEY);
      if (!envelope) return json({ error: "no policy published" }, 503);
      // Short cache: agents refresh every 10 minutes and must see changes quickly.
      return json(envelope, 200, { "cache-control": "public, max-age=60" });
    }

    if (request.method === "PUT") {
      const auth = request.headers.get("authorization") || "";
      if (!env.ADMIN_TOKEN || !timingSafeEqual(auth, `Bearer ${env.ADMIN_TOKEN}`)) {
        return json({ error: "unauthorized" }, 401);
      }
      const text = await request.text();
      if (text.length > MAX_BODY_BYTES) return json({ error: "too large" }, 413);
      let envelope;
      try {
        envelope = JSON.parse(text);
      } catch {
        return json({ error: "invalid JSON" }, 400);
      }
      if (!looksLikeEnvelope(envelope)) return json({ error: "expected {payload, sig}" }, 400);
      await env.POLICY_KV.put(KEY, JSON.stringify({ payload: envelope.payload, sig: envelope.sig }));
      return json({ ok: true });
    }

    return json({ error: "method not allowed" }, 405, { allow: "GET, PUT" });
  },
};
