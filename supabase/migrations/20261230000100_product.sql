-- Everything the product needs beyond the foundation: messaging extras, proposals that
-- wait for a person's approval, the assistant, briefings, external messages, background jobs.

-- ---------------------------------------------------------------- permissions
insert into permissions (key, area, label, description, sort_order) values
  ('commitments.manage',            'Commitments',    'Manage others'' commitments', 'Reassign, edit or cancel any commitment they can see.', 90),
  ('analytics.view',                'Commitments',    'View analytics',              'See completion rates and delays for the commitments they can see.', 100),
  ('conversations.create_channels', 'Communication',  'Create channels',             'Start department and project channels.', 110),
  ('integrations.manage',           'Communication',  'Manage company integrations', 'Connect Zoom and WhatsApp for the whole company.', 120);

create or replace function app.default_role_permissions()
returns table (role public.member_role, permission_key text)
language sql stable set search_path = '' as $$
  select 'admin'::public.member_role, p.key from public.permissions p where p.key <> 'roles.manage'
  union all
  select 'manager'::public.member_role, k from unnest(array['members.invite', 'commitments.view_department',
    'commitments.manage', 'analytics.view', 'conversations.create_channels']) k
$$;
insert into role_permissions (company_id, role, permission_key)
  select c.id, d.role, d.permission_key from companies c, app.default_role_permissions() d
   where d.permission_key in ('commitments.manage', 'analytics.view', 'conversations.create_channels', 'integrations.manage')
  on conflict do nothing;

-- ---------------------------------------------------------------- personal preferences
create table member_preferences (
  member_id           uuid primary key,
  company_id          uuid not null,
  detect_commitments  boolean not null default true,   -- a person can opt out even when the company allows it
  daily_briefing      boolean not null default true,
  briefing_hour       int not null default 8 check (briefing_hour between 0 and 23),
  email_notifications boolean not null default true,
  created_at          timestamptz not null default now(),
  updated_at          timestamptz not null default now(),
  foreign key (company_id, member_id) references company_members (company_id, id) on delete cascade
);
create function app.add_member_preferences() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  insert into public.member_preferences (member_id, company_id) values (new.id, new.company_id) on conflict do nothing;
  return new;
end $$;
create trigger add_preferences after insert on company_members for each row execute function app.add_member_preferences();
insert into member_preferences (member_id, company_id) select id, company_id from company_members;

create table member_presence (
  member_id    uuid primary key,
  company_id   uuid not null,
  last_seen_at timestamptz not null default now(),
  foreign key (company_id, member_id) references company_members (company_id, id) on delete cascade
);

-- ---------------------------------------------------------------- messaging
alter table conversations add column direct_key text;
alter table conversations add column analyzed_until timestamptz not null default now();
create unique index conversations_direct on conversations (company_id, direct_key) where direct_key is not null;
create unique index conversations_department on conversations (company_id, department_id) where kind = 'department';

create table attachments (
  id           uuid primary key default gen_random_uuid(),
  company_id   uuid not null references companies (id) on delete cascade,
  uploaded_by  uuid,
  message_id   uuid,
  name         text not null check (char_length(name) between 1 and 200),
  content_type text not null,
  size_bytes   int not null check (size_bytes > 0),
  storage_key  text not null unique,
  created_at   timestamptz not null default now(),
  unique (company_id, id),
  foreign key (company_id, uploaded_by) references company_members (company_id, id) on delete set null (uploaded_by),
  foreign key (company_id, message_id) references messages (company_id, id) on delete cascade
);
create index attachments_message on attachments (message_id);
alter table commitment_evidence add column attachment_id uuid;
alter table commitment_evidence add foreign key (company_id, attachment_id) references attachments (company_id, id) on delete set null (attachment_id);

create table message_reactions (
  company_id uuid not null,
  message_id uuid not null,
  member_id  uuid not null,
  emoji      text not null check (char_length(emoji) between 1 and 16),
  created_at timestamptz not null default now(),
  primary key (message_id, member_id, emoji),
  foreign key (company_id, message_id) references messages (company_id, id) on delete cascade,
  foreign key (company_id, member_id) references company_members (company_id, id) on delete cascade
);

-- ---------------------------------------------------------------- meetings and appointments
alter table meetings add column guest_code text unique default encode(gen_random_bytes(18), 'hex');
alter table meetings add column recording_egress_id text;
alter table meetings add column external_source text check (external_source in ('zoom'));
alter table meetings add column external_id text;
alter table meetings add column analyzed_until_ms int not null default 0;
create unique index meetings_external on meetings (company_id, external_source, external_id) where external_id is not null;
alter table meeting_transcripts add column search tsvector generated always as (to_tsvector('simple', content)) stored;
create index meeting_transcripts_search on meeting_transcripts using gin (search);
alter table meeting_summaries add column search tsvector generated always as (to_tsvector('simple', overview)) stored;
create index meeting_summaries_search on meeting_summaries using gin (search);

