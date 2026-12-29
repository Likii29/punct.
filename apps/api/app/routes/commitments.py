from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import AwareDatetime, BaseModel, Field, HttpUrl, StringConstraints

from ..context import Ctx, Workspace
from ..errors import ApiError, forbidden, not_found
from ..services import commitments as service
from ..services import storage
from ..services.notify import notify
from ..validation import Input
from .conversations import visible_members

router = APIRouter(prefix="/companies/{company_id}", tags=["commitments"])

Priority = Literal["low", "normal", "high", "urgent"]
Title = Annotated[str, StringConstraints(min_length=2, max_length=200)]
Offsets = Annotated[list[Annotated[int, Field(ge=5, le=20160)]], Field(max_length=5)]

# "Overdue" follows the deadline, not the worker's last run.
STATUS = "case when c.status in ('confirmed', 'in_progress', 'rescheduled') and c.due_at < now() then 'overdue' else c.status::text end"
OPEN = "c.status not in ('completed', 'cancelled')"


class Commitment(BaseModel):
    id: UUID
    ref_number: int
    title: str
    description: str
    status: str
    priority: Priority
    due_at: datetime | None
    created_at: datetime
    completed_at: datetime | None
    responsible_id: UUID | None
    responsible_name: str | None
    requested_by_id: UUID | None
    requested_by_name: str | None
    expected_by_id: UUID | None
    expected_by_name: str | None
    department_name: str | None
    project_name: str | None
    source: str
    ai_confidence: float | None


class Event(BaseModel):
    id: UUID
    kind: str
    actor_name: str | None
    from_value: str | None
    to_value: str | None
    note: str | None
    created_at: datetime


class Evidence(BaseModel):
    id: UUID
    kind: Literal["link", "file", "message", "note"]
    url: str | None
    note: str | None
    file_name: str | None
    added_by_name: str | None
    created_at: datetime


class ReminderItem(BaseModel):
    remind_at: datetime
    sent_at: datetime | None


class SourceLink(BaseModel):
    kind: Literal["message", "meeting", "external"]
    label: str
    path: str | None
    url: str | None


class CommitmentDetail(Commitment):
    source_quote: str | None
    source_link: SourceLink | None
    reminder_offsets_minutes: list[int]
    events: list[Event]
    evidence: list[Evidence]
    reminders: list[ReminderItem]
    actions: list[str]
    can_edit: bool


class CommitmentCreate(Input):
    title: Title
    description: Annotated[str, StringConstraints(max_length=5000)] = ""
    responsible_id: UUID | None = None
    expected_by_id: UUID | None = None
    expected_by_name: Annotated[str, StringConstraints(max_length=120)] | None = None
    project_id: UUID | None = None
    due_at: AwareDatetime | None = None
    priority: Priority = "normal"
    reminder_offsets_minutes: Offsets = [1440, 120]
    message_id: UUID | None = None
    source_url: HttpUrl | None = None
    source_quote: Annotated[str, StringConstraints(max_length=2000)] | None = None
    from_extension: bool = False


class CommitmentUpdate(Input):
    title: Title | None = None
    description: Annotated[str, StringConstraints(max_length=5000)] | None = None
    responsible_id: UUID | None = None
    expected_by_name: Annotated[str, StringConstraints(max_length=120)] | None = None
    due_at: AwareDatetime | None = None
    priority: Priority | None = None
    reminder_offsets_minutes: Offsets | None = None


class ActionInput(Input):
    action: service.Action
    due_at: AwareDatetime | None = None
    note: Annotated[str, StringConstraints(max_length=2000)] | None = None


class EvidenceInput(Input):
    kind: Literal["link", "file", "message", "note"]
    url: HttpUrl | None = None
    attachment_id: UUID | None = None
    message_id: UUID | None = None
    note: Annotated[str, StringConstraints(max_length=2000)] | None = None


class NoteInput(Input):
    note: Annotated[str, StringConstraints(min_length=1, max_length=2000)]


FROM = """
    from commitments c
    left join company_members r on r.id = c.responsible_id left join users ru on ru.id = r.user_id
    left join departments d on d.id = r.department_id
    left join company_members q on q.id = c.requested_by_id left join users qu on qu.id = q.user_id
    left join company_members x on x.id = c.expected_by_id left join users xu on xu.id = x.user_id
    left join projects p on p.id = c.project_id
   where c.company_id = $1"""
