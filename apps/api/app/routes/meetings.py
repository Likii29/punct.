from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Depends, Form, Header, UploadFile
from livekit.api import TwirpError
from pydantic import AwareDatetime, BaseModel, Field, StringConstraints

from ..config import get_settings
from ..context import Ctx, Workspace
from ..db import db
from ..errors import ApiError, forbidden, not_found
from ..rate_limit import limit
from ..services import storage, video
from ..services.ai import llm
from ..services.ai.agents import meeting_changed
from ..services.jobs import enqueue
from ..services.notify import notify
from ..services.scheduling import when_text
from ..validation import Input
from .conversations import visible_members

router = APIRouter(prefix="/companies/{company_id}/meetings", tags=["meetings"])
public = APIRouter(prefix="/guest", tags=["meetings"])

Title = Annotated[str, StringConstraints(min_length=1, max_length=160)]


class Participant(BaseModel):
    id: UUID
    member_id: UUID | None
    name: str
    response: str
    joined: bool
    agreed_to_ai: bool


class Note(BaseModel):
    id: UUID
    kind: Literal["decision", "question", "follow_up", "note"]
    content: str
    author: str | None


class TranscriptLine(BaseModel):
    id: UUID
    speaker_name: str
    content: str
    starts_ms: int


class MeetingCommitment(BaseModel):
    id: UUID
    ref_number: int
    title: str
    status: str
    responsible_name: str | None
    due_at: datetime | None


class Meeting(BaseModel):
    id: UUID
    title: str
    agenda: str | None
    status: Literal["scheduled", "live", "ended", "cancelled"]
    starts_at: datetime
    ends_at: datetime
    started_at: datetime | None
    ended_at: datetime | None
    host_id: UUID | None
    host_name: str | None
    transcription_enabled: bool
    recording: bool
    source: str | None
    participant_count: int
    my_response: str | None


class MeetingDetail(Meeting):
    participants: list[Participant]
    overview: str | None
    notes: list[Note]
    transcript: list[TranscriptLine]
    commitments: list[MeetingCommitment]
    guest_link: str | None
    can_transcribe: bool
    can_record: bool
    analysis_pending: bool


class MeetingInput(Input):
    title: Title
    agenda: Annotated[str, StringConstraints(max_length=2000)] | None = None
    starts_at: AwareDatetime | None = None  # none: start now
    duration_minutes: Annotated[int, Field(ge=5, le=480)] = 30
    member_ids: Annotated[list[UUID], Field(max_length=100)] = []
    project_id: UUID | None = None
    transcription: bool = False


class MeetingUpdate(Input):
    title: Title | None = None
    agenda: Annotated[str, StringConstraints(max_length=2000)] | None = None
    starts_at: AwareDatetime | None = None
    duration_minutes: Annotated[int, Field(ge=5, le=480)] | None = None
    add_member_ids: list[UUID] = []


class JoinInput(Input):
    acknowledge_ai: bool = False


class Joined(BaseModel):
    token: str
    url: str
    participant_id: UUID
    started_at: datetime


class ChatMessage(BaseModel):
    id: UUID
    sender_name: str
    body: str
    created_at: datetime


class ChatInput(Input):
    body: Annotated[str, StringConstraints(min_length=1, max_length=2000)]


class NoteInput(Input):
    content: Annotated[str, StringConstraints(min_length=1, max_length=2000)]
    kind: Literal["decision", "question", "follow_up", "note"] = "note"


class RespondInput(Input):
    response: Literal["accepted", "declined", "tentative"]


class Toggle(Input):
    on: bool


NAME = "coalesce(nullif(u.full_name, ''), u.email::text)"
LIST = f"""
  select m.id, m.title, m.agenda, m.status::text, m.starts_at, m.ends_at, m.started_at, m.ended_at, m.host_id, {NAME} as host_name,
         m.transcription_enabled, m.recording_egress_id is not null as recording, m.external_source as source, m.guest_code, m.recording_enabled,
         (select count(*) from meeting_participants p where p.meeting_id = m.id) as participant_count,
         (select p.response::text from meeting_participants p where p.meeting_id = m.id and p.member_id = $2) as my_response
    from meetings m left join company_members h on h.id = m.host_id left join users u on u.id = h.user_id where m.company_id = $1"""


