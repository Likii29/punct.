-- Grants and Row Level Security. Default is deny: a table with no write policy here
-- cannot be written for a user until the phase that builds that feature adds one.

-- Supabase grants broad table privileges by default; start from nothing.
revoke all on all tables in schema public from anon, authenticated, punct_api;
alter default privileges in schema public revoke all on tables from anon, authenticated;
revoke all on all functions in schema app from public, anon;
grant execute on all functions in schema app to authenticated, punct_api;

-- ---------------------------------------------------------------- visibility helpers
create function app.in_conversation(p_conversation uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (select 1 from public.conversation_members cm
    where cm.conversation_id = p_conversation and cm.member_id = app.my_member_id(cm.company_id))
$$;

create function app.in_meeting(p_meeting uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (select 1 from public.meetings m
    where m.id = p_meeting and (
      m.host_id = app.my_member_id(m.company_id)
      or exists (select 1 from public.meeting_participants p
                  where p.meeting_id = m.id and p.member_id = app.my_member_id(m.company_id))))
$$;

create function app.in_appointment(p_appointment uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (select 1 from public.appointments a
    where a.id = p_appointment and (
      a.organizer_id = app.my_member_id(a.company_id)
      or exists (select 1 from public.appointment_participants p
                  where p.appointment_id = a.id and p.member_id = app.my_member_id(a.company_id))))
$$;

create function app.can_view_commitment(p_commitment uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (
    select 1 from public.commitments c
     cross join lateral (select app.my_member_id(c.company_id) as id) me
     where c.id = p_commitment and me.id is not null and (
       me.id in (c.responsible_id, c.requested_by_id, c.expected_by_id, c.created_by)
       or app.has_permission(c.company_id, 'commitments.view_all')
       or (app.has_permission(c.company_id, 'commitments.view_department') and exists (
             select 1 from public.company_members r
              where r.id = c.responsible_id and r.department_id = app.my_department(c.company_id)))))
$$;

grant execute on function app.in_conversation(uuid), app.in_meeting(uuid),
  app.in_appointment(uuid), app.can_view_commitment(uuid) to authenticated, punct_api;
revoke execute on function app.in_conversation(uuid), app.in_meeting(uuid),
  app.in_appointment(uuid), app.can_view_commitment(uuid) from public;

-- ---------------------------------------------------------------- enable everywhere
do $$
declare t record;
begin
  for t in select tablename from pg_tables where schemaname = 'public' loop
    execute format('alter table public.%I enable row level security', t.tablename);
  end loop;
end $$;

-- ---------------------------------------------------------------- read access
grant select on users, companies, company_settings, departments, company_members, permissions,
  role_permissions, audit_logs, projects, conversations, conversation_members, messages, meetings,
  meeting_participants, meeting_transcripts, meeting_summaries, meeting_notes, appointments,
  appointment_participants, commitments, commitment_events, commitment_evidence, reminders,
  notifications, integrations, ai_agent_runs
  to authenticated, punct_api;
-- token_hash is deliberately left out.
grant select (id, company_id, email, role, department_id, job_title, invited_by, expires_at,
  accepted_at, revoked_at, created_at, updated_at) on invitations to authenticated, punct_api;

create policy read on users for select to authenticated, punct_api using (app.can_view_user(id));
create policy read on companies for select to authenticated, punct_api using (app.is_member(id));
create policy read on company_settings for select to authenticated, punct_api using (app.is_member(company_id));
create policy read on departments for select to authenticated, punct_api using (app.is_member(company_id));
create policy read on company_members for select to authenticated, punct_api
  using (app.can_view_member(company_id, user_id, role, department_id));
create policy read on permissions for select to authenticated, punct_api using (true);
create policy read on role_permissions for select to authenticated, punct_api using (app.is_member(company_id));
create policy read on invitations for select to authenticated, punct_api using (app.has_permission(company_id, 'members.invite'));
create policy read on audit_logs for select to authenticated, punct_api using (app.has_permission(company_id, 'audit.view'));
create policy read on projects for select to authenticated, punct_api using (app.is_member(company_id));
create policy read on conversations for select to authenticated, punct_api using (app.in_conversation(id));
create policy read on conversation_members for select to authenticated, punct_api using (app.in_conversation(conversation_id));
create policy read on messages for select to authenticated, punct_api using (app.in_conversation(conversation_id));
create policy read on meetings for select to authenticated, punct_api using (app.in_meeting(id));
create policy read on meeting_participants for select to authenticated, punct_api using (app.in_meeting(meeting_id));
create policy read on meeting_transcripts for select to authenticated, punct_api using (app.in_meeting(meeting_id));
create policy read on meeting_summaries for select to authenticated, punct_api using (app.in_meeting(meeting_id));
create policy read on meeting_notes for select to authenticated, punct_api using (app.in_meeting(meeting_id));
create policy read on appointments for select to authenticated, punct_api using (app.in_appointment(id));
create policy read on appointment_participants for select to authenticated, punct_api using (app.in_appointment(appointment_id));
create policy read on commitments for select to authenticated, punct_api using (app.can_view_commitment(id));
create policy read on commitment_events for select to authenticated, punct_api using (app.can_view_commitment(commitment_id));
create policy read on commitment_evidence for select to authenticated, punct_api using (app.can_view_commitment(commitment_id));
create policy read on reminders for select to authenticated, punct_api using (member_id = app.my_member_id(company_id));
create policy read on notifications for select to authenticated, punct_api using (member_id = app.my_member_id(company_id));
create policy read on integrations for select to authenticated, punct_api
  using (member_id = app.my_member_id(company_id) or (member_id is null and app.is_member(company_id)));
create policy read on ai_agent_runs for select to authenticated, punct_api using (member_id = app.my_member_id(company_id));
-- integration_secrets: no grant, no policy, for anyone.

-- ---------------------------------------------------------------- writes, API only
grant update (full_name, timezone, avatar_url) on users to punct_api;
create policy edit on users for update to punct_api using (id = (select auth.uid())) with check (id = (select auth.uid()));

grant update (name, industry, size_band, website, about, timezone) on companies to punct_api;
create policy edit on companies for update to punct_api
  using (app.has_permission(id, 'workspace.manage')) with check (app.has_permission(id, 'workspace.manage'));

grant update on company_settings to punct_api;
create policy edit on company_settings for update to punct_api
  using (app.has_permission(company_id, 'workspace.manage')) with check (app.has_permission(company_id, 'workspace.manage'));

grant insert, update, delete on departments to punct_api;
create policy add on departments for insert to punct_api with check (app.has_permission(company_id, 'departments.manage'));
create policy edit on departments for update to punct_api
  using (app.has_permission(company_id, 'departments.manage')) with check (app.has_permission(company_id, 'departments.manage'));
create policy remove on departments for delete to punct_api using (app.has_permission(company_id, 'departments.manage'));

grant update (role, status, department_id, manager_id, job_title, onboarded_at) on company_members to punct_api;
create policy edit on company_members for update to punct_api
  using (app.has_permission(company_id, 'members.manage') or user_id = (select auth.uid()))
  with check (app.has_permission(company_id, 'members.manage') or user_id = (select auth.uid()));

grant insert, update on invitations to punct_api;
create policy add on invitations for insert to punct_api
  with check (app.has_permission(company_id, 'members.invite') and app.role_rank(role) < app.my_rank(company_id)
              and invited_by = (select auth.uid()));
create policy edit on invitations for update to punct_api
  using (app.has_permission(company_id, 'members.invite') and app.role_rank(role) < app.my_rank(company_id))
  with check (app.has_permission(company_id, 'members.invite') and app.role_rank(role) < app.my_rank(company_id));

-- You can only configure roles below yours, and only hand out what you hold yourself.
grant insert, delete on role_permissions to punct_api;
create policy add on role_permissions for insert to punct_api
  with check (app.has_permission(company_id, 'roles.manage') and app.role_rank(role) < app.my_rank(company_id)
              and app.has_permission(company_id, permission_key));
create policy remove on role_permissions for delete to punct_api
  using (app.has_permission(company_id, 'roles.manage') and app.role_rank(role) < app.my_rank(company_id)
         and app.has_permission(company_id, permission_key));

-- Append-only: no update or delete grant exists.
grant insert on audit_logs to punct_api;
create policy add on audit_logs for insert to punct_api
  with check (app.is_member(company_id) and actor_user_id = (select auth.uid()));
