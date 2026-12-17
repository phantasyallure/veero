"use strict";
/* Platform settings stored in veero_settings: the platform name and the public pricing shown on the home page.
   Pure validators only; reading and writing is done by the handler in core.js. */
const CURRENCIES = ["DZD", "EUR", "USD", "MAD", "TND"];
const txt = (v, n) => String(v == null ? "" : v).replace(/[<>"&]/g, "").replace(/\s+/g, " ").trim().slice(0, n);
const price = (v) => { const n = Math.round(Number(v) * 100) / 100; return Number.isFinite(n) && n >= 0 && n <= 1e9 ? n : 0; };

/* keeps only what the home page can display: max 4 plans, 10 features each, plain text only */
function cleanPricing(b) {
  b = b && typeof b === "object" ? b : {};
  const plans = (Array.isArray(b.plans) ? b.plans : []).filter((p) => p && txt(p.name, 40)).slice(0, 4).map((p, i) => ({
    id: "p" + (i + 1), name: txt(p.name, 40), desc: txt(p.desc, 120), monthly: price(p.monthly), yearly: price(p.yearly),
    features: (Array.isArray(p.features) ? p.features : []).map((f) => txt(f, 90)).filter(Boolean).slice(0, 10),
    featured: !!p.featured,
  }));
  let seen = false;   // only one highlighted plan
  plans.forEach((p) => { if (p.featured && seen) p.featured = false; seen = seen || p.featured; });
  return { currency: CURRENCIES.includes(b.currency) ? b.currency : "DZD", plans };
}
const cleanBrand = (v) => txt(v, 40);

module.exports = { cleanPricing, cleanBrand, CURRENCIES };
