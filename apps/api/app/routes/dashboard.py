"""Home screen data. Everything is counted from real records under the caller's RLS."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel

from ..context import Ctx

router = APIRouter(prefix="/companies/{company_id}/dashboard", tags=["dashboard"])


class CommitmentItem(BaseModel):
    id: UUID
    ref_number: int
    title: str
    status: str
    priority: str
    due_at: datetime | None
    responsible_name: str | None
    counterpart_name: str | None


class MeetingItem(BaseModel):
    id: UUID
    title: str
    status: str
    starts_at: datetime
    ends_at: datetime
    participants: int


class AppointmentItem(BaseModel):
    id: UUID
    title: str
    starts_at: datetime
    organizer_name: str | None


class ConversationItem(BaseModel):
    id: UUID
    title: str
    preview: str
    sender_name: str | None
    last_message_at: datetime
    unread: int


class Counts(BaseModel):
    open: int
    due_today: int
    overdue: int
    needs_confirmation: int
    completed_this_week: int


class TeamRow(BaseModel):
    member_id: UUID
    name: str
    open: int
    overdue: int


class SetupStep(BaseModel):
    key: str
    done: bool


class QuestionItem(BaseModel):
    id: UUID
    conversation_id: UUID
    message_id: UUID
    summary: str
    other_name: str | None
    mine_to_answer: bool
    created_at: datetime


class Briefing(BaseModel):
    body: str
    written_by: str


class Dashboard(BaseModel):
    timezone: str
    counts: Counts
    overdue: list[CommitmentItem]
    needs_confirmation: list[CommitmentItem]
    upcoming: list[CommitmentItem]
    waiting_on: list[CommitmentItem]
    meetings: list[MeetingItem]
    appointments: list[AppointmentItem]
    conversations: list[ConversationItem]
    team: list[TeamRow] | None
    questions: list[QuestionItem]
    briefing: Briefing | None
    setup: list[SetupStep] | None


# Overdue is judged from the deadline, so the page is right even between worker runs.
OPEN = "c.status not in ('completed', 'cancelled')"
CONFIRMED = f"{OPEN} and c.status <> 'pending_confirmation'"
OVERDUE = f"{CONFIRMED} and (c.status = 'overdue' or c.due_at < now())"

ITEM = """
  select c.id, c.ref_number, c.title, c.priority::text, c.due_at,
         case when c.status in ('confirmed', 'in_progress', 'rescheduled') and c.due_at < now()
              then 'overdue' else c.status::text end as status,
         nullif(ru.full_name, '') as responsible_name,
         coalesce(c.expected_by_name, nullif(eu.full_name, ''), nullif(qu.full_name, '')) as counterpart_name
    from commitments c
    left join company_members r on r.id = c.responsible_id left join users ru on ru.id = r.user_id
    left join company_members e on e.id = c.expected_by_id left join users eu on eu.id = e.user_id
    left join company_members q on q.id = c.requested_by_id left join users qu on qu.id = q.user_id
   where c.company_id = $1"""


@router.get("")
async def get_dashboard(ctx: Ctx) -> Dashboard:
    conn, cid, me = ctx.conn, ctx.company_id, ctx.member_id
    tz = await conn.fetchval("select timezone from users where id = $1", ctx.user_id)

    async def items(where: str, *extra, limit: int = 5) -> list[dict]:
        rows = await conn.fetch(
            f"{ITEM} and {where} order by c.due_at nulls last, c.ref_number limit {limit}",
            cid, me, *extra,
        )  # fmt: skip
        return [dict(r) for r in rows]

    counts = await conn.fetchrow(
        f"""select
              count(*) filter (where {CONFIRMED}) as open,
              count(*) filter (where {CONFIRMED}
                and (c.due_at at time zone $3)::date = (now() at time zone $3)::date) as due_today,
              count(*) filter (where {OVERDUE}) as overdue,
              count(*) filter (where c.status = 'pending_confirmation') as needs_confirmation,
              count(*) filter (where c.status = 'completed'
                and c.completed_at > now() - interval '7 days') as completed_this_week
            from commitments c where c.company_id = $1 and c.responsible_id = $2""",
        cid,
        me,
        tz,
    )
    meetings = await conn.fetch(
        """select m.id, m.title, m.status::text, m.starts_at, m.ends_at,
                  (select count(*) from meeting_participants p where p.meeting_id = m.id) as participants
             from meetings m
            where m.company_id = $1 and m.status in ('scheduled', 'live') and m.ends_at > now()
              and m.starts_at < now() + interval '7 days'
            order by m.starts_at limit 5""",
        cid,
    )
    appointments = await conn.fetch(
        """select a.id, a.title, a.starts_at, nullif(u.full_name, '') as organizer_name
             from appointments a
             join appointment_participants p on p.appointment_id = a.id and p.member_id = $2
             left join company_members o on o.id = a.organizer_id left join users u on u.id = o.user_id
            where a.company_id = $1 and p.response = 'pending' and a.starts_at > now()
              and a.status in ('proposed', 'awaiting_confirmation')
            order by a.starts_at limit 5""",
        cid,
        me,
    )
    conversations = await conn.fetch(
        """select v.id, last.body as preview, last.created_at as last_message_at,
                  nullif(su.full_name, '') as sender_name,
                  coalesce(v.title, (
                    select string_agg(coalesce(nullif(ou.full_name, ''), ou.email::text), ', ')
                      from conversation_members ocm join company_members om on om.id = ocm.member_id
                      join users ou on ou.id = om.user_id
                     where ocm.conversation_id = v.id and ocm.member_id <> $2), 'Conversation') as title,
                  (select count(*) from messages x where x.conversation_id = v.id
                      and x.deleted_at is null and x.sender_id is distinct from $2
                      and x.created_at > coalesce(mine.last_read_at, '-infinity')) as unread
             from conversations v
             join conversation_members mine on mine.conversation_id = v.id and mine.member_id = $2
             join lateral (select * from messages m where m.conversation_id = v.id
                 and m.deleted_at is null order by m.created_at desc limit 1) last on true
             left join company_members s on s.id = last.sender_id left join users su on su.id = s.user_id
            where v.company_id = $1 order by last.created_at desc limit 5""",
        cid,
        me,
    )

    team = None
    if ctx.can("commitments.view_all") or ctx.can("commitments.view_department"):
        team = [
            dict(r)
            for r in await conn.fetch(
                f"""select r.id as member_id, coalesce(nullif(u.full_name, ''), u.email::text) as name,
                           count(*) filter (where {CONFIRMED}) as open,
                           count(*) filter (where {OVERDUE}) as overdue
                      from company_members r join users u on u.id = r.user_id
                      join commitments c on c.responsible_id = r.id and c.company_id = r.company_id
                     where r.company_id = $1 and {CONFIRMED}
                     group by r.id, u.full_name, u.email
                     order by overdue desc, open desc, name limit 8""",
                cid,
            )
        ]

    setup = None
    if ctx.can("workspace.manage"):
        s = await conn.fetchrow(
            """select (c.industry is not null and c.size_band is not null) as profile,
                      exists (select 1 from departments d where d.company_id = c.id) as departments,
                      (exists (select 1 from invitations i where i.company_id = c.id) or
                       (select count(*) from company_members m where m.company_id = c.id) > 1) as people
                 from companies c where c.id = $1""",
            cid,
        )
        if not all(s.values()):
            setup = [SetupStep(key=k, done=v) for k, v in s.items()]

    questions = await conn.fetch(
        """select o.id, o.conversation_id, o.message_id, o.summary, o.created_at, o.asked_of = $2 as mine_to_answer, nullif(u.full_name, '') as other_name
             from open_requests o left join company_members m on m.id = case when o.asked_of = $2 then o.asked_by else o.asked_of end
             left join users u on u.id = m.user_id where o.company_id = $1 and o.resolved_at is null order by mine_to_answer desc, o.created_at limit 6""",
        cid, me,
    )  # fmt: skip
    briefing = await conn.fetchrow(
        "select body, written_by from briefings where member_id = $1 and for_date = (now() at time zone $2)::date",
        me,
        tz,
    )

    return Dashboard(
        questions=[dict(q) for q in questions],
        briefing=dict(briefing) if briefing else None,
        timezone=tz,
        counts=dict(counts),
        overdue=await items(f"c.responsible_id = $2 and {OVERDUE}"),
        needs_confirmation=await items("c.responsible_id = $2 and c.status = 'pending_confirmation'"),
        upcoming=await items(
            f"c.responsible_id = $2 and {CONFIRMED} and c.status <> 'overdue' "
            "and (c.due_at is null or c.due_at >= now())"
        ),
        waiting_on=await items(
            f"c.responsible_id is distinct from $2 and $2 in (c.requested_by_id, c.expected_by_id) and {OPEN}"
        ),
        meetings=[dict(r) for r in meetings],
        appointments=[dict(r) for r in appointments],
        conversations=[dict(r) for r in conversations],
        team=team,
        setup=setup,
    )