@router.get("")
async def list_meetings(ctx: Ctx, when: Literal["upcoming", "past"] = "upcoming") -> list[Meeting]:
    clause = (
        "m.status in ('scheduled', 'live') and m.ends_at > now() - interval '2 hours' order by m.starts_at"
        if when == "upcoming"
        else "(m.status = 'ended' or (m.status = 'scheduled' and m.ends_at <= now() - interval '2 hours')) order by m.starts_at desc"
    )
    return [
        Meeting(**dict(r))
        for r in await ctx.conn.fetch(f"{LIST} and {clause} limit 100", ctx.company_id, ctx.member_id)
    ]


async def basic(ctx: Workspace, meeting_id: UUID) -> asyncpg.Record:
    row = await ctx.conn.fetchrow(f"{LIST} and m.id = $3", ctx.company_id, ctx.member_id, meeting_id)
    if row is None:
        raise not_found("That meeting")
    return row


async def as_host(ctx: Workspace, meeting_id: UUID) -> asyncpg.Record:
    m = await basic(ctx, meeting_id)
    if m["host_id"] != ctx.member_id:
        raise forbidden("Only the host can do that.")
    return m


@router.get("/{meeting_id}")
async def get_meeting(meeting_id: UUID, ctx: Ctx) -> MeetingDetail:
    m = await basic(ctx, meeting_id)
    people = await ctx.conn.fetch(
        f"""select p.id, p.member_id, coalesce({NAME}, p.guest_name, 'Guest') as name, p.response::text, p.joined_at is not null and p.left_at is null as joined,
                   p.ai_notice_acknowledged_at is not null as agreed_to_ai from meeting_participants p left join company_members c on c.id = p.member_id
              left join users u on u.id = c.user_id where p.meeting_id = $1 order by p.created_at""",
        meeting_id,
    )
    notes = await ctx.conn.fetch(
        f"select n.id, n.kind, n.content, {NAME} as author from meeting_notes n left join company_members c on c.id = n.created_by left join users u on u.id = c.user_id where n.meeting_id = $1 order by n.created_at",
        meeting_id,
    )
    lines = await ctx.conn.fetch(
        "select id, speaker_name, content, starts_ms from meeting_transcripts where meeting_id = $1 order by starts_ms, created_at limit 5000",
        meeting_id,
    )
    items = await ctx.conn.fetch(
        f"select k.id, k.ref_number, k.title, k.status::text, k.due_at, {NAME} as responsible_name from commitments k left join company_members c on c.id = k.responsible_id left join users u on u.id = c.user_id where k.meeting_id = $1 order by k.ref_number",
        meeting_id,
    )
    async with ctx.elevated() as conn:
        pending = await conn.fetchval(
            "select exists (select 1 from jobs where failed_at is null and kind in ('summarize_meeting', 'transcribe', 'zoom_transcript') and $1 in (payload ->> 'id', payload ->> 'meeting_id'))",
            str(meeting_id),
        )
    return MeetingDetail(
        **dict(m), participants=[dict(p) for p in people], notes=[dict(n) for n in notes], transcript=[dict(x) for x in lines], commitments=[dict(i) for i in items],
        overview=await ctx.conn.fetchval("select overview from meeting_summaries where meeting_id = $1", meeting_id),
        guest_link=f"{get_settings().web_url}/join/{m['guest_code']}" if m["guest_code"] and m["status"] in ("scheduled", "live") else None,
        can_transcribe=await llm.allowed(ctx.conn, ctx.company_id), can_record=get_settings().recording_configured, analysis_pending=pending,
    )  # fmt: skip


@router.post("", status_code=201)
async def create_meeting(data: MeetingInput, ctx: Ctx) -> Meeting:
    now = datetime.now(UTC)
    if data.starts_at and data.starts_at < now - timedelta(minutes=5):
        raise ApiError(422, "bad_time", "Choose a time in the future.")
    start = data.starts_at or now
    members = [m for m in await visible_members(ctx, data.member_ids) if m != ctx.member_id]
    if data.transcription and not await llm.allowed(ctx.conn, ctx.company_id):
        raise ApiError(
            422,
            "ai_unavailable",
            "Transcription isn't available: AI is off for this workspace or not set up on this server.",
        )
    async with ctx.elevated() as conn:
        mid = await conn.fetchval(
            """insert into meetings (company_id, title, agenda, host_id, project_id, starts_at, ends_at, transcription_enabled) values ($1, $2, $3, $4, $5, $6, $7, $8) returning id""",
            ctx.company_id, data.title, data.agenda or None, ctx.member_id, data.project_id, start, start + timedelta(minutes=data.duration_minutes), data.transcription,
        )  # fmt: skip
        await conn.executemany("insert into meeting_participants (company_id, meeting_id, member_id, response) values ($1, $2, $3, $4::attendance_response)",
                               [(ctx.company_id, mid, ctx.member_id, "accepted"), *((ctx.company_id, mid, m, "pending") for m in members)])  # fmt: skip
        text = when_text(start, ctx.timezone) if data.starts_at else "Starting now"
        await notify(
            conn,
            ctx.company_id,
            members,
            "meeting_invite",
            f"{ctx.name} invited you to {data.title}",
            text,
            "meeting",
            mid,
        )
        await meeting_changed(conn, mid)
    return Meeting(**dict(await basic(ctx, mid)))