COLUMNS = f"""c.id, c.ref_number, c.title, c.description, {STATUS} as status, c.priority::text, c.due_at, c.created_at, c.completed_at,
    c.responsible_id, nullif(ru.full_name, '') as responsible_name, c.requested_by_id, nullif(qu.full_name, '') as requested_by_name,
    c.expected_by_id, coalesce(c.expected_by_name, nullif(xu.full_name, '')) as expected_by_name, d.name::text as department_name,
    p.name as project_name, c.source::text, c.ai_confidence"""


@router.get("/commitments")
async def list_commitments(
    ctx: Ctx,
    scope: Literal["mine", "waiting", "made", "all"] = "mine",
    status: Annotated[list[str] | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    member_id: UUID | None = None,
    department_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=300)] = 200,
) -> list[Commitment]:
    """`mine`: I'm responsible. `waiting`: others owe me. `made`: I asked for or recorded it. `all`: everything I may see."""
    scopes = {
        "mine": "c.responsible_id = $2",
        "waiting": "c.responsible_id is distinct from $2 and $2 in (c.requested_by_id, c.expected_by_id)",
        "made": "$2 in (c.requested_by_id, c.created_by)",
        "all": "$2::uuid is not null",
    }
    rows = await ctx.conn.fetch(
        f"""select {COLUMNS} {FROM} and {scopes[scope]}
              and ($3::text[] is null or {STATUS} = any($3)) and ($4::uuid is null or c.responsible_id = $4)
              and ($5::uuid is null or r.department_id = $5) and ($6::text is null or c.title ilike '%' || $6 || '%' or c.expected_by_name ilike '%' || $6 || '%')
            order by ({OPEN}) desc, case when {OPEN} then c.due_at end nulls last, c.completed_at desc nulls last, c.ref_number desc limit $7""",
        ctx.company_id, ctx.member_id, status or None, member_id, department_id, q or None, limit,
    )  # fmt: skip
    return [Commitment(**dict(r)) for r in rows]


class PersonStat(BaseModel):
    id: UUID | None
    name: str
    open: int
    overdue: int
    completed: int


class WeekStat(BaseModel):
    week: str
    completed_on_time: int
    completed_late: int
    created: int


class Delay(BaseModel):
    label: str
    kind: Literal["person", "client"]
    late: int
    total: int


class Stats(BaseModel):
    total: int
    completed: int
    pending: int
    open: int
    overdue: int
    completion_rate: float | None
    on_time_rate: float | None
    average_days_late: float | None
    people: list[PersonStat]
    departments: list[PersonStat]
    weeks: list[WeekStat]
    recurring_delays: list[Delay]