create table meeting_messages (
  id          uuid primary key default gen_random_uuid(),
  company_id  uuid not null,
  meeting_id  uuid not null,
  sender_id   uuid,
  sender_name text not null,
  body        text not null check (char_length(body) between 1 and 2000),
  created_at  timestamptz not null default now(),
  foreign key (company_id, meeting_id) references meetings (company_id, id) on delete cascade,
  foreign key (company_id, sender_id) references company_members (company_id, id) on delete set null (sender_id)
);
create index meeting_messages_order on meeting_messages (meeting_id, created_at);

alter table appointments add column description text not null default '' check (char_length(description) <= 2000);
alter table appointments add column location text check (char_length(location) <= 300);
alter table appointments add column google_event_id text;
alter table appointments add column commitment_id uuid;
alter table appointments add column reminded_at timestamptz;
alter table appointments add foreign key (company_id, commitment_id) references commitments (company_id, id) on delete set null (commitment_id);
alter table appointment_participants add column token_hash text unique;
alter table meetings add column reminded_at timestamptz;

-- ---------------------------------------------------------------- commitments
alter table commitments add column overdue_notified_at timestamptz;
alter table commitments add column escalated_at timestamptz;
alter table commitments add column followed_up_at timestamptz;
alter table commitments add column reschedule_count int not null default 0;
alter table reminders add column kind text not null default 'personal' check (kind in ('personal', 'commitment'));

-- ---------------------------------------------------------------- external conversations
create table external_messages (
  id              uuid primary key default gen_random_uuid(),
  company_id      uuid not null references companies (id) on delete cascade,
  integration_id  uuid not null,
  member_id       uuid,             -- whose mailbox; null for a company-wide channel
  provider        integration_provider not null,
  external_id     text not null,
  thread_id       text not null,
  direction       text not null check (direction in ('in', 'out')),
  contact         text not null,    -- email address, phone number or WhatsApp user id
  contact_name    text,
  subject         text,
  body            text not null default '',
  source_url      text,
  sent_at         timestamptz not null,
  analyzed_at     timestamptz,
  created_at      timestamptz not null default now(),
  unique (integration_id, external_id),
  unique (company_id, id),
  foreign key (company_id, integration_id) references integrations (company_id, id) on delete cascade,
  foreign key (company_id, member_id) references company_members (company_id, id) on delete cascade
);
create index external_messages_thread on external_messages (integration_id, thread_id, sent_at);
alter table commitments add column external_message_id uuid;
alter table commitments add foreign key (company_id, external_message_id) references external_messages (company_id, id) on delete set null (external_message_id);

alter table integrations add column config jsonb not null default '{}';
alter table integrations add column last_synced_at timestamptz;
alter table integrations add column last_error text;

create table oauth_states (
  state_hash  text primary key,
  company_id  uuid not null references companies (id) on delete cascade,
  member_id   uuid not null,
  provider    integration_provider not null,
  verifier    text not null,
  created_at  timestamptz not null default now()
);

-- ---------------------------------------------------------------- proposals: what AI suggests, a person decides
create type proposal_kind as enum ('commitment', 'appointment', 'internal_message', 'email', 'whatsapp', 'reminder');
create type proposal_status as enum ('pending', 'accepted', 'dismissed', 'failed', 'expired');
create table proposals (
  id                  uuid primary key default gen_random_uuid(),
  company_id          uuid not null references companies (id) on delete cascade,
  member_id           uuid not null,   -- who decides
  kind                proposal_kind not null,
  agent               agent_name not null,
  status              proposal_status not null default 'pending',
  title               text not null,
  reason              text not null default '',
  payload             jsonb not null,  -- validated against the kind's schema on write and again on accept
  confidence          numeric(4, 3),
  dedupe_key          text,
  conversation_id     uuid,
  message_id          uuid,
  meeting_id          uuid,
  external_message_id uuid,
  commitment_id       uuid,
  assistant_message_id uuid,
  result_type         text,
  result_id           uuid,
  error               text,
  decided_at          timestamptz,
  created_at          timestamptz not null default now(),
  updated_at          timestamptz not null default now(),
  unique (company_id, id),
  foreign key (company_id, member_id) references company_members (company_id, id) on delete cascade,
  foreign key (company_id, conversation_id) references conversations (company_id, id) on delete cascade,
  foreign key (company_id, message_id) references messages (company_id, id) on delete cascade,
  foreign key (company_id, meeting_id) references meetings (company_id, id) on delete cascade,
  foreign key (company_id, external_message_id) references external_messages (company_id, id) on delete cascade,
  foreign key (company_id, commitment_id) references commitments (company_id, id) on delete cascade
);
create index proposals_inbox on proposals (company_id, member_id, created_at desc) where status = 'pending';
create unique index proposals_dedupe on proposals (company_id, dedupe_key) where dedupe_key is not null;

