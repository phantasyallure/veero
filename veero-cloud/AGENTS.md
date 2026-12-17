# Veero Solutions: project briefing (read first)

Camera-based **HSE (hygiene, safety, environment) + quality** monitoring cloud. Static pages + one API, Supabase for data. No framework, no build step.

## Layout
- `lib/core.js`: the whole API (`createHandler`). Pure helpers live in `lib/register.js`, `lib/settings.js`, `lib/analytics.js`, `lib/ai.js` and are unit-tested.
- Hosts: `worker.js` + `wrangler.jsonc` (Cloudflare) or `api/index.js` + `vercel.json` (Vercel). Both call `lib/core.js`. `dev-server.js` is the local host (`npm run dev`, or `npm run dev:mock` with an in-memory Supabase, then `npm run seed`).
- `public/`: `index` (landing + sign-in), `app` (site administration), `admin` (platform owner), `about`, `contact`, `privacy`.
- `public/static/`: `ui.css` (design system), `ui.js` (shared UI kit `window.U`), `icons.js` (SVG icons `window.IC`, the only icon source, no emojis), `hse.js` (single source of risk and register types, fr/en/ar), `brand.js`, `site.js` (public header/footer).
- Database: `lib/core.js` speaks a small PostgREST subset. Supabase answers it natively (`supabase.sql`, also migrates old `nj_*` tables); Cloudflare D1 answers it through `lib/d1.js` (`d1.sql`, used when the `DB` binding exists). Keep new queries inside that subset (see the header of `lib/d1.js`) and add them to `test/d1.test.js`.
- `docs/INTEGRATION.md`: roles, endpoints, employee-app contract. `docs/ENGINE_CONTRACT.md`: what the camera engine pushes.

## Domain rules
- Vocabulary: **site**, **zone**, **responder**, **employee**. Two domains only: `hse`, `quality`; exactly one employee (manager) per domain per site.
- There is **no employee web interface**: employees use the separate mobile app through the `e_*` operations.
- A manager only gets risks of his own domain; the domain comes from the database, never from the request.
- Register (`veero_assets`): items with `expires_on`; state expired / soon / ok is computed in the site timezone (`TZ_NAME`).

## Conventions
- `npm test` must stay green. Add or change an API op: add a test in `test/core.test.js` (fake `fetch`).
- Never put the Supabase secret key or any key in a page. Validate every id (`idOk`) and `encodeURIComponent` PostgREST filters.
- New risk or register type: edit `hse.js` only (all three languages).
- UI: use the classes of `ui.css` and the helpers of `ui.js`; icons only from `icons.js`. `admin.html` strings are the `D` object (fr, en, ar); `app.html` is French.
- Keep texts short; readers are managers on phones.
