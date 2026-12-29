-- Punct. foundation: tenancy, people, permissions, invitations, audit.
--
-- Access model (see docs/ARCHITECTURE.md):
--   authenticated  browser clients through Supabase. Read-only, always behind RLS.
--   punct_api      the FastAPI service acting *for a signed-in user*. Assumed per
--                  transaction with SET LOCAL ROLE, so RLS also constrains the backend.
--   login role     migrations and a handful of system operations only.

create extension if not exists pgcrypto;
create extension if not exists citext;

create schema if not exists app;

do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'punct_api') then
    create role punct_api nologin;
  end if;
  execute format('grant punct_api to %I', current_user);
end $$;

grant usage on schema public, app to punct_api;
grant usage on schema app to authenticated;

-- ---------------------------------------------------------------- enums
create type member_role as enum ('owner', 'admin', 'manager', 'employee');
create type member_status as enum ('active', 'suspended', 'removed');
create type directory_visibility as enum ('company', 'department');
create type detection_mode as enum ('off', 'suggest', 'auto');
create type message_policy as enum ('off', 'ask', 'auto');
create type escalation_target as enum ('manager', 'admins');

-- ---------------------------------------------------------------- helpers
create function app.touch_updated_at() returns trigger
language plpgsql set search_path = '' as $$
begin
  new.updated_at := now();
  return new;
end $$;

create function app.role_rank(r public.member_role) returns int
language sql immutable parallel safe set search_path = '' as $$
  select case r
    when 'owner'::public.member_role then 4
    when 'admin'::public.member_role then 3
    when 'manager'::public.member_role then 2
    else 1 end
$$;

-- ---------------------------------------------------------------- tables
create table users (
  id          uuid primary key references auth.users (id) on delete cascade,
  email       citext not null,
  full_name   text not null default '' check (char_length(full_name) <= 120),
  avatar_url  text,
  timezone    text not null default 'UTC',
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now()
);

create table companies (
  id                 uuid primary key default gen_random_uuid(),
  name               text not null check (char_length(btrim(name)) between 2 and 80),
  slug               text not null unique check (slug ~ '^[a-z0-9]([a-z0-9-]{0,46}[a-z0-9])?$'),
  industry           text check (char_length(industry) <= 80),
  size_band          text check (size_band in ('1-4', '5-10', '11-25', '26-50', '51+')),
  website            text check (char_length(website) <= 200),
  about              text check (char_length(about) <= 500),
  timezone           text not null default 'UTC',
  commitment_counter int  not null default 0,
  created_by         uuid references users (id) on delete set null,
  created_at         timestamptz not null default now(),
  updated_at         timestamptz not null default now()
);

create table company_settings (
  company_id                 uuid primary key references companies (id) on delete cascade,
  directory_visibility       directory_visibility not null default 'company',
  ai_enabled                 boolean not null default true,
  commitment_detection       detection_mode not null default 'suggest',
  internal_messages          message_policy not null default 'ask',
  -- Messages leaving the company can never be fully automatic.
  external_messages          message_policy not null default 'ask' check (external_messages <> 'auto'),
  message_retention_days     int check (message_retention_days between 30 and 3650),
  transcript_retention_days  int check (transcript_retention_days between 30 and 3650),
  escalation_enabled         boolean not null default true,
  escalation_after_hours     int not null default 24 check (escalation_after_hours between 1 and 720),
  escalation_target          escalation_target not null default 'manager',
  created_at                 timestamptz not null default now(),
  updated_at                 timestamptz not null default now()
);

create table departments (
  id          uuid primary key default gen_random_uuid(),
  company_id  uuid not null references companies (id) on delete cascade,
  name        citext not null check (char_length(btrim(name::text)) between 2 and 60),
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now(),
  unique (company_id, id),
  unique (company_id, name)
);

