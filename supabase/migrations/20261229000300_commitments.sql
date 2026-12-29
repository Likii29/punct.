-- The Promise Ledger, plus reminders, notifications, integrations and agent runs.

create type commitment_status as enum
  ('pending_confirmation', 'confirmed', 'in_progress', 'completed', 'overdue', 'rescheduled', 'cancelled', 'disputed');
create type commitment_priority as enum ('low', 'normal', 'high', 'urgent');
create type commitment_source as enum ('manual', 'meeting', 'message', 'assistant', 'gmail', 'whatsapp', 'zoom', 'extension');
create type integration_provider as enum ('gmail', 'google_calendar', 'whatsapp', 'zoom');
create type agent_name as enum ('meeting', 'message', 'scheduling', 'follow_up', 'accountability', 'memory');
create type agent_run_status as enum ('queued', 'running', 'waiting_approval', 'succeeded', 'failed', 'cancelled');

create table commitments (
  id              uuid primary key default gen_random_uuid(),
  company_id      uuid not null references companies (id) on delete cascade,
  ref_number      int  not null,
  title           text not null check (char_length(btrim(title)) between 2 and 200),
  description     text not null default '' check (char_length(description) <= 5000),
  responsible_id  uuid,
  requested_by_id uuid,
  expected_by_id  uuid,
  expected_by_name text,          -- a client or anyone outside the workspace
  project_id      uuid,
  source          commitment_source not null default 'manual',
  meeting_id      uuid,
  message_id      uuid,
  source_quote    text,
  source_url      text,
  due_at          timestamptz,
  priority        commitment_priority not null default 'normal',
  status          commitment_status not null default 'pending_confirmation',
  ai_confidence   numeric(4, 3) check (ai_confidence between 0 and 1),
  reminder_offsets_minutes int[] not null default '{1440,120}',
  completed_at    timestamptz,
  created_by      uuid,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),
  unique (company_id, id),
  unique (company_id, ref_number),
  -- Someone has to own it before it can leave confirmation.
  check (responsible_id is not null or status in ('pending_confirmation', 'cancelled')),
  check ((status = 'completed') = (completed_at is not null)),
  foreign key (company_id, responsible_id)  references company_members (company_id, id),
  foreign key (company_id, requested_by_id) references company_members (company_id, id) on delete set null (requested_by_id),
  foreign key (company_id, expected_by_id)  references company_members (company_id, id) on delete set null (expected_by_id),
  foreign key (company_id, created_by)      references company_members (company_id, id) on delete set null (created_by),
  foreign key (company_id, project_id)      references projects (company_id, id) on delete set null (project_id),
  foreign key (company_id, meeting_id)      references meetings (company_id, id) on delete set null (meeting_id),
  foreign key (company_id, message_id)      references messages (company_id, id) on delete set null (message_id)
);
create index commitments_responsible on commitments (company_id, responsible_id, status);
create index commitments_requested on commitments (company_id, requested_by_id);
create index commitments_expected on commitments (company_id, expected_by_id);
create index commitments_due on commitments (company_id, due_at) where status not in ('completed', 'cancelled');

create table commitment_events (
  id            uuid primary key default gen_random_uuid(),
  company_id    uuid not null,
  commitment_id uuid not null,
  kind          text not null check (kind in ('created', 'status', 'due_date', 'reassigned', 'note', 'evidence', 'reminder', 'escalation')),
  actor_id      uuid,
  from_value    text,
  to_value      text,
  note          text,
  created_at    timestamptz not null default now(),
  foreign key (company_id, commitment_id) references commitments (company_id, id) on delete cascade,
  foreign key (company_id, actor_id) references company_members (company_id, id) on delete set null (actor_id)
);
create index commitment_events_timeline on commitment_events (commitment_id, created_at);

create table commitment_evidence (
  id            uuid primary key default gen_random_uuid(),
  company_id    uuid not null,
  commitment_id uuid not null,
  kind          text not null check (kind in ('link', 'file', 'message', 'note')),
  url           text,
  storage_path  text,
  message_id    uuid,
  note          text,
  added_by      uuid,
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now(),
  foreign key (company_id, commitment_id) references commitments (company_id, id) on delete cascade,
  foreign key (company_id, message_id) references messages (company_id, id) on delete set null (message_id),
  foreign key (company_id, added_by) references company_members (company_id, id) on delete set null (added_by)
);
create index commitment_evidence_commitment on commitment_evidence (commitment_id);

