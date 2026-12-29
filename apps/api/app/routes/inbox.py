"""Things that want a person's attention: notifications, reminders, preferences."""

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter
from pydantic import AwareDatetime, BaseModel, Field, StringConstraints

from ..context import Ctx
from ..errors import ApiError, not_found
from ..validation import Input

router = APIRouter(prefix="/companies/{company_id}", tags=["inbox"])


class Notification(BaseModel):
    id: UUID
    kind: str
    title: str
    body: str | None
    entity_type: str | None
    entity_id: UUID | None
    read_at: datetime | None
    created_at: datetime


class NotificationList(BaseModel):
    items: list[Notification]
    unread: int
    unread_messages: int
    pending_proposals: int


class ReadInput(Input):
    ids: Annotated[list[UUID], Field(max_length=200)] | None = None


class Reminder(BaseModel):
    id: UUID
    body: str
    remind_at: datetime
    sent_at: datetime | None
    commitment_id: UUID | None


class ReminderInput(Input):
    body: Annotated[str, StringConstraints(min_length=1, max_length=500)]
    remind_at: AwareDatetime


class Preferences(Input):
    detect_commitments: bool
    daily_briefing: bool
    briefing_hour: Annotated[int, Field(ge=0, le=23)]
    email_notifications: bool


@router.get("/notifications")
async def list_notifications(ctx: Ctx) -> NotificationList:
    rows = await ctx.conn.fetch(
        "select * from notifications where member_id = $1 order by created_at desc limit 60", ctx.member_id
    )
    counts = await ctx.conn.fetchrow(
        """select (select count(*) from notifications where member_id = $1 and read_at is null and kind not in ('message', 'proposal')) as unread,
                  (select count(*) from messages m join conversation_members c on c.conversation_id = m.conversation_id and c.member_id = $1
                    where m.sender_id is distinct from $1 and m.deleted_at is null and not c.muted
                      and m.created_at > coalesce(c.last_read_at, '-infinity')) as unread_messages,
                  (select count(*) from proposals where member_id = $1 and status = 'pending') as pending_proposals""",
        ctx.member_id,
    )
    return NotificationList(items=[dict(r) for r in rows], **dict(counts))


@router.post("/notifications/read", status_code=204)
async def mark_read(data: ReadInput, ctx: Ctx) -> None:
    await ctx.conn.execute(
        "update notifications set read_at = now() where member_id = $1 and read_at is null and ($2::uuid[] is null or id = any($2))",
        ctx.member_id,
        data.ids,
    )


@router.get("/reminders")
async def list_reminders(ctx: Ctx) -> list[Reminder]:
    rows = await ctx.conn.fetch(
        "select * from reminders where member_id = $1 and cancelled_at is null and sent_at is null and kind = 'personal' order by remind_at limit 100",
        ctx.member_id,
    )
    return [Reminder(**dict(r)) for r in rows]


@router.post("/reminders", status_code=201)
async def create_reminder(data: ReminderInput, ctx: Ctx) -> Reminder:
    if data.remind_at <= datetime.now(UTC):
        raise ApiError(422, "past", "Choose a time in the future.")
    row = await ctx.conn.fetchrow(
        "insert into reminders (company_id, member_id, body, remind_at) values ($1, $2, $3, $4) returning *",
        ctx.company_id,
        ctx.member_id,
        data.body,
        data.remind_at,
    )
    return Reminder(**dict(row))


@router.delete("/reminders/{reminder_id}", status_code=204)
async def cancel_reminder(reminder_id: UUID, ctx: Ctx) -> None:
    done = await ctx.conn.fetchval(
        "update reminders set cancelled_at = now() where id = $1 and member_id = $2 and sent_at is null and kind = 'personal' returning id",
        reminder_id,
        ctx.member_id,
    )
    if done is None:
        raise not_found("That reminder")


@router.get("/preferences")
async def get_preferences(ctx: Ctx) -> Preferences:
    row = await ctx.conn.fetchrow(
        "select detect_commitments, daily_briefing, briefing_hour, email_notifications from member_preferences where member_id = $1",
        ctx.member_id,
    )
    return Preferences(**dict(row))


@router.put("/preferences")
async def update_preferences(data: Preferences, ctx: Ctx) -> Preferences:
    await ctx.conn.execute(
        "update member_preferences set detect_commitments = $2, daily_briefing = $3, briefing_hour = $4, email_notifications = $5 where member_id = $1",
        ctx.member_id, data.detect_commitments, data.daily_briefing, data.briefing_hour, data.email_notifications,
    )  # fmt: skip
    return data