@router.patch("/{meeting_id}")
async def update_meeting(meeting_id: UUID, data: MeetingUpdate, ctx: Ctx) -> Meeting:
    m = await as_host(ctx, meeting_id)
    if m["status"] not in ("scheduled", "live"):
        raise ApiError(409, "closed", "This meeting is over.")
    start = data.starts_at or m["starts_at"]
    length = (
        timedelta(minutes=data.duration_minutes) if data.duration_minutes else m["ends_at"] - m["starts_at"]
    )
    if data.starts_at and data.starts_at < datetime.now(UTC):
        raise ApiError(422, "bad_time", "Choose a time in the future.")
    added = [x for x in await visible_members(ctx, data.add_member_ids) if x != ctx.member_id]
    async with ctx.elevated() as conn:
        await conn.execute("update meetings set title = coalesce($2, title), agenda = coalesce($3, agenda), starts_at = $4, ends_at = $5, reminded_at = case when $6 then null else reminded_at end where id = $1",
                           meeting_id, data.title, data.agenda, start, start + length, bool(data.starts_at))  # fmt: skip
        if data.starts_at:
            rows = await conn.fetch(
                "update meeting_participants set response = 'pending' where meeting_id = $1 and member_id <> $2 returning member_id",
                meeting_id,
                ctx.member_id,
            )
            await notify(
                conn,
                ctx.company_id,
                [r["member_id"] for r in rows],
                "meeting_invite",
                f"New time for {data.title or m['title']}",
                when_text(start, ctx.timezone),
                "meeting",
                meeting_id,
            )
        await conn.executemany(
            "insert into meeting_participants (company_id, meeting_id, member_id) values ($1, $2, $3) on conflict do nothing",
            [(ctx.company_id, meeting_id, x) for x in added],
        )
        await notify(
            conn,
            ctx.company_id,
            added,
            "meeting_invite",
            f"{ctx.name} invited you to {data.title or m['title']}",
            when_text(start, ctx.timezone),
            "meeting",
            meeting_id,
        )
        await meeting_changed(conn, meeting_id)
    return Meeting(**dict(await basic(ctx, meeting_id)))


@router.post("/{meeting_id}/cancel", status_code=204)
async def cancel_meeting(meeting_id: UUID, ctx: Ctx) -> None:
    m = await as_host(ctx, meeting_id)
    async with ctx.elevated() as conn:
        await conn.execute(
            "update meetings set status = 'cancelled' where id = $1 and status = 'scheduled'", meeting_id
        )
        rows = await conn.fetch("select member_id from meeting_participants where meeting_id = $1", meeting_id)
        await notify(
            conn,
            ctx.company_id,
            {r["member_id"] for r in rows} - {ctx.member_id},
            "meeting_cancelled",
            f"{ctx.name} cancelled {m['title']}",
            None,
            "meeting",
            meeting_id,
        )
        await meeting_changed(conn, meeting_id)


@router.post("/{meeting_id}/respond", status_code=204)
async def respond(meeting_id: UUID, data: RespondInput, ctx: Ctx) -> None:
    await basic(ctx, meeting_id)
    async with ctx.elevated() as conn:
        await conn.execute(
            "update meeting_participants set response = $3::attendance_response where meeting_id = $1 and member_id = $2",
            meeting_id,
            ctx.member_id,
            data.response,
        )
        await meeting_changed(conn, meeting_id)


