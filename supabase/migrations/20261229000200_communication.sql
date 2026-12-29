-- Conversations, meetings and appointments. Phase 1 creates the structure and read
-- policies; write policies arrive with the phase that builds each feature.

create type conversation_kind as enum ('direct', 'group', 'department', 'project');
create type message_kind as enum ('text', 'image', 'document', 'voice', 'system');
create type meeting_status as enum ('scheduled', 'live', 'ended', 'cancelled');
create type attendance_response as enum ('pending', 'accepted', 'declined', 'tentative');
create type appointment_status as enum ('proposed', 'awaiting_confirmation', 'confirmed', 'declined', 'cancelled');

create table projects (
  id          uuid primary key default gen_random_uuid(),
  company_id  uuid not null references companies (id) on delete cascade,
  name        text not null check (char_length(btrim(name)) between 2 and 100),
  client_name text,
  lead_id     uuid,
  archived_at timestamptz,
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now(),
  unique (company_id, id),
  foreign key (company_id, lead_id) references company_members (company_id, id) on delete set null (lead_id)
);

create table conversations (
  id              uuid primary key default gen_random_uuid(),
  company_id      uuid not null references companies (id) on delete cascade,
  kind            conversation_kind not null,
  title           text check (char_length(title) <= 100),
  department_id   uuid,
  project_id      uuid,
  created_by      uuid,
  last_message_at timestamptz,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),
  unique (company_id, id),
  foreign key (company_id, department_id) references departments (company_id, id) on delete set null (department_id),
  foreign key (company_id, project_id) references projects (company_id, id) on delete set null (project_id),
  foreign key (company_id, created_by) references company_members (company_id, id) on delete set null (created_by)
);
create index conversations_recent on conversations (company_id, last_message_at desc nulls last);

create table conversation_members (
  company_id      uuid not null,
  conversation_id uuid not null,
  member_id       uuid not null,
  last_read_at    timestamptz,
  muted           boolean not null default false,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),
  primary key (conversation_id, member_id),
  foreign key (company_id, conversation_id) references conversations (company_id, id) on delete cascade,
  foreign key (company_id, member_id) references company_members (company_id, id) on delete cascade
);
create index conversation_members_member on conversation_members (company_id, member_id);

create table messages (
  id              uuid primary key default gen_random_uuid(),
  company_id      uuid not null,
  conversation_id uuid not null,
  sender_id       uuid,
  kind            message_kind not null default 'text',
  body            text not null default '' check (char_length(body) <= 8000),
  reply_to_id     uuid,
  edited_at       timestamptz,
  deleted_at      timestamptz,
  search          tsvector generated always as (to_tsvector('simple', body)) stored,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),
  unique (company_id, id),
  unique (conversation_id, id),
  foreign key (company_id, conversation_id) references conversations (company_id, id) on delete cascade,
  foreign key (company_id, sender_id) references company_members (company_id, id) on delete set null (sender_id),
  -- A reply must stay in its own conversation.
  foreign key (conversation_id, reply_to_id) references messages (conversation_id, id) on delete set null (reply_to_id)
);
create index messages_timeline on messages (conversation_id, created_at desc);
create index messages_search on messages using gin (search);

create table meetings (
  id              uuid primary key default gen_random_uuid(),
  company_id      uuid not null references companies (id) on delete cascade,
  title           text not null check (char_length(btrim(title)) between 1 and 160),
  agenda          text,
  host_id         uuid,
  project_id      uuid,
  status          meeting_status not null default 'scheduled',
  starts_at       timestamptz not null,
  ends_at         timestamptz not null,
  started_at      timestamptz,
  ended_at        timestamptz,
  room_name       text unique,
  transcription_enabled boolean not null default false,
  recording_enabled     boolean not null default false,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),
  unique (company_id, id),
  check (ends_at > starts_at),
  foreign key (company_id, host_id) references company_members (company_id, id) on delete set null (host_id),
  foreign key (company_id, project_id) references projects (company_id, id) on delete set null (project_id)
);
create index meetings_schedule on meetings (company_id, starts_at);