create table reminders (
  id            uuid primary key default gen_random_uuid(),
  company_id    uuid not null references companies (id) on delete cascade,
  member_id     uuid not null,
  commitment_id uuid,
  body          text not null,
  remind_at     timestamptz not null,
  sent_at       timestamptz,
  cancelled_at  timestamptz,
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now(),
  foreign key (company_id, member_id) references company_members (company_id, id) on delete cascade,
  foreign key (company_id, commitment_id) references commitments (company_id, id) on delete cascade
);
create index reminders_due on reminders (remind_at) where sent_at is null and cancelled_at is null;

create table notifications (
  id          uuid primary key default gen_random_uuid(),
  company_id  uuid not null references companies (id) on delete cascade,
  member_id   uuid not null,
  kind        text not null,
  title       text not null,
  body        text,
  entity_type text,
  entity_id   uuid,
  read_at     timestamptz,
  created_at  timestamptz not null default now(),
  foreign key (company_id, member_id) references company_members (company_id, id) on delete cascade
);
create index notifications_inbox on notifications (company_id, member_id, created_at desc);

create table integrations (
  id            uuid primary key default gen_random_uuid(),
  company_id    uuid not null references companies (id) on delete cascade,
  member_id     uuid,             -- null for a workspace-wide connection
  provider      integration_provider not null,
  status        text not null default 'connected' check (status in ('connected', 'needs_attention', 'disconnected')),
  account_label text,
  scopes        text[] not null default '{}',
  connected_at  timestamptz not null default now(),
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now(),
  unique (company_id, id),
  unique nulls not distinct (company_id, provider, member_id),
  foreign key (company_id, member_id) references company_members (company_id, id) on delete cascade
);

-- Tokens live apart from integrations and are never readable by any user-facing role.
-- Values are encrypted by the API before they reach the database.
create table integration_secrets (
  integration_id uuid primary key,
  company_id     uuid not null,
  ciphertext     bytea not null,
  key_version    int not null default 1,
  expires_at     timestamptz,
  created_at     timestamptz not null default now(),
  updated_at     timestamptz not null default now(),
  foreign key (company_id, integration_id) references integrations (company_id, id) on delete cascade
);

create table ai_agent_runs (
  id            uuid primary key default gen_random_uuid(),
  company_id    uuid not null references companies (id) on delete cascade,
  member_id     uuid,
  agent         agent_name not null,
  status        agent_run_status not null default 'queued',
  trigger_type  text not null,
  trigger_id    uuid,
  model         text,
  input_tokens  int,
  output_tokens int,
  attempts      int not null default 0,
  result        jsonb,
  error         text,
  started_at    timestamptz,
  finished_at   timestamptz,
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now(),
  foreign key (company_id, member_id) references company_members (company_id, id) on delete set null (member_id)
);
create index ai_agent_runs_recent on ai_agent_runs (company_id, created_at desc);

do $$
declare t text;
begin
  foreach t in array array['commitments', 'commitment_evidence', 'reminders', 'integrations',
    'integration_secrets', 'ai_agent_runs'] loop
    execute format('create trigger touch before update on %I for each row execute function app.touch_updated_at()', t);
  end loop;
end $$;

-- Human-friendly, gap-free numbering per company.
create function app.number_commitment() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  update public.companies set commitment_counter = commitment_counter + 1
   where id = new.company_id returning commitment_counter into new.ref_number;
  return new;
end $$;
create trigger number_commitment before insert on commitments
  for each row execute function app.number_commitment();

-- History is written by the database, so no code path can change a commitment silently.
create function app.record_commitment_change() returns trigger
language plpgsql security definer set search_path = '' as $$
declare actor uuid := app.my_member_id(new.company_id);
begin
  if tg_op = 'INSERT' then
    insert into public.commitment_events (company_id, commitment_id, kind, actor_id, to_value)
    values (new.company_id, new.id, 'created', coalesce(actor, new.created_by), new.status::text);
    return new;
  end if;
  if new.status is distinct from old.status then
    insert into public.commitment_events (company_id, commitment_id, kind, actor_id, from_value, to_value)
    values (new.company_id, new.id, 'status', actor, old.status::text, new.status::text);
  end if;
  if new.due_at is distinct from old.due_at then
    insert into public.commitment_events (company_id, commitment_id, kind, actor_id, from_value, to_value)
    values (new.company_id, new.id, 'due_date', actor, old.due_at::text, new.due_at::text);
  end if;
  if new.responsible_id is distinct from old.responsible_id then
    insert into public.commitment_events (company_id, commitment_id, kind, actor_id, from_value, to_value)
    values (new.company_id, new.id, 'reassigned', actor, old.responsible_id::text, new.responsible_id::text);
  end if;
  return new;
end $$;
create trigger record_change after insert or update on commitments
  for each row execute function app.record_commitment_change();
