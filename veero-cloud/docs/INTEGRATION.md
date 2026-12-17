# Integration: dashboard, employee app, backend

One backend (`/api?op=...`, `lib/core.js`) serves three clients. Business rules live only there.

| Client | Who | Credentials | Session | Operations |
|---|---|---|---|---|
| Dashboard `/admin` | platform owner | `ACCESS_CODE` | cookie `nsess` | `login logout overview state report managers assets asset_save asset_del analytics site_set brand_set pricing_set ask insights` |
| Dashboard `/app` | site administration | e-mail + password | cookie `msess` or `Authorization: Bearer` | `m_signup m_login m_logout m_me m_pair m_pair_reset m_state m_report m_report_text m_employees m_employee_add m_employee_edit m_employee_del m_assets m_asset_save m_asset_del` |
| Employee mobile app | HSE or quality manager (1 each per site) | employee ID + PIN | signed token (`token` in the `e_login` answer, sent as `Authorization: Bearer`, 30 days) | `e_login e_logout e_me e_state e_events e_ack e_device e_device_del` |
| Camera engine | `veero-software` | site id + pairing code in each body | none | `d_register d_push d_due` |
| Public | anyone | | | `brand pricing auth` |

Tokens are HMAC-signed with `SESSION_SECRET` and carry kind (`m` administration, `e` employee), account and site. A token of one kind is refused by the other's operations. Changing the secret signs everyone out.

## Employee app contract
* `e_login {id, pin}` → `{ok, token, expires_in, name, role: "hse"|"quality", site}`. Wrong ID/PIN → 401, repeated failures → 429.
* `e_state?since=<rev>` → `{unchanged: true, rev}` when nothing changed, else `{name, role, site, online, risks, due, rev}`: the risks **of the employee’s own domain** and the register deadlines of that domain. Poll every 3 to 5 s in the foreground.
* `e_events?after=<id>` → events (detected, resolved, ack) of the employee's domain after the cursor, oldest first, with `cursor`. A first call without `after` returns the cursor only. Use it for notifications and a history list.
* `e_ack {id}` (the risk id) → `{ok}`; `{ok, already: true}` when already acknowledged; 404 `gone` when the risk is closed or not in the employee's domain. Zone and type are read server-side.
* `e_device {token, platform}` / `e_device_del {token}` store or remove a push token (table `veero_devices`). Sending the push (FCM) is done by a relay that reads `veero_devices` and `e_events`; the API only stores tokens.

## Data flow
engine `d_push` (state, summary, events) → `veero_state` / `veero_events` → administration and owner dashboards and the employee app read the same rows. An acknowledgement made in the app is written as an `ack` event, shown on both dashboards, and returned to the engine in the next `d_push` answer (`acks`).

## Real-time path
Everything is poll-based and cheap: `rev` makes an unchanged poll a tiny answer. To add server push later, keep the same operations and add a relay that watches `veero_events`; clients need no change.

## Deploying changes
Run the new `supabase.sql` first (it migrates old tables), then deploy. Sessions of the previous version are invalidated.
