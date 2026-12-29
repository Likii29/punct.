"""Suggestions from the agents, waiting for a person.

An agent can only write a proposal. Accepting one runs ordinary backend code with the
person's own permissions, using a payload validated again at that moment.
"""

from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID

import asyncpg
from pydantic import AwareDatetime, BaseModel, ConfigDict, EmailStr, Field, StringConstraints, ValidationError

from ..context import Workspace
from ..errors import ApiError, conflict, not_found
from . import commitments, scheduling
from .events import emit
from .notify import notify


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CommitmentPayload(Payload):
    title: Annotated[str, StringConstraints(min_length=2, max_length=200)]
    description: str = ""
    responsible_id: UUID | None = None
    requested_by_id: UUID | None = None
    expected_by_name: str | None = None
    due_at: AwareDatetime | None = None
    priority: str = Field("normal", pattern="^(low|normal|high|urgent)$")
    source: str = "message"
    quote: str | None = None
    source_url: str | None = None


class AppointmentPayload(Payload):
    title: Annotated[str, StringConstraints(min_length=2, max_length=160)]
    description: str = ""
    member_ids: list[UUID] = []
    guest_emails: list[EmailStr] = []
    duration_minutes: int = Field(30, ge=10, le=480)
    starts_at: AwareDatetime | None = None
    slots: list[AwareDatetime] = []
    commitment_id: UUID | None = None


class InternalMessagePayload(Payload):
    to_member_id: UUID
    body: Annotated[str, StringConstraints(min_length=1, max_length=4000)]


class EmailPayload(Payload):
    to: EmailStr
    subject: Annotated[str, StringConstraints(min_length=1, max_length=300)]
    body: Annotated[str, StringConstraints(min_length=1, max_length=20000)]
    thread_id: str | None = None


class WhatsAppPayload(Payload):
    integration_id: UUID
    to: str
    body: Annotated[str, StringConstraints(min_length=1, max_length=4000)]
    template: str | None = None
    template_language: str = "en"


class ReminderPayload(Payload):
    body: Annotated[str, StringConstraints(min_length=1, max_length=500)]
    remind_at: AwareDatetime


PAYLOADS: dict[str, type[Payload]] = {
    "commitment": CommitmentPayload, "appointment": AppointmentPayload, "internal_message": InternalMessagePayload,
    "email": EmailPayload, "whatsapp": WhatsAppPayload, "reminder": ReminderPayload,
}  # fmt: skip
REFERENCES = ("conversation_id", "message_id", "meeting_id", "external_message_id", "commitment_id")


async def propose(
    conn: asyncpg.Connection, company_id: UUID, member_id: UUID, kind: str, payload: Payload, *, agent: str, title: str,
    reason: str = "", confidence: float | None = None, dedupe_key: str | None = None, announce: bool = True, **refs: UUID | None,
) -> UUID | None:  # fmt: skip
    """Call elevated or as system. Returns None if the same suggestion was already made."""
    pid = await conn.fetchval(
        """insert into proposals (company_id, member_id, kind, agent, title, reason, payload, confidence, dedupe_key,
             conversation_id, message_id, meeting_id, external_message_id, commitment_id)
           values ($1, $2, $3::proposal_kind, $4::agent_name, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14)
           on conflict (company_id, dedupe_key) where dedupe_key is not null do nothing returning id""",
        company_id, member_id, kind, agent, title[:300], reason[:1000], payload.model_dump(mode="json"), confidence, dedupe_key,
        *(refs.get(r) for r in REFERENCES),
    )  # fmt: skip
    if pid:
        await emit(
            conn,
            [member_id],
            "proposal",
            id=pid,
            conversation_id=refs.get("conversation_id"),
            meeting_id=refs.get("meeting_id"),
        )
        if announce:
            await notify(
                conn,
                company_id,
                [member_id],
                "proposal",
                f"Suggestion: {title}",
                reason or None,
                "proposal",
                pid,
            )
    return pid


