#!/usr/bin/env node
"use strict";
/* Fills a running platform (usually `npm run dev:mock`) with demo sites, managers, register items and a week of history,
   through the public API only (sign-up, pairing, engine push). Prints the logins.
   Usage: node tools/seed-demo.js [http://localhost:3000] */
const base = (process.argv[2] || "http://localhost:3000").replace(/\/$/, "");
const HSE = require("../public/static/hse.js");
const post = async (op, body, cookie) => {
  const r = await fetch(`${base}/api?op=${op}`, { method: "POST", headers: { "Content-Type": "application/json", ...(cookie ? { cookie } : {}) }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(`${op}: ${r.status} ${JSON.stringify(j)}`);
  return { j, cookie: (r.headers.get("set-cookie") || "").split(";")[0] };
};
const get = async (op, cookie) => (await fetch(`${base}/api?op=${op}`, { headers: { cookie } })).json();
const rnd = (a) => a[Math.floor(Math.random() * a.length)];
const SITES = [
  { business: "Conserverie Atlas", type: "food", city: "Oran", manager: "Karim Benali", email: "admin@atlas.example", password: "motdepasse1" },
  { business: "Logistique Sahara", type: "logistics", city: "Alger", manager: "Nadia Messaoud", email: "admin@sahara.example", password: "motdepasse1" },
  { business: "Chantier Tafna", type: "construction", city: "Tlemcen", manager: "Yacine Haddad", email: "admin@tafna.example", password: "motdepasse1" },
];
const ZONES = [["Atelier de production", "hse"], ["Quai de chargement", "hse"], ["Conditionnement", "quality"], ["Chambre froide", "quality"]];
const TYPES = { hse: ["no_ppe", "no_ppe", "spill", "vehicle", "restricted", "exit_blocked", "fire"], quality: ["dirt", "hygiene_ppe", "hygiene_ppe", "foreign", "floor_product", "cold_chain", "pest"] };
const CRIT = new Set(["fire", "smoke", "fall", "height"]);

(async () => {
  const out = [];
  for (const [n, s] of SITES.entries()) {
    const { cookie } = await post("m_signup", s);
    const me = await get("m_me", cookie), code = (await get("m_pair", cookie)).code, id = me.site_id;
    const hse = (await post("m_employee_add", { name: ["Samir Cherif", "Omar Rahmani", "Lamine Zidane"][n], role: "hse" }, cookie)).j;
    const qua = n < 2 ? (await post("m_employee_add", { name: ["Lina Bouzid", "Amel Taleb"][n], role: "quality" }, cookie)).j : null;
    const today = new Date().toISOString().slice(0, 10), add = (d) => new Date(Date.now() + d * 864e5).toISOString().slice(0, 10);
    for (const [domain, category, name, location, days] of [
      ["hse", "extinguisher", "Extincteur CO2 n°12", "Atelier 2, porte nord", -6], ["hse", "first_aid", "Trousse de secours Quai", "Quai de chargement", 12],
      ["hse", "electrical", "Contrôle électrique annuel", "Tableau général", 140], ["quality", "probe", "Sonde chambre froide", "Chambre froide", 4],
      ["quality", "pest_control", "Dératisation trimestrielle", "Périmètre", 48], ["quality", "certificate", "Certificat ISO 22000", "Direction", 410],
    ]) await post("m_asset_save", { domain, category, name, location, expires_on: add(days), last_check: today, remind_days: 30 }, cookie);

    /* one week of history, pushed like the engine would (timestamps within the 7 days the API accepts) */
    const events = [];
    for (let d = 6; d >= 0; d--) {
      const count = 6 + Math.floor(Math.random() * 14);
      for (let i = 0; i < count; i++) {
        const [zone, zd] = rnd(ZONES), domain = Math.random() < 0.7 ? zd : zd === "hse" ? "quality" : "hse", type = rnd(TYPES[domain]);
        const hour = 6 + Math.floor(Math.random() * 14), ts = Date.now() - d * 864e5 - Math.floor(Math.random() * 3) * 36e5 - (new Date().getHours() - hour) * 36e5 - 6e4;
        if (ts > Date.now() - 6e4 || ts < Date.now() - 6.9 * 864e5) continue;
        const ref = `h${d}-${i}`, level = CRIT.has(type) ? "critical" : "warn";
        events.push({ ts, type: "detected", domain, risk_type: type, level, zone, ref, notify: domain });
        events.push({ ts: ts + 6e4, type: "ack", domain, ref, zone, responder: domain === "hse" ? hse.name : (qua ? qua.name : "Qualité") });
        if (Math.random() < 0.9) events.push({ ts: ts + (120 + Math.random() * 500) * 1e3, type: "resolved", domain, risk_type: type, zone, ref, seconds: 120 + Math.random() * 500, responder: domain === "hse" ? hse.name : (qua ? qua.name : "Qualité") });
        else events.push({ ts: ts + 9e5, type: "escalated", domain, risk_type: type, zone, ref, seconds: 900, notify: "admin" });
      }
    }
    for (let i = 0; i < events.length; i += 150) await post("d_push", { id, code, events: events.slice(i, i + 150) });
    /* a live snapshot with two open risks */
    const risks = [
      { id: "live-1", domain: "hse", type: "no_ppe", zone: "Atelier de production", level: "warn", seconds: 140, camera: "CAM-01", detail: "sans casque" },
      { id: "live-2", domain: "quality", type: "hygiene_ppe", zone: "Conditionnement", level: "warn", seconds: 75, camera: "CAM-03" },
      ...(n === 0 ? [{ id: "live-3", domain: "hse", type: "fire", zone: "Quai de chargement", level: "critical", seconds: 32, camera: "CAM-02" }] : []),
    ].slice(0, n === 2 ? 1 : 3);
    const zones = ZONES.map(([name, domain], i) => { const r = risks.filter((x) => x.zone === name); return { name, domain, state: r.length ? "risk" : "ok", level: r.some((x) => x.level === "critical") ? "critical" : r.length ? "warn" : "ok", polygon: [[(i % 2) * .5 + .04, (i >> 1) * .5 + .06], [(i % 2) * .5 + .46, (i >> 1) * .5 + .06], [(i % 2) * .5 + .46, (i >> 1) * .5 + .44], [(i % 2) * .5 + .04, (i >> 1) * .5 + .44]], center: [(i % 2) * .5 + .25, (i >> 1) * .5 + .25] }; });
    const kpi = { open: risks.length, hse_open: risks.filter((r) => r.domain === "hse").length, quality_open: risks.filter((r) => r.domain === "quality").length, critical: risks.filter((r) => r.level === "critical").length, alerts: 14 + n * 5, resolved: 11 + n * 3, avg_response: 240 + n * 60, longest_open: 140 };
    const state = { meta: { mode: "demo", generated_at: new Date().toISOString() }, kpi, zones, risks, resolved: [{ domain: "hse", type: "spill", zone: "Quai de chargement", seconds: 210, responder: hse.name }, { domain: "quality", type: "dirt", zone: "Conditionnement", seconds: 330, responder: qua ? qua.name : "Qualité" }], events: [] };
    await post("d_push", { id, code, state, summary: { mode: "demo", health: [82, 91, 67][n], kpi, zones: zones.map(({ name, domain, state: st, level }) => ({ name, domain, state: st, level })) } });
    out.push({ site: s.business, id, code, admin: `${s.email} / ${s.password}`, hse: `${hse.emp_code} / ${hse.pin}`, quality: qua ? `${qua.emp_code} / ${qua.pin}` : "(not named)" });
  }
  console.table(out);
})().catch((e) => { console.error(e.message); process.exit(1); });