# ---------------------------------------------------------------- in the room
async def enter(
    conn: asyncpg.Connection, meeting_id: UUID, participant_id: UUID, acknowledged: bool
) -> asyncpg.Record:
    """Shared by members and guests. Nobody enters a transcribed or recorded meeting without agreeing to it."""
    m = await conn.fetchrow("select *, status::text as s from meetings where id = $1 for update", meeting_id)
    if m["s"] in ("ended", "cancelled"):
        raise ApiError(410, "over", "This meeting is over.")
    if m["starts_at"] > datetime.now(UTC) + timedelta(minutes=15):
        raise ApiError(425, "early", "You can join from 15 minutes before the start.")
    if (m["transcription_enabled"] or m["recording_egress_id"]) and not acknowledged:
        raise ApiError(428, "ai_notice", "This meeting is being transcribed or recorded. Agree to continue.")
    await conn.execute(
        "update meeting_participants set joined_at = coalesce(joined_at, now()), left_at = null, ai_notice_acknowledged_at = case when $2 then coalesce(ai_notice_acknowledged_at, now()) else ai_notice_acknowledged_at end where id = $1",
        participant_id,
        acknowledged,
    )
    m = await conn.fetchrow(
        "update meetings set status = 'live', started_at = coalesce(started_at, now()) where id = $1 returning *",
        meeting_id,
    )
    await meeting_changed(conn, meeting_id)
    return m


@router.post("/{meeting_id}/join")
async def join(meeting_id: UUID, data: JoinInput, ctx: Ctx) -> Joined:
    m = await basic(ctx, meeting_id)
    token = video.token(meeting_id, f"m:{ctx.member_id}", ctx.name, host=m["host_id"] == ctx.member_id)
    async with ctx.elevated() as conn:
        pid = await conn.fetchval(
            "insert into meeting_participants (company_id, meeting_id, member_id, response) values ($1, $2, $3, 'accepted') on conflict (meeting_id, member_id) do update set response = 'accepted' returning id",
            ctx.company_id,
            meeting_id,
            ctx.member_id,
        )
        row = await enter(conn, meeting_id, pid, data.acknowledge_ai)
    return Joined(token=token, url=get_settings().livekit_url, participant_id=pid, started_at=row["started_at"])


@router.post("/{meeting_id}/leave", status_code=204)
async def leave(meeting_id: UUID, ctx: Ctx) -> None:
    async with ctx.elevated() as conn:
        await conn.execute(
            "update meeting_participants set left_at = now() where meeting_id = $1 and member_id = $2",
            meeting_id,
            ctx.member_id,
        )
        await meeting_changed(conn, meeting_id)


async def finish(conn: asyncpg.Connection, meeting_id: UUID) -> None:
    """Ends a meeting and hands it to the meeting agent. Call elevated or as system."""
    row = await conn.fetchrow(
        "update meetings set status = 'ended', ended_at = now(), recording_egress_id = null where id = $1 and status = 'live' returning transcription_enabled",
        meeting_id,
    )
    if row is None:
        return
    await conn.execute(
        "update meeting_participants set left_at = coalesce(left_at, now()) where meeting_id = $1 and joined_at is not null",
        meeting_id,
    )
    if await conn.fetchval(
        "select exists (select 1 from meeting_transcripts where meeting_id = $1) or $2",
        meeting_id,
        row["transcription_enabled"],
    ):
        await enqueue(
            conn, "summarize_meeting", {"id": meeting_id}, key=f"summarize_meeting:{meeting_id}", delay=8
        )
    await enqueue(conn, "close_room", {"id": meeting_id})
    await meeting_changed(conn, meeting_id)


@router.post("/{meeting_id}/end", status_code=204)
async def end(meeting_id: UUID, ctx: Ctx) -> None:
    await as_host(ctx, meeting_id)
    async with ctx.elevated() as conn:
        egress = await conn.fetchval("select recording_egress_id from meetings where id = $1", meeting_id)
        if egress:
            await video.stop_recording(egress)
        await finish(conn, meeting_id)


@router.post("/{meeting_id}/acknowledge", status_code=204)
async def acknowledge(meeting_id: UUID, ctx: Ctx) -> None:
    """Agreeing part-way through. Until someone agrees, their microphone is never sent for transcription."""
    async with ctx.elevated() as conn:
        await conn.execute(
            "update meeting_participants set ai_notice_acknowledged_at = coalesce(ai_notice_acknowledged_at, now()) where meeting_id = $1 and member_id = $2",
            meeting_id,
            ctx.member_id,
        )
        await meeting_changed(conn, meeting_id)