create table company_members (
  id            uuid primary key default gen_random_uuid(),
  company_id    uuid not null references companies (id) on delete cascade,
  user_id       uuid not null references users (id) on delete cascade,
  role          member_role not null default 'employee',
  status        member_status not null default 'active',
  department_id uuid,
  manager_id    uuid,
  job_title     text check (char_length(job_title) <= 80),
  onboarded_at  timestamptz,
  joined_at     timestamptz not null default now(),
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now(),
  unique (company_id, id),
  unique (company_id, user_id),
  -- Composite keys make a cross-company reference impossible, not merely unlikely.
  foreign key (company_id, department_id) references departments (company_id, id)
    on delete set null (department_id),
  foreign key (company_id, manager_id) references company_members (company_id, id)
    on delete set null (manager_id),
  check (role <> 'owner' or status = 'active'),
  check (manager_id is distinct from id)
);
create unique index company_members_one_owner on company_members (company_id) where role = 'owner';
create index company_members_user on company_members (user_id) where status = 'active';
create index company_members_department on company_members (company_id, department_id);
create index company_members_manager on company_members (company_id, manager_id);

create table permissions (
  key         text primary key,
  area        text not null,
  label       text not null,
  description text not null,
  sort_order  int  not null
);

create table role_permissions (
  company_id     uuid not null references companies (id) on delete cascade,
  role           member_role not null check (role <> 'owner'),
  permission_key text not null references permissions (key) on delete cascade,
  created_at     timestamptz not null default now(),
  primary key (company_id, role, permission_key)
);

create table invitations (
  id            uuid primary key default gen_random_uuid(),
  company_id    uuid not null references companies (id) on delete cascade,
  email         citext not null,
  role          member_role not null check (role <> 'owner'),
  department_id uuid,
  job_title     text check (char_length(job_title) <= 80),
  token_hash    text not null unique,
  invited_by    uuid references users (id) on delete set null,
  expires_at    timestamptz not null,
  accepted_at   timestamptz,
  revoked_at    timestamptz,
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now(),
  foreign key (company_id, department_id) references departments (company_id, id)
    on delete set null (department_id)
);
create unique index invitations_one_open on invitations (company_id, email)
  where accepted_at is null and revoked_at is null;

create table audit_logs (
  id            uuid primary key default gen_random_uuid(),
  company_id    uuid not null references companies (id) on delete cascade,
  actor_user_id uuid references users (id) on delete set null,
  actor_type    text not null default 'user' check (actor_type in ('user', 'agent', 'system')),
  action        text not null,
  entity_type   text not null,
  entity_id     uuid,
  summary       text not null,
  details       jsonb not null default '{}',
  created_at    timestamptz not null default now()
);
create index audit_logs_company_time on audit_logs (company_id, created_at desc, id desc);

-- ---------------------------------------------------------------- permission catalogue
insert into permissions (key, area, label, description, sort_order) values
  ('workspace.manage',            'Workspace',   'Manage the workspace',       'Edit the company profile and workspace policies.', 10),
  ('roles.manage',                'Workspace',   'Change role permissions',    'Decide what lower roles can do.', 20),
  ('audit.view',                  'Workspace',   'View the audit log',         'See who changed what, and when.', 30),
  ('members.invite',              'People',      'Invite people',              'Send, renew and revoke invitations.', 40),
  ('members.manage',              'People',      'Manage people',              'Change roles, departments and access.', 50),
  ('departments.manage',          'People',      'Manage departments',         'Create, rename and delete departments.', 60),
  ('commitments.view_department', 'Commitments', 'See department commitments', 'See every commitment held by their own department.', 70),
  ('commitments.view_all',        'Commitments', 'See all commitments',        'See every commitment in the company.', 80);

create function app.default_role_permissions()
returns table (role public.member_role, permission_key text)
language sql stable set search_path = '' as $$
  select 'admin'::public.member_role, p.key from public.permissions p where p.key <> 'roles.manage'
  union all
  select 'manager'::public.member_role, k
    from unnest(array['members.invite', 'commitments.view_department']) k
$$;

-- ---------------------------------------------------------------- authorization functions
-- SECURITY DEFINER so policies can consult membership without recursing into RLS.
create function app.my_role(p_company uuid) returns public.member_role
language sql stable security definer set search_path = '' as $$
  select m.role from public.company_members m
   where m.company_id = p_company and m.user_id = (select auth.uid()) and m.status = 'active'
$$;

