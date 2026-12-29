"""Availability and appointments. Pure rules: an AI may ask for slots, never decide them."""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

import asyncpg

from .. import email
from ..config import get_settings
from ..errors import ApiError
from .events import emit
from .notify import notify

WORKDAY = (time(9), time(18))
Interval = tuple[datetime, datetime]


@dataclass
class Guest:
    email: str
    name: str | None = None


async def busy(
    conn: asyncpg.Connection, members: list[UUID], start: datetime, end: datetime, ignore: UUID | None = None
) -> list[Interval]:
    """Commitments of time inside Punct. Call elevated: it reads when people are busy, not why."""
    rows = await conn.fetch(
        """select m.starts_at, m.ends_at from meetings m
            where m.status in ('scheduled', 'live') and m.starts_at < $3 and m.ends_at > $2
              and (m.host_id = any($1) or exists (select 1 from meeting_participants p
                    where p.meeting_id = m.id and p.member_id = any($1) and p.response <> 'declined'))
           union all
           select a.starts_at, a.ends_at from appointments a
            where a.status not in ('declined', 'cancelled') and a.starts_at < $3 and a.ends_at > $2 and a.id is distinct from $4
              and (a.organizer_id = any($1) or exists (select 1 from appointment_participants p
                    where p.appointment_id = a.id and p.member_id = any($1) and p.response <> 'declined'))""",
        members, start, end, ignore,
    )  # fmt: skip
    return [(r["starts_at"], r["ends_at"]) for r in rows]


def free_slots(
    taken: list[Interval],
    start: datetime,
    end: datetime,
    minutes: int,
    tz: str,
    limit: int = 6,
    now: datetime | None = None,
) -> list[Interval]:
    """Working-hours slots on the half hour that overlap nothing, spread across days."""
    zone, length = ZoneInfo(tz), timedelta(minutes=minutes)
    earliest = max(start, (now or datetime.now(UTC)) + timedelta(minutes=30))
    by_day: list[list[Interval]] = []
    day: date = earliest.astimezone(zone).date()
    while day <= end.astimezone(zone).date() and len(by_day) < 14:
        found: list[Interval] = []
        if day.weekday() < 5:
            t = datetime.combine(day, WORKDAY[0], zone)
            close = datetime.combine(day, WORKDAY[1], zone)
            while t + length <= close:
                a, b = t.astimezone(UTC), (t + length).astimezone(UTC)
                if a >= earliest and b <= end and not any(x < b and y > a for x, y in taken):
                    found.append((a, b))
                    t += length
                else:
                    t += timedelta(minutes=30)
        by_day.append(found)
        day += timedelta(days=1)
    days = [d for d in by_day if d]
    picked: list[Interval] = []
    while len(picked) < limit and any(days):
        for d in days:
            if d and len(picked) < limit:
                picked.append(d.pop(0))
    return sorted(picked)


async def conflicts(
    conn: asyncpg.Connection, members: list[UUID], start: datetime, end: datetime, ignore: UUID | None = None
) -> bool:
    return bool(await busy(conn, members, start, end, ignore))


def when_text(start: datetime, tz: str) -> str:
    return start.astimezone(ZoneInfo(tz)).strftime("%A %-d %B at %-I:%M %p") + f" ({tz})"


