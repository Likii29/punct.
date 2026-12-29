-- LOCAL DEVELOPMENT ONLY. Recreates the few objects Supabase provides out of the box,
-- so the real migrations run unmodified on plain Postgres. Never run against Supabase.
do $$
declare r text;
begin
  foreach r in array array['anon', 'authenticated', 'service_role'] loop
    if not exists (select 1 from pg_roles where rolname = r) then
      execute format('create role %I nologin', r);
    end if;
  end loop;
end $$;

create schema auth;
grant usage on schema auth to anon, authenticated, service_role;
grant usage on schema public to anon, authenticated, service_role;

create table auth.users (
  id                 uuid primary key default gen_random_uuid(),
  email              text unique,
  encrypted_password text,
  email_confirmed_at timestamptz,
  raw_user_meta_data jsonb not null default '{}',
  created_at         timestamptz not null default now(),
  updated_at         timestamptz not null default now()
);
create table auth.dev_refresh_tokens (
  token text primary key, user_id uuid not null references auth.users on delete cascade,
  created_at timestamptz not null default now()
);
create table auth.dev_codes (
  code text primary key, user_id uuid not null references auth.users on delete cascade,
  code_challenge text, created_at timestamptz not null default now()
);

create function auth.uid() returns uuid language sql stable as $$
  select nullif(coalesce(nullif(current_setting('request.jwt.claim.sub', true), ''),
    (nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'sub')), '')::uuid
$$;
grant execute on function auth.uid() to public;
