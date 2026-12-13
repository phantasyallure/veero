# Veero Solutions — HSE & Quality control by camera

Cameras detect **HSE risks** (fire, smoke, missing PPE, falls, spills, blocked exits, restricted zones…) and **quality issues**
(dirt or foreign objects near food/product, missing hygiene gear, pests, cold-chain breaks…). The right manager is alerted, the
administration sees both domains in one dashboard, and a manual **register** tracks everything that expires (extinguishers, lots,
calibrations, certificates) with alerts before the date.

Stack: static pages + one API function on **Cloudflare Workers** (`worker.js`, see `docs/CLOUDFLARE.md`) or **Vercel** (`api/index.js`), data in **Supabase**, optional AI (Gemini).

## Who uses what
| Who | Where | What they see |
|---|---|---|
| Platform owner | `/admin` (access code, not linked from the public pages) | All sites: live risks, register, reports, analytics, subscriptions, system status, AI assistant, settings (name, public pricing) |
| Site administration | home page sign-in: e-mail + password, opens `/app` | Their site, both domains: risks, register, reports, the two managers, pairing code |
| HSE and quality managers (1 each per site) | **separate employee mobile app** (ID + PIN) | Their own domain only; acknowledge risks. No web interface: the cloud only provides the API, see `docs/INTEGRATION.md` |
| Camera software (`veero-software`) | `POST /api?op=d_push` | Detects risks on site and sends them here. See `docs/ENGINE_CONTRACT.md` |

## Set up
1. **Database** (one of two). **Cloudflare D1**: create a D1 database, run `d1.sql` in its Console, put its ID in `wrangler.jsonc` (see `docs/CLOUDFLARE.md`). **Or Supabase** → SQL Editor → paste `supabase.sql` → Run (safe to re-run; it migrates an older `nj_*` database in place).
2. **Cloudflare** (recommended): `docs/CLOUDFLARE.md`. **Or Vercel**: import the project and add the variables of `.env.example`.
3. Open the site → **Créer un compte** → **Compte** shows the *site id* and *pairing code*.
4. **Responsables** → create the HSE and quality managers (each gets an ID and a one-time PIN for the mobile app).
5. Connect the engine with the id and code, or try without cameras: `node tools/simulate.js URL SITE-ID PAIRING-CODE`.

Local: `cp .env.example .env`, then `npm run dev`; or with no account at all, `npm run dev:d1` (SQLite) or `npm run dev:mock` and, in another terminal, `npm run seed` (demo sites; owner code `demo`). Tests: `npm test`.

## Registre (manual entry)
Equipment and checks with a deadline: extinguishers, fire hose reels, alarms, electrical checks, first-aid kits, PPE, lifting gear,
trainings (HSE) and lots / use-by dates, probe calibration, pest control, water tests, ISO / HACCP certificates (quality).
Each item has a *remind X days before* setting (default 30). Pick a type and the form suggests a date; **Renouveler** pushes the deadline by the
suggested interval after a check. Suggested intervals live in `public/static/hse.js` and are only defaults — adapt them to your
supplier, your standard (ISO 45001 / 14001 / 9001 / 22000, HACCP plan) and the local regulation (in Algeria, law 88-07 on hygiene, safety and occupational medicine).

## Reports and analytics
* **Daily / monthly report** (text, copy or print): detections by domain, critical, resolved, average and longest handling time, escalations,
  most frequent risk, most exposed zone, busiest day, deadlines of the register.
* **Analytics**: detections per day, HSE vs quality, risks by type, zones and hours, per site (platform admin) — computed from the real event history.

## Customising for a client
* Risk catalogue and register types: `public/static/hse.js` (labels in FR / EN / AR).
* Platform name and public pricing: `/admin` → *Réglages*. Subscription of a site: its page in `/admin` → *Sites*.
* Wording of each page: the pages are plain HTML (`public/*.html`); `/admin` strings are in the `D` object of `admin.html`; styling is in `public/static/ui.css`.

## Security notes
The Supabase secret key and the Gemini key stay on the server. Tables have row-level security on and no public policy.
The employee app (managers) can only read and acknowledge the risks of their own domain; the domain is read from the database, never from the request.
