"use strict";
/* Cloudflare D1 as the database. It answers the same small subset of the Supabase REST API (PostgREST) that
   lib/core.js already speaks, so the API logic is identical whichever database is used:
     select (columns), eq / neq / gt / gte / lt / lte / in / is (and not.), order, limit, offset,
     insert, upsert (on_conflict + merge-duplicates), PATCH, DELETE, Prefer: return=representation | minimal.
   Table and column names are checked against the list below and every value is a bound parameter. */
const crypto = require("crypto");

const T = {
  veero_sites: { cols: "id name pair_ver plan plan_end created_at", uuid: false },
  veero_state: { cols: "site_id state summary updated_at", json: ["state", "summary"], touch: true },
  veero_events: { cols: "id site_id ts type domain risk_type level ref zone responder seconds notify" },
  veero_accounts: { cols: "id site_id business_name business_type city manager_name email pass_salt pass_hash created_at", uuid: true },
  veero_employees: { cols: "id site_id emp_code name role active pin_salt pin_hash created_at", uuid: true, bool: ["active"] },
  veero_devices: { cols: "id token employee_id site_id domain platform lang app_version last_seen created_at", uuid: true },
  veero_assets: { cols: "id site_id domain category name location ref expires_on last_check remind_days notes created_at", uuid: true },
  veero_settings: { cols: "key value", json: ["value"] },
};
for (const t of Object.values(T)) { t.set = new Set(t.cols.split(" ")); t.json ||= []; t.bool ||= []; }

class HttpError extends Error { constructor(status) { super("db " + status); this.status = status; } }
const RESERVED = new Set(["select", "order", "limit", "offset", "on_conflict"]);
const col = (t, c) => { if (!T[t].set.has(c)) throw new HttpError(400); return `"${c}"`; };
const ISO_COLS = new Set(["ts", "created_at", "updated_at", "last_seen"]);

function enc(t, c, v) {   // JS value -> SQLite value
  if (v === undefined) return undefined;
  if (v === null) return null;
  if (T[t].json.includes(c)) return typeof v === "string" ? v : JSON.stringify(v);
  if (typeof v === "boolean") return v ? 1 : 0;
  if (ISO_COLS.has(c) && typeof v === "number") return new Date(v).toISOString();
  return v;
}
function dec(t, row) {   // SQLite row -> what PostgREST would return
  for (const c of T[t].json) if (typeof row[c] === "string") { try { row[c] = JSON.parse(row[c]); } catch { /* keep text */ } }
  for (const c of T[t].bool) if (row[c] != null) row[c] = !!row[c];
  return row;
}

function where(t, params) {
  const sql = [], args = [];
  for (const [k, expr] of params) {
    if (RESERVED.has(k)) continue;
    const m = /^(not\.)?(eq|neq|gt|gte|lt|lte|in|is)\.(.*)$/s.exec(expr);
    if (!m) throw new HttpError(400);
    const [, not, op, raw] = m, c = col(t, k);
    const val = (x) => (T[t].bool.includes(k) ? (x === "true" ? 1 : x === "false" ? 0 : x) : x);
    let s;
    if (op === "is") s = raw === "null" ? `${c} IS NULL` : (args.push(raw === "true" ? 1 : raw === "false" ? 0 : raw), `${c} = ?`);
    else if (op === "in") { const l = raw.replace(/^\(|\)$/g, "").split(",").filter((x) => x !== ""); if (!l.length) s = "0"; else { s = `${c} IN (${l.map(() => "?").join(",")})`; args.push(...l.map(val)); } }
    else { s = `${c} ${{ eq: "=", neq: "<>", gt: ">", gte: ">=", lt: "<", lte: "<=" }[op]} ?`; args.push(val(raw)); }
    sql.push(not ? `NOT (${s})` : `(${s})`);
  }
  return { sql: sql.length ? " WHERE " + sql.join(" AND ") : "", args };
}
const tail = (t, params) => {
  let s = "";
  const o = params.get("order");
  if (o) s += " ORDER BY " + o.split(",").map((p) => { const [c, d] = p.split("."); return `${col(t, c)} ${d === "desc" ? "DESC NULLS FIRST" : "ASC NULLS LAST"}`; }).join(", ");
  const lim = params.get("limit"), off = params.get("offset");
  if (lim != null || off != null) s += ` LIMIT ${Math.max(-1, Math.min(100000, parseInt(lim, 10))) || (lim == null ? -1 : 0)}`;
  if (off != null) s += ` OFFSET ${Math.max(0, parseInt(off, 10) || 0)}`;
  return s;
};

