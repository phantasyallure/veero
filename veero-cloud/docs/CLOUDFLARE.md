# Deploy Veero on Cloudflare (Workers + Supabase)

The site (HTML, images) is served by Cloudflare itself; only `/api` runs code (`worker.js`, which wraps the same `lib/core.js` as on Vercel).
Tested on Cloudflare's own runtime (`wrangler dev` / workerd): signup, both logins, managers, camera push + acknowledgements, register, reports, `/admin`.

## 0. Database: Cloudflare D1 (no Supabase needed)
1. Dashboard → **Storage & databases → D1 → Create** (any name, for example `veero-db`). Copy its **Database ID**.
2. Open the database → **Console** → paste the whole `d1.sql` → **Execute** (safe to run again). Or: `npx wrangler d1 execute veero-db --remote --file=d1.sql`.
3. In `wrangler.jsonc`, set `database_name` to your database's name and paste the ID in `database_id`. Commit and deploy.
4. Secrets needed: `ACCESS_CODE` and `SESSION_SECRET` only. The `SUPABASE_*` secrets are ignored while the `DB` binding exists.
Local test without an account: `npm run dev:d1` (SQLite file `.dev-d1.sqlite`).
`supabase.sql` stays for deployments that use Supabase instead; the API picks D1 when the `DB` binding exists.

## 1. Use the Workers **Paid** plan ($5 / month)
The free plan will not carry real use, for two reasons:
* **CPU: 10 ms per request on Free.** Checking a password (scrypt) costs about 30 ms of CPU, so logins and sign-ups would be cut. Paid allows 30 s.
* **Requests: 100,000 per day on Free.** One camera PC sends an update every 2 s = about 43,000 API requests per day, and every open dashboard refreshes every 3 s (about 29,000 per day per open tab).
  Static files (pages, images) are free and do not count; only `/api` does. Paid includes 10 million requests per month, then $0.30 per million.

## 2. Deploy (command line, 5 minutes)
Needs Node.js 20+ on your PC.
```bash
cd veero-cloud
npm install
npx wrangler login                 # opens the browser once
npx wrangler deploy                # prints  https://veero.<your-account>.workers.dev
```
Then add the secrets (each command asks you to paste the value). They are never stored in the project:
```bash
npx wrangler secret put ACCESS_CODE            # your owner password for /admin (long!)
npx wrangler secret put SESSION_SECRET         # any long random text; signs the login cookies
# Supabase only (not needed with D1):
npx wrangler secret put SUPABASE_URL           # https://xxxx.supabase.co
npx wrangler secret put SUPABASE_SERVICE_KEY   # the SECRET key (sb_secret_... / service_role), never the public one
npx wrangler secret put GEMINI_API_KEY         # optional (AI briefing and chat)
```
Open the address: the homepage appears. `/admin` is your owner login (it is not linked anywhere).
`TZ_NAME` (default `Africa/Algiers`, used for "today" and "this month" in reports) and `PLATFORM_NAME` are in `wrangler.jsonc` under `vars`.

### Or: connect a Git repository
Cloudflare dashboard → **Workers & Pages → Create → Import a repository**. Build command: empty. Deploy command: `npx wrangler deploy`.
If `veero-cloud` is a sub-folder of the repository, set it as the *root directory*. Add the secrets in **Settings → Variables and Secrets**.

## 3. Your own domain
Worker → **Settings → Domains & Routes → Add → Custom domain** (the domain must be on Cloudflare DNS). Use that address in the Windows app's `config.yaml`:
```yaml
platform_url: "https://app.yourdomain.com"
```

## 4. Protect the logins (recommended)
The built-in "5 attempts per minute" limiter lives in memory, and Cloudflare runs many short-lived copies of the Worker, so it is only a first line.
Add a rule in **Security → WAF → Rate limiting rules**: if *URI Path* equals `/api` and *URI Query String* contains `op=login` or `op=m_login` or `op=e_login` or `op=m_signup`,
then block for 10 minutes when more than 10 requests per minute come from the same IP.

## 5. Test locally
```bash
cp .dev.vars.example .dev.vars     # fill in the values
npm run cf:dev                     # http://localhost:8787
```

## Notes
* Vercel still works: `api/index.js` and `vercel.json` are kept. Pick one host per deployment.
* Cookies are `Secure` automatically on https.
* Nothing is stored on Cloudflare: all data is in Supabase.
