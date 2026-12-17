-- Veero Solutions (HSE & Quality) - Supabase schema.
-- Supabase dashboard -> SQL Editor -> New query -> paste this whole file -> Run.
-- Safe to run again, and safe on a database created by an earlier version: old tables (nj_*) and columns
-- are renamed in place with their data (step 0), then every statement only adds what is missing.
--
--   veero_sites      one row per client site (plant, warehouse, work site...)
--   veero_state      latest snapshot of each site, overwritten every ~2 s by the camera engine
--   veero_events     history: detected / resolved / escalated / ack  (reports, analytics, employee alert feed)
--   veero_accounts   site administration login (e-mail + password)
--   veero_employees  the HSE manager and the quality manager of a site (ID + PIN), used by the employee app
--   veero_devices    push-notification tokens of the employees' phones
--   veero_assets     manual register: equipment, lots, calibrations, certificates with an expiry date
--   veero_settings   platform name and public pricing

-- 0. upgrade an existing database ------------------------------------------------------------------------
do $$
declare t text; pairs text[][] := array[
  ['nj_restaurants','veero_sites'], ['nj_state','veero_state'], ['nj_events','veero_events'],
  ['nj_accounts','veero_accounts'], ['nj_employees','veero_employees'], ['nj_assets','veero_assets'], ['nj_settings','veero_settings']];
begin
  for i in 1 .. array_length(pairs, 1) loop
    if to_regclass('public.' || pairs[i][1]) is not null and to_regclass('public.' || pairs[i][2]) is null then
      execute format('alter table public.%I rename to %I', pairs[i][1], pairs[i][2]);
    end if;
  end loop;
  foreach t in array array['veero_state','veero_events','veero_accounts','veero_employees','veero_assets'] loop
    if exists (select 1 from information_schema.columns where table_schema='public' and table_name=t and column_name='restaurant_id') then
      execute format('alter table public.%I rename column restaurant_id to site_id', t);
    end if;
  end loop;
  if exists (select 1 from information_schema.columns where table_schema='public' and table_name='veero_events' and column_name='table_name') then
    alter table public.veero_events rename column table_name to zone;
  end if;
  if exists (select 1 from information_schema.columns where table_schema='public' and table_name='veero_events' and column_name='staff') then
    alter table public.veero_events rename column staff to responder;
  end if;
end $$;
drop index if exists nj_events_rest_ts;
drop index if exists nj_events_ack;
drop index if exists nj_employees_rest;
drop index if exists nj_assets_rest_exp;
drop trigger if exists nj_state_touch on veero_state;
drop function if exists nj_touch();

-- 1. tables ----------------------------------------------------------------------------------------------
create table if not exists veero_sites (
  id          text primary key,
  name        text not null,
  pair_ver    int  not null default 1,          -- bump = the old pairing code stops working
  plan        text not null default '',         -- subscription plan name (set by the platform owner)
  plan_end    date,                             -- end of the current subscription period
  created_at  timestamptz not null default now()
);
alter table veero_sites add column if not exists pair_ver int not null default 1;
alter table veero_sites add column if not exists plan text not null default '';
alter table veero_sites add column if not exists plan_end date;

create table if not exists veero_state (
  site_id    text primary key references veero_sites(id) on delete cascade,
  state      jsonb not null,                    -- full snapshot: zones, open risks, kpi, recent events
  summary    jsonb not null,                    -- small card for the home screen
  updated_at timestamptz not null default now()
);

create table if not exists veero_events (
  id         bigserial primary key,             -- also the cursor of the employee alert feed (e_events)
  site_id    text not null references veero_sites(id) on delete cascade,
  ts         timestamptz not null default now(),
  type       text not null,                     -- detected | resolved | escalated | ack
  domain     text,                              -- hse | quality
  risk_type  text,                              -- key of the catalogue in public/static/hse.js
  level      text,                              -- warn | critical
  ref        text,                              -- id of the risk (links detected / resolved / ack)
  zone       text,                              -- zone name
  responder  text,                              -- who handled it (resolved / ack)
  seconds    real,                              -- handling time for "resolved", waiting time for "escalated"
  notify     text                               -- who was alerted: hse | quality | admin
);
alter table veero_events add column if not exists domain text;
alter table veero_events add column if not exists risk_type text;
alter table veero_events add column if not exists level text;
alter table veero_events add column if not exists ref text;
alter table veero_events add column if not exists zone text;
alter table veero_events add column if not exists responder text;
create index if not exists veero_events_site_ts  on veero_events (site_id, ts desc);
create index if not exists veero_events_ack      on veero_events (site_id, type, ts desc);
create index if not exists veero_events_feed     on veero_events (site_id, domain, id);