@router.post("/{meeting_id}/transcription", status_code=204)
async def set_transcription(meeting_id: UUID, data: Toggle, ctx: Ctx) -> None:
    await as_host(ctx, meeting_id)
    if data.on and not await llm.allowed(ctx.conn, ctx.company_id):
        raise ApiError(
            422,
            "ai_unavailable",
            "Transcription isn't available: AI is off for this workspace or not set up on this server.",
        )
    async with ctx.elevated() as conn:
        await conn.execute("update meetings set transcription_enabled = $2 where id = $1", meeting_id, data.on)
        await meeting_changed(conn, meeting_id)


@router.post("/{meeting_id}/recording", status_code=204)
async def set_recording(meeting_id: UUID, data: Toggle, ctx: Ctx) -> None:
    m = await as_host(ctx, meeting_id)
    async with ctx.elevated() as conn:
        egress = await conn.fetchval("select recording_egress_id from meetings where id = $1", meeting_id)
        if data.on and not egress:
            if m["status"] != "live":
                raise ApiError(409, "not_live", "Recording can start once the meeting has started.")
            waiting = await conn.fetchval(
                "select count(*) from meeting_participants where meeting_id = $1 and joined_at is not null and left_at is null and ai_notice_acknowledged_at is null",
                meeting_id,
            )
            if waiting:
                await conn.execute("update meetings set recording_enabled = true where id = $1", meeting_id)
                await meeting_changed(conn, meeting_id)
                return  # everyone is asked first; the host starts again once they have agreed
            try:
                egress, path = await video.start_recording(meeting_id, ctx.company_id)
            except TwirpError as e:
                raise ApiError(502, "recording_failed", "Recording couldn't start. Try again.") from e
            await conn.execute(
                "update meetings set recording_egress_id = $2, recording_enabled = true where id = $1",
                meeting_id,
                egress,
            )
            await ctx.audit(
                "meeting.recorded", f"Started recording {m['title']}", "meeting", meeting_id, path=path
            )
        elif not data.on and egress:
            await video.stop_recording(egress)
            await conn.execute("update meetings set recording_egress_id = null where id = $1", meeting_id)
        await meeting_changed(conn, meeting_id)


@router.delete("/{meeting_id}/participants/{participant_id}", status_code=204)
async def remove_participant(meeting_id: UUID, participant_id: UUID, ctx: Ctx) -> None:
    await as_host(ctx, meeting_id)
    async with ctx.elevated() as conn:
        p = await conn.fetchrow(
            "select member_id from meeting_participants where id = $1 and meeting_id = $2",
            participant_id,
            meeting_id,
        )
        if p is None or p["member_id"] == ctx.member_id:
            raise not_found("That participant")
        try:
            await video.remove(meeting_id, f"m:{p['member_id']}" if p["member_id"] else f"g:{participant_id}")
        except TwirpError:
            pass  # already gone from the room
        await conn.execute("update meeting_participants set left_at = now() where id = $1", participant_id)
        await meeting_changed(conn, meeting_id)


async def receive_clip(
    conn: asyncpg.Connection,
    participant_id: UUID,
    meeting_id: UUID,
    file: UploadFile,
    starts_ms: int,
    ends_ms: int,
) -> None:
    ok = await conn.fetchrow(
        """select m.company_id from meeting_participants p join meetings m on m.id = p.meeting_id
            where p.id = $1 and m.id = $2 and p.ai_notice_acknowledged_at is not null and m.transcription_enabled
              and (m.status = 'live' or m.ended_at > now() - interval '1 minute')""",
        participant_id, meeting_id,
    )  # fmt: skip
    if ok is None:
        raise ApiError(409, "not_transcribing", "This meeting isn't being transcribed.")
    data = await file.read(6 * 1024 * 1024 + 1)
    kind = storage.sniff(data, file.content_type or "")
    if len(data) > 6 * 1024 * 1024 or not kind.startswith(("audio/", "video/mp4")):
        raise ApiError(422, "bad_audio", "That isn't a usable audio clip.")
    if not 0 <= starts_ms <= ends_ms <= 24 * 3600 * 1000:
        raise ApiError(422, "bad_audio", "The clip's times are wrong.")
    key = await storage.save(ok["company_id"], data, kind)
    await enqueue(
        conn,
        "transcribe",
        {
            "participant_id": participant_id,
            "meeting_id": meeting_id,
            "key": key,
            "content_type": kind,
            "starts_ms": starts_ms,
            "ends_ms": ends_ms,
        },
    )


