-- Veero Solutions (HSE & Quality) - Cloudflare D1 schema (SQLite).
-- Cloudflare dashboard -> Storage & databases -> D1 -> your database -> Console -> paste this file -> Execute.
-- Or:  npx wrangler d1 execute veero-db --remote --file=d1.sql
-- Safe to run again (only creates what is missing). Dates are ISO-8601 text, JSON is text.

CREATE TABLE IF NOT EXISTS veero_sites (
  id         TEXT PRIMARY KEY,
  name       TEXT NOT NULL,
  pair_ver   INTEGER NOT NULL DEFAULT 1,
  plan       TEXT NOT NULL DEFAULT '',
  plan_end   TEXT,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE IF NOT EXISTS veero_state (
  site_id    TEXT PRIMARY KEY REFERENCES veero_sites(id) ON DELETE CASCADE,
  state      TEXT NOT NULL,
  summary    TEXT NOT NULL,
  updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE IF NOT EXISTS veero_events (
  id        INTEGER PRIMARY KEY AUTOINCREMENT,
  site_id   TEXT NOT NULL REFERENCES veero_sites(id) ON DELETE CASCADE,
  ts        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  type      TEXT NOT NULL,
  domain    TEXT,
  risk_type TEXT,
  level     TEXT,
  ref       TEXT,
  zone      TEXT,
  responder TEXT,
  seconds   REAL,
  notify    TEXT
);
CREATE INDEX IF NOT EXISTS veero_events_site_ts ON veero_events (site_id, ts);
CREATE INDEX IF NOT EXISTS veero_events_ack     ON veero_events (site_id, type, ts);
CREATE INDEX IF NOT EXISTS veero_events_feed    ON veero_events (site_id, domain, id);

CREATE TABLE IF NOT EXISTS veero_accounts (
  id            TEXT PRIMARY KEY,
  site_id       TEXT NOT NULL REFERENCES veero_sites(id) ON DELETE CASCADE,
  business_name TEXT NOT NULL,
  business_type TEXT NOT NULL DEFAULT 'industry',
  city          TEXT,
  manager_name  TEXT NOT NULL,
  email         TEXT NOT NULL UNIQUE,
  pass_salt     TEXT NOT NULL,
  pass_hash     TEXT NOT NULL,
  created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE IF NOT EXISTS veero_employees (
  id         TEXT PRIMARY KEY,
  site_id    TEXT NOT NULL REFERENCES veero_sites(id) ON DELETE CASCADE,
  emp_code   TEXT NOT NULL UNIQUE,
  name       TEXT NOT NULL,
  role       TEXT NOT NULL DEFAULT 'hse' CHECK (role IN ('hse','quality')),
  active     INTEGER NOT NULL DEFAULT 1,
  pin_salt   TEXT,
  pin_hash   TEXT,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX IF NOT EXISTS veero_employees_site ON veero_employees (site_id);

CREATE TABLE IF NOT EXISTS veero_devices (
  id          TEXT PRIMARY KEY,
  token       TEXT NOT NULL UNIQUE,
  employee_id TEXT NOT NULL REFERENCES veero_employees(id) ON DELETE CASCADE,
  site_id     TEXT NOT NULL REFERENCES veero_sites(id) ON DELETE CASCADE,
  domain      TEXT NOT NULL,
  platform    TEXT NOT NULL DEFAULT 'android',
  lang        TEXT,
  app_version TEXT,
  last_seen   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX IF NOT EXISTS veero_devices_site_domain ON veero_devices (site_id, domain);

CREATE TABLE IF NOT EXISTS veero_assets (
  id          TEXT PRIMARY KEY,
  site_id     TEXT NOT NULL REFERENCES veero_sites(id) ON DELETE CASCADE,
  domain      TEXT NOT NULL CHECK (domain IN ('hse','quality')),
  category    TEXT NOT NULL DEFAULT 'other',
  name        TEXT NOT NULL,
  location    TEXT NOT NULL DEFAULT '',
  ref         TEXT NOT NULL DEFAULT '',
  expires_on  TEXT NOT NULL,
  last_check  TEXT,
  remind_days INTEGER NOT NULL DEFAULT 30,
  notes       TEXT NOT NULL DEFAULT '',
  created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX IF NOT EXISTS veero_assets_site_exp ON veero_assets (site_id, expires_on);

CREATE TABLE IF NOT EXISTS veero_settings (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