create table if not exists veero_accounts (
  id            uuid primary key default gen_random_uuid(),
  site_id       text not null references veero_sites(id) on delete cascade,
  business_name text not null,
  business_type text not null default 'industry',   -- industry | food | logistics | construction | other
  city          text,
  manager_name  text not null,
  email         text not null unique,
  pass_salt     text not null,
  pass_hash     text not null,
  created_at    timestamptz not null default now()
);
alter table veero_accounts drop constraint if exists nj_accounts_business_type_check;
alter table veero_accounts drop constraint if exists veero_accounts_business_type_check;

create table if not exists veero_employees (
  id         uuid primary key default gen_random_uuid(),
  site_id    text not null references veero_sites(id) on delete cascade,
  emp_code   text not null unique,
  name       text not null,
  role       text not null default 'hse',       -- hse | quality (one employee per role and site)
  active     boolean not null default true,
  pin_salt   text,
  pin_hash   text,
  created_at timestamptz not null default now()
);
alter table veero_employees drop constraint if exists nj_employees_role_check;
alter table veero_employees drop constraint if exists veero_employees_role_check;
create index if not exists veero_employees_site on veero_employees (site_id);
-- accounts left over from an older product (other roles) cannot log in any more: remove them
delete from veero_employees where role not in ('hse','quality');
alter table veero_employees drop constraint if exists veero_employees_role_valid;
alter table veero_employees add constraint veero_employees_role_valid check (role in ('hse','quality'));

create table if not exists veero_devices (
  id          uuid primary key default gen_random_uuid(),
  token       text not null unique,             -- FCM / APNs / Expo token
  employee_id uuid not null references veero_employees(id) on delete cascade,
  site_id     text not null references veero_sites(id) on delete cascade,
  domain      text not null,
  platform    text not null default 'android',
  lang        text,
  app_version text,
  last_seen   timestamptz not null default now(),
  created_at  timestamptz not null default now()
);
create index if not exists veero_devices_site_domain on veero_devices (site_id, domain);

create table if not exists veero_assets (
  id         uuid primary key default gen_random_uuid(),
  site_id    text not null references veero_sites(id) on delete cascade,
  domain     text not null check (domain in ('hse','quality')),
  category   text not null default 'other',     -- extinguisher, probe, food_lot, certificate ... (public/static/hse.js)
  name       text not null,
  location   text not null default '',
  ref        text not null default '',          -- serial number or lot number
  expires_on date not null,                     -- next check / expiry / end of validity
  last_check date,
  remind_days int not null default 30,          -- alert starts this many days before expires_on
  notes      text not null default '',
  created_at timestamptz not null default now()
);
create index if not exists veero_assets_site_exp on veero_assets (site_id, expires_on);

create table if not exists veero_settings (
  key   text primary key,
  value jsonb not null
);

-- 2. updated_at is set by the database, so "online / offline" never depends on the engine computer's clock ----
create or replace function veero_touch() returns trigger language plpgsql as $$
begin new.updated_at = now(); return new; end $$;
drop trigger if exists veero_state_touch on veero_state;
create trigger veero_state_touch before update on veero_state for each row execute function veero_touch();

-- 3. lock the tables: nobody can read or write them with the public (anon) key ------------------------------
-- Only the secret / service key (the API of this project) can, because it bypasses row-level security.
alter table veero_sites     enable row level security;
alter table veero_state     enable row level security;
alter table veero_events    enable row level security;
alter table veero_accounts  enable row level security;
alter table veero_employees enable row level security;
alter table veero_devices   enable row level security;
alter table veero_assets    enable row level security;
alter table veero_settings  enable row level security;

notify pgrst, 'reload schema';

-- optional: keep the history small (delete events older than 400 days)
-- delete from veero_events where ts < now() - interval '400 days';
