"use strict";
/* Pure helpers that turn events and snapshots into overviews, text reports and analytics.
   No I/O here: everything is unit-tested in test/core.test.js. */
const HSE = require("../public/static/hse.js");

const REPORT = {
  fr: { title_d: "Rapport HSE & Qualité du jour", title_m: "Rapport HSE & Qualité du mois", detected: "Risques détectés", hse: "dont HSE", quality: "dont Qualité", critical: "dont critiques", resolved: "Risques résolus", avg: "Temps moyen de traitement", longest: "Traitement le plus long", escalated: "Escalades vers l’administration", top: "Risque le plus fréquent", zone: "Zone la plus exposée", busiest: "Jour le plus chargé", due: "Registre — échéances", expired: "expirés", soon: "à échéance proche", none: "aucune donnée", unit: "min" },
  en: { title_d: "Daily HSE & Quality report", title_m: "Monthly HSE & Quality report", detected: "Risks detected", hse: "of which HSE", quality: "of which Quality", critical: "of which critical", resolved: "Risks resolved", avg: "Average handling time", longest: "Longest handling time", escalated: "Escalations to administration", top: "Most frequent risk", zone: "Most exposed zone", busiest: "Busiest day", due: "Register — deadlines", expired: "expired", soon: "due soon", none: "no data", unit: "min" },
  ar: { title_d: "تقرير اليوم (السلامة والجودة)", title_m: "تقرير الشهر (السلامة والجودة)", detected: "مخاطر تم رصدها", hse: "منها السلامة والبيئة", quality: "منها الجودة", critical: "منها حرجة", resolved: "مخاطر تمت معالجتها", avg: "متوسط وقت المعالجة", longest: "أطول وقت معالجة", escalated: "تصعيدات إلى الإدارة", top: "الخطر الأكثر تكراراً", zone: "المنطقة الأكثر تعرضاً", busiest: "اليوم الأكثر ازدحاماً", due: "السجل — الآجال", expired: "منتهية", soon: "قريبة الانتهاء", none: "لا توجد بيانات", unit: "د" },
};

const min1 = (x) => (x == null ? null : Math.round((x / 60) * 10) / 10);
const top = (counts) => Object.entries(counts).sort((a, b) => b[1] - a[1])[0] || null;

/* sites = one summary card per site (plus online / due). Adds the group totals shown on the home screen. */
function groupOverview(sites, aiEnabled) {
  const live = sites.filter((x) => x.kpi);
  const add = (k) => live.reduce((a, x) => a + (x.kpi[k] || 0), 0);
  const done = add("resolved");
  const avg = done ? live.reduce((a, x) => a + (x.kpi.avg_response || 0) * (x.kpi.resolved || 0), 0) / done : null;
  const dsum = (k) => sites.reduce((a, x) => a + ((x.due && x.due[k]) || 0), 0);
  return {
    sites,
    group: {
      count: sites.length, online: sites.filter((x) => x.online).length,
      open: add("open"), hse_open: add("hse_open"), quality_open: add("quality_open"), critical: add("critical"),
      alerts: add("alerts"), resolved: done, avg_response: avg, due_soon: dsum("soon"), due_expired: dsum("expired"),
    },
    ai: !!aiEnabled,
  };
}

/* what is sent to the AI: numbers and names only (no coordinates, no images) */
function buildContext(items) {
  return JSON.stringify(items.map(([name, s, due]) => {
    const k = s.kpi || {};
    return {
      site: name, mode: s.meta && s.meta.mode,
      kpi: { open_risks: k.open, hse_open: k.hse_open, quality_open: k.quality_open, critical_open: k.critical, alerts_sent_today: k.alerts, resolved_today: k.resolved, avg_handling_min: min1(k.avg_response), longest_open_min: min1(k.longest_open) },
      zones: (s.zones || []).map((z) => ({ name: z.name, domain: z.domain, status: z.state, level: z.level })),
      open_risks: (s.risks || []).map((r) => ({ domain: r.domain, type: r.type, zone: r.zone, level: r.level, open_min: min1(r.seconds), acknowledged: !!r.ack, camera: r.camera })),
      recently_resolved: [...(s.resolved || [])].slice(0, 6).map((w) => ({ domain: w.domain, type: w.type, zone: w.zone, handling_min: min1(w.seconds), by: w.responder })),
      recent_event_counts: (s.events || []).reduce((a, e) => { const key = (e.domain || "") + ":" + e.type; a[key] = (a[key] || 0) + 1; return a; }, {}),
      equipment_due: (due || []).slice(0, 12).map((a) => ({ domain: a.domain, category: a.category, name: a.name, location: a.location, days_left: a.days, status: a.state })),
    };
  }));
}