@router.post("/{meeting_id}/audio", status_code=204, dependencies=[Depends(limit("audio", 30, 60))])
async def upload_audio(
    meeting_id: UUID,
    ctx: Ctx,
    file: UploadFile,
    starts_ms: Annotated[int, Form()],
    ends_ms: Annotated[int, Form()],
) -> None:
    pid = await ctx.conn.fetchval(
        "select id from meeting_participants where meeting_id = $1 and member_id = $2",
        meeting_id,
        ctx.member_id,
    )
    if pid is None:
        raise not_found("That meeting")
    async with ctx.elevated() as conn:
        await receive_clip(conn, pid, meeting_id, file, starts_ms, ends_ms)


@router.get("/{meeting_id}/chat")
async def get_chat(meeting_id: UUID, ctx: Ctx) -> list[ChatMessage]:
    await basic(ctx, meeting_id)
    return [
        ChatMessage(**dict(r))
        for r in await ctx.conn.fetch(
            "select * from meeting_messages where meeting_id = $1 order by created_at limit 500", meeting_id
        )
    ]


@router.post("/{meeting_id}/chat", status_code=204, dependencies=[Depends(limit("meeting-chat", 60, 60))])
async def post_chat(meeting_id: UUID, data: ChatInput, ctx: Ctx) -> None:
    await basic(ctx, meeting_id)
    async with ctx.elevated() as conn:
        await conn.execute(
            "insert into meeting_messages (company_id, meeting_id, sender_id, sender_name, body) values ($1, $2, $3, $4, $5)",
            ctx.company_id,
            meeting_id,
            ctx.member_id,
            ctx.name,
            data.body,
        )
        await meeting_changed(conn, meeting_id)


@router.post("/{meeting_id}/notes", status_code=204)
async def add_note(meeting_id: UUID, data: NoteInput, ctx: Ctx) -> None:
    await basic(ctx, meeting_id)
    async with ctx.elevated() as conn:
        await conn.execute(
            "insert into meeting_notes (company_id, meeting_id, kind, content, created_by) values ($1, $2, $3, $4, $5)",
            ctx.company_id,
            meeting_id,
            data.kind,
            data.content,
            ctx.member_id,
        )
        await meeting_changed(conn, meeting_id)


@router.post("/{meeting_id}/summarize", status_code=204)
async def summarize_again(meeting_id: UUID, ctx: Ctx) -> None:
    m = await basic(ctx, meeting_id)
    if m["status"] != "ended" or not await llm.allowed(ctx.conn, ctx.company_id):
        raise ApiError(409, "unavailable", "A summary can't be made for this meeting right now.")
    async with ctx.elevated() as conn:
        await enqueue(conn, "summarize_meeting", {"id": meeting_id}, key=f"summarize_meeting:{meeting_id}")
        await meeting_changed(conn, meeting_id)


# ---------------------------------------------------------------- guests: the meeting link, and nothing else
class GuestCode(Input):
    code: Annotated[str, StringConstraints(min_length=20, max_length=80)]


class GuestJoin(GuestCode):
    name: Annotated[str, StringConstraints(min_length=1, max_length=80)]
    acknowledge_ai: bool = False


class GuestPreview(BaseModel):
    title: str
    company_name: str
    host_name: str | None
    status: str
    starts_at: datetime
    transcribed: bool


class GuestJoined(Joined):
    session: str


class GuestState(BaseModel):
    status: str
    transcription_enabled: bool
    recording: bool
    recording_requested: bool
    agreed_to_ai: bool
    chat: list[ChatMessage]


async def by_code(conn: asyncpg.Connection, code: str) -> asyncpg.Record:
    m = await conn.fetchrow(
        f"select m.*, m.status::text as s, c.name as company_name, {NAME} as host_name from meetings m join companies c on c.id = m.company_id left join company_members h on h.id = m.host_id left join users u on u.id = h.user_id where m.guest_code = $1",
        code,
    )
    if m is None or m["s"] == "cancelled":
        raise ApiError(404, "invalid", "This meeting link isn't valid.")
    return m


