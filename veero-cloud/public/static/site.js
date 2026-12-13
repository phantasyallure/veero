/* Public header and footer (landing, about, contact, privacy). Needs icons.js. */
(function () {
  const { ic } = window.IC, P = location.pathname.replace(/\/$/, "") || "/";
  const N = [["/", "Accueil"], ["/about", "À propos"], ["/contact", "Contact"], ["/privacy", "Confidentialité"]];
  const brand = `<a class="brand" href="/"><img src="/static/emblem.png" alt="" onerror="this.remove()"><b data-brand>Veero</b></a>`;
  const links = (cls) => N.map(([u, l]) => `<a href="${u}" class="${cls || ""}${P === u ? " on" : ""}"${P === u ? ' aria-current="page"' : ""}>${l}</a>`).join("");
  const h = document.getElementById("hdr"), f = document.getElementById("ftr");
  document.body.classList.add("pub");
  if (h) {
    h.outerHTML = `<header class="pub-hdr">${brand}<nav aria-label="Navigation">${links()}</nav><span class="sp"></span>
<a class="btn sm" href="/#login">Connexion</a><button class="ibtn pub-burger" id="pb" aria-label="Menu" aria-expanded="false" aria-controls="pp">${ic("menu")}</button></header>
<nav class="pub-panel" id="pp" hidden aria-label="Menu">${links()}<a href="/#signup">Créer un compte</a></nav>`;
    const pb = document.getElementById("pb"), pp = document.getElementById("pp");
    const set = (o) => { pp.hidden = !o; pb.setAttribute("aria-expanded", o); pb.innerHTML = ic(o ? "x" : "menu"); };
    pb.onclick = () => set(pp.hidden);
    pp.addEventListener("click", (e) => { if (e.target.closest("a")) set(false); });
    addEventListener("keydown", (e) => { if (e.key === "Escape") set(false); });
  }
  if (f) {
    f.outerHTML = `<footer class="ft"><div class="ft-in"><div class="ft-brand">${brand}<p>Surveillance HSE et qualité par caméras : industrie, agroalimentaire, logistique, chantiers.</p><a class="ft-mail" href="mailto:support@veero.com">support@veero.com</a></div>
<nav class="ft-col" aria-label="Plateforme"><h3>Plateforme</h3><a href="/">Accueil</a><a href="/#signup">Créer un compte</a><a href="/#tarifs">Tarifs</a></nav>
<nav class="ft-col" aria-label="Société"><h3>Société</h3><a href="/about">À propos</a><a href="/contact">Contact</a></nav>
<nav class="ft-col" aria-label="Légal"><h3>Légal</h3><a href="/privacy">Confidentialité</a></nav></div>
<div class="ft-bar"><span>© ${new Date().getFullYear()} <span data-brand>Veero</span></span><span>Visages floutés · aucune donnée vendue</span></div></footer>`;
  }
  if (window.BRAND) document.querySelectorAll("[data-brand]").forEach((e) => { e.textContent = BRAND.name; });
})();