async def accept(ctx: Workspace, proposal_id: UUID, edits: dict[str, Any]) -> tuple[str, UUID | None]:
    """Carries out a proposal as the person who approved it."""
    from ..routes.conversations import MessageCreate, find_or_create_direct, post_message, visible_members
    from .integrations import google, whatsapp

    async with ctx.elevated() as conn:
        p = await conn.fetchrow(
            "select *, kind::text as kind_text from proposals where company_id = $1 and id = $2 and member_id = $3 for update",
            ctx.company_id,
            proposal_id,
            ctx.member_id,
        )
    if p is None:
        raise not_found("That suggestion")
    if p["status"] not in ("pending", "failed"):
        raise conflict("decided", "This suggestion has already been handled.")
    try:
        data = PAYLOADS[p["kind_text"]].model_validate({**p["payload"], **edits})
    except ValidationError as e:
        first = e.errors()[0]
        raise ApiError(422, "invalid", f"{'.'.join(map(str, first['loc']))}: {first['msg']}") from e

    result: tuple[str, UUID | None]
    if isinstance(data, CommitmentPayload):
        ids = {i for i in (data.responsible_id, data.requested_by_id) if i}
        await visible_members(ctx, list(ids))
        async with ctx.elevated() as conn:
            result = "commitment", await commitments.create(
                conn, ctx.company_id, title=data.title, description=data.description, actor_id=ctx.member_id, responsible_id=data.responsible_id or ctx.member_id,
                requested_by_id=data.requested_by_id, expected_by_name=data.expected_by_name, due_at=data.due_at, priority=data.priority,
                source=data.source, quote=data.quote, source_url=data.source_url, message_id=p["message_id"], meeting_id=p["meeting_id"],
                external_message_id=p["external_message_id"], confidence=p["confidence"],
                agreed=(data.responsible_id or ctx.member_id) == ctx.member_id,
            )  # fmt: skip
    elif isinstance(data, AppointmentPayload):
        if data.starts_at is None:
            raise ApiError(422, "time_required", "Choose a time.")
        await visible_members(ctx, data.member_ids)
        end = data.starts_at + scheduling.timedelta(minutes=data.duration_minutes)
        async with ctx.elevated() as conn:
            aid, _ = await scheduling.create_appointment(
                conn, ctx.company_id, organizer_id=ctx.member_id, organizer_name=ctx.name, title=data.title, description=data.description,
                starts_at=data.starts_at, ends_at=end, tz=ctx.timezone, members=data.member_ids,
                guests=[scheduling.Guest(e) for e in data.guest_emails], commitment_id=data.commitment_id,
            )  # fmt: skip
        result = "appointment", aid
    elif isinstance(data, InternalMessagePayload):
        cid = await find_or_create_direct(ctx, data.to_member_id)
        await post_message(ctx, cid, MessageCreate(body=data.body))
        result = "conversation", cid
    elif isinstance(data, ReminderPayload):
        if data.remind_at <= datetime.now(UTC):
            raise ApiError(422, "past", "Choose a time in the future.")
        rid = await ctx.conn.fetchval(
            "insert into reminders (company_id, member_id, body, remind_at) values ($1, $2, $3, $4) returning id",
            ctx.company_id,
            ctx.member_id,
            data.body,
            data.remind_at,
        )
        result = "reminder", rid
    else:
        if await ctx.conn.fetchval(
            "select external_messages = 'off' from company_settings where company_id = $1", ctx.company_id
        ):
            raise ApiError(403, "external_off", "Your company doesn't allow messages to people outside it.")
        send = google.send_email if isinstance(data, EmailPayload) else whatsapp.send
        async with ctx.elevated() as conn:
            result = "external_message", await send(conn, ctx, data)
        await ctx.audit("external_message.sent", f"Sent a message to {data.to}", "external_message", result[1])
    async with ctx.elevated() as conn:
        await conn.execute(
            "update proposals set status = 'accepted', payload = $2, result_type = $3, result_id = $4, decided_at = now(), error = null where id = $1",
            proposal_id, data.model_dump(mode="json"), result[0], result[1],
        )  # fmt: skip
        await emit(
            conn,
            [ctx.member_id],
            "proposal",
            id=proposal_id,
            conversation_id=p["conversation_id"],
            meeting_id=p["meeting_id"],
        )
    return result
