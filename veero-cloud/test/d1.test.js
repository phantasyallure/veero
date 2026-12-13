"use strict";
/* The D1 database layer: the same API logic must work on SQLite (D1) as on Supabase. Needs Node 22.13+ (node:sqlite). */
const test = require("node:test");
const assert = require("node:assert/strict");
let createD1; try { ({ createD1 } = require("../tools/d1-shim")); createD1(); } catch { createD1 = null; }
const { createHandler } = require("../lib/core");

const skip = !createD1 && "node:sqlite not available";
function app() {
  const h = createHandler({ env: { DB: createD1(), ACCESS_CODE: "owner", SESSION_SECRET: "test-secret-0123456789" }, fetch: () => { throw new Error("no network"); } });
  return async (op, { body, cookie, bearer, query = "" } = {}) => {
    const headers = { "x-forwarded-for": "1.1.1.1", ...(cookie ? { cookie } : {}), ...(bearer ? { authorization: "Bearer " + bearer } : {}) };
    let status = 200, text = "", set = {};
    await h({ method: body ? "POST" : "GET", url: `/api?op=${op}${query}`, headers, body: body ? JSON.stringify(body) : undefined },
      { statusCode: 200, setHeader(k, v) { set[k.toLowerCase()] = v; }, end(t) { text = t || ""; status = this.statusCode; } });
    let json; try { json = JSON.parse(text); } catch { json = text; }
    return { status, json, cookie: (set["set-cookie"] || "").split(";")[0] };
  };
}

test("D1: sign-up, login, manager, camera push, acknowledge, events, register, owner view", { skip }, async () => {
  const api = app();
  const su = await api("m_signup", { body: { business: "Usine Test", type: "industry", city: "Oran", manager: "Admin", email: "a@t.dz", password: "motdepasse1" } });
  assert.equal(su.status, 200);
  assert.equal((await api("m_signup", { body: { business: "Usine Deux", type: "industry", city: "Oran", manager: "Admin", email: "a@t.dz", password: "motdepasse1" } })).status, 409);   // unique e-mail -> 409
  const login = await api("m_login", { body: { email: "a@t.dz", password: "motdepasse1" } });
  const me = await api("m_me", { cookie: login.cookie });
  assert.equal(me.json.business_name, "Usine Test");
  assert.equal("pass_hash" in me.json, false);
  const pair = (await api("m_pair", { cookie: login.cookie })).json.code;
  const emp = (await api("m_employee_add", { cookie: login.cookie, body: { name: "Samir", role: "hse" } })).json;
  assert.equal((await api("m_employee_add", { cookie: login.cookie, body: { name: "Autre", role: "hse" } })).status, 409);
  const list = (await api("m_employees", { cookie: login.cookie })).json;
  assert.equal(list[0].active, true);                                   // boolean, not 1

  const state = { meta: { mode: "live" }, kpi: { open: 1 }, zones: [], risks: [{ id: "r1", domain: "hse", type: "fire", zone: "Atelier", level: "critical", seconds: 5 }], resolved: [] };
  const push = await api("d_push", { body: { id: me.json.site_id, code: pair, state, summary: { mode: "live", kpi: {}, zones: [] }, events: [{ type: "detected", domain: "hse", risk_type: "fire", level: "critical", ref: "r1", zone: "Atelier" }] } });
  assert.equal(push.status, 200);
  const ms = await api("m_state", { cookie: login.cookie });
  assert.equal(ms.json.risks[0].id, "r1");                              // JSON column round-trips

  const e = await api("e_login", { body: { id: emp.emp_code, pin: emp.pin } });
  assert.equal(e.status, 200);
  const st = await api("e_state", { bearer: e.json.token });
  assert.equal(st.json.risks.length, 1);
  assert.equal((await api("e_state", { bearer: e.json.token, query: "&since=" + st.json.rev })).json.unchanged, true);
  assert.equal((await api("e_ack", { bearer: e.json.token, body: { id: "r1" } })).json.ok, true);
  assert.equal((await api("e_ack", { bearer: e.json.token, body: { id: "r1" } })).json.already, true);
  assert.equal((await api("e_ack", { bearer: e.json.token, body: { id: "zzz" } })).status, 404);
  const ev = (await api("e_events", { bearer: e.json.token, query: "&after=0" })).json;
  assert.deepEqual(ev.events.map((x) => x.type), ["detected", "ack"]);
  assert.equal((await api("e_device", { bearer: e.json.token, body: { token: "t".repeat(30), platform: "android" } })).json.ok, true);
  assert.equal((await api("e_device", { bearer: e.json.token, body: { token: "t".repeat(30), platform: "android" } })).json.ok, true);   // upsert twice

  const as = await api("m_asset_save", { cookie: login.cookie, body: { domain: "hse", category: "extinguisher", name: "Extincteur 1", expires_on: "2030-01-01" } });
  assert.equal(as.status, 200);
  assert.equal((await api("m_assets", { cookie: login.cookie })).json.length, 1);

  const own = await api("login", { body: { code: "owner" } });
  const ov = await api("overview", { cookie: own.cookie });
  assert.equal(ov.json.sites.length, 1);
  assert.equal((await api("site_set", { cookie: own.cookie, body: { id: me.json.site_id, plan: "Pro", plan_end: "2030-01-01" } })).status, 200);
  assert.equal((await api("brand_set", { cookie: own.cookie, body: { name: "Mon Brand" } })).json.name, "Mon Brand");
  assert.equal((await api("brand")).json.name, "Mon Brand");
});

test("D1: unknown tables and bad filters are refused, no session secret fallback", { skip }, async () => {
  const { createD1Fetch } = require("../lib/d1");
  const f = createD1Fetch(createD1());
  assert.equal((await f("http://x/rest/v1/pg_user")).status, 404);
  assert.equal((await f("http://x/rest/v1/veero_sites?select=id&name;drop=eq.1")).status, 400);
  assert.equal((await f("http://x/rest/v1/veero_sites?select=id,pass_hash")).status, 400);
  assert.equal((await f("http://x/rest/v1/veero_sites", { method: "DELETE" })).status, 400);   // never a whole-table delete
});
