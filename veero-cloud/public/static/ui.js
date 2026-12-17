/* Veero UI kit: helpers and components shared by /app (site administration) and /admin (platform owner).
   Requires icons.js and hse.js. Exposes window.U. No framework: components are functions that return HTML strings. */
(function () {
  const { ic, riskIc, assetIc } = window.IC;
  const U = { ic, riskIc, assetIc, lang: "fr", t: (k) => k };

  /* ---------- basics ---------- */
  U.$ = (s, r) => (r || document).querySelector(s);
  U.$$ = (s, r) => [...(r || document).querySelectorAll(s)];
  U.esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  U.mm = (s) => { s = Math.max(0, Math.round(s || 0)); return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0"); };
  U.minutes = (s) => (s == null ? "–" : U.mm(s));
  U.locale = () => ({ ar: "ar-DZ", en: "en-GB", fr: "fr-FR" }[U.lang] || "fr-FR");
  U.fmtDate = (iso) => { if (!iso) return "–"; try { return new Intl.DateTimeFormat(U.locale(), { day: "2-digit", month: "short", year: "numeric" }).format(new Date(String(iso).slice(0, 10) + "T00:00:00")); } catch { return String(iso).slice(0, 10); } };
  U.n = (v) => Number(v || 0).toLocaleString(U.locale());
  U.today = () => HSE.ymd(new Date());
  U.clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  U.store = {   // localStorage can throw (private mode, blocked): never let it break the page
    get(k, d) { try { const v = localStorage.getItem(k); return v == null ? d : v; } catch { return d; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch { /* ignore */ } },
  };
  U.makeT = (dicts) => (k) => { const d = dicts[U.lang] || {}; return d[k] != null ? d[k] : dicts.fr && dicts.fr[k] != null ? dicts.fr[k] : k; };
  U.setLang = (l, dicts) => { U.lang = l; document.documentElement.lang = l; document.documentElement.dir = l === "ar" ? "rtl" : "ltr"; U.store.set("veero_lang", l); if (dicts) U.t = U.makeT(dicts); };
  U.copy = async (txt) => { try { await navigator.clipboard.writeText(txt); return true; } catch { return false; } };

  /* ---------- API ---------- */
  U.onAuth = null;   // called on a 401 (the page shows its sign-in)
  U.api = async (op, o = {}) => {
    const qs = new URLSearchParams({ op, ...(o.query || {}) });
    const r = await fetch("/api?" + qs, o.body === undefined ? { cache: "no-store" } : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(o.body) });
    if (r.status === 401 && !o.noAuth && U.onAuth) { U.onAuth(); const e = new Error("auth"); e.status = 401; throw e; }
    const isJson = (r.headers.get("content-type") || "").includes("json");
    const data = r.ok || isJson ? (isJson ? await r.json().catch(() => ({})) : await r.text()) : {};
    if (!r.ok) { const e = new Error((data && data.error) || "error"); e.status = r.status; e.code = data && data.error; throw e; }
    return data;
  };
  /* run fn every `ms` while the tab is visible; never overlaps; returns stop() */
  U.poll = (fn, ms) => {
    let stop = false, busy = false, timer;
    const run = async () => { if (stop || busy || document.hidden) return; busy = true; try { await fn(); } catch { /* next tick retries */ } busy = false; };
    const onVis = () => { if (!document.hidden) run(); };
    document.addEventListener("visibilitychange", onVis);
    timer = setInterval(run, ms); run();
    return () => { stop = true; clearInterval(timer); document.removeEventListener("visibilitychange", onVis); };
  };

  /* ---------- toast + dialog ---------- */
  let toastT;
  U.toast = (msg) => {
    let el = U.$("#toast"); if (!el) { el = document.createElement("div"); el.id = "toast"; el.setAttribute("role", "status"); el.setAttribute("aria-live", "polite"); document.body.appendChild(el); }
    el.innerHTML = `<span>${U.esc(msg)}</span>`; el.classList.add("on"); clearTimeout(toastT); toastT = setTimeout(() => el.classList.remove("on"), 2600);
  };
  U.dialog = ({ title, body, footer }) => {
    let d = U.$("#dlg");
    if (!d) {
      d = document.createElement("dialog"); d.id = "dlg";
      d.innerHTML = `<div class="dlg-h"><h3 id="dlgT"></h3><button class="ibtn bare" id="dlgX" aria-label="Close">${ic("x")}</button></div><div class="dlg-b" id="dlgB"></div><div class="dlg-f" id="dlgF"></div>`;
      document.body.appendChild(d);
      U.$("#dlgX").onclick = () => d.close();
      d.addEventListener("click", (e) => { if (e.target === d) d.close(); });
    }
    U.$("#dlgT").textContent = title || ""; U.$("#dlgB").innerHTML = body || ""; const f = U.$("#dlgF"); f.innerHTML = footer || ""; f.hidden = !footer;
    if (!d.open) d.showModal();
    return d;
  };
  U.closeDialog = () => { const d = U.$("#dlg"); if (d && d.open) d.close(); };
  U.confirm = (message, okLabel, cancelLabel, danger) => new Promise((res) => {
    const d = U.dialog({ title: message, body: "", footer: `<button class="btn ghost" id="cNo">${U.esc(cancelLabel)}</button><button class="btn ${danger ? "danger" : ""}" id="cOk">${U.esc(okLabel)}</button>` });
    U.$("#dlgB").hidden = true; let done = false;
    const end = (v) => { if (!done) { done = true; U.$("#dlgB").hidden = false; res(v); } };
    U.$("#cOk").onclick = () => { end(true); d.close(); }; U.$("#cNo").onclick = () => { end(false); d.close(); }; d.addEventListener("close", () => end(false), { once: true });
  });

  /* ---------- theme ---------- */
  U.theme = {
    pref() { return U.store.get("veero_theme", "light"); },
    apply() {
      const dark = U.theme.pref() === "dark" || (U.theme.pref() === "auto" && matchMedia("(prefers-color-scheme: dark)").matches);
      document.documentElement.dataset.theme = dark ? "dark" : "light";
      const m = U.$('meta[name="theme-color"]'); if (m) m.content = dark ? "#0a1a2f" : "#f4f7fa";
      const b = U.$("#themeBtn"); if (b) b.innerHTML = ic(dark ? "sun" : "moon");
    },
    toggle() { U.store.set("veero_theme", document.documentElement.dataset.theme === "dark" ? "light" : "dark"); U.theme.apply(); },
  };

  /* ---------- small components ---------- */
  U.kpi = ({ icon, tone, label, value, sub }) => `<div class="card kpi"><div class="k-h"><span class="k-i ${tone || ""}">${ic(icon)}</span><span>${U.esc(label)}</span></div><div class="k-v num">${value}</div>${sub ? `<div class="k-s">${sub}</div>` : ""}</div>`;
  U.chip = (text, tone) => `<span class="chip ${tone || ""}">${U.esc(text)}</span>`;
  U.empty = (msg, icon) => `<div class="empty">${ic(icon || "info")}<span>${U.esc(msg)}</span></div>`;
  U.hbar = (label, value, max, text, tone) => `<div class="hbar"><div class="t"><span>${label}</span><b class="num">${text}</b></div><span class="meter"><i class="${tone || ""}" style="width:${max > 0 ? U.clamp(value / max * 100, 2, 100) : 0}%"></i></span></div>`;
  U.ring = (pct, label) => { const c = pct >= 80 ? "var(--ok)" : pct >= 55 ? "var(--orange)" : "var(--bad)"; return `<div class="ring" style="--p:${U.clamp(pct || 0, 0, 100)};--c:${c}"><b>${label == null ? (pct == null ? "–" : pct) : label}</b></div>`; };
  U.domainChip = (d) => `<span class="chip ${d}">${U.esc(HSE.domainLabel(d, U.lang))}</span>`;
  U.stateChip = (st, labels) => `<span class="chip ${st === "expired" ? "bad" : st === "soon" ? "warn" : "ok"}">${U.esc(labels[st])}</span>`;
  U.daysText = (d, L) => (d < 0 ? L.ago.replace("{n}", -d) : d === 0 ? L.today : L.in.replace("{n}", d));
  /* one open risk: icon, label, zone, camera, timer, acknowledged flag */
  U.riskRow = (r, L) => `<div class="risk ${r.level === "critical" ? "critical" : ""}"><span class="ri">${riskIc(r.type)}</span><div><b>${U.esc(HSE.riskLabel(r.type, U.lang))}</b><small>${U.esc(r.zone || "")}${r.camera ? " · " + U.esc(r.camera) : ""}${r.detail ? " · " + U.esc(r.detail) : ""}</small></div><div class="tm"><span style="color:${r.level === "critical" ? "var(--bad)" : "var(--warn)"}">${U.mm(r.seconds)}</span>${r.ack ? `<br><span class="chip ok">${ic("check", "sm")} ${U.esc(L.ack)}</span>` : r.level === "critical" ? `<br><span class="chip bad">${U.esc(L.critical)}</span>` : ""}</div></div>`;
  U.zoneCards = (state, L) => (state.zones || []).map((z) => { const n = (state.risks || []).filter((r) => r.zone === z.name).length, risk = z.state === "risk", c = risk ? (z.level === "critical" ? "var(--bad)" : "var(--orange)") : "var(--ok)"; return `<div class="zone" style="--c:${c}"><b>${U.esc(z.name)}</b><small>${z.domain ? U.esc(HSE.domainLabel(z.domain, U.lang)) : ""}</small><em style="color:${c}">${risk ? L.risks.replace("{n}", n) : L.ok}</em></div>`; }).join("");
  U.floorPlan = (state) => {
    const zs = (state.zones || []).filter((z) => z.polygon && z.center); if (!zs.length) return "";
    const body = zs.map((z) => { const c = z.state === "risk" ? (z.level === "critical" ? "var(--bad)" : "var(--orange)") : "var(--ok)"; return `<polygon points="${z.polygon.map((p) => p[0] * 100 + "," + p[1] * 62).join(" ")}" fill="${c}" fill-opacity="${z.state === "risk" ? .28 : .12}" stroke="${c}" stroke-width=".5"/><text x="${z.center[0] * 100}" y="${z.center[1] * 62}" font-size="2.6" text-anchor="middle" dominant-baseline="middle" fill="currentColor">${U.esc(z.name)}</text>`; }).join("");
    return `<svg class="plan" viewBox="0 0 100 62" preserveAspectRatio="xMidYMid meet" role="img">${body}</svg>`;
  };
  U.download = (name, text, type) => { const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([text], { type: type || "text/plain;charset=utf-8" })); a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000); };
  U.csv = (rows) => "﻿" + rows.map((r) => r.map((v) => `"${String(v == null ? "" : v).replace(/"/g, '""')}"`).join(",")).join("\n");

  /* ---------- DOM update without flicker (used by polled screens) ---------- */
  function morph(a, b) {
    const A = [...a.childNodes], B = [...b.childNodes];
    B.forEach((nb, i) => {
      const na = A[i];
      if (!na) { a.appendChild(nb.cloneNode(true)); return; }
      if (na.nodeType !== nb.nodeType || na.nodeName !== nb.nodeName) { a.replaceChild(nb.cloneNode(true), na); return; }
      if (nb.nodeType === 3) { if (na.nodeValue !== nb.nodeValue) na.nodeValue = nb.nodeValue; return; }
      [...na.attributes].forEach((x) => { if (!nb.hasAttribute(x.name)) na.removeAttribute(x.name); });
      [...nb.attributes].forEach((x) => { if (na.getAttribute(x.name) !== x.value) na.setAttribute(x.name, x.value); });
      morph(na, nb);
    });
    while (a.childNodes.length > B.length) a.removeChild(a.lastChild);
  }
  const lastHtml = new WeakMap();
  U.paint = (el, html) => {
    if (lastHtml.get(el) === html) return false;
    const first = !lastHtml.has(el); lastHtml.set(el, html);
    if (first) { el.innerHTML = html; return true; }
    const t = document.createElement("div"); t.innerHTML = html; morph(el, t); return true;
  };
  U.fresh = (el) => lastHtml.delete(el);   // next paint replaces everything (after a route change)

  /* ---------- charts: real-pixel SVG, hover tooltip ---------- */
  const CH = {}; let chartRO = null;
  const niceMax = (v) => { if (v <= 0) return 4; const p = Math.pow(10, Math.floor(Math.log10(v / 4))), m = [1, 2, 2.5, 5, 10].find((k) => k * p * 4 >= v - 1e-9); return m * p * 4; };
  const fmtN = (n) => { const a = Math.abs(n); return a >= 10000 ? (n / 1000).toFixed(a >= 100000 ? 0 : 1).replace(/\.0$/, "") + "k" : Math.round(n).toLocaleString(U.locale()); };
  U.chartBox = (id, spec) => { CH[id] = spec; return `<div class="chart-box" data-ch="${id}" style="height:${spec.h || 220}px"></div>`; };
  function drawChart(el) {
    const sp = CH[el.dataset.ch]; if (!sp) return;
    const W = el.clientWidth, H = sp.h || 220; if (W < 60) return;
    const m = { l: 40, r: 10, t: 12, b: 26 }, pw = W - m.l - m.r, ph = H - m.t - m.b, vals = sp.values, n = vals.length, bar = sp.kind === "bar";
    const max = niceMax(Math.max(0, ...vals)), x = (i) => m.l + (bar ? (i + .5) * pw / n : (n === 1 ? pw / 2 : i * pw / (n - 1))), y = (v) => m.t + ph - v / max * ph, col = sp.color || "var(--acc)", gid = "g" + el.dataset.ch;
    let grid = ""; for (let k = 0; k <= 4; k++) { const v = max / 4 * k, yy = Math.round(y(v)) + .5; grid += `<line class="gl" x1="${m.l}" x2="${W - m.r}" y1="${yy}" y2="${yy}"/><text class="yt" x="${m.l - 8}" y="${yy + 4}" text-anchor="end">${fmtN(v)}</text>`; }
    const step = Math.max(1, Math.ceil(n / Math.max(2, Math.floor(pw / 70)))); let xl = "";
    for (let i = n - 1; i >= 0; i -= step) xl += `<text class="xt" x="${x(i)}" y="${H - 7}" text-anchor="${!bar && i === 0 ? "start" : !bar && i === n - 1 ? "end" : "middle"}">${U.esc(sp.labels[i])}</text>`;
    let marks = "";
    if (bar) {
      const bw = Math.max(1.5, Math.min(22, pw / n * .62));
      marks = vals.map((v, i) => { if (v <= 0) return ""; const x0 = x(i) - bw / 2, x1 = x0 + bw, yt = y(v), yb = m.t + ph, r = Math.min(4, bw / 2, yb - yt); return `<path class="bar" data-i="${i}" fill="${col}" d="M${x0},${yb} V${yt + r} Q${x0},${yt} ${x0 + r},${yt} H${x1 - r} Q${x1},${yt} ${x1},${yt + r} V${yb} Z"/>`; }).join("");
    } else {
      const pts = vals.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`);
      marks = `<defs><linearGradient id="${gid}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" style="stop-color:${col};stop-opacity:.26"/><stop offset="1" style="stop-color:${col};stop-opacity:0"/></linearGradient></defs><path d="M${x(0).toFixed(1)},${m.t + ph} L${pts.join(" L")} L${x(n - 1).toFixed(1)},${m.t + ph} Z" fill="url(#${gid})"/><polyline class="ln" stroke="${col}" points="${pts.join(" ")}"/><g class="xh-g" hidden><line class="xh" y1="${m.t}" y2="${m.t + ph}"/><circle r="4.5" fill="${col}" stroke="var(--surface)" stroke-width="2"/></g>`;
    }
    el.innerHTML = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="${U.esc(sp.name || "")}">${grid}${xl}${marks}</svg><div class="ctip" hidden></div>`;
    const svg = el.firstChild, tip = el.lastChild, xg = svg.querySelector(".xh-g");
    const show = (ev) => {
      const px = ev.clientX - el.getBoundingClientRect().left; let i = bar ? Math.floor((px - m.l) / (pw / n)) : Math.round((px - m.l) / (pw / Math.max(1, n - 1))); i = U.clamp(i, 0, n - 1);
      tip.hidden = false; tip.innerHTML = `<b>${U.esc(sp.labels[i])}</b><span>${fmtN(vals[i])}</span>`;
      tip.style.left = U.clamp(x(i) - tip.offsetWidth / 2, 0, W - tip.offsetWidth) + "px"; tip.style.top = Math.max(0, y(vals[i]) - tip.offsetHeight - 12) + "px";
      if (xg) { xg.hidden = false; const l = xg.querySelector("line"); l.setAttribute("x1", x(i)); l.setAttribute("x2", x(i)); const c = xg.querySelector("circle"); c.setAttribute("cx", x(i)); c.setAttribute("cy", y(vals[i])); }
      if (bar) { el.classList.add("hov"); svg.querySelectorAll(".bar").forEach((b) => b.classList.toggle("hv", +b.dataset.i === i)); }
    };
    const hide = () => { tip.hidden = true; if (xg) xg.hidden = true; el.classList.remove("hov"); };
    el.onpointermove = show; el.onpointerdown = show; el.onpointerleave = hide; el.onpointercancel = hide;
  }
  U.drawCharts = () => {
    if (chartRO) chartRO.disconnect();
    const boxes = U.$$("[data-ch]");
    if (typeof ResizeObserver === "undefined") { boxes.forEach(drawChart); return; }
    chartRO = new ResizeObserver((es) => es.forEach((e) => drawChart(e.target))); boxes.forEach((b) => chartRO.observe(b));
  };
  U.donut = (parts, center, sub) => {
    const tot = parts.reduce((a, p) => a + p.v, 0) || 1, R = 52, C = 2 * Math.PI * R, live = parts.filter((p) => p.v > 0), gap = live.length > 1 ? 3 : 0; let off = 0;
    const segs = live.map((p) => { const len = p.v / tot * C, d = Math.max(0, len - gap), e = `<circle cx="70" cy="70" r="${R}" fill="none" stroke="${p.color}" stroke-width="14" stroke-dasharray="${d} ${C - d}" stroke-dashoffset="${-off}" transform="rotate(-90 70 70)"><title>${U.esc(p.label)}: ${p.v}</title></circle>`; off += len; return e; }).join("");
    return `<svg class="ring-svg" viewBox="0 0 140 140" width="140" height="140" role="img"><circle cx="70" cy="70" r="${R}" fill="none" stroke="var(--surface-2)" stroke-width="14"/>${segs}<text class="rn" x="70" y="68" text-anchor="middle">${U.esc(center)}</text><text class="rs" x="70" y="87" text-anchor="middle">${U.esc(sub || "")}</text></svg>`;
  };

  /* ---------- app shell ----------
     cfg: { brand, sub, nav:[{g?, items:[{k, label, icon, href, badge?(), warn?()}]}], mobile:[k...], who:{name, role}, onLogout, langs?:[[code,label]], onLang?(code), extras?: html for the top bar }
     returns { view, setTitle(title, sub), refreshNav(activeKey), open(bool) } */
  U.shell = (cfg) => {
    document.body.innerHTML = `<div class="shell"><aside class="side" id="side"><div class="side-head"><img src="/static/emblem.png" alt="" onerror="this.remove()"><div><b id="brandName"></b><small id="brandSub"></small></div></div><nav class="nav" id="nav" aria-label="Navigation"></nav><div class="side-foot"><div class="who"><span class="avatar" id="whoAv"></span><div><b id="whoName"></b><span id="whoRole"></span></div></div><button class="btn ghost sm block" id="logoutBtn">${ic("logout", "sm")}<span id="logoutL"></span></button></div></aside><div class="scrim" id="scrim"></div><div class="main"><header class="top"><div class="top-in"><button class="ibtn burger" id="burger" aria-label="Menu">${ic("menu")}</button><div class="crumb"><b id="crumbT"></b><span id="crumbS"></span></div><span class="sp"></span><span id="topExtras" class="row" style="gap:8px;flex-wrap:nowrap"></span><div class="menu-wrap" id="langWrap" hidden><button class="ibtn" id="langBtn" aria-label="Language">${ic("globe")}</button><div class="menu" id="langMenu" hidden></div></div><button class="ibtn" id="themeBtn" aria-label="Theme"></button></div></header><main class="view" id="view"></main></div></div><nav class="mobnav" id="mobnav" aria-label="Navigation"></nav>`;
    const $ = U.$, side = $("#side"), scrim = $("#scrim");
    const open = (on) => { side.classList.toggle("on", on); scrim.classList.toggle("on", on); };
    $("#burger").onclick = () => open(!side.classList.contains("on")); scrim.onclick = () => open(false);
    $("#themeBtn").onclick = U.theme.toggle; U.theme.apply();
    $("#logoutBtn").onclick = () => cfg.onLogout && cfg.onLogout();
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") { open(false); $("#langMenu").hidden = true; } });
    document.addEventListener("click", (e) => { if (!e.target.closest("#langWrap")) $("#langMenu").hidden = true; });
    $("#langBtn").onclick = (e) => { e.stopPropagation(); $("#langMenu").hidden = !$("#langMenu").hidden; };
    const all = () => cfg.nav.flatMap((g) => g.items);
    let active = null;
    const api = {
      view: $("#view"),
      setTitle(title, sub) { $("#crumbT").textContent = title; $("#crumbS").textContent = sub || ""; document.title = title + " · " + (window.BRAND ? BRAND.name : "Veero"); },
      refreshNav(key) {
        if (key !== undefined) active = key;
        $("#brandName").textContent = cfg.brand(); $("#brandSub").textContent = cfg.sub();
        $("#nav").innerHTML = cfg.nav.map((g) => (g.g ? `<div class="nav-g">${U.esc(g.g)}</div>` : "") + g.items.map((it) => { const b = it.badge ? it.badge() : 0; return `<a href="${it.href}" class="${it.k === active ? "on" : ""}" ${it.k === active ? 'aria-current="page"' : ""}>${ic(it.icon)}<span>${U.esc(it.label)}</span>${b ? `<span class="cnt ${it.warn && it.warn() ? "warn" : ""}">${b}</span>` : ""}</a>`; }).join("")).join("");
        const items = all(), mob = cfg.mobile.map((k) => items.find((i) => i.k === k)).filter(Boolean), more = items.length > mob.length;
        const moreOn = more && !mob.some((i) => i.k === active);
        $("#mobnav").innerHTML = mob.map((it) => { const b = it.badge ? it.badge() : 0; return `<a href="${it.href}" class="${it.k === active ? "on" : ""}">${ic(it.icon)}<span class="l">${U.esc(it.short || it.label)}</span>${b && it.warn && it.warn() ? `<span class="bn">${b}</span>` : ""}</a>`; }).join("") + (more ? `<button id="moreBtn" class="${moreOn ? "on" : ""}">${ic("more")}<span class="l">${U.esc(cfg.moreLabel || "")}</span></button>` : "");
        const mb = $("#moreBtn"); if (mb) mb.onclick = () => open(true);
        $("#nav").querySelectorAll("a").forEach((a) => a.addEventListener("click", () => open(false)));
        const w = cfg.who(); $("#whoName").textContent = w.name; $("#whoRole").textContent = w.role; $("#whoAv").textContent = String(w.name || "?").trim().split(/\s+/).slice(0, 2).map((x) => x[0]).join("").toUpperCase(); $("#logoutL").textContent = cfg.logoutLabel();
      },
      buildLangs() {
        if (!cfg.langs) return; $("#langWrap").hidden = false;
        $("#langMenu").innerHTML = `<div class="menu-h">${U.esc(cfg.langTitle ? cfg.langTitle() : "")}</div>` + cfg.langs.map(([c, l]) => `<button data-l="${c}" class="${c === U.lang ? "on" : ""}">${U.esc(l)}</button>`).join("");
        U.$$("#langMenu button").forEach((b) => b.onclick = (e) => { e.stopPropagation(); $("#langMenu").hidden = true; cfg.onLang(b.dataset.l); });
      },
      open,
      extras(html) { $("#topExtras").innerHTML = html; },
    };
    return api;
  };

  window.U = U;
})();