/* build one INSERT statement (optionally an upsert) */
function insertStmt(t, row, conflict, merge) {
  const r = {};
  for (const [c, v] of Object.entries(row)) { col(t, c); const e = enc(t, c, v); if (e !== undefined) r[c] = e; }
  if (T[t].uuid && r.id == null) r.id = crypto.randomUUID();
  if (T[t].touch) r.updated_at = new Date().toISOString();
  const keys = Object.keys(r);
  let sql = `INSERT INTO ${t} (${keys.map((k) => col(t, k)).join(",")}) VALUES (${keys.map(() => "?").join(",")})`;
  if (conflict) {
    const cc = conflict.split(",").map((c) => col(t, c));
    const upd = keys.filter((k) => !conflict.split(",").includes(k));
    sql += ` ON CONFLICT (${cc.join(",")}) ` + (merge && upd.length ? `DO UPDATE SET ${upd.map((k) => `"${k}" = excluded."${k}"`).join(",")}` : "DO NOTHING");
  }
  return { sql: sql + " RETURNING *", args: keys.map((k) => r[k]) };
}

function createD1Fetch(db) {
  const reply = (status, body) => ({ ok: status < 300, status, text: async () => (body === undefined ? "" : JSON.stringify(body)) });
  const run = async (stmts) => {
    const out = [];
    for (let i = 0; i < stmts.length; i += 50) {
      const res = await db.batch(stmts.slice(i, i + 50).map((s) => db.prepare(s.sql).bind(...s.args)));
      for (const r of res) out.push(...(r.results || []));
    }
    return out;
  };
  return async function d1Fetch(url, opt = {}) {
    try {
      const u = new URL(url), m = /\/rest\/v1\/([a-z_]+)$/.exec(u.pathname);
      if (!m || !T[m[1]]) return reply(404, { message: "relation does not exist" });
      const t = m[1], p = u.searchParams, method = (opt.method || "GET").toUpperCase();
      const prefer = (opt.headers && (opt.headers.Prefer || opt.headers.prefer)) || "";
      const rep = prefer.includes("return=representation");
      const body = opt.body ? JSON.parse(opt.body) : null;
      if (method === "GET") {
        const sel = (p.get("select") || "*").split(",").map((c) => c.trim());
        const cols = sel.includes("*") ? "*" : sel.map((c) => col(t, c)).join(",");
        const w = where(t, p);
        const rows = await run([{ sql: `SELECT ${cols} FROM ${t}${w.sql}${tail(t, p)}`, args: w.args }]);
        return reply(200, rows.map((r) => dec(t, r)));
      }
      if (method === "POST") {
        const rows = Array.isArray(body) ? body : [body];
        if (!rows.length) return reply(rep ? 201 : 204, rep ? [] : undefined);
        const conflict = p.get("on_conflict");
        const res = await run(rows.map((r) => insertStmt(t, r, conflict, prefer.includes("merge-duplicates"))));
        return rep ? reply(201, res.map((r) => dec(t, r))) : reply(204);
      }
      if (method === "PATCH") {
        const set = [], args = [];
        for (const [c, v] of Object.entries(body || {})) { const e = enc(t, c, v); if (e !== undefined) { set.push(`${col(t, c)} = ?`); args.push(e); } }
        if (T[t].touch) { set.push(`"updated_at" = ?`); args.push(new Date().toISOString()); }
        if (!set.length) return rep ? reply(200, []) : reply(204);
        const w = where(t, p);
        const res = await run([{ sql: `UPDATE ${t} SET ${set.join(",")}${w.sql} RETURNING *`, args: [...args, ...w.args] }]);
        return rep ? reply(200, res.map((r) => dec(t, r))) : reply(204);
      }
      if (method === "DELETE") {
        const w = where(t, p);
        if (!w.sql) return reply(400, { message: "refusing to delete a whole table" });
        const res = await run([{ sql: `DELETE FROM ${t}${w.sql} RETURNING *`, args: w.args }]);
        return rep ? reply(200, res.map((r) => dec(t, r))) : reply(204);
      }
      return reply(405);
    } catch (e) {
      if (e instanceof HttpError) return reply(e.status, { message: "bad request" });
      const msg = String((e && e.message) || e);
      if (/no such table/i.test(msg)) return reply(404, { message: "relation does not exist" });
      if (/UNIQUE|FOREIGN KEY|constraint/i.test(msg)) return reply(409, { message: "conflict" });
      throw e;
    }
  };
}
module.exports = { createD1Fetch };