async def create_appointment(
    conn: asyncpg.Connection, company_id: UUID, *, organizer_id: UUID, organizer_name: str, title: str, starts_at: datetime,
    ends_at: datetime, tz: str, members: list[UUID], guests: list[Guest], description: str = "", location: str | None = None,
    commitment_id: UUID | None = None,
) -> tuple[UUID, list[dict]]:  # fmt: skip
    """Call elevated. Returns the appointment and, for each guest, a link and whether it was emailed."""
    if starts_at <= datetime.now(UTC) or ends_at <= starts_at:
        raise ApiError(422, "bad_time", "Choose a time in the future.")
    members = [m for m in dict.fromkeys(members) if m != organizer_id]
    if guests and await conn.fetchval(
        "select external_messages = 'off' from company_settings where company_id = $1", company_id
    ):
        raise ApiError(403, "external_off", "Your company doesn't allow messages to people outside it.")
    aid = await conn.fetchval(
        """insert into appointments (company_id, title, description, location, organizer_id, starts_at, ends_at, status, commitment_id)
           values ($1, $2, $3, $4, $5, $6, $7, $8::appointment_status, $9) returning id""",
        company_id, title.strip()[:160], description, location, organizer_id, starts_at, ends_at,
        "awaiting_confirmation" if members or guests else "confirmed", commitment_id,
    )  # fmt: skip
    await conn.executemany(
        "insert into appointment_participants (company_id, appointment_id, member_id) values ($1, $2, $3)",
        [(company_id, aid, m) for m in members],
    )
    await notify(
        conn,
        company_id,
        members,
        "appointment_request",
        f"{organizer_name} invited you: {title}",
        when_text(starts_at, tz),
        "appointment",
        aid,
    )
    sent = [await invite_guest(conn, company_id, aid, g, organizer_name, title, starts_at, tz) for g in guests]
    await appointment_changed(conn, aid)
    return aid, sent


async def invite_guest(
    conn, company_id, appointment_id, guest: Guest, organizer: str, title: str, starts_at: datetime, tz: str
) -> dict:
    token = secrets.token_urlsafe(32)
    await conn.execute(
        "insert into appointment_participants (company_id, appointment_id, guest_name, guest_email, token_hash) values ($1, $2, $3, $4, $5)",
        company_id, appointment_id, guest.name, guest.email, hashlib.sha256(token.encode()).hexdigest(),
    )  # fmt: skip
    link = f"{get_settings().web_url}/rsvp/{token}"
    company = await conn.fetchval("select name from companies where id = $1", company_id)
    status = await email.send(
        guest.email, f"{title}: {when_text(starts_at, tz)}",
        f"{organizer} from {company} would like to meet you.\n\n{title}\n{when_text(starts_at, tz)}\n\nAccept or decline: {link}\n",
    )  # fmt: skip
    return {"email": guest.email, "link": link, "email_status": status}


async def respond(conn: asyncpg.Connection, participant_id: UUID, response: str) -> None:
    """Records an answer and settles the appointment once everyone has given one. Call elevated."""
    p = await conn.fetchrow(
        """update appointment_participants p set response = $2::attendance_response, responded_at = now()
             from appointments a where p.id = $1 and a.id = p.appointment_id and a.status not in ('cancelled') and a.starts_at > now()
           returning p.*, a.title, a.organizer_id""",
        participant_id, response,
    )  # fmt: skip
    if p is None:
        raise ApiError(410, "closed", "This invitation is no longer open.")
    await settle(conn, p["appointment_id"])
    who = p["guest_name"] or p["guest_email"] or await conn.fetchval(
        "select coalesce(nullif(u.full_name, ''), u.email::text) from company_members m join users u on u.id = m.user_id where m.id = $1", p["member_id"]
    )  # fmt: skip
    await notify(
        conn,
        p["company_id"],
        [p["organizer_id"]],
        "appointment_response",
        f"{who} {response}: {p['title']}",
        None,
        "appointment",
        p["appointment_id"],
    )
    await appointment_changed(conn, p["appointment_id"])


async def settle(conn: asyncpg.Connection, appointment_id: UUID) -> None:
    await conn.execute(
        """update appointments a set status = case
             when not exists (select 1 from appointment_participants p where p.appointment_id = a.id and p.response <> 'accepted') then 'confirmed'
             when not exists (select 1 from appointment_participants p where p.appointment_id = a.id and p.response <> 'declined') then 'declined'
             else 'awaiting_confirmation' end::appointment_status
            where a.id = $1 and a.status <> 'cancelled'""",
        appointment_id,
    )


async def appointment_changed(conn: asyncpg.Connection, appointment_id: UUID) -> None:
    from .jobs import enqueue

    rows = await conn.fetch(
        """select organizer_id as id from appointments where id = $1
           union select member_id from appointment_participants where appointment_id = $1 and member_id is not null""",
        appointment_id,
    )
    await emit(conn, [r["id"] for r in rows if r["id"]], "calendar", id=appointment_id)
    await enqueue(conn, "push_appointment", {"id": appointment_id}, key=f"push_appointment:{appointment_id}")
