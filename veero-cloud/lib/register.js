"use strict";
/* Manual register (equipment, lots, calibrations, certificates with an expiry date): validation and due-date logic.
   Pure functions, shared by every API operation that reads or writes the register. */
const HSE = require("../public/static/hse.js");

const DATE_RX = /^\d{4}-\d{2}-\d{2}$/;
const validDate = (s) => DATE_RX.test(s) && !Number.isNaN(Date.parse(s));
const cut = (v, n) => String(v == null ? "" : v).replace(/\s+/g, " ").trim().slice(0, n);

/* one item coming from a form -> clean row, or null when it must be refused */
function cleanAsset(b) {
  b = b && typeof b === "object" ? b : {};
  const domain = HSE.DOMAINS.includes(b.domain) ? b.domain : null;
  const name = cut(b.name, 80);
  const exp = String(b.expires_on || "").slice(0, 10), chk = String(b.last_check || "").slice(0, 10);
  const rd = Math.round(Number(b.remind_days));
  if (!domain || name.length < 2 || !validDate(exp)) return null;
  return {
    domain, category: String(b.category || "other").replace(/[^a-z_]/g, "").slice(0, 30) || "other", name,
    location: cut(b.location, 80), ref: cut(b.ref, 60), expires_on: exp, last_check: validDate(chk) ? chk : null,
    remind_days: Number.isFinite(rd) && rd >= 0 && rd <= 730 ? rd : 30, notes: cut(b.notes, 300),
  };
}

/* adds { days, state: "expired" | "soon" | "ok" } to each row */
const withState = (rows, today) => rows.map((a) => ({ ...a, ...HSE.assetState(a, today) }));
/* only what needs attention, most urgent first */
const dueOnly = (rows, today) => withState(rows, today).filter((a) => a.state !== "ok").sort((a, b) => a.days - b.days);
const dueCounts = (rows, today) => {
  const d = dueOnly(rows, today);
  return { soon: d.filter((a) => a.state === "soon").length, expired: d.filter((a) => a.state === "expired").length, hse: d.filter((a) => a.domain === "hse").length, quality: d.filter((a) => a.domain === "quality").length };
};

module.exports = { cleanAsset, withState, dueOnly, dueCounts, validDate };
