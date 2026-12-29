from collections.abc import Iterable
from uuid import UUID

import asyncpg

from .. import email
from ..config import get_settings
from ..db import db
from .events import emit
from .jobs import enqueue, job

# Worth an email when the person isn't looking at the app.
EMAILED = {
    "commitment_assigned",
    "overdue",
    "escalation",
    "appointment_request",
    "meeting_invite",
    "briefing",
    "reminder",
}


async def notify(
    conn: asyncpg.Connection, company_id: UUID, members: Iterable[UUID | None], kind: str, title: str,
    body: str | None = None, entity_type: str | None = None, entity_id: UUID | None = None,
) -> None:  # fmt: skip
    """Call with an elevated or system connection."""
    for member in {m for m in members if m}:
        nid = await conn.fetchval(
            """insert into notifications (company_id, member_id, kind, title, body, entity_type, entity_id)
               select $1, m.id, $3, $4, $5, $6, $7 from company_members m
                where m.id = $2 and m.company_id = $1 and m.status = 'active' returning id""",
            company_id, member, kind, title[:300], body and body[:1000], entity_type, entity_id,
        )  # fmt: skip
        if nid is None:
            continue
        await emit(conn, [member], "notification", id=nid, title=title[:200], about=kind)
        if kind in EMAILED and get_settings().email_configured:
            await enqueue(conn, "email_notification", {"id": nid}, delay=60)


@job("email_notification")
async def email_notification(p: dict) -> None:
    async with db.as_system() as conn:
        n = await conn.fetchrow(
            """select n.*, u.email::text as address, c.name as company, c.slug from notifications n
                 join company_members m on m.id = n.member_id and m.status = 'active'
                 join users u on u.id = m.user_id join companies c on c.id = n.company_id
                 join member_preferences p on p.member_id = m.id and p.email_notifications
                where n.id = $1 and n.read_at is null""",
            UUID(p["id"]),
        )
    if n is None:  # read already, or emails turned off
        return
    link = f"{get_settings().web_url}/w/{n['slug']}{path_for(n['entity_type'], n['entity_id'])}"
    text = f"{n['title']}\n\n{n['body'] or ''}\n\nOpen in Punct.: {link}\n\nYou can turn these emails off in your settings."
    if await email.send(n["address"], f"{n['title']} ({n['company']})", text) == "failed":
        raise RuntimeError("notification email failed")


def path_for(entity: str | None, entity_id: UUID | None) -> str:
    routes = {"commitment": "/ledger/", "meeting": "/meetings/", "conversation": "/messages/"}
    if entity in routes:
        return f"{routes[entity]}{entity_id}"
    return {"appointment": "/calendar", "proposal": "/inbox"}.get(entity or "", "")
