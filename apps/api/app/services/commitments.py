"""The commitment lifecycle. Every status change in the product goes through here."""

from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

import asyncpg

from ..errors import ApiError, conflict, forbidden, not_found
from .events import emit
from .notify import notify

Action = Literal["confirm", "start", "complete", "reschedule", "cancel", "dispute", "reopen"]
ACTIVE = ("confirmed", "in_progress", "rescheduled", "overdue")

# action: (statuses it is allowed from, status it leads to)
TRANSITIONS: dict[str, tuple[tuple[str, ...], str]] = {
    "confirm": (("pending_confirmation", "disputed"), "confirmed"),
    "start": (("confirmed", "rescheduled"), "in_progress"),
    "complete": (ACTIVE, "completed"),
    "reschedule": ((*ACTIVE, "pending_confirmation"), "rescheduled"),
    "cancel": ((*ACTIVE, "pending_confirmation", "disputed"), "cancelled"),
    "dispute": ((*ACTIVE, "pending_confirmation"), "disputed"),
    "reopen": (("completed", "cancelled"), "in_progress"),
}
# Who may do it: the person responsible, or whoever asked for it (or manages it).
BY_RESPONSIBLE = {"confirm", "start", "complete", "reschedule", "dispute", "reopen"}
BY_REQUESTER = {"reschedule", "cancel", "reopen"}
VERB = {
    "confirm": "confirmed", "start": "started", "complete": "completed", "reschedule": "rescheduled",
    "cancel": "cancelled", "dispute": "disputed", "reopen": "reopened",
}  # fmt: skip


def allowed_actions(status: str, *, responsible: bool, requester: bool) -> list[str]:
    return [
        a for a, (sources, _) in TRANSITIONS.items()
        # Agreeing to a commitment belongs to the person making it, so only they confirm.
        if status in sources and ((responsible and a in BY_RESPONSIBLE) or (requester and a in BY_REQUESTER))
    ]  # fmt: skip


async def create(
    conn: asyncpg.Connection, company_id: UUID, *, title: str, actor_id: UUID | None, responsible_id: UUID | None,
    requested_by_id: UUID | None = None, expected_by_id: UUID | None = None, expected_by_name: str | None = None,
    description: str = "", due_at: datetime | None = None, priority: str = "normal", project_id: UUID | None = None,
    source: str = "manual", agreed: bool = False, quote: str | None = None, source_url: str | None = None,
    message_id: UUID | None = None, meeting_id: UUID | None = None, external_message_id: UUID | None = None,
    confidence: float | None = None, reminder_offsets: list[int] | None = None,
) -> UUID:  # fmt: skip
    """Call elevated. `agreed` means the responsible person has already said yes."""
    for member in {responsible_id, requested_by_id, expected_by_id} - {None}:
        if not await conn.fetchval(
            "select 1 from company_members where company_id = $1 and id = $2 and status = 'active'",
            company_id,
            member,
        ):
            raise ApiError(422, "bad_reference", "That person is not in this workspace.")
    status = "confirmed" if agreed and responsible_id else "pending_confirmation"
    cid = await conn.fetchval(
        """insert into commitments (company_id, title, description, responsible_id, requested_by_id, expected_by_id,
             expected_by_name, due_at, priority, project_id, source, status, source_quote, source_url, message_id, meeting_id,
             external_message_id, ai_confidence, created_by, reminder_offsets_minutes)
           values ($1, $2, $3, $4, $5, $6, $7, $8, $9::commitment_priority, $10, $11::commitment_source,
                   $12::commitment_status, $13, $14, $15, $16, $17, $18, $19, coalesce($20::int[], '{1440,120}')) returning id""",
        company_id, title.strip()[:200], description, responsible_id, requested_by_id, expected_by_id, expected_by_name,
        due_at, priority, project_id, source, status, quote, source_url, message_id, meeting_id, external_message_id,
        confidence, actor_id, reminder_offsets,
    )  # fmt: skip
    await sync_reminders(conn, cid)
    if responsible_id and responsible_id != actor_id and not agreed:
        await notify(conn, company_id, [responsible_id], "commitment_assigned", f"Please confirm: {title}",
                     "Confirm it, correct it, or say why it isn't right.", "commitment", cid)  # fmt: skip
    if agreed and requested_by_id and requested_by_id != responsible_id:
        await notify(
            conn,
            company_id,
            [requested_by_id],
            "commitment_confirmed",
            f"Agreed: {title}",
            None,
            "commitment",
            cid,
        )
    await changed(conn, company_id, cid)
    return cid


