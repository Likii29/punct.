import hashlib
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime, BaseModel, EmailStr, Field, StringConstraints

from ..context import Ctx, Workspace
from ..db import db
from ..errors import ApiError, forbidden, not_found
from ..rate_limit import limit
from ..services import scheduling
from ..services.integrations import base, google
from ..services.notify import notify
from ..validation import Input
from .conversations import visible_members

router = APIRouter(prefix="/companies/{company_id}", tags=["calendar"])
public = APIRouter(tags=["calendar"])

Response_ = Literal["pending", "accepted", "declined", "tentative"]


class CalendarEvent(BaseModel):
    kind: Literal["meeting", "appointment", "commitment", "google"]
    id: UUID | None
    title: str
    starts_at: datetime
    ends_at: datetime
    status: str | None = None
    my_response: Response_ | None = None
    url: str | None = None


class Calendar(BaseModel):
    events: list[CalendarEvent]
    google_error: str | None


class Participant(BaseModel):
    id: UUID
    name: str
    response: Response_
    guest: bool


class Appointment(BaseModel):
    id: UUID
    title: str
    description: str
    location: str | None
    status: str
    starts_at: datetime
    ends_at: datetime
    organizer_id: UUID | None
    organizer_name: str | None
    participants: list[Participant]
    my_response: Response_ | None


class AppointmentInput(Input):
    title: Annotated[str, StringConstraints(min_length=2, max_length=160)]
    description: Annotated[str, StringConstraints(max_length=2000)] = ""
    location: Annotated[str, StringConstraints(max_length=300)] | None = None
    starts_at: AwareDatetime
    duration_minutes: Annotated[int, Field(ge=10, le=480)] = 30
    member_ids: Annotated[list[UUID], Field(max_length=50)] = []
    guest_emails: Annotated[list[EmailStr], Field(max_length=20)] = []


class GuestInvite(BaseModel):
    email: str
    link: str
    email_status: str


class AppointmentCreated(BaseModel):
    appointment: Appointment
    guest_invites: list[GuestInvite]
    conflict: bool


class RescheduleInput(Input):
    starts_at: AwareDatetime


class RespondInput(Input):
    response: Literal["accepted", "declined"]


class SlotsInput(Input):
    member_ids: Annotated[list[UUID], Field(max_length=50)] = []
    start: AwareDatetime
    end: AwareDatetime
    duration_minutes: Annotated[int, Field(ge=10, le=480)] = 30


async def calendar_events(ctx: Workspace, start: datetime, end: datetime) -> list[CalendarEvent]:
    rows = await ctx.conn.fetch(
        """select 'meeting' as kind, m.id, m.title, m.starts_at, m.ends_at, m.status::text,
                  (select p.response::text from meeting_participants p where p.meeting_id = m.id and p.member_id = $2) as my_response
             from meetings m where m.company_id = $1 and m.status <> 'cancelled' and m.starts_at < $4 and m.ends_at > $3
           union all
           select 'appointment', a.id, a.title, a.starts_at, a.ends_at, a.status::text,
                  (select p.response::text from appointment_participants p where p.appointment_id = a.id and p.member_id = $2)
             from appointments a where a.company_id = $1 and a.status <> 'cancelled' and a.starts_at < $4 and a.ends_at > $3
           union all
           select 'commitment', c.id, c.title, c.due_at, c.due_at, c.status::text, null from commitments c
            where c.company_id = $1 and c.responsible_id = $2 and c.status not in ('completed', 'cancelled') and c.due_at >= $3 and c.due_at < $4
            order by starts_at""",
        ctx.company_id, ctx.member_id, start, end,
    )  # fmt: skip
    return [CalendarEvent(**dict(r)) for r in rows]


@router.get("/calendar")
async def get_calendar(
    ctx: Ctx, start: Annotated[AwareDatetime, Query()], end: Annotated[AwareDatetime, Query()]
) -> Calendar:
    if not timedelta(0) < end - start <= timedelta(days=62):
        raise ApiError(422, "bad_range", "Choose a range of up to two months.")
    events, error = await calendar_events(ctx, start, end), None
    if i := await base.find(ctx.conn, ctx.company_id, "google_calendar", ctx.member_id):
        ours = {
            r[0]
            for r in await ctx.conn.fetch(
                "select google_event_id from appointments where company_id = $1 and google_event_id is not null",
                ctx.company_id,
            )
        }
        try:
            for e in await google.events(i["id"], start, end):
                if e["id"] not in ours:
                    events.append(
                        CalendarEvent(
                            kind="google",
                            id=None,
                            title=e.get("summary") or "Busy",
                            starts_at=e["start"]["dateTime"],
                            ends_at=e["end"]["dateTime"],
                            url=e.get("htmlLink"),
                        )
                    )
        except base.IntegrationError as e:
            error = str(e)
    return Calendar(events=sorted(events, key=lambda x: x.starts_at), google_error=error)


