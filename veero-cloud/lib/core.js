"use strict";
/* Veero Solutions - the one API shared by every client of the platform:
     - cloud dashboards (platform owner /admin, site administration /app)
     - the employee mobile app (HSE manager / quality manager)
     - the camera engine (veero-software, Windows)
   Each client talks to the same operations below; all business rules live here and nowhere else.
   Data is stored in Supabase (tables veero_*). The Supabase secret key and the Gemini key never reach a client.

   Vocabulary: a SITE (plant, warehouse, work site...) has ZONES watched by cameras. The engine reports risks of two
   DOMAINS - "hse" and "quality" - and each domain has ONE employee account (the manager of that domain) per site.

   Operation families (see docs/INTEGRATION.md for the full contract):
     public     brand, pricing
     platform   auth, login, logout, overview, state, report, assets, asset_save, asset_del, managers, analytics,
                ask, insights, brand_set, pricing_set, site_set          (cookie nsess, ACCESS_CODE)
     site admin m_*                                                    (cookie msess or Bearer token)
     employee   e_*                                                    (cookie esess or Bearer token)
     engine     d_*                                                    (site id + pairing code)            */
const crypto = require("crypto");
const HSE = require("../public/static/hse.js");
const A = require("./analytics");
const R = require("./register");
const S = require("./settings");
const AI = require("./ai");

const DOMAINS = HSE.DOMAINS;
const EVENT_TYPES = ["detected", "resolved", "escalated", "ack"];
const SESSION_MS = 30 * 864e5;
const ACK_WINDOW_MS = 12 * 36e5;
const UUID = /^[0-9a-f-]{36}$/i;
const SITE_ID = /^[a-z0-9][a-z0-9_-]{2,60}$/;
const idOk = (id) => /^[\w-]{1,64}$/.test(id || "");
const clip = (v, n) => (v == null ? null : String(v).slice(0, n));
const E = encodeURIComponent;