async def sync_reminders(conn: asyncpg.Connection, commitment_id: UUID) -> None:
    """Keeps unsent reminders in step with the deadline, owner and status."""
    await conn.execute(
        "delete from reminders where commitment_id = $1 and kind = 'commitment' and sent_at is null",
        commitment_id,
    )
    await conn.execute(
        """insert into reminders (company_id, member_id, commitment_id, kind, body, remind_at)
           select c.company_id, c.responsible_id, c.id, 'commitment', c.title, c.due_at - make_interval(mins => o)
             from commitments c, unnest(c.reminder_offsets_minutes) o
            where c.id = $1 and c.responsible_id is not null and c.due_at - make_interval(mins => o) > now()
              and c.status in ('pending_confirmation', 'confirmed', 'in_progress', 'rescheduled')""",
        commitment_id,
    )


async def changed(conn: asyncpg.Connection, company_id: UUID, commitment_id: UUID) -> None:
    """Tells everyone who can see it to refresh."""
    rows = await conn.fetch(
        """select distinct m.id from commitments c join company_members m on m.company_id = c.company_id and m.status = 'active'
            where c.id = $1 and (m.id in (c.responsible_id, c.requested_by_id, c.expected_by_id, c.created_by)
              or m.role in ('owner', 'admin', 'manager'))""",
        commitment_id,
    )
    await emit(conn, [r["id"] for r in rows], "commitment", id=commitment_id)


async def act(
    conn: asyncpg.Connection, company_id: UUID, commitment_id: UUID, action: Action, *, member_id: UUID, member_name: str,
    can_manage: bool, due_at: datetime | None = None, note: str | None = None,
) -> str:  # fmt: skip
    """Call elevated, after checking the caller can see the commitment."""
    c = await conn.fetchrow(
        "select *, status::text as status_text from commitments where company_id = $1 and id = $2 for update",
        company_id,
        commitment_id,
    )
    if c is None:
        raise not_found("That commitment")
    responsible = c["responsible_id"] == member_id
    requester = can_manage or member_id in (c["requested_by_id"], c["created_by"], c["expected_by_id"])
    sources, target = TRANSITIONS[action]
    if c["status_text"] not in sources:
        raise conflict("wrong_status", f"This can't be {VERB[action]} now. Someone may have just updated it.")
    if action not in allowed_actions(c["status_text"], responsible=responsible, requester=requester):
        raise forbidden("Only the person responsible or the person who asked can do that.")
    if action == "reschedule":
        if due_at is None or due_at <= datetime.now(UTC):
            raise ApiError(422, "bad_deadline", "Choose a new deadline in the future.")
    if action in ("dispute", "cancel") and not note:
        raise ApiError(422, "note_required", "Add a short reason so the other person understands.")
    if action == "confirm" and c["responsible_id"] is None:
        raise ApiError(422, "no_owner", "Choose who is responsible first.")
    if action == "reopen" and c["responsible_id"] is None:
        target = "pending_confirmation"
    await conn.execute(
        """update commitments set status = $2::commitment_status, completed_at = case when $2 = 'completed' then now() end,
                  due_at = coalesce($3, due_at), reschedule_count = reschedule_count + $4,
                  overdue_notified_at = case when $3::timestamptz is null then overdue_notified_at end,
                  escalated_at = case when $3::timestamptz is null then escalated_at end,
                  followed_up_at = case when $3::timestamptz is null then followed_up_at end
            where id = $1""",
        commitment_id, target, due_at if action in ("reschedule", "confirm") else None, int(action == "reschedule"),
    )  # fmt: skip
    if note:
        await add_note(conn, company_id, commitment_id, member_id, note)
    await sync_reminders(conn, commitment_id)
    others = {c["responsible_id"], c["requested_by_id"], c["expected_by_id"]} - {member_id, None}
    if action != "start":
        await notify(
            conn,
            company_id,
            others,
            f"commitment_{VERB[action]}",
            f"{member_name} {VERB[action]}: {c['title']}",
            note,
            "commitment",
            commitment_id,
        )
    await changed(conn, company_id, commitment_id)
    return target


async def add_note(
    conn: asyncpg.Connection,
    company_id: UUID,
    commitment_id: UUID,
    member_id: UUID | None,
    note: str,
    kind: str = "note",
) -> None:
    await conn.execute(
        "insert into commitment_events (company_id, commitment_id, kind, actor_id, note) values ($1, $2, $3, $4, $5)",
        company_id, commitment_id, kind, member_id, note,
    )  # fmt: skip
