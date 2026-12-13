/* Landing page: sign-in / sign-up, pricing, installer link. */
(function () {
  const $ = (s) => document.querySelector(s), ic = IC.ic;
  function show(m) {
    $("#fl").hidden = m === "s"; $("#fs").hidden = m !== "s";
    const i = (m === "s" ? $("#fs") : $("#fl")).querySelector("input");
    if (i && matchMedia("(min-width:901px)").matches) i.focus();
  }
  $("#goS").onclick = () => { history.replaceState(null, "", "#signup"); show("s"); };
  $("#goL").onclick = () => { history.replaceState(null, "", location.pathname); show("l"); };
  const route = () => {
    if (location.hash === "#signup") { show("s"); $("#login").scrollIntoView({ behavior: "smooth", block: "center" }); }
    else if (location.hash === "#login") { show("l"); $("#login").scrollIntoView({ behavior: "smooth", block: "center" }); }
  };
  route(); addEventListener("hashchange", route);

  const MSG = { bad_login: "E-mail ou mot de passe incorrect.", email_taken: "Cet e-mail a déjà un compte.", weak: "Mot de passe : 8 caractères minimum.", invalid: "Vérifiez les champs.", busy: "Trop d’essais, patientez une minute.", not_configured: "Service pas encore configuré." };
  async function send(f, op, body) {
    const er = f.querySelector(".err"), b = f.querySelector("button:not([type=button])");
    er.textContent = ""; b.disabled = true;
    try {
      const r = await fetch("/api?op=" + op, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      if (r.ok) return (location.href = "/app");
      const j = await r.json().catch(() => ({}));
      er.textContent = MSG[j.error] || "Erreur, réessayez.";
    } catch { er.textContent = "Connexion impossible."; }
    b.disabled = false;
  }
  $("#fl").onsubmit = (e) => {
    e.preventDefault(); const f = e.target, id = f.elements.ident.value.trim();
    if (!id.includes("@")) { f.querySelector(".err").textContent = "Saisissez l’e-mail de l’administration. Les responsables se connectent dans l’application mobile."; return; }
    send(f, "m_login", { email: id, password: f.elements.secret.value });
  };
  $("#fs").onsubmit = (e) => { e.preventDefault(); send(e.target, "m_signup", Object.fromEntries(new FormData(e.target))); };

  /* pricing: only shown when the platform owner has configured plans */
  (async () => {
    const box = $("#plans"), sec = $("#tarifs"), bill = $("#bill"), bsv = $("#bsv");
    let D; try { const r = await fetch("/api?op=pricing", { cache: "no-store" }); if (!r.ok) return; D = await r.json(); } catch { return; }
    if (!D || !Array.isArray(D.plans) || !D.plans.length) return;
    const cur = D.currency || "DZD", nf = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 2 }), num = (n) => nf.format(n).replace(/ | /g, " ");
    const sav = (p) => (p.monthly > 0 && p.yearly > 0 ? Math.round(100 - p.yearly / (p.monthly * 12) * 100) : 0);
    const best = Math.max(0, ...D.plans.map(sav)); let mode = "m";
    const el = (t, c, x) => { const e = document.createElement(t); if (c) e.className = c; if (x != null) e.textContent = x; return e; };
    function draw() {
      box.textContent = "";
      D.plans.forEach((p) => {
        const c = el("div", "plan-c" + (p.featured ? " hot" : ""));
        if (p.featured) { const t = el("span", "tag"); t.innerHTML = ic("star", "sm"); t.append("Le plus populaire"); c.appendChild(t); }
        c.appendChild(el("h3", null, p.name)); c.appendChild(el("p", "d", p.desc || ""));
        let v = mode === "y" ? p.yearly : p.monthly, per = mode === "y" ? "/ an" : "/ mois";
        if (!(v > 0)) { const o = mode === "y" ? p.monthly : p.yearly; if (o > 0) { v = o; per = mode === "y" ? "/ mois" : "/ an"; } }
        const pr = el("div", "pr");
        if (v > 0) { pr.appendChild(el("b", null, num(v))); pr.appendChild(el("span", "cu", cur)); pr.appendChild(el("span", "pe", per)); } else pr.appendChild(el("b", null, "Sur devis"));
        c.appendChild(pr);
        const sv = el("div", "sv");
        if (mode === "y" && p.yearly > 0) { const s = sav(p); if (s > 0) sv.appendChild(el("em", null, "-" + s + " %")); sv.appendChild(document.createTextNode("soit " + num(Math.round(p.yearly / 12)) + " " + cur + " / mois")); }
        else if (mode === "m" && p.monthly > 0 && p.yearly > 0 && sav(p) > 0) sv.textContent = "Passez à l’annuel : -" + sav(p) + " %";
        c.appendChild(sv);
        const ul = el("ul"); (p.features || []).forEach((f) => { const li = el("li"); li.innerHTML = ic("check"); li.appendChild(el("span", null, f)); ul.appendChild(li); }); c.appendChild(ul);
        const a = el("a", "btn", "Commencer"); a.href = "#signup"; c.appendChild(a); box.appendChild(c);
      });
    }
    if (D.plans.some((p) => p.yearly > 0)) {
      bill.hidden = false; if (best > 0) { bsv.hidden = false; bsv.textContent = "-" + best + " %"; }
      bill.querySelectorAll("button").forEach((b) => b.onclick = () => { mode = b.dataset.b; bill.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b)); draw(); });
    }
    draw(); sec.hidden = false; if (location.hash === "#tarifs") sec.scrollIntoView();
  })();

  const D = window.VEERO_DOWNLOAD || {};
  if (D.url) { $("#dl").href = D.url; $("#telecharger").hidden = false; if (location.hash === "#telecharger") $("#telecharger").scrollIntoView(); }
})();