@router.get("/commitments/stats")
async def stats(
    ctx: Ctx, days: Annotated[int, Query(ge=7, le=365)] = 90, scope: Literal["mine", "all"] = "all"
) -> Stats:
    """Everything is counted from the commitments the caller may see."""
    if scope == "all" and not ctx.can("analytics.view"):
        scope = "mine"
    base = f"{FROM} and c.status <> 'cancelled' and c.created_at > now() - make_interval(days => $2) and ($3::uuid is null or c.responsible_id = $3)"
    args = (ctx.company_id, days, ctx.member_id if scope == "mine" else None)
    late = f"({STATUS} = 'overdue' or (c.status = 'completed' and c.completed_at > c.due_at) or c.reschedule_count > 0)"
    counts = f"""count(*) filter (where c.status not in ('completed', 'pending_confirmation')) as open,
                 count(*) filter (where {STATUS} = 'overdue') as overdue, count(*) filter (where c.status = 'completed') as completed"""
    total = await ctx.conn.fetchrow(
        f"""select count(*) as total, count(*) filter (where c.status = 'pending_confirmation') as pending, {counts},
                   count(*) filter (where c.status = 'completed' and c.due_at is not null) as with_deadline,
                   count(*) filter (where c.status = 'completed' and c.completed_at <= c.due_at) as on_time,
                   avg(extract(epoch from c.completed_at - c.due_at) / 86400) filter (where c.completed_at > c.due_at) as days_late {base}""",
        *args,
    )
    people = await ctx.conn.fetch(
        f"""select r.id, coalesce(nullif(ru.full_name, ''), 'Unassigned') as name, {counts} {base}
            group by r.id, ru.full_name order by overdue desc, open desc, name""", *args,
    )  # fmt: skip
    departments = await ctx.conn.fetch(
        f"select d.id, coalesce(d.name::text, 'No department') as name, {counts} {base} group by d.id, d.name order by overdue desc, open desc",
        *args,
    )
    weeks = await ctx.conn.fetch(
        f"""with c as (select c.created_at, c.completed_at, c.due_at, c.status {base})
            select to_char(w, 'YYYY-MM-DD') as week,
                   (select count(*) from c where date_trunc('week', c.created_at) = w) as created,
                   (select count(*) from c where date_trunc('week', c.completed_at) = w and (c.due_at is null or c.completed_at <= c.due_at)) as completed_on_time,
                   (select count(*) from c where date_trunc('week', c.completed_at) = w and c.completed_at > c.due_at) as completed_late
              from generate_series(date_trunc('week', now() - make_interval(days => least($2, 84) - 7)), date_trunc('week', now()), '1 week') w order by w""",
        *args,
    )
    delays = await ctx.conn.fetch(
        f"""select * from (
              select ru.full_name as label, 'person' as kind, count(*) filter (where {late}) as late, count(*) as total {base} and r.id is not null group by r.id, ru.full_name
              union all
              select c.expected_by_name, 'client', count(*) filter (where {late}), count(*) {base} and c.expected_by_name is not null group by c.expected_by_name) x
            where late >= 2 and late * 3 >= total order by late desc limit 6""",
        *args,
    )
    done, all_ = total["completed"], total["total"]
    return Stats(
        total=all_, completed=done, pending=total["pending"], open=total["open"], overdue=total["overdue"],
        completion_rate=done / all_ if all_ else None,
        on_time_rate=total["on_time"] / total["with_deadline"] if total["with_deadline"] else None,
        average_days_late=total["days_late"], people=[dict(r) for r in people], departments=[dict(r) for r in departments],
        weeks=[dict(r) for r in weeks], recurring_delays=[dict(r) for r in delays],
    )  # fmt: skip


async def load(ctx: Workspace, commitment_id: UUID) -> CommitmentDetail:
    row = await ctx.conn.fetchrow(
        f"select {COLUMNS}, c.source_quote, c.source_url, c.reminder_offsets_minutes, c.message_id, c.meeting_id, c.created_by, c.status::text as stored {FROM} and c.id = $2",
        ctx.company_id,
        commitment_id,
    )
    if row is None:
        raise not_found("That commitment")
    c = dict(row)
    events = await ctx.conn.fetch(
        """select e.*, nullif(u.full_name, '') as actor_name from commitment_events e left join company_members m on m.id = e.actor_id
             left join users u on u.id = m.user_id where e.commitment_id = $1 order by e.created_at, e.id""",
        commitment_id,
    )
    names = {str(r["id"]): r["full_name"] for r in await ctx.conn.fetch(
        "select m.id, u.full_name from company_members m join users u on u.id = m.user_id where m.company_id = $1", ctx.company_id)}  # fmt: skip
    evidence = await ctx.conn.fetch(
        """select e.*, a.name as file_name, a.storage_key, a.content_type, a.name, m.conversation_id, nullif(u.full_name, '') as added_by_name
             from commitment_evidence e left join attachments a on a.id = e.attachment_id left join messages m on m.id = e.message_id
             left join company_members b on b.id = e.added_by left join users u on u.id = b.user_id
            where e.commitment_id = $1 order by e.created_at""",
        commitment_id,
    )
    async with ctx.elevated() as conn:  # reminder history belongs to the commitment, not only its recipient
        reminders = await conn.fetch(
            "select remind_at, sent_at from reminders where commitment_id = $1 order by remind_at",
            commitment_id,
        )
    link = None
    if c["message_id"]:
        conversation = await ctx.conn.fetchval(
            "select conversation_id from messages where id = $1", c["message_id"]
        )
        link = SourceLink(kind="message", label="Open the conversation" if conversation else "From a conversation you're not in",
                          path=f"/messages/{conversation}?m={c['message_id']}" if conversation else None, url=None)  # fmt: skip
    elif c["meeting_id"]:
        title = await ctx.conn.fetchval("select title from meetings where id = $1", c["meeting_id"])
        link = SourceLink(
            kind="meeting",
            label=title or "A meeting you weren't in",
            path=f"/meetings/{c['meeting_id']}" if title else None,
            url=None,
        )
    elif c["source_url"]:
        link = SourceLink(kind="external", label="Open the original", path=None, url=c["source_url"])
    responsible = c["responsible_id"] == ctx.member_id
    requester = ctx.can("commitments.manage") or ctx.member_id in (
        c["requested_by_id"],
        c["created_by"],
        c["expected_by_id"],
    )
    return CommitmentDetail(
        **{k: v for k, v in c.items() if k in CommitmentDetail.model_fields},
        source_link=link,
        events=[
            {
                **dict(e),
                "from_value": names.get(e["from_value"], e["from_value"]),
                "to_value": names.get(e["to_value"], e["to_value"]),
            }
            for e in events
        ],
        evidence=[
            {
                **dict(e),
                "url": storage.file_url(e)
                if e["storage_key"]
                else f"/messages/{e['conversation_id']}?m={e['message_id']}"
                if e["conversation_id"]
                else e["url"],
            }
            for e in evidence
        ],
        reminders=[dict(r) for r in reminders],
        actions=service.allowed_actions(c["stored"], responsible=responsible, requester=requester),
        can_edit=c["stored"] not in ("completed", "cancelled")
        and (requester or (responsible and c["stored"] == "pending_confirmation")),
    )