@public.post("/preview", dependencies=[Depends(limit("guest", 30, 60))])
async def guest_preview(data: GuestCode) -> GuestPreview:
    async with db.as_system() as conn:
        m = await by_code(conn, data.code)
    return GuestPreview(
        title=m["title"],
        company_name=m["company_name"],
        host_name=m["host_name"],
        status=m["s"],
        starts_at=m["starts_at"],
        transcribed=m["transcription_enabled"] or m["recording_egress_id"] is not None,
    )


@public.post("/join", dependencies=[Depends(limit("guest", 30, 60))])
async def guest_join(data: GuestJoin) -> GuestJoined:
    async with db.as_system() as conn:
        m = await by_code(conn, data.code)
        if m["s"] != "live":
            raise ApiError(
                425, "not_started", "The host hasn't started the meeting yet. Try again in a moment."
            )
        pid = await conn.fetchval(
            "insert into meeting_participants (company_id, meeting_id, guest_name, response) values ($1, $2, $3, 'accepted') returning id",
            m["company_id"],
            m["id"],
            data.name,
        )
        token = video.token(m["id"], f"g:{pid}", f"{data.name} (guest)")
        m = await enter(conn, m["id"], pid, data.acknowledge_ai)
    return GuestJoined(
        token=token,
        url=get_settings().livekit_url,
        participant_id=pid,
        started_at=m["started_at"],
        session=storage.sign(
            "guest", 6 * 3600, pt=str(pid), m=str(m["id"]), c=str(m["company_id"]), n=data.name
        ),
    )


async def guest_session(x_guest_session: Annotated[str, Header()]) -> dict:
    return storage.unsign("guest", x_guest_session)


Guest = Annotated[dict, Depends(guest_session)]


@public.get("/state")
async def guest_state(g: Guest) -> GuestState:
    async with db.as_system() as conn:
        r = await conn.fetchrow(
            "select m.*, m.status::text as s, p.ai_notice_acknowledged_at, p.left_at from meeting_participants p join meetings m on m.id = p.meeting_id where p.id = $1",
            UUID(g["pt"]),
        )
        if r is None or r["left_at"]:
            raise ApiError(410, "over", "You're no longer in this meeting.")
        chat = await conn.fetch(
            "select * from meeting_messages where meeting_id = $1 order by created_at limit 500", r["id"]
        )
    return GuestState(status=r["s"], transcription_enabled=r["transcription_enabled"], recording=r["recording_egress_id"] is not None, recording_requested=r["recording_enabled"],
                      agreed_to_ai=r["ai_notice_acknowledged_at"] is not None, chat=[dict(c) for c in chat])  # fmt: skip


@public.post("/acknowledge", status_code=204)
async def guest_acknowledge(g: Guest) -> None:
    async with db.as_system() as conn:
        await conn.execute(
            "update meeting_participants set ai_notice_acknowledged_at = coalesce(ai_notice_acknowledged_at, now()) where id = $1",
            UUID(g["pt"]),
        )
        await meeting_changed(conn, UUID(g["m"]))


@public.post("/chat", status_code=204, dependencies=[Depends(limit("guest-chat", 60, 60))])
async def guest_chat(data: ChatInput, g: Guest) -> None:
    async with db.as_system() as conn:
        if not await conn.fetchval(
            "select 1 from meeting_participants p join meetings m on m.id = p.meeting_id where p.id = $1 and p.left_at is null and m.status = 'live'",
            UUID(g["pt"]),
        ):
            raise ApiError(410, "over", "You're no longer in this meeting.")
        await conn.execute(
            "insert into meeting_messages (company_id, meeting_id, sender_name, body) values ($1, $2, $3, $4)",
            UUID(g["c"]),
            UUID(g["m"]),
            f"{g['n']} (guest)",
            data.body,
        )
        await meeting_changed(conn, UUID(g["m"]))


@public.post("/audio", status_code=204, dependencies=[Depends(limit("guest-audio", 60, 60))])
async def guest_audio(
    g: Guest, file: UploadFile, starts_ms: Annotated[int, Form()], ends_ms: Annotated[int, Form()]
) -> None:
    async with db.as_system() as conn:
        await receive_clip(conn, UUID(g["pt"]), UUID(g["m"]), file, starts_ms, ends_ms)


@public.post("/leave", status_code=204)
async def guest_leave(g: Guest) -> None:
    async with db.as_system() as conn:
        await conn.execute("update meeting_participants set left_at = now() where id = $1", UUID(g["pt"]))
        await meeting_changed(conn, UUID(g["m"]))