async def find_slots(
    ctx: Workspace, members: list[UUID], start: datetime, end: datetime, minutes: int
) -> list[scheduling.Interval]:
    end = min(end, start + timedelta(days=31))
    everyone = [ctx.member_id, *await visible_members(ctx, members)]
    async with ctx.elevated() as conn:
        taken = await scheduling.busy(conn, everyone, start, end) + await google.busy(
            conn, ctx.company_id, everyone, start, end
        )
    return scheduling.free_slots(taken, start, end, minutes, ctx.timezone)


@router.post("/calendar/slots")
async def slots(data: SlotsInput, ctx: Ctx) -> list[datetime]:
    """Free times in working hours for everyone listed. Shows that people are busy, never why."""
    return [a for a, _ in await find_slots(ctx, data.member_ids, data.start, data.end, data.duration_minutes)]


async def load(ctx: Workspace, appointment_id: UUID) -> Appointment:
    a = await ctx.conn.fetchrow(
        """select a.*, a.status::text as status_text, nullif(u.full_name, '') as organizer_name from appointments a left join company_members m on m.id = a.organizer_id
             left join users u on u.id = m.user_id where a.company_id = $1 and a.id = $2""",
        ctx.company_id, appointment_id,
    )  # fmt: skip
    if a is None:
        raise not_found("That appointment")
    people = await ctx.conn.fetch(
        """select p.id, p.member_id, coalesce(nullif(u.full_name, ''), u.email::text, p.guest_name, p.guest_email::text, 'A teammate') as name, p.response::text, p.member_id is null as guest
             from appointment_participants p left join company_members m on m.id = p.member_id left join users u on u.id = m.user_id where p.appointment_id = $1 order by guest, name""",
        appointment_id,
    )
    mine = next((p["response"] for p in people if p["member_id"] == ctx.member_id), None)
    return Appointment(
        **{**dict(a), "status": a["status_text"]}, participants=[dict(p) for p in people], my_response=mine
    )


@router.get("/appointments/{appointment_id}")
async def get_appointment(appointment_id: UUID, ctx: Ctx) -> Appointment:
    return await load(ctx, appointment_id)


@router.post("/appointments", status_code=201, dependencies=[Depends(limit("appointment", 40, 3600))])
async def create_appointment(data: AppointmentInput, ctx: Ctx) -> AppointmentCreated:
    members = await visible_members(ctx, data.member_ids)
    end = data.starts_at + timedelta(minutes=data.duration_minutes)
    async with ctx.elevated() as conn:
        clash = await scheduling.conflicts(conn, [ctx.member_id, *members], data.starts_at, end)
        aid, sent = await scheduling.create_appointment(
            conn, ctx.company_id, organizer_id=ctx.member_id, organizer_name=ctx.name, title=data.title, description=data.description, location=data.location,
            starts_at=data.starts_at, ends_at=end, tz=ctx.timezone, members=members, guests=[scheduling.Guest(e) for e in dict.fromkeys(data.guest_emails)],
        )  # fmt: skip
    return AppointmentCreated(appointment=await load(ctx, aid), guest_invites=sent, conflict=clash)


async def organized(ctx: Workspace, appointment_id: UUID) -> Appointment:
    a = await load(ctx, appointment_id)
    if a.organizer_id != ctx.member_id:
        raise forbidden("Only the organizer can change this appointment.")
    if a.status == "cancelled" or a.starts_at <= datetime.now(UTC):
        raise ApiError(409, "closed", "This appointment can no longer be changed.")
    return a


