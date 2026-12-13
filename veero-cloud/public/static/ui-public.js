/* Public pages: turn <span data-ic="name" data-c="classes"> into inline SVG icons, apply brand name. */
(function () {
  const fill = () => document.querySelectorAll("[data-ic]").forEach((e) => {
    const n = e.dataset.ic, c = e.dataset.c || "";
    if (e.classList.contains("k-i")) e.innerHTML = IC.ic(n); else e.outerHTML = IC.ic(n, c);
  });
  fill();
  document.querySelectorAll("[data-brand]").forEach((e) => { e.textContent = BRAND.name; });
  window.addEventListener("brand", (ev) => document.querySelectorAll("[data-brand]").forEach((e) => { e.textContent = ev.detail; }));
})();