-- A question someone asked that hasn't been answered yet.
create table open_requests (
  id              uuid primary key default gen_random_uuid(),
  company_id      uuid not null references companies (id) on delete cascade,
  conversation_id uuid not null,
  message_id      uuid not null unique,
  asked_by        uuid not null,
  asked_of        uuid not null,
  summary         text not null,
  resolved_at     timestamptz,
  nudged_at       timestamptz,
  created_at      timestamptz not null default now(),
  foreign key (company_id, conversation_id) references conversations (company_id, id) on delete cascade,
  foreign key (company_id, message_id) references messages (company_id, id) on delete cascade,
  foreign key (company_id, asked_by) references company_members (company_id, id) on delete cascade,
  foreign key (company_id, asked_of) references company_members (company_id, id) on delete cascade
);
create index open_requests_open on open_requests (company_id, asked_of) where resolved_at is null;

-- ---------------------------------------------------------------- assistant and briefings
create table assistant_threads (
  id         uuid primary key default gen_random_uuid(),
  company_id uuid not null references companies (id) on delete cascade,
  member_id  uuid not null,
  title      text not null default 'New chat',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (company_id, id),
  foreign key (company_id, member_id) references company_members (company_id, id) on delete cascade
);
create index assistant_threads_mine on assistant_threads (company_id, member_id, updated_at desc);
create table assistant_messages (
  id         uuid primary key default gen_random_uuid(),
  company_id uuid not null,
  thread_id  uuid not null,
  role       text not null check (role in ('user', 'assistant')),
  content    text not null,
  sources    jsonb not null default '[]',
  created_at timestamptz not null default now(),
  foreign key (company_id, thread_id) references assistant_threads (company_id, id) on delete cascade
);
create index assistant_messages_thread on assistant_messages (thread_id, created_at);

create table briefings (
  id         uuid primary key default gen_random_uuid(),
  company_id uuid not null,
  member_id  uuid not null,
  for_date   date not null,
  body       text not null,
  written_by text not null check (written_by in ('ai', 'records')),
  created_at timestamptz not null default now(),
  unique (member_id, for_date),
  foreign key (company_id, member_id) references company_members (company_id, id) on delete cascade
);

create table extension_tokens (
  id           uuid primary key default gen_random_uuid(),
  company_id   uuid not null,
  member_id    uuid not null,
  user_id      uuid not null references users (id) on delete cascade,
  token_hash   text not null unique,
  last_used_at timestamptz,
  created_at   timestamptz not null default now(),
  foreign key (company_id, member_id) references company_members (company_id, id) on delete cascade
);

-- ---------------------------------------------------------------- background jobs
-- Jobs are enqueued in the same transaction as the change that caused them, so a job
-- exists if and only if the change did.
create table jobs (
  id         bigint generated always as identity primary key,
  kind       text not null,
  payload    jsonb not null default '{}',
  unique_key text,
  run_at     timestamptz not null default now(),
  attempts   int not null default 0,
  locked_at  timestamptz,
  failed_at  timestamptz,
  last_error text,
  created_at timestamptz not null default now()
);
create index jobs_ready on jobs (run_at) where failed_at is null;
create unique index jobs_unique on jobs (unique_key) where unique_key is not null and locked_at is null and failed_at is null;

do $$
declare t text;
begin
  foreach t in array array['member_preferences', 'proposals', 'assistant_threads'] loop
    execute format('create trigger touch before update on %I for each row execute function app.touch_updated_at()', t);
  end loop;
  foreach t in array array['member_preferences', 'member_presence', 'attachments', 'message_reactions', 'meeting_messages',
    'external_messages', 'oauth_states', 'proposals', 'open_requests', 'assistant_threads', 'assistant_messages',
    'briefings', 'extension_tokens', 'jobs'] loop
    execute format('alter table %I enable row level security', t);
    execute format('revoke all on %I from anon, authenticated, punct_api', t);
  end loop;
end $$;

-- ---------------------------------------------------------------- read access
create function app.can_view_attachment(a public.attachments) returns boolean
language sql stable security definer set search_path = '' as $$
  select a.uploaded_by = app.my_member_id(a.company_id)
    or exists (select 1 from public.messages m where m.id = a.message_id and app.in_conversation(m.conversation_id))
    or exists (select 1 from public.commitment_evidence e where e.attachment_id = a.id and app.can_view_commitment(e.commitment_id))
