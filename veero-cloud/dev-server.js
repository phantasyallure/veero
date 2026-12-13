"use strict";
// Run the platform on your own computer:
//   npm run dev        needs a .env (see .env.example) pointing to a real Supabase project
//   npm run dev:mock   no account needed: starts an in-memory Supabase stand-in and demo data, open http://localhost:3000
const http = require("http");
const fs = require("fs");
const path = require("path");

try {  // minimal .env loader (real environment variables win)
  for (const line of fs.readFileSync(path.join(__dirname, ".env"), "utf8").split(/\r?\n/)) {
    const m = line.match(/^\s*([A-Za-z_][\w]*)\s*=\s*(.*?)\s*(?:#.*)?$/);
    if (m && !(m[1] in process.env)) process.env[m[1]] = m[2].replace(/^['"]|['"]$/g, "");
  }
} catch {}

const MOCK = process.argv.includes("--mock");
const PORT = process.env.PORT || 3000;
if (MOCK) {
  const mockPort = +process.env.MOCK_PORT || 54321;
  require("./tools/mock-supabase").createMock().server.listen(mockPort);
  Object.assign(process.env, { SUPABASE_URL: `http://localhost:${mockPort}`, SUPABASE_SERVICE_KEY: "mock-key", ACCESS_CODE: process.env.ACCESS_CODE || "demo", SESSION_SECRET: "mock-session-secret" });
  console.log(`Mock database on :${mockPort} | platform owner code: ${process.env.ACCESS_CODE}`);
}

const D1 = process.argv.includes("--d1");   // npm run dev:d1 : Cloudflare D1 stand-in (SQLite file .dev-d1.sqlite), no account needed
if (D1) {
  const f = path.join(__dirname, ".dev-d1.sqlite");
  process.env.ACCESS_CODE = process.env.ACCESS_CODE || "demo";
  process.env.SESSION_SECRET = process.env.SESSION_SECRET || "d1-session-secret";
  globalThis.__D1 = require("./tools/d1-shim").createD1(f);
  console.log(`D1 stand-in (${f}) | platform owner code: ${process.env.ACCESS_CODE}`);
}
const { createHandler } = require("./lib/core");
const api = createHandler({ env: D1 ? { ...process.env, DB: globalThis.__D1 } : process.env, fetch: globalThis.fetch });
const PUB = path.join(__dirname, "public");
const TYPES = { ".html": "text/html; charset=utf-8", ".png": "image/png", ".json": "application/json", ".js": "text/javascript", ".css": "text/css", ".jpg": "image/jpeg", ".svg": "image/svg+xml" };

http.createServer((req, res) => {
  const p = decodeURIComponent(new URL(req.url, "http://x").pathname);
  if (p === "/api") return api(req, res);
  let file = path.join(PUB, p === "/" ? "index.html" : p);
  if (!path.extname(file) && fs.existsSync(file + ".html")) file += ".html";   // clean URLs: /admin -> admin.html
  if (!file.startsWith(PUB) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) { res.statusCode = 404; return res.end("not found"); }
  res.setHeader("Content-Type", TYPES[path.extname(file)] || "application/octet-stream");
  fs.createReadStream(file).pipe(res);
}).listen(PORT, () => console.log(`Veero -> http://localhost:${PORT}`));