@router.get("/commitments/{commitment_id}")
async def get_commitment(commitment_id: UUID, ctx: Ctx) -> CommitmentDetail:
    return await load(ctx, commitment_id)


@router.post("/commitments", status_code=201)
async def create_commitment(data: CommitmentCreate, ctx: Ctx) -> CommitmentDetail:
    responsible = data.responsible_id or ctx.member_id
    await visible_members(ctx, [m for m in {responsible, data.expected_by_id} if m])
    quote, source = data.source_quote, "extension" if data.from_extension else "manual"
    if data.message_id:
        body = await ctx.conn.fetchval(
            "select body from messages where company_id = $1 and id = $2 and deleted_at is null",
            ctx.company_id,
            data.message_id,
        )
        if body is None:
            raise not_found("That message")
        quote, source = body[:2000], "message"
    async with ctx.elevated() as conn:
        cid = await service.create(
            conn, ctx.company_id, title=data.title, description=data.description, actor_id=ctx.member_id, responsible_id=responsible,
            requested_by_id=ctx.member_id if responsible != ctx.member_id else None, expected_by_id=data.expected_by_id,
            expected_by_name=data.expected_by_name or None, project_id=data.project_id, due_at=data.due_at, priority=data.priority,
            agreed=responsible == ctx.member_id, source=source, quote=quote, message_id=data.message_id,
            source_url=str(data.source_url) if data.source_url else None, reminder_offsets=data.reminder_offsets_minutes,
        )  # fmt: skip
    return await load(ctx, cid)