$$;
create function app.is_me(p_company uuid, p_member uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select p_member = app.my_member_id(p_company)
$$;
revoke execute on function app.can_view_attachment(public.attachments), app.is_me(uuid, uuid), app.add_member_preferences() from public;
grant execute on function app.can_view_attachment(public.attachments), app.is_me(uuid, uuid) to authenticated, punct_api;

grant select on member_preferences, member_presence, attachments, message_reactions, meeting_messages, proposals, open_requests,
  assistant_threads, assistant_messages, briefings, external_messages to authenticated, punct_api;
grant select (id, company_id, member_id, last_used_at, created_at) on extension_tokens to authenticated, punct_api;

create policy read on member_preferences for select to authenticated, punct_api using (app.is_me(company_id, member_id));
create policy read on member_presence for select to authenticated, punct_api
  using (exists (select 1 from company_members m where m.id = member_presence.member_id));
create policy read on attachments for select to authenticated, punct_api using (app.can_view_attachment(attachments));
create policy read on message_reactions for select to authenticated, punct_api
  using (exists (select 1 from messages m where m.id = message_reactions.message_id));
create policy read on meeting_messages for select to authenticated, punct_api using (app.in_meeting(meeting_id));
create policy read on proposals for select to authenticated, punct_api using (app.is_me(company_id, member_id));
create policy read on open_requests for select to authenticated, punct_api
  using (app.is_me(company_id, asked_by) or app.is_me(company_id, asked_of));
create policy read on assistant_threads for select to authenticated, punct_api using (app.is_me(company_id, member_id));
create policy read on assistant_messages for select to authenticated, punct_api
  using (exists (select 1 from assistant_threads t where t.id = assistant_messages.thread_id));
create policy read on briefings for select to authenticated, punct_api using (app.is_me(company_id, member_id));
-- A mailbox is private to its owner. A company-wide channel is visible to those who manage integrations.
create policy read on external_messages for select to authenticated, punct_api
  using (app.is_me(company_id, member_id) or (member_id is null and app.has_permission(company_id, 'integrations.manage')));
create policy read on extension_tokens for select to authenticated, punct_api using (app.is_me(company_id, member_id));

-- ---------------------------------------------------------------- writes by the API on a person's behalf
-- Only what someone does to their own records. Anything that touches other people's rows
-- (delivering a notification, creating a conversation) runs elevated, after explicit checks.
grant insert on messages to punct_api;
grant update (body, edited_at, deleted_at) on messages to punct_api;
create policy send on messages for insert to punct_api
  with check (app.in_conversation(conversation_id) and app.is_me(company_id, sender_id));
create policy edit on messages for update to punct_api
  using (app.is_me(company_id, sender_id)) with check (app.is_me(company_id, sender_id));
grant update (last_read_at, muted) on conversation_members to punct_api;
create policy own on conversation_members for update to punct_api
  using (app.is_me(company_id, member_id)) with check (app.is_me(company_id, member_id));
grant insert, delete on message_reactions to punct_api;
create policy add on message_reactions for insert to punct_api with check (app.is_me(company_id, member_id)
  and exists (select 1 from messages m where m.id = message_id));
create policy remove on message_reactions for delete to punct_api using (app.is_me(company_id, member_id));
grant update on member_preferences to punct_api;
create policy own on member_preferences for update to punct_api
  using (app.is_me(company_id, member_id)) with check (app.is_me(company_id, member_id));
grant update (read_at) on notifications to punct_api;
create policy own on notifications for update to punct_api
  using (app.is_me(company_id, member_id)) with check (app.is_me(company_id, member_id));
grant insert, update on reminders to punct_api;
create policy add on reminders for insert to punct_api with check (app.is_me(company_id, member_id));
create policy own on reminders for update to punct_api
  using (app.is_me(company_id, member_id)) with check (app.is_me(company_id, member_id));
grant insert, update, delete on assistant_threads to punct_api;
create policy own on assistant_threads for all to punct_api
  using (app.is_me(company_id, member_id)) with check (app.is_me(company_id, member_id));
grant insert on assistant_messages to punct_api;
create policy add on assistant_messages for insert to punct_api
  with check (exists (select 1 from assistant_threads t where t.id = thread_id));

-- Several things can happen to a commitment in one transaction; keep them in order.
alter table commitment_events alter column created_at set default clock_timestamp();
alter table meeting_notes alter column created_at set default clock_timestamp();
alter table proposals alter column created_at set default clock_timestamp();