function createHandler({ env, fetch: realFetch }) {
  /* database: a Cloudflare D1 binding named DB (lib/d1.js), else Supabase through SUPABASE_URL + SUPABASE_SERVICE_KEY */
  const useD1 = !!(env.DB && typeof env.DB.prepare === "function");
  const fetchFn = useD1 ? require("./d1").createD1Fetch(env.DB) : realFetch;
  /* database: a Cloudflare D1 binding named DB (lib/d1.js), else Supabase through SUPABASE_URL + SUPABASE_SERVICE_KEY */
  const useD1 = !!(env.DB && typeof env.DB.prepare === "function");
  const fetchFn = useD1 ? require("./d1").createD1Fetch(env.DB) : realFetch;
  const code = env.ACCESS_CODE || "";
  const platformToken = code ? crypto.createHmac("sha256", code).update("veero-session").digest("hex") : "";
 const sbUrl = useD1 ? "http://d1.local" : (env.SUPABASE_URL || "").replace(/\/+$/, "");
  const sbKey = useD1 ? "d1" : (env.SUPABASE_SERVICE_KEY || "");
  const geminiKey = env.GEMINI_API_KEY || "";
  const models = env.GEMINI_MODELS ? env.GEMINI_MODELS.split(",").map((s) => s.trim()).filter(Boolean) : AI.MODELS;
  const tz = env.TZ_NAME || "Africa/Algiers";
 const secret = env.SESSION_SECRET || (useD1 ? "" : sbKey) || code;
  const DEFAULT_BRAND = (env.PLATFORM_NAME || "Veero").trim() || "Veero";
  const fails = new Map();
  let asks = [];
  let brandCache = { name: DEFAULT_BRAND, at: 0 };

  /* ---------- small helpers ---------- */
  const h256 = (x) => crypto.createHash("sha256").update(String(x)).digest();
  const same = (a, b) => crypto.timingSafeEqual(h256(a), h256(b));
  const cookies = (req) => Object.fromEntries((req.headers.cookie || "").split(";").map((c) => c.trim().split(/=(.*)/s).slice(0, 2)).filter((x) => x[0]));
  const today = () => HSE.ymd(new Date(), tz);
  const ipOf = (req) => String(req.headers["x-forwarded-for"] || "?").split(",")[0].trim();

  /* failed-attempt limiter (per IP and key, one minute window). Memory is bounded. */
  function tooMany(req, key, max, record = true) {
    const k = ipOf(req) + "|" + key, now = Date.now();
    const f = (fails.get(k) || []).filter((t) => now - t < 60000);
    if (f.length >= max) return true;
    if (record) { f.push(now); if (fails.size > 2000) fails.clear(); fails.set(k, f); }
    return false;
  }

  async function readBody(req) {
    if (req.body !== undefined && req.body !== null) {
      if (typeof req.body === "string") { try { return JSON.parse(req.body); } catch { return {}; } }
      return typeof req.body === "object" ? req.body : {};
    }
    const chunks = [];
    for await (const c of req) chunks.push(c);
    try { return JSON.parse(Buffer.concat(chunks).toString() || "{}"); } catch { return {}; }
  }

  /* ---------- database (Supabase REST) ---------- */
  async function sb(path, opt = {}) {
    const headers = { apikey: sbKey, ...(opt.headers || {}) };
    if (sbKey.startsWith("eyJ")) headers.Authorization = `Bearer ${sbKey}`;
    const r = await fetchFn(`${sbUrl}/rest/v1/${path}`, { ...opt, headers });
    if (!r.ok) throw new Error(`db ${r.status}`);
    const txt = r.status === 204 ? "" : await r.text();
    return txt ? JSON.parse(txt) : null;
  }
  const JSONH = { "Content-Type": "application/json" };
  const sbw = (path, method, body) => sb(path, { method, body: JSON.stringify(body), headers: { ...JSONH, Prefer: "return=representation" } });
  const sbmin = (path, method, body) => sb(path, { method, body: body === undefined ? undefined : JSON.stringify(body), headers: { ...JSONH, Prefer: "return=minimal" } });
  const upsert = (table, conflict, rows) => sb(`${table}?on_conflict=${conflict}`, { method: "POST", body: JSON.stringify(rows), headers: { ...JSONH, Prefer: "resolution=merge-duplicates,return=minimal" } });
  const noTable = (e) => e && e.message === "db 404";

  /* the register table may not exist before the SQL migration is run: reading then gives an empty list */
  async function assetsFor(filter, cols = "*") {
    try { return await sb(`veero_assets?select=${cols}&${filter}&order=expires_on&limit=5000`); } catch { return []; }
  }
  async function eventsSince(filter, sinceISO, cols) {
    const out = [];
    for (let off = 0; off < 20000; off += 1000) {
      const part = await sb(`veero_events?select=${cols}&${filter}ts=gte.${E(sinceISO)}&order=ts&limit=1000&offset=${off}`);
      out.push(...part); if (part.length < 1000) break;
    }
    return out;
  }

  /* ---------- platform settings: name and pricing ---------- */
  async function brandName() {
    if (Date.now() - brandCache.at < 15000) return brandCache.name;
    let name = DEFAULT_BRAND;
    if (sbUrl && sbKey) {
      try { const rows = await sb("veero_settings?select=value&key=eq.brand"); const n = rows && rows[0] && rows[0].value && rows[0].value.name; if (typeof n === "string" && n.trim()) name = n.trim(); } catch { /* table missing: default name */ }
    }
    brandCache = { name, at: Date.now() };
    return name;
  }

  /* ---------- sessions: signed tokens, sent as a cookie (web) or as "Authorization: Bearer" (mobile app) ----------
     kind "m" = site administration, kind "e" = employee (HSE / quality manager). */
  const sig = (b) => crypto.createHmac("sha256", secret).update(b).digest("base64url");
  const signToken = (p) => { const b = Buffer.from(JSON.stringify({ ...p, exp: Date.now() + SESSION_MS })).toString("base64url"); return `${b}.${sig(b)}`; };
  const COOKIE = { m: "msess", e: "esess" };
  function session(req, kind) {
    const bearer = /^Bearer\s+(\S+)/i.exec(req.headers.authorization || "");
    const raw = bearer ? bearer[1] : cookies(req)[COOKIE[kind]] || "";
    const [b, s] = raw.split(".");
    if (!b || !s || !secret || !same(s, sig(b))) return null;
    try { const p = JSON.parse(Buffer.from(b, "base64url")); return p.exp > Date.now() && p.k === kind ? p : null; } catch { return null; }
  }
  const platformOk = (req) => !!code && same(cookies(req).nsess || "", platformToken);
  const hashSecret = (pw, salt) => crypto.scryptSync(String(pw), salt, 32).toString("hex");

  /* ---------- pairing: the engine proves itself with the site id + a pairing code ---------- */
  const PAIR_ALPH = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
  const pairCode = (sid, ver) => {
    const h = crypto.createHmac("sha256", secret).update(`pair:${sid}:${ver}`).digest();
    let o = ""; for (let i = 0; i < 12; i++) o += PAIR_ALPH[h[i] % 32];
    return o.replace(/(.{4})(?=.)/g, "$1-");
  };
  const normCode = (c) => String(c || "").toUpperCase().replace(/[^A-Z0-9]/g, "");
  async function siteInfo(sid) {
    let r;
    try { r = await sb(`veero_sites?select=id,name,pair_ver&id=eq.${E(sid)}`); } catch { r = await sb(`veero_sites?select=id,name&id=eq.${E(sid)}`); }
    return r.length ? { name: r[0].name, ver: r[0].pair_ver || 1 } : null;
  }

  /* ---------- acknowledgements ("pris en charge"): events of type ack carrying the risk id in ref ---------- */
  async function ackRows(sid, cols = "ref,responder") {
    try { return (await sb(`veero_events?select=${cols}&site_id=eq.${E(sid)}&type=eq.ack&ts=gte.${E(new Date(Date.now() - ACK_WINDOW_MS).toISOString())}&limit=500`)) || []; } catch { return []; }
  }
  async function withAcks(sid, st) {
    if (!st || !Array.isArray(st.risks) || !st.risks.length) return st;
    const set = new Set((await ackRows(sid, "ref")).map((x) => x.ref).filter(Boolean));
    st.risks.forEach((r) => { if (set.has(r.id)) r.ack = true; });
    return st;
  }
  /* "revision" of what an employee sees: changes when the engine pushes or when a risk is acknowledged */
  const revOf = (updatedAt, ackCount) => `${updatedAt ? Date.parse(updatedAt) : 0}.${ackCount}`;

  async function textReport(sid, lang, period) {
    const since = period === "month" ? A.monthStartISO(tz) : A.midnightISO(tz);
    const [ev, assets, brand] = await Promise.all([
      eventsSince(`site_id=eq.${E(sid)}&`, since, "ts,type,domain,risk_type,level,zone,responder,seconds"),
      assetsFor(`site_id=eq.${E(sid)}`), brandName(),
    ]);
    return A.buildReport(ev, lang, { period, due: R.dueOnly(assets, today()), tz, brand });
  }

  async function overview() {
    const [sites, states, assets, accounts] = await Promise.all([
      sb("veero_sites?select=id,name,plan,plan_end,created_at&order=created_at"),
      sb("veero_state?select=site_id,updated_at,summary"),
      assetsFor("site_id=not.is.null", "site_id,domain,expires_on,remind_days"),
      sb("veero_accounts?select=site_id,business_type,city,manager_name,email"),
    ]);
    const st = Object.fromEntries(states.map((s) => [s.site_id, s])), ac = Object.fromEntries(accounts.map((a) => [a.site_id, a]));
    const due = {}; for (const a of assets) (due[a.site_id] = due[a.site_id] || []).push(a);
    const list = sites.map((r) => {
      const s = st[r.id], a = ac[r.id] || {};
      const base = { id: r.id, name: r.name, plan: r.plan || "", plan_end: r.plan_end || null, created_at: r.created_at, type: a.business_type || null, city: a.city || "", contact: a.manager_name || "", email: a.email || "", due: R.dueCounts(due[r.id] || [], today()) };
      if (!s) return { ...base, online: false, starting: true };
      return { ...s.summary, ...base, last_seen: s.updated_at, online: Date.now() - Date.parse(s.updated_at) < 30000 };
    });
    return A.groupOverview(list, !!geminiKey);
  }

  async function aiContext(scope) {
    const rows = scope === "all" ? await sb("veero_state?select=site_id,state&order=site_id") : await sb(`veero_state?select=site_id,state&site_id=eq.${E(scope)}`);
    if (!rows.length) return null;
    const [names, assets] = await Promise.all([sb("veero_sites?select=id,name"), assetsFor(scope === "all" ? "site_id=not.is.null" : `site_id=eq.${E(scope)}`)]);
    const nm = Object.fromEntries(names.map((r) => [r.id, r.name]));
    return A.buildContext(rows.map((r) => [nm[r.site_id] || r.site_id, r.state, R.dueOnly(assets.filter((a) => a.site_id === r.site_id), today())]));
  }
  async function runAi(fn) {
    const now = Date.now();
    asks = asks.filter((t) => now - t < 60000);
    if (asks.length >= 15) return [429, { error: "busy" }];
    asks.push(now);
    try { return [200, { answer: await fn() }]; } catch (e) {
      if (e instanceof AI.AiError) return [{ no_key: 503, quota: 429 }[e.code] || 502, { error: e.code }];
      throw e;
    }
  }

  /* =====================================================================================================
     ENGINE  (d_*)
     ===================================================================================================== */
  async function engine(op, req, post, send) {
    if (!post) return send(405, { error: "method" });
    if (tooMany(req, "d", 10, false)) return send(429, { error: "busy" });
    const b = await readBody(req), sid = String(b.id || "").trim().toLowerCase();
    const info = SITE_ID.test(sid) ? await siteInfo(sid) : null;
    if (!info || !same(normCode(b.code), normCode(pairCode(sid, info.ver)))) { tooMany(req, "d", 10, true); return send(401, { error: "bad_pairing" }); }
    if (op === "d_register") return send(200, { ok: true, name: info.name });
    if (op === "d_due") return send(200, { ok: true, due: R.dueOnly(await assetsFor(`site_id=eq.${E(sid)}`), today()) });
    if (op !== "d_push") return send(404, { error: "unknown" });

    const st = b.state;
    if (st !== undefined && st !== null) {
      if (typeof st !== "object" || Array.isArray(st)) return send(400, { error: "invalid_state" });
      if (JSON.stringify(st).length >= 400000) return send(413, { error: "state_too_large" });
      const sm = b.summary && typeof b.summary === "object" && !Array.isArray(b.summary) ? b.summary : {};
      await upsert("veero_state", "site_id", [{ site_id: sid, state: st, summary: sm }]);
    }
    /* event contract: { type: detected|resolved|escalated|ack, domain: hse|quality, risk_type, level: warn|critical, zone, responder, seconds, notify, ref, ts? } */
    const now = Date.now();
    const when = (v) => { const t = typeof v === "number" ? v : Date.parse(v); return new Date(Number.isFinite(t) && t <= now + 6e4 && t > now - 7 * 864e5 ? t : now).toISOString(); };
    const evs = (Array.isArray(b.events) ? b.events : []).slice(0, 200).map((e) => e || {}).map((e) => ({
      site_id: sid, ts: when(e.ts), type: EVENT_TYPES.includes(e.type) ? e.type : null, domain: DOMAINS.includes(e.domain) ? e.domain : null,
      risk_type: clip(e.risk_type, 40), level: ["warn", "critical"].includes(e.level) ? e.level : null, ref: clip(e.ref, 60),
      zone: clip(e.zone, 60), responder: clip(e.responder, 60), seconds: Number.isFinite(+e.seconds) && e.seconds !== null && e.seconds !== "" ? +e.seconds : null, notify: clip(e.notify, 40),
    })).filter((e) => e.type);
    if (evs.length) await sbmin("veero_events", "POST", evs);
    /* the answer carries the acknowledgements of the last 12 h: the engine stops escalating those risks and credits the manager */
    const acks = st && Array.isArray(st.risks) && st.risks.length ? (await ackRows(sid)).filter((x) => x.ref).map((x) => ({ ref: x.ref, by: x.responder || null })) : [];
    return send(200, { ok: true, acks });
  }

  /* =====================================================================================================
     EMPLOYEES  (e_*): the HSE manager and the quality manager. Used by the mobile app.
     ===================================================================================================== */
  async function employeeOf(req) {
    const s = session(req, "e");
    if (!s) return null;
    const [m] = await sb(`veero_employees?select=id,name,role,active,site_id&id=eq.${E(s.eid)}`);
    return m && m.active && DOMAINS.includes(m.role) ? m : null;   // deactivated, deleted or invalid role: the session stops working at once
  }
  const riskView = (r) => ({ id: r.id, type: r.type, zone: r.zone, level: r.level, seconds: r.seconds, camera: r.camera, detail: r.detail, ack: !!r.ack });

  async function employee(op, req, post, send, ck) {
    if (op === "e_login" && post) {
      if (tooMany(req, "e_login", 5)) return send(429, { error: "busy" });
      const b = await readBody(req);
      const [m] = await sb(`veero_employees?select=*&emp_code=eq.${E(String(b.id || "").trim().toUpperCase())}`);
      if (!m || !m.active || !m.pin_hash || !DOMAINS.includes(m.role) || !same(hashSecret(String(b.pin || ""), m.pin_salt), m.pin_hash)) return send(401, { error: "bad_login" });
      const [s] = await sb(`veero_sites?select=name&id=eq.${E(m.site_id)}`);
      const token = signToken({ k: "e", eid: m.id, sid: m.site_id });
      return send(200, { ok: true, token, expires_in: SESSION_MS / 1000, name: m.name, role: m.role, site: s ? s.name : "" }, "application/json", ck(token, SESSION_MS / 1000, "esess"));
    }
    if (op === "e_logout" && post) {
      const m = await employeeOf(req), b = await readBody(req);
      if (m && typeof b.device_token === "string") await sbmin(`veero_devices?employee_id=eq.${E(m.id)}&token=eq.${E(b.device_token)}`, "DELETE");
      return send(200, { ok: true }, "application/json", ck("", 0, "esess"));
    }
    const m = await employeeOf(req);
    if (!m) return send(401, { error: "auth" });
    const [site] = await sb(`veero_sites?select=name&id=eq.${E(m.site_id)}`);

    if (op === "e_me" && !post) return send(200, { name: m.name, role: m.role, site: site ? site.name : "" });

    if (op === "e_state" && !post) {
      const [st, assets, acks] = await Promise.all([sb(`veero_state?select=state,updated_at&site_id=eq.${E(m.site_id)}`), assetsFor(`site_id=eq.${E(m.site_id)}&domain=eq.${m.role}`), ackRows(m.site_id, "ref")]);
      const rev = revOf(st.length ? st[0].updated_at : null, acks.length);
      const since = new URL(req.url, "http://x").searchParams.get("since");
      if (since && since === rev) return send(200, { unchanged: true, rev });   // cheap polling: nothing new since the last answer
      const state = st.length ? await withAcks(m.site_id, st[0].state) : null;
      /* an employee only receives the risks of his own domain: the role comes from the database, never from the request */
      const risks = ((state && state.risks) || []).filter((r) => r.domain === m.role).map(riskView);
      return send(200, { name: m.name, role: m.role, site: site ? site.name : "", online: st.length ? Date.now() - Date.parse(st[0].updated_at) < 30000 : false, risks, due: R.dueOnly(assets, today()), rev });
    }

    /* reliable alerts: every detection / resolution / acknowledgement of the employee's domain, in order, with a cursor.
       A risk that opens and closes between two polls of e_state is still delivered here. First call without `after` only returns the cursor. */
    if (op === "e_events" && !post) {
      const q = new URL(req.url, "http://x").searchParams, after = parseInt(q.get("after"), 10);
      if (!Number.isFinite(after)) {
        const [last] = await sb(`veero_events?select=id&site_id=eq.${E(m.site_id)}&order=id.desc&limit=1`);
        return send(200, { events: [], cursor: last ? last.id : 0 });
      }
      const rows = await sb(`veero_events?select=id,ts,type,domain,risk_type,level,ref,zone,responder,seconds&site_id=eq.${E(m.site_id)}&domain=eq.${m.role}&type=in.(detected,resolved,ack)&id=gt.${after}&order=id&limit=200`);
      return send(200, { events: rows, cursor: rows.length ? rows[rows.length - 1].id : after });
    }

    if (op === "e_ack" && post) {
      const b = await readBody(req), ref = clip(b.id, 60);
      if (!ref) return send(400, { error: "invalid" });
      const [st] = await sb(`veero_state?select=state&site_id=eq.${E(m.site_id)}`);
      const risk = st && st.state && Array.isArray(st.state.risks) ? st.state.risks.find((r) => r.id === ref && r.domain === m.role) : null;
      if (!risk) return send(404, { error: "gone" });   // closed meanwhile, or belongs to the other domain
      if ((await ackRows(m.site_id, "ref")).some((x) => x.ref === ref)) return send(200, { ok: true, already: true });
      await sbmin("veero_events", "POST", [{ site_id: m.site_id, type: "ack", domain: m.role, ref, zone: clip(risk.zone, 60), risk_type: clip(risk.type, 40), level: ["warn", "critical"].includes(risk.level) ? risk.level : null, responder: m.name }]);
      return send(200, { ok: true });
    }

    /* push-notification tokens of the employee's phones (FCM / APNs / Expo). Stored here; delivery is done by a relay that reads veero_devices. */
    if (op === "e_device" && post) {
      const b = await readBody(req), token = String(b.token || "");
      if (token.length < 16 || token.length > 4096) return send(400, { error: "invalid" });
      const platform = ["android", "ios", "web"].includes(b.platform) ? b.platform : "android";
      try { await upsert("veero_devices", "token", [{ token, employee_id: m.id, site_id: m.site_id, domain: m.role, platform, lang: clip(b.lang, 5), app_version: clip(b.app_version, 20), last_seen: new Date().toISOString() }]); }
      catch (e) { if (noTable(e)) return send(503, { error: "migration" }); throw e; }
      return send(200, { ok: true });
    }
    if (op === "e_device_del" && post) {
      const b = await readBody(req);
      await sbmin(`veero_devices?employee_id=eq.${E(m.id)}&token=eq.${E(String(b.token || ""))}`, "DELETE");
      return send(200, { ok: true });
    }
    return send(404, { error: "unknown op" });
  }

  /* =====================================================================================================
     SITE ADMINISTRATION  (m_*)
     ===================================================================================================== */
  async function siteAdmin(op, req, post, send, ck) {
    if (op === "m_logout" && post) return send(200, { ok: true }, "application/json", ck("", 0, "msess"));
    if ((op === "m_signup" || op === "m_login") && post) {
      if (tooMany(req, op, 5)) return send(429, { error: "busy" });
      const b = await readBody(req), email = String(b.email || "").trim().toLowerCase(), pw = String(b.password || "");
      const open = (a) => { const token = signToken({ k: "m", aid: a.id, sid: a.site_id }); return send(200, { ok: true, token }, "application/json", ck(token, SESSION_MS / 1000, "msess")); };
      if (op === "m_login") {
        const [a] = await sb(`veero_accounts?select=*&email=eq.${E(email)}`);
        if (!a || !same(hashSecret(pw, a.pass_salt), a.pass_hash)) return send(401, { error: "bad_login" });
        return open(a);
      }
      const name = String(b.business || "").trim().slice(0, 60), mgr = String(b.manager || "").trim().slice(0, 60);
      if (name.length < 2 || mgr.length < 2 || !/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email)) return send(400, { error: "invalid" });
      if (pw.length < 8) return send(400, { error: "weak" });
      if ((await sb(`veero_accounts?select=id&email=eq.${E(email)}`)).length) return send(409, { error: "email_taken" });
      const sid = (name.toLowerCase().normalize("NFD").replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 30) || "site") + "-" + crypto.randomBytes(2).toString("hex");
      const salt = crypto.randomBytes(16).toString("hex");
      await sbw("veero_sites", "POST", { id: sid, name });
      const [a] = await sbw("veero_accounts", "POST", {
        site_id: sid, business_name: name, business_type: ["industry", "food", "logistics", "construction", "other"].includes(b.type) ? b.type : "industry",
        city: String(b.city || "").trim().slice(0, 60), manager_name: mgr, email, pass_salt: salt, pass_hash: hashSecret(pw, salt),
      });
      return open(a);
    }
    const s = session(req, "m");
    if (!s || !s.aid) return send(401, { error: "auth" });
    const SID = `site_id=eq.${E(s.sid)}`;
    const q = new URL(req.url, "http://x").searchParams;

    if (op === "m_me" && !post) {
      const [a] = await sb(`veero_accounts?select=business_name,business_type,city,manager_name,email,site_id&id=eq.${E(s.aid)}`);
      return a ? send(200, a) : send(401, { error: "auth" });
    }
    if (op === "m_pair" && !post) { const info = await siteInfo(s.sid); return info ? send(200, { code: pairCode(s.sid, info.ver) }) : send(404, { error: "unknown" }); }
    if (op === "m_pair_reset" && post) {
      const info = await siteInfo(s.sid);
      if (!info) return send(404, { error: "unknown" });
      try { await sbmin(`veero_sites?id=eq.${E(s.sid)}`, "PATCH", { pair_ver: info.ver + 1 }); } catch { return send(503, { error: "migration" }); }
      return send(200, { code: pairCode(s.sid, info.ver + 1) });
    }
    if (op === "m_state" && !post) {
      const [r, assets] = await Promise.all([sb(`veero_state?select=state,updated_at&${SID}`), assetsFor(SID, "domain,expires_on,remind_days")]);
      const due = R.dueCounts(assets, today());
      return send(200, r.length ? { ...(await withAcks(s.sid, r[0].state)), online: Date.now() - Date.parse(r[0].updated_at) < 30000, due } : { waiting: true, due });
    }
    if (op === "m_report" && !post) {
      const days = Math.min(90, Math.max(1, parseInt(q.get("days"), 10) || 30));
      const ev = await eventsSince(`${SID}&`, new Date(Date.now() - days * 864e5).toISOString(), "ts,type,domain,risk_type,level,zone,responder,seconds");
      const st = await sb(`veero_state?select=state&${SID}`);
      return send(200, { days, ...A.buildRiskReport(ev, st.length ? (st[0].state.zones || []).map((z) => z.name) : [], tz) });
    }
    if (op === "m_report_text" && !post) return send(200, await textReport(s.sid, q.get("lang") || "fr", q.get("period") === "month" ? "month" : "day"), "text/plain");

    /* the two employees of the site (one per domain) */
    if (op === "m_employees" && !post) return send(200, await sb(`veero_employees?select=id,emp_code,name,role,active&${SID}&order=created_at`));
    if (post && /^m_employee_(add|edit|del)$/.test(op)) {
      const b = await readBody(req);
      if (op === "m_employee_add") {
        const nm = String(b.name || "").trim().slice(0, 60);
        if (nm.length < 2 || !DOMAINS.includes(b.role)) return send(400, { error: "invalid" });
        if ((await sb(`veero_employees?select=id&${SID}&role=eq.${b.role}`)).length) return send(409, { error: "role_taken" });   // one employee per domain
        const pre = s.sid.replace(/[^a-z]/g, "").slice(0, 3).toUpperCase().padEnd(3, "X");
        const pin = String(crypto.randomInt(0, 1e6)).padStart(6, "0"), salt = crypto.randomBytes(8).toString("hex");
        for (let i = 0; ; i++) {
          try {
            const [m] = await sbw("veero_employees", "POST", { site_id: s.sid, emp_code: `${pre}-${crypto.randomInt(1000, 10000)}`, name: nm, role: b.role, pin_salt: salt, pin_hash: hashSecret(pin, salt) });
            return send(200, { id: m.id, emp_code: m.emp_code, name: m.name, role: m.role, active: m.active, pin });   // the PIN is shown once, never stored in clear
          } catch (err) { if (i >= 4) throw err; }   // emp_code collision: draw another
        }
      }
      if (!UUID.test(String(b.id || ""))) return send(404, { error: "unknown" });
      const f = `veero_employees?${SID}&id=eq.${E(b.id)}`, patch = {};
      if (typeof b.name === "string" && b.name.trim().length > 1) patch.name = b.name.trim().slice(0, 60);
      if (DOMAINS.includes(b.role)) {
        if ((await sb(`veero_employees?select=id&${SID}&role=eq.${b.role}&id=neq.${E(b.id)}`)).length) return send(409, { error: "role_taken" });
        patch.role = b.role;
      }
      if (typeof b.active === "boolean") patch.active = b.active;
      let pin;
      if (op === "m_employee_edit" && b.reset_pin) { pin = String(crypto.randomInt(0, 1e6)).padStart(6, "0"); patch.pin_salt = crypto.randomBytes(8).toString("hex"); patch.pin_hash = hashSecret(pin, patch.pin_salt); }
      if (op === "m_employee_del") await sbmin(f, "DELETE");
      else if (Object.keys(patch).length) await sbmin(f, "PATCH", patch);
      return send(200, pin ? { ok: true, pin } : { ok: true });
    }

    /* register */
    if (op === "m_assets" && !post) return send(200, R.withState(await assetsFor(SID), today()));
    if (op === "m_asset_save" && post) {
      const b = await readBody(req), a = R.cleanAsset(b);
      if (!a) return send(400, { error: "invalid" });
      try {
        if (b.id) { if (!UUID.test(String(b.id))) return send(404, { error: "unknown" }); await sbmin(`veero_assets?${SID}&id=eq.${E(b.id)}`, "PATCH", a); }
        else await sbmin("veero_assets", "POST", { site_id: s.sid, ...a });
      } catch (e) { if (noTable(e)) return send(503, { error: "migration" }); throw e; }
      return send(200, { ok: true });
    }
    if (op === "m_asset_del" && post) {
      const b = await readBody(req);
      if (!UUID.test(String(b.id || ""))) return send(404, { error: "unknown" });
      await sbmin(`veero_assets?${SID}&id=eq.${E(b.id)}`, "DELETE");
      return send(200, { ok: true });
    }
    return send(404, { error: "unknown op" });
  }

  /* =====================================================================================================
     PLATFORM OWNER  (cookie nsess, ACCESS_CODE)
     ===================================================================================================== */
  async function platform(op, req, post, send) {
    const q = new URL(req.url, "http://x").searchParams, id = q.get("id") || "";
    if (op === "login" && post) {
      if (tooMany(req, "login", 5, false)) return send(429, { error: "too many attempts" });
      const b = await readBody(req);
      if (!same(String(b.code || ""), code)) { tooMany(req, "login", 5, true); return send(401, { error: "wrong code" }); }
      const secure = req.headers["x-forwarded-proto"] === "https" ? "; Secure" : "";
      return send(200, { ok: true }, "application/json", { "Set-Cookie": `nsess=${platformToken}; HttpOnly; SameSite=Lax; Path=/; Max-Age=2592000${secure}` });
    }
    if (op === "logout" && post) return send(200, { ok: true }, "application/json", { "Set-Cookie": "nsess=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0" });
    if (!platformOk(req)) return send(401, { error: "auth" });
    if (!sbUrl || !sbKey) return send(503, { error: "supabase_not_configured" });

    if (op === "overview" && !post) return send(200, await overview());
    if (op === "state" && !post) {
      if (!idOk(id)) return send(404, { error: "unknown site" });
      const rows = await sb(`veero_state?select=state,updated_at&site_id=eq.${E(id)}`);
      return send(200, rows.length ? { ...(await withAcks(id, rows[0].state)), online: Date.now() - Date.parse(rows[0].updated_at) < 30000 } : { waiting: true });
    }
    if (op === "report" && !post) {
      if (!idOk(id)) return send(404, { error: "unknown site" });
      return send(200, await textReport(id, q.get("lang") || "fr", q.get("period") === "month" ? "month" : "day"), "text/plain");
    }
    if (op === "managers" && !post) {
      if (!idOk(id)) return send(404, { error: "unknown site" });
      return send(200, await sb(`veero_employees?select=emp_code,name,role,active&site_id=eq.${E(id)}&order=created_at`));
    }
    if (op === "assets" && !post) {
      if (id && !idOk(id)) return send(404, { error: "unknown site" });
      const [rows, names] = await Promise.all([assetsFor(id ? `site_id=eq.${E(id)}` : "site_id=not.is.null"), sb("veero_sites?select=id,name")]);
      const nm = Object.fromEntries(names.map((r) => [r.id, r.name]));
      return send(200, R.withState(rows, today()).map((a) => ({ ...a, site_name: nm[a.site_id] || a.site_id })));
    }
    if (op === "asset_save" && post) {
      const b = await readBody(req), a = R.cleanAsset(b), site = String(b.site || "");
      if (!a || !idOk(site) || !(await siteInfo(site))) return send(400, { error: "invalid" });
      try {
        if (b.id) { if (!UUID.test(String(b.id))) return send(404, { error: "unknown" }); await sbmin(`veero_assets?id=eq.${E(b.id)}`, "PATCH", { site_id: site, ...a }); }
        else await sbmin("veero_assets", "POST", { site_id: site, ...a });
      } catch (e) { if (noTable(e)) return send(503, { error: "migration" }); throw e; }
      return send(200, { ok: true });
    }
    if (op === "asset_del" && post) {
      const b = await readBody(req);
      if (!UUID.test(String(b.id || ""))) return send(404, { error: "unknown" });
      await sbmin(`veero_assets?id=eq.${E(b.id)}`, "DELETE");
      return send(200, { ok: true });
    }
    if (op === "analytics" && !post) {
      const days = Math.min(90, Math.max(1, parseInt(q.get("days"), 10) || 30));
      const [ev, names] = await Promise.all([eventsSince("", new Date(Date.now() - days * 864e5).toISOString(), "site_id,ts,type,domain,risk_type,level,zone,responder,seconds"), sb("veero_sites?select=id,name")]);
      const per = {}; for (const e of ev) (per[e.site_id] = per[e.site_id] || []).push(e);
      const sites = names.map((n) => ({ id: n.id, name: n.name, ...A.buildRiskReport(per[n.id] || [], [], tz).kpi }));
      return send(200, { days, ...A.buildRiskReport(ev, [], tz), sites });
    }
    /* subscription of one site (plan name + end date), edited by the platform owner */
    if (op === "site_set" && post) {
      const b = await readBody(req), patch = {};
      if (!idOk(b.id)) return send(404, { error: "unknown site" });
      if (b.plan !== undefined) patch.plan = S.cleanBrand(b.plan);
      if (b.plan_end !== undefined) { const d = String(b.plan_end || "").slice(0, 10); if (d && !R.validDate(d)) return send(400, { error: "invalid" }); patch.plan_end = d || null; }
      if (!Object.keys(patch).length) return send(400, { error: "invalid" });
      try { await sbmin(`veero_sites?id=eq.${E(b.id)}`, "PATCH", patch); } catch { return send(503, { error: "migration" }); }
      return send(200, { ok: true });
    }
    if (op === "brand_set" && post) {
      const name = S.cleanBrand((await readBody(req)).name);
      if (!name) return send(400, { error: "invalid" });
      try { await upsert("veero_settings", "key", [{ key: "brand", value: { name } }]); } catch { return send(500, { error: "setup" }); }
      brandCache = { name, at: Date.now() };
      return send(200, { ok: true, name });
    }
    if (op === "pricing_set" && post) {
      const clean = S.cleanPricing(await readBody(req));
      try { await upsert("veero_settings", "key", [{ key: "pricing", value: clean }]); } catch { return send(500, { error: "setup" }); }
      return send(200, { ok: true, ...clean });
    }
    if ((op === "ask" || op === "insights") && post) {
      const body = await readBody(req), question = String(body.question || "").slice(0, 600);
      const scope = String(body.site || "all"), L = AI.LANGS[String(body.lang || "fr")] || "French";
      if (op === "ask" && !question.trim()) return send(400, { error: "empty question" });
      if (scope !== "all" && !idOk(scope)) return send(404, { error: "unknown site" });
      const ctx = await aiContext(scope);
      if (!ctx) return send(503, { error: "no data yet" });
      const prompt = op === "ask" ? `DATA:\n${ctx}\n\nLANGUAGE: ${L}\nQUESTION:\n${question.trim()}` : `DATA:\n${ctx}\n\nTASK:\n${AI.INSIGHTS(L)}`;
      const [status, out] = await runAi(() => AI.gemini(fetchFn, geminiKey, models, prompt));
      return send(status, out);
    }
    return send(404, { error: "unknown op" });
  }

  /* =====================================================================================================
     ENTRY POINT
     ===================================================================================================== */
  return async function handler(req, res) {
    const send = (status, body, type = "application/json", extra = {}) => {
      res.statusCode = status;
      res.setHeader("Content-Type", type + (type === "application/json" || type.startsWith("text/") ? "; charset=utf-8" : ""));
      res.setHeader("Cache-Control", "no-store");
      for (const [k, v] of Object.entries(extra)) res.setHeader(k, v);
      res.end(type === "application/json" ? JSON.stringify(body) : body);
    };
    const secure = req.headers["x-forwarded-proto"] === "https" ? "; Secure" : "";
    const ck = (v, age, name) => ({ "Set-Cookie": `${name}=${v}; HttpOnly; SameSite=Lax; Path=/; Max-Age=${age}${secure}` });
    try {
      const q = new URL(req.url, "http://x").searchParams, op = q.get("op") || "", post = req.method === "POST";

      /* public */
      if (op === "brand" && !post) return send(200, { name: await brandName() });
      if (op === "pricing" && !post) {
        let out = { currency: "DZD", plans: [] };
        if (sbUrl && sbKey) { try { const rows = await sb("veero_settings?select=value&key=eq.pricing"); if (rows && rows[0] && rows[0].value) out = S.cleanPricing(rows[0].value); } catch { /* table missing: no pricing */ } }
        return send(200, out);
      }
      if (op === "auth" && !post) return send(200, { ok: platformOk(req), configured: !!code });

      if (/^[med]_/.test(op)) {
        if (!sbUrl || !sbKey || !secret) return send(503, { error: "not_configured" });
        if (op[0] === "d") return await engine(op, req, post, send);
        if (op[0] === "e") return await employee(op, req, post, send, ck);
        return await siteAdmin(op, req, post, send, ck);
      }
      if (!code) return send(503, { error: "not_configured" });   // fail closed: never serve platform data without ACCESS_CODE
      return await platform(op, req, post, send);
    } catch (e) {
      console.error("[veero]", e && e.message);
      return send(502, { error: "backend" });
    }
  };
}

module.exports = {
  createHandler,
  groupOverview: A.groupOverview, buildContext: A.buildContext, buildReport: A.buildReport, buildRiskReport: A.buildRiskReport, midnightISO: A.midnightISO, monthStartISO: A.monthStartISO,
  cleanAsset: R.cleanAsset, withState: R.withState, dueOnly: R.dueOnly, dueCounts: R.dueCounts, cleanPricing: S.cleanPricing, gemini: AI.gemini, AiError: AI.AiError,
};