create function app.is_member(p_company uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select app.my_role(p_company) is not null
$$;

create function app.my_member_id(p_company uuid) returns uuid
language sql stable security definer set search_path = '' as $$
  select m.id from public.company_members m
   where m.company_id = p_company and m.user_id = (select auth.uid()) and m.status = 'active'
$$;

create function app.my_department(p_company uuid) returns uuid
language sql stable security definer set search_path = '' as $$
  select m.department_id from public.company_members m
   where m.company_id = p_company and m.user_id = (select auth.uid()) and m.status = 'active'
$$;

create function app.my_rank(p_company uuid) returns int
language sql stable security definer set search_path = '' as $$
  select coalesce(app.role_rank(app.my_role(p_company)), 0)
$$;

create function app.has_permission(p_company uuid, p_key text) returns boolean
language sql stable security definer set search_path = '' as $$
  select coalesce(
    (select r.role = 'owner' or exists (
       select 1 from public.role_permissions rp
        where rp.company_id = p_company and rp.role = r.role and rp.permission_key = p_key)
     from (select app.my_role(p_company) as role) r), false)
$$;

create function app.can_view_member(p_company uuid, p_user uuid, p_role public.member_role, p_department uuid)
returns boolean
language sql stable security definer set search_path = '' as $$
  select app.is_member(p_company) and (
    p_user = (select auth.uid())
    or p_role in ('owner', 'admin')
    or (p_department is not null and p_department = app.my_department(p_company))
    or app.has_permission(p_company, 'members.manage')
    or app.has_permission(p_company, 'members.invite')
    or exists (select 1 from public.company_settings s
                where s.company_id = p_company and s.directory_visibility = 'company'))
$$;

create function app.can_view_user(p_user uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select p_user = (select auth.uid()) or exists (
    select 1 from public.company_members m
     where m.user_id = p_user
       and app.can_view_member(m.company_id, m.user_id, m.role, m.department_id))
$$;

-- ---------------------------------------------------------------- triggers
create trigger touch before update on users for each row execute function app.touch_updated_at();
create trigger touch before update on companies for each row execute function app.touch_updated_at();
create trigger touch before update on company_settings for each row execute function app.touch_updated_at();
create trigger touch before update on departments for each row execute function app.touch_updated_at();
create trigger touch before update on company_members for each row execute function app.touch_updated_at();
create trigger touch before update on invitations for each row execute function app.touch_updated_at();

-- Mirror auth.users into public.users.
create function app.sync_auth_user() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  if new.email is null then
    return new;
  end if;
  insert into public.users (id, email, full_name, avatar_url)
  values (new.id, new.email,
          left(coalesce(new.raw_user_meta_data ->> 'full_name', new.raw_user_meta_data ->> 'name', ''), 120),
          new.raw_user_meta_data ->> 'avatar_url')
  on conflict (id) do update set email = excluded.email;
  return new;
end $$;
create trigger punct_sync_user after insert or update of email on auth.users
  for each row execute function app.sync_auth_user();

-- Nobody acting for a user may touch someone at or above their own rank, or promote
-- anyone to it. Holds even if a service-layer check is missed. System operations
-- (ownership transfer) run without a JWT and are exempt.
create function app.guard_member_change() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  if auth.uid() is null then
    return new;
  end if;
  if (new.role, new.status) is distinct from (old.role, old.status)
     and app.my_rank(old.company_id) <= greatest(app.role_rank(old.role), app.role_rank(new.role)) then
    raise exception 'insufficient rank to change this member' using errcode = '42501';
  end if;
  if (new.company_id, new.user_id) is distinct from (old.company_id, old.user_id) then
    raise exception 'membership identity is immutable' using errcode = '42501';
  end if;
  -- Department and manager decide what people can see, so they are never self-service.
  if (new.department_id, new.manager_id) is distinct from (old.department_id, old.manager_id)
     and not app.has_permission(old.company_id, 'members.manage') then
    raise exception 'only people managers can move members' using errcode = '42501';
  end if;
  if old.user_id <> auth.uid() and app.my_rank(old.company_id) <= app.role_rank(old.role) then
    raise exception 'insufficient rank to edit this member' using errcode = '42501';
  end if;
  return new;
end $$;
create trigger guard_change before update on company_members
  for each row execute function app.guard_member_change();