@router.post("/appointments/{appointment_id}/reschedule")
async def reschedule(appointment_id: UUID, data: RescheduleInput, ctx: Ctx) -> Appointment:
    """Moves it and asks everyone again, because agreeing to one time isn't agreeing to another."""
    a = await organized(ctx, appointment_id)
    if data.starts_at <= datetime.now(UTC):
        raise ApiError(422, "bad_time", "Choose a time in the future.")
    async with ctx.elevated() as conn:
        await conn.execute(
            "update appointments set starts_at = $2, ends_at = $3, reminded_at = null where id = $1",
            appointment_id,
            data.starts_at,
            data.starts_at + (a.ends_at - a.starts_at),
        )
        rows = await conn.fetch(
            "update appointment_participants set response = 'pending', responded_at = null where appointment_id = $1 returning member_id, guest_name, guest_email::text",
            appointment_id,
        )
        await scheduling.settle(conn, appointment_id)
        text = scheduling.when_text(data.starts_at, ctx.timezone)
        await notify(
            conn,
            ctx.company_id,
            [r["member_id"] for r in rows],
            "appointment_request",
            f"New time for {a.title}",
            text,
            "appointment",
            appointment_id,
        )
        guests = [scheduling.Guest(r["guest_email"], r["guest_name"]) for r in rows if r["guest_email"]]
        await conn.execute(
            "delete from appointment_participants where appointment_id = $1 and guest_email is not null",
            appointment_id,
        )
        for g in guests:
            await scheduling.invite_guest(
                conn,
                ctx.company_id,
                appointment_id,
                g,
                ctx.name,
                f"New time: {a.title}",
                data.starts_at,
                ctx.timezone,
            )
        await scheduling.appointment_changed(conn, appointment_id)
    return await load(ctx, appointment_id)


@router.post("/appointments/{appointment_id}/cancel")
async def cancel(appointment_id: UUID, ctx: Ctx) -> Appointment:
    a = await organized(ctx, appointment_id)
    async with ctx.elevated() as conn:
        await conn.execute("update appointments set status = 'cancelled' where id = $1", appointment_id)
        rows = await conn.fetch(
            "select member_id from appointment_participants where appointment_id = $1", appointment_id
        )
        await notify(
            conn,
            ctx.company_id,
            [r["member_id"] for r in rows],
            "appointment_cancelled",
            f"{ctx.name} cancelled: {a.title}",
            None,
            "appointment",
            appointment_id,
        )
        await scheduling.appointment_changed(conn, appointment_id)
    return await load(ctx, appointment_id)


@router.post("/appointments/{appointment_id}/respond")
async def respond(appointment_id: UUID, data: RespondInput, ctx: Ctx) -> Appointment:
    await load(ctx, appointment_id)
    pid = await ctx.conn.fetchval(
        "select id from appointment_participants where appointment_id = $1 and member_id = $2",
        appointment_id,
        ctx.member_id,
    )
    if pid is None:
        raise not_found("Your invitation")
    async with ctx.elevated() as conn:
        await scheduling.respond(conn, pid, data.response)
    return await load(ctx, appointment_id)


# ---------------------------------------------------------------- guests answer from their own link
class RsvpToken(Input):
    token: Annotated[str, StringConstraints(min_length=20, max_length=100)]


class RsvpAnswer(RsvpToken):
    response: Literal["accepted", "declined"]


class Rsvp(BaseModel):
    company_name: str
    organizer_name: str | None
    title: str
    description: str
    location: str | None
    starts_at: datetime
    ends_at: datetime
    status: str
    response: Response_


async def _rsvp(conn, token: str):
    row = await conn.fetchrow(
        """select p.id as pid, p.response::text, a.*, a.status::text as status_text, c.name as company_name, nullif(u.full_name, '') as organizer_name
             from appointment_participants p join appointments a on a.id = p.appointment_id join companies c on c.id = a.company_id
             left join company_members m on m.id = a.organizer_id left join users u on u.id = m.user_id where p.token_hash = $1""",
        hashlib.sha256(token.encode()).hexdigest(),
    )
    if row is None:
        raise ApiError(404, "invalid", "This invitation link isn't valid any more.")
    return row


@public.post("/rsvp/preview", dependencies=[Depends(limit("rsvp", 30, 60))])
async def rsvp_preview(data: RsvpToken) -> Rsvp:
    async with db.as_system() as conn:
        r = await _rsvp(conn, data.token)
    return Rsvp(**{**dict(r), "status": r["status_text"]})


@public.post("/rsvp/answer", dependencies=[Depends(limit("rsvp", 30, 60))])
async def rsvp_answer(data: RsvpAnswer) -> Rsvp:
    async with db.as_system() as conn:
        r = await _rsvp(conn, data.token)
        await scheduling.respond(conn, r["pid"], data.response)
        r = await _rsvp(conn, data.token)
    return Rsvp(**{**dict(r), "status": r["status_text"]})
