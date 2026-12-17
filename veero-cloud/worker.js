// Veero on Cloudflare Workers: static pages are served from ./public by Cloudflare itself (free, no code runs);
// only /api reaches this file. The API logic is lib/core.js, shared with the Vercel and local hosts: Node-style
// req/res objects are built here from the Workers Request and turned back into a Response.
import core from "./lib/core.js";

let handler;   // one per isolate: env never changes between requests
const build = (env) => (handler ||= core.createHandler({ env, fetch: (...a) => fetch(...a) }));

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname !== "/api") return env.ASSETS.fetch(request);

    const headers = {};
    request.headers.forEach((v, k) => { headers[k] = v; });
    headers["x-forwarded-for"] = request.headers.get("cf-connecting-ip") || headers["x-forwarded-for"] || "?";   // real client IP (rate limiting)
    headers["x-forwarded-proto"] = url.protocol.replace(":", "");                                                  // "https" -> Secure cookies
    const body = request.method === "GET" || request.method === "HEAD" ? undefined : await request.text();

    return new Promise((resolve) => {
      let done = false;
      const res = {
        statusCode: 200, _h: new Headers(),
        setHeader(k, v) { this._h.set(k, String(v)); },
        getHeader(k) { return this._h.get(k); },
        end(chunk) {
          if (done) return;
          done = true;
          resolve(new Response(chunk == null || request.method === "HEAD" ? null : chunk, { status: this.statusCode, headers: this._h }));
        },
      };
      const fail = (label, e) => { res.statusCode = 500; res.setHeader("Content-Type", "text/plain"); res.end(label + ": " + ((e && e.stack) || e)); };
      Promise.resolve()
        .then(() => build(env)({ method: request.method, url: url.pathname + url.search, headers, body }, res))
        .then(() => { if (!done) fail("NO RESPONSE", "the handler returned without answering"); })
        .catch((e) => fail("RUNTIME ERROR", e));
    });
  },
};