@router.patch("/commitments/{commitment_id}")
async def update_commitment(commitment_id: UUID, data: CommitmentUpdate, ctx: Ctx) -> CommitmentDetail:
    current = await load(ctx, commitment_id)
    if not current.can_edit:
        raise forbidden("Only the person who asked for this can change it.")
    changes = {k: v for k, v in data.model_dump(exclude_unset=True).items() if getattr(current, k) != v}
    for required in ("title", "description", "priority", "reminder_offsets_minutes", "responsible_id"):
        if changes.get(required, "") is None:
            del changes[required]
    if not changes:
        return current
    new_owner = changes.get("responsible_id")
    if new_owner:
        await visible_members(ctx, [new_owner])
    async with ctx.elevated() as conn:
        sets = ", ".join(
            f"{col} = ${i}{'::commitment_priority' if col == 'priority' else ''}"
            for i, col in enumerate(changes, 2)
        )
        # A new owner hasn't agreed to anything yet.
        if new_owner and new_owner != ctx.member_id:
            sets += ", status = 'pending_confirmation'"
        elif new_owner:
            sets += ", status = 'confirmed'"
        await conn.execute(f"update commitments set {sets} where id = $1", commitment_id, *changes.values())
        await service.sync_reminders(conn, commitment_id)
        if new_owner and new_owner != ctx.member_id:
            await notify(
                conn,
                ctx.company_id,
                [new_owner],
                "commitment_assigned",
                f"Please confirm: {data.title or current.title}",
                None,
                "commitment",
                commitment_id,
            )
        elif (
            not new_owner
            and current.responsible_id != ctx.member_id
            and changes.keys() & {"title", "due_at", "description"}
        ):
            await notify(
                conn,
                ctx.company_id,
                [current.responsible_id],
                "commitment_changed",
                f"{ctx.name} changed: {data.title or current.title}",
                None,
                "commitment",
                commitment_id,
            )
        await service.changed(conn, ctx.company_id, commitment_id)
    return await load(ctx, commitment_id)


@router.post("/commitments/{commitment_id}/actions")
async def act(commitment_id: UUID, data: ActionInput, ctx: Ctx) -> CommitmentDetail:
    if not await ctx.conn.fetchval(
        "select 1 from commitments where company_id = $1 and id = $2", ctx.company_id, commitment_id
    ):
        raise not_found("That commitment")
    async with ctx.elevated() as conn:
        await service.act(
            conn, ctx.company_id, commitment_id, data.action, member_id=ctx.member_id, member_name=ctx.name,
            can_manage=ctx.can("commitments.manage"), due_at=data.due_at, note=data.note,
        )  # fmt: skip
    return await load(ctx, commitment_id)


@router.post("/commitments/{commitment_id}/notes", status_code=201)
async def add_note(commitment_id: UUID, data: NoteInput, ctx: Ctx) -> CommitmentDetail:
    current = await load(ctx, commitment_id)
    async with ctx.elevated() as conn:
        await service.add_note(conn, ctx.company_id, commitment_id, ctx.member_id, data.note)
        others = {current.responsible_id, current.requested_by_id} - {ctx.member_id}
        await notify(
            conn,
            ctx.company_id,
            others,
            "commitment_note",
            f"{ctx.name} on: {current.title}",
            data.note,
            "commitment",
            commitment_id,
        )
        await service.changed(conn, ctx.company_id, commitment_id)
    return await load(ctx, commitment_id)


@router.post("/commitments/{commitment_id}/evidence", status_code=201)
async def add_evidence(commitment_id: UUID, data: EvidenceInput, ctx: Ctx) -> CommitmentDetail:
    current = await load(ctx, commitment_id)
    if current.responsible_id != ctx.member_id and not current.can_edit and not ctx.can("commitments.manage"):
        raise forbidden("Only people involved in this commitment can add evidence.")
    needs = {"link": data.url, "file": data.attachment_id, "message": data.message_id, "note": data.note}[
        data.kind
    ]
    if not needs:
        raise ApiError(422, "missing", "Add the link, file, message or note.")
    if data.attachment_id and not await ctx.conn.fetchval(
        "select 1 from attachments where id = $1 and uploaded_by = $2", data.attachment_id, ctx.member_id
    ):
        raise not_found("That file")
    if data.message_id and not await ctx.conn.fetchval(
        "select 1 from messages where id = $1 and company_id = $2", data.message_id, ctx.company_id
    ):
        raise not_found("That message")
    async with ctx.elevated() as conn:
        await conn.execute(
            """insert into commitment_evidence (company_id, commitment_id, kind, url, attachment_id, message_id, note, added_by)
               values ($1, $2, $3, $4, $5, $6, $7, $8)""",
            ctx.company_id, commitment_id, data.kind, str(data.url) if data.url else None, data.attachment_id, data.message_id, data.note, ctx.member_id,
        )  # fmt: skip
        await service.add_note(
            conn, ctx.company_id, commitment_id, ctx.member_id, data.note or f"Added a {data.kind}", "evidence"
        )
        await service.changed(conn, ctx.company_id, commitment_id)
    return await load(ctx, commitment_id)