/* plain-text report. opts: { period: "day" | "month", due: [register rows with .days/.state], tz, brand } */
function buildReport(events, lang, opts = {}) {
  const L = REPORT[lang] ? lang : "fr", t = REPORT[L], period = opts.period === "month" ? "month" : "day";
  const det = events.filter((e) => e.type === "detected"), res = events.filter((e) => e.type === "resolved"), esc = events.filter((e) => e.type === "escalated");
  const by = (d) => det.filter((e) => e.domain === d).length;
  const mn = (s) => `${(s / 60).toFixed(1)} ${t.unit}`;
  const lines = [`${opts.brand ? opts.brand + " — " : ""}${period === "month" ? t.title_m : t.title_d}`, "", `${t.detected}: ${det.length}`, `   ${t.hse}: ${by("hse")}`, `   ${t.quality}: ${by("quality")}`,
    `   ${t.critical}: ${det.filter((e) => e.level === "critical").length}`, `${t.resolved}: ${res.length}`];
  if (res.length) {
    const sec = res.reduce((a, e) => a + (e.seconds || 0), 0), w = res.reduce((a, b) => ((b.seconds || 0) > (a.seconds || 0) ? b : a));
    lines.push(`${t.avg}: ${mn(sec / res.length)}`, `${t.longest}: ${mn(w.seconds || 0)} (${w.zone || "—"})`);
  } else lines.push(`${t.avg}: ${t.none}`);
  lines.push(`${t.escalated}: ${esc.length}`);
  const types = {}, zones = {}, days = {};
  for (const e of det) {
    const k = HSE.riskLabel(e.risk_type, L); types[k] = (types[k] || 0) + 1;
    if (e.zone) zones[e.zone] = (zones[e.zone] || 0) + 1;
    if (period === "month" && e.ts) { const d = HSE.ymd(new Date(e.ts), opts.tz); days[d] = (days[d] || 0) + 1; }
  }
  const tt = top(types), tz = top(zones), td = top(days);
  if (tt) lines.push(`${t.top}: ${tt[0]} (${tt[1]})`);
  if (tz) lines.push(`${t.zone}: ${tz[0]} (${tz[1]})`);
  if (td) lines.push(`${t.busiest}: ${td[0]} (${td[1]})`);
  const due = opts.due || [];
  if (due.length) {
    const ex = due.filter((a) => a.state === "expired"), so = due.filter((a) => a.state === "soon");
    lines.push("", `${t.due}: ${ex.length} ${t.expired} · ${so.length} ${t.soon}`);
    for (const a of due.slice(0, 6)) lines.push(`   - ${a.name}${a.location ? " — " + a.location : ""} (${a.expires_on})`);
  }
  return lines.join("\n");
}

function midnightISO(tz, now = new Date()) {
  const p = new Intl.DateTimeFormat("en-CA", { timeZone: tz, hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }).formatToParts(now);
  const g = (k) => +p.find((x) => x.type === k).value;
  const ms = (((g("hour") % 24) * 60 + g("minute")) * 60 + g("second")) * 1000 + now.getMilliseconds();
  return new Date(now.getTime() - ms).toISOString();
}
/* local midnight of the 1st day of the current month */
function monthStartISO(tz, now = new Date()) {
  const day = +HSE.ymd(now, tz).slice(8, 10);
  let at = midnightISO(tz, now);
  for (let i = 1; i < day; i++) at = midnightISO(tz, new Date(Date.parse(at) - 1000));
  return at;
}

/* JSON analytics for one site or for all sites, from the events history */
function buildRiskReport(events, zoneNames, tz) {
  const fmt = new Intl.DateTimeFormat("en-CA", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", hourCycle: "h23" });
  const loc = (ts) => { const p = Object.fromEntries(fmt.formatToParts(new Date(ts)).map((x) => [x.type, x.value])); return { day: `${p.year}-${p.month}-${p.day}`, hour: +p.hour }; };
  const days = {}, hours = Array(24).fill(0), types = {}, zones = {}, who = {};
  for (const n of zoneNames || []) zones[n] = 0;
  const k = { detected: 0, hse: 0, quality: 0, critical: 0, resolved: 0, escalated: 0, secs: 0 };
  for (const e of events) {
    const { day, hour } = loc(e.ts);
    const d = days[day] || (days[day] = { day, hse: 0, quality: 0, critical: 0, resolved: 0 });
    if (e.type === "detected") {
      k.detected++; hours[hour]++;
      if (e.domain === "hse") { k.hse++; d.hse++; } else if (e.domain === "quality") { k.quality++; d.quality++; }
      if (e.level === "critical") { k.critical++; d.critical++; }
      const tk = (e.domain || "hse") + ":" + (e.risk_type || "other"); types[tk] = (types[tk] || 0) + 1;
      if (e.zone) zones[e.zone] = (zones[e.zone] || 0) + 1;
    } else if (e.type === "resolved") {
      k.resolved++; d.resolved++; k.secs += e.seconds || 0;
      if (e.responder) { const p = who[e.responder] || (who[e.responder] = { name: e.responder, domain: e.domain || null, resolved: 0, secs: 0 }); p.resolved++; p.secs += e.seconds || 0; }
    } else if (e.type === "escalated") k.escalated++;
  }
  const peak = Math.max(...hours);
  const zl = Object.entries(zones).map(([name, count]) => ({ name, count }));
  return {
    kpi: { detected: k.detected, hse: k.hse, quality: k.quality, critical: k.critical, resolved: k.resolved, escalated: k.escalated, avg_resolution: k.resolved ? k.secs / k.resolved : null },
    days: Object.values(days).sort((a, b) => a.day.localeCompare(b.day)),
    hours, peak_hour: peak ? hours.indexOf(peak) : null,
    types: Object.entries(types).map(([key, count]) => { const [domain, type] = key.split(":"); return { domain, type, count }; }).sort((a, b) => b.count - a.count),
    zones: zl.filter((z) => z.count > 0).sort((a, b) => b.count - a.count), quiet: zl.filter((z) => z.count === 0).map((z) => z.name),
    responders: Object.values(who).map((p) => ({ name: p.name, domain: p.domain, resolved: p.resolved, avg_response: p.resolved ? p.secs / p.resolved : null })).sort((a, b) => b.resolved - a.resolved),
  };
}

module.exports = { REPORT, groupOverview, buildContext, buildReport, buildRiskReport, midnightISO, monthStartISO, min1 };
