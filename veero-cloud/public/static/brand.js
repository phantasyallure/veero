/* Platform name: one source of truth (platform owner > Settings > Platform name, stored in the database).
   Elements marked data-brand show the saved name. window.BRAND.name is the current name; "brand" fires when it is known. */
(function () {
  const KEY = "veero_brand";
  let name = "Veero"; try { name = localStorage.getItem(KEY) || name; } catch { /* storage blocked */ }
  const B = window.BRAND = { name };
  const apply = () => { document.querySelectorAll("[data-brand]").forEach((e) => { e.textContent = B.name; }); };
  document.addEventListener("DOMContentLoaded", apply);
  fetch("/api?op=brand").then((r) => (r.ok ? r.json() : null)).then((j) => {
    if (!j || !j.name) return;
    B.name = j.name; try { localStorage.setItem(KEY, j.name); } catch { /* ignore */ }
    apply(); window.dispatchEvent(new CustomEvent("brand", { detail: j.name }));
  }).catch(() => {});
})();
