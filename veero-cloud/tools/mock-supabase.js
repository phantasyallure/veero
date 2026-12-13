#!/usr/bin/env node
"use strict";
/* Tiny in-memory stand-in for the Supabase REST API (PostgREST), so the whole platform can run on a laptop with no
   account:  npm run dev:mock .  It understands exactly what lib/core.js uses: select, eq / neq / gt / gte /
   in / not.is.null filters, order, limit, offset, insert, upsert (on_conflict), PATCH and DELETE.
   NOT for production: data is lost when the process stops. */
const http = require("http");
const crypto = require("crypto");

const TABLES = {
  veero_sites: { pk: "id", defaults: () => ({ pair_ver: 1, plan: "", plan_end: null, created_at: new Date().toISOString() }) },
  veero_state: { pk: "site_id", defaults: () => ({ updated_at: new Date().toISOString() }), touch: true },
  veero_events: { pk: "id", serial: true, defaults: () => ({ ts: new Date().toISOString() }) },
  veero_accounts: { pk: "id", uuid: true, unique: ["email"], defaults: () => ({ created_at: new Date().toISOString() }) },
  veero_employees: { pk: "id", uuid: true, unique: ["emp_code"], defaults: () => ({ active: true, created_at: new Date().toISOString() }) },
  veero_devices: { pk: "id", uuid: true, unique: ["token"], defaults: () => ({ last_seen: new Date().toISOString(), created_at: new Date().toISOString() }) },
  veero_assets: { pk: "id", uuid: true, defaults: () => ({ location: "", ref: "", notes: "", remind_days: 30, last_check: null, created_at: new Date().toISOString() }) },
  veero_settings: { pk: "key", defaults: () => ({}) },
};

function createMock() {
  const data = Object.fromEntries(Object.keys(TABLES).map((t) => [t, []]));
  const serial = { veero_events: 0 };

  const cmp = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
  const num = (v) => (v !== "" && !Number.isNaN(Number(v)) ? Number(v) : v);
  function matcher(key, expr) {
    const m = /^(not\.)?(eq|neq|gt|gte|lt|lte|in|is)\.(.*)$/.exec(expr);
    if (!m) return () => true;
    const [, not, op, raw] = m;
    const test = (row) => {
      const v = row[key];
      switch (op) {
        case "eq": return String(v) === raw;
        case "neq": return String(v) !== raw;
        case "gt": return v != null && cmp(num(v), num(raw)) > 0;
        case "gte": return v != null && cmp(typeof v === "string" ? v : num(v), typeof v === "string" ? raw : num(raw)) >= 0;
        case "lt": return v != null && cmp(num(v), num(raw)) < 0;
        case "lte": return v != null && cmp(num(v), num(raw)) <= 0;
        case "in": return raw.replace(/^\(|\)$/g, "").split(",").includes(String(v));
        case "is": return raw === "null" ? v == null : String(v) === raw;
        default: return true;
      }
    };
    return not ? (row) => !test(row) : test;
  }
  function filterRows(table, params) {
    const tests = [];
    for (const [k, v] of params) if (!["select", "order", "limit", "offset", "on_conflict"].includes(k)) tests.push(matcher(k, v));
    return data[table].filter((r) => tests.every((t) => t(r)));
  }

  async function handle(req, res) {
    const url = new URL(req.url, "http://x");
    const m = /^\/rest\/v1\/([a-z_]+)$/.exec(url.pathname);
    const send = (status, body) => { res.statusCode = status; res.setHeader("Content-Type", "application/json"); res.end(body === undefined ? "" : JSON.stringify(body)); };
    if (!m || !TABLES[m[1]]) return send(404, { message: "relation does not exist" });
    const table = m[1], def = TABLES[table], prefer = req.headers.prefer || "";
    const chunks = []; for await (const c of req) chunks.push(c);
    const raw = Buffer.concat(chunks).toString(), body = raw ? JSON.parse(raw) : null;
    const rep = prefer.includes("return=representation");

    if (req.method === "GET") {
      let rows = filterRows(table, url.searchParams);
      const order = url.searchParams.get("order");
      if (order) { const [col, dir] = order.split("."); rows = [...rows].sort((a, b) => cmp(a[col], b[col]) * (dir === "desc" ? -1 : 1)); }
      const off = +url.searchParams.get("offset") || 0, lim = url.searchParams.get("limit");
      rows = rows.slice(off, lim ? off + +lim : undefined);
      const sel = url.searchParams.get("select");
      if (sel && sel !== "*") { const cols = sel.split(","); rows = rows.map((r) => Object.fromEntries(cols.filter((c) => c in r).map((c) => [c, r[c]]))); }
      return send(200, JSON.parse(JSON.stringify(rows)));
    }
    if (req.method === "POST") {
      const items = Array.isArray(body) ? body : [body], out = [];
      const conflict = url.searchParams.get("on_conflict"), merge = prefer.includes("merge-duplicates");
      for (const item of items) {
        const clean = Object.fromEntries(Object.entries(item).filter(([, v]) => v !== undefined));
        const key = conflict || def.pk;
        const existing = (conflict || !def.serial) && clean[key] != null ? data[table].find((r) => r[key] === clean[key]) : null;
        if (existing) {
          if (!merge) return send(409, { message: "duplicate key" });
          Object.assign(existing, clean); if (def.touch) existing.updated_at = new Date().toISOString();
          out.push(existing); continue;
        }
        const row = { ...def.defaults(), ...clean };
        if (def.serial) row.id = ++serial[table];
        else if (def.uuid && !row.id) row.id = crypto.randomUUID();
        if (table === "veero_events" && row.ts == null) row.ts = new Date().toISOString();
        if ((def.unique || []).some((u) => data[table].some((r) => r[u] === row[u]))) return send(409, { message: "duplicate key value violates unique constraint" });
        if (def.pk && row[def.pk] == null) return send(400, { message: "null value in primary key" });
        data[table].push(row); out.push(row);
      }
      return rep ? send(201, JSON.parse(JSON.stringify(out))) : send(201);
    }
    if (req.method === "PATCH") {
      const rows = filterRows(table, url.searchParams);
      rows.forEach((r) => Object.assign(r, body));
      return rep ? send(200, JSON.parse(JSON.stringify(rows))) : send(204);
    }
    if (req.method === "DELETE") {
      const rows = new Set(filterRows(table, url.searchParams));
      data[table] = data[table].filter((r) => !rows.has(r));
      // foreign keys with "on delete cascade"
      if (table === "veero_employees") data.veero_devices = data.veero_devices.filter((d) => data.veero_employees.some((e) => e.id === d.employee_id));
      return send(204);
    }
    return send(405, {});
  }

  const server = http.createServer((req, res) => handle(req, res).catch((e) => { res.statusCode = 500; res.end(String(e && e.stack)); }));
  return { server, data };
}

module.exports = { createMock };

if (require.main === module) {
  const port = +process.env.MOCK_PORT || 54321;
  createMock().server.listen(port, () => console.log(`Mock Supabase REST on http://localhost:${port} (in-memory)`));
}