create table meeting_participants (
  id             uuid primary key default gen_random_uuid(),
  company_id     uuid not null,
  meeting_id     uuid not null,
  member_id      uuid,
  guest_name     text,
  guest_email    citext,
  response       attendance_response not null default 'pending',
  -- When this person was told AI transcription/recording is active, and agreed.
  ai_notice_acknowledged_at timestamptz,
  joined_at      timestamptz,
  left_at        timestamptz,
  created_at     timestamptz not null default now(),
  updated_at     timestamptz not null default now(),
  unique (meeting_id, member_id),
  check (member_id is not null or guest_name is not null or guest_email is not null),
  foreign key (company_id, meeting_id) references meetings (company_id, id) on delete cascade,
  foreign key (company_id, member_id) references company_members (company_id, id) on delete cascade
);
create index meeting_participants_member on meeting_participants (company_id, member_id);

create table meeting_transcripts (
  id           uuid primary key default gen_random_uuid(),
  company_id   uuid not null,
  meeting_id   uuid not null,
  speaker_id   uuid,
  speaker_name text not null,
  content      text not null,
  starts_ms    int not null check (starts_ms >= 0),
  ends_ms      int not null,
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now(),
  unique (company_id, id),
  check (ends_ms >= starts_ms),
  foreign key (company_id, meeting_id) references meetings (company_id, id) on delete cascade,
  foreign key (company_id, speaker_id) references company_members (company_id, id) on delete set null (speaker_id)
);
create index meeting_transcripts_order on meeting_transcripts (meeting_id, starts_ms);

create table meeting_summaries (
  id         uuid primary key default gen_random_uuid(),
  company_id uuid not null,
  meeting_id uuid not null unique,
  overview   text not null,
  model      text not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  foreign key (company_id, meeting_id) references meetings (company_id, id) on delete cascade
);

create table meeting_notes (
  id            uuid primary key default gen_random_uuid(),
  company_id    uuid not null,
  meeting_id    uuid not null,
  kind          text not null check (kind in ('decision', 'question', 'follow_up', 'note')),
  content       text not null,
  transcript_id uuid,
  created_by    uuid,
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now(),
  foreign key (company_id, meeting_id) references meetings (company_id, id) on delete cascade,
  foreign key (company_id, transcript_id) references meeting_transcripts (company_id, id) on delete set null (transcript_id),
  foreign key (company_id, created_by) references company_members (company_id, id) on delete set null (created_by)
);
create index meeting_notes_meeting on meeting_notes (company_id, meeting_id);

create table appointments (
  id           uuid primary key default gen_random_uuid(),
  company_id   uuid not null references companies (id) on delete cascade,
  title        text not null check (char_length(btrim(title)) between 1 and 160),
  organizer_id uuid,
  meeting_id   uuid,
  status       appointment_status not null default 'proposed',
  starts_at    timestamptz not null,
  ends_at      timestamptz not null,
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now(),
  unique (company_id, id),
  check (ends_at > starts_at),
  foreign key (company_id, organizer_id) references company_members (company_id, id) on delete set null (organizer_id),
  foreign key (company_id, meeting_id) references meetings (company_id, id) on delete set null (meeting_id)
);
create index appointments_schedule on appointments (company_id, starts_at);

create table appointment_participants (
  id             uuid primary key default gen_random_uuid(),
  company_id     uuid not null,
  appointment_id uuid not null,
  member_id      uuid,
  guest_name     text,
  guest_email    citext,
  response       attendance_response not null default 'pending',
  responded_at   timestamptz,
  created_at     timestamptz not null default now(),
  updated_at     timestamptz not null default now(),
  unique (appointment_id, member_id),
  check (member_id is not null or guest_name is not null or guest_email is not null),
  foreign key (company_id, appointment_id) references appointments (company_id, id) on delete cascade,
  foreign key (company_id, member_id) references company_members (company_id, id) on delete cascade
);
create index appointment_participants_member on appointment_participants (company_id, member_id);

do $$
declare t text;
begin
  foreach t in array array['projects', 'conversations', 'conversation_members', 'messages', 'meetings',
    'meeting_participants', 'meeting_transcripts', 'meeting_summaries', 'meeting_notes',
    'appointments', 'appointment_participants'] loop
    execute format('create trigger touch before update on %I for each row execute function app.touch_updated_at()', t);
  end loop;
end $$;
