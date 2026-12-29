"""Background worker: runs queued jobs, and once a minute the scheduled rules.

    python -m app.worker

Any number can run. Jobs are claimed with SKIP LOCKED, and an advisory lock lets only
one worker run the scheduled rules at a time.
"""

import asyncio
import logging
import signal
from uuid import UUID

import asyncpg

from .config import get_settings
from .db import db
from .services import briefing, commitments, video  # noqa: F401  briefing registers a job
from .services.ai import (
    agents,  # noqa: F401  registers jobs
    llm,
)
from .services.integrations import google, zoom  # noqa: F401  registers jobs
from .services.jobs import enqueue, job, run_next
from .services.notify import notify
from .services.proposals import InternalMessagePayload, propose

log = logging.getLogger("punct.worker")
TICK_LOCK = 7_201_936


@job("close_room")
async def close_room(p: dict) -> None:
    await video.close_room(UUID(p["id"]))


# ---------------------------------------------------------------- follow-up and accountability rules
async def send_reminders(conn: asyncpg.Connection) -> None:
    rows = await conn.fetch(
        """update reminders r set sent_at = now() where r.id in (select id from reminders where sent_at is null and cancelled_at is null and remind_at <= now()
                                                                order by remind_at limit 200 for update skip locked) returning r.*"""
    )
    for r in rows:
        if r["commitment_id"]:
            c = await conn.fetchrow(
                "select title, due_at from commitments where id = $1 and status not in ('completed', 'cancelled')",
                r["commitment_id"],
            )
            if c is None:
                continue
            tz = await conn.fetchval(
                "select u.timezone from company_members m join users u on u.id = m.user_id where m.id = $1",
                r["member_id"],
            )
            await notify(
                conn,
                r["company_id"],
                [r["member_id"]],
                "reminder",
                f"Due soon: {c['title']}",
                f"Due {commitments_when(c['due_at'], tz)}",
                "commitment",
                r["commitment_id"],
            )
            await commitments.add_note(
                conn, r["company_id"], r["commitment_id"], None, "Reminder sent", "reminder"
            )
        else:
            await notify(conn, r["company_id"], [r["member_id"]], "reminder", r["body"])


def commitments_when(at, tz: str) -> str:
    from .services.scheduling import when_text

    return when_text(at, tz) if at else ""


async def mark_overdue(conn: asyncpg.Connection) -> None:
    rows = await conn.fetch(
        """update commitments set status = 'overdue', overdue_notified_at = now()
            where status in ('confirmed', 'in_progress', 'rescheduled') and due_at < now() returning *"""
    )
    for c in rows:
        await notify(
            conn,
            c["company_id"],
            [c["responsible_id"]],
            "overdue",
            f"Overdue: {c['title']}",
            "Mark it done, choose a new date, or say what's holding it up.",
            "commitment",
            c["id"],
        )
        await commitments.changed(conn, c["company_id"], c["id"])


async def follow_up(conn: asyncpg.Connection) -> None:
    """Four hours after something goes overdue, chase it the way the company has chosen."""
    rows = await conn.fetch(
        """update commitments c set followed_up_at = now() from company_settings s
            where s.company_id = c.company_id and c.status = 'overdue' and c.followed_up_at is null and c.overdue_notified_at < now() - interval '4 hours'
              and c.requested_by_id is not null and c.requested_by_id <> c.responsible_id and s.internal_messages <> 'off'
           returning c.*, s.internal_messages::text as mode"""
    )
    for c in rows:
        text = (
            f"Hi, “{c['title']}” was due and isn't marked done yet. Is it finished, or do you need a new date?"
        )
        if c["mode"] == "auto":
            sender = await conn.fetchrow(
                "select user_id from company_members where id = $1 and status = 'active'", c["requested_by_id"]
            )
            if sender:
                await enqueue(
                    conn,
                    "send_follow_up",
                    {
                        "user_id": sender["user_id"],
                        "company_id": c["company_id"],
                        "to": c["responsible_id"],
                        "body": text,
                        "commitment_id": c["id"],
                    },
                )
        else:
            name = await conn.fetchval(
                "select u.full_name from company_members m join users u on u.id = m.user_id where m.id = $1",
                c["responsible_id"],
            )
            await propose(conn, c["company_id"], c["requested_by_id"], "internal_message", InternalMessagePayload(to_member_id=c["responsible_id"], body=text), agent="follow_up",
                          title=f"Ask {name} about “{c['title']}”", reason="It's overdue and you're waiting for it.", dedupe_key=f"f:{c['id']}:{c['due_at']}", commitment_id=c["id"])  # fmt: skip


@job("send_follow_up")
async def send_follow_up(p: dict) -> None:
    """Company policy allows automatic internal messages. Marked as automatic, so nobody mistakes it for a typed one."""
    from .context import open_workspace
    from .routes.conversations import MessageCreate, find_or_create_direct, post_message

    async with open_workspace(UUID(p["user_id"]), UUID(p["company_id"])) as ctx:
        cid = await find_or_create_direct(ctx, UUID(p["to"]))
        await post_message(ctx, cid, MessageCreate(body=f"{p['body']}\n\n(Sent automatically by Punct.)"))
        async with ctx.elevated() as conn:
            await commitments.add_note(
                conn, ctx.company_id, UUID(p["commitment_id"]), None, "Automatic follow-up sent", "reminder"
            )


async def escalate(conn: asyncpg.Connection) -> None:
    rows = await conn.fetch(
        """update commitments c set escalated_at = now() from company_settings s
            where s.company_id = c.company_id and s.escalation_enabled and c.status = 'overdue' and c.escalated_at is null
              and c.due_at < now() - make_interval(hours => s.escalation_after_hours) returning c.*, s.escalation_target::text as target"""
    )
    for c in rows:
        person = await conn.fetchrow(
            "select m.manager_id, coalesce(nullif(u.full_name, ''), u.email::text) as name from company_members m join users u on u.id = m.user_id where m.id = $1",
            c["responsible_id"],
        )
        to = [person["manager_id"]] if c["target"] == "manager" and person["manager_id"] else []
        if not to:  # nobody to report to, or the company sends these to administrators
            to = [
                r["id"]
                for r in await conn.fetch(
                    "select id from company_members where company_id = $1 and role in ('owner', 'admin') and status = 'active' and id <> $2",
                    c["company_id"],
                    c["responsible_id"],
                )
            ]
        if to:
            await notify(
                conn,
                c["company_id"],
                to,
                "escalation",
                f"Still overdue: {c['title']}",
                f"{person['name']} is responsible. It hasn't been completed or rescheduled.",
                "commitment",
                c["id"],
            )
            await commitments.add_note(conn, c["company_id"], c["id"], None, "Escalated", "escalation")
            await commitments.changed(conn, c["company_id"], c["id"])


async def nudge_questions(conn: asyncpg.Connection) -> None:
    rows = await conn.fetch(
        "update open_requests set nudged_at = now() where resolved_at is null and nudged_at is null and created_at < now() - interval '24 hours' returning *"
    )
    for r in rows:
        name = await conn.fetchval(
            "select u.full_name from company_members m join users u on u.id = m.user_id where m.id = $1",
            r["asked_by"],
        )
        await notify(
            conn,
            r["company_id"],
            [r["asked_of"]],
            "question",
            f"{name} is waiting for an answer",
            r["summary"],
            "conversation",
            r["conversation_id"],
        )


async def upcoming_events(conn: asyncpg.Connection) -> None:
    for m in await conn.fetch(
        "update meetings set reminded_at = now() where status = 'scheduled' and reminded_at is null and starts_at between now() and now() + interval '10 minutes' returning *"
    ):
        rows = await conn.fetch(
            "select member_id from meeting_participants where meeting_id = $1 and response <> 'declined'",
            m["id"],
        )
        await notify(
            conn,
            m["company_id"],
            [r["member_id"] for r in rows],
            "meeting_soon",
            f"Starting soon: {m['title']}",
            None,
            "meeting",
            m["id"],
        )
    for a in await conn.fetch(
        "update appointments set reminded_at = now() where status = 'confirmed' and reminded_at is null and starts_at between now() and now() + interval '15 minutes' returning *"
    ):
        rows = await conn.fetch(
            "select member_id from appointment_participants where appointment_id = $1 and response = 'accepted'",
            a["id"],
        )
        await notify(
            conn,
            a["company_id"],
            [a["organizer_id"], *(r["member_id"] for r in rows)],
            "meeting_soon",
            f"Starting soon: {a['title']}",
            None,
            "appointment",
            a["id"],
        )


async def end_abandoned_meetings(conn: asyncpg.Connection) -> None:
    from .routes.meetings import finish

    rows = await conn.fetch(
        """select m.id from meetings m where m.status = 'live' and m.recording_egress_id is null and (m.ends_at < now() - interval '3 hours' or (m.started_at < now() - interval '10 minutes' and not exists
             (select 1 from meeting_participants p where p.meeting_id = m.id and p.joined_at is not null and (p.left_at is null or p.left_at > now() - interval '10 minutes'))))"""
    )
    for r in rows:
        await finish(conn, r["id"])


async def morning_briefings(conn: asyncpg.Connection) -> None:
    rows = await conn.fetch(
        """select m.id from company_members m join member_preferences p on p.member_id = m.id and p.daily_briefing join users u on u.id = m.user_id
            where m.status = 'active' and extract(hour from now() at time zone u.timezone) = p.briefing_hour
              and not exists (select 1 from briefings b where b.member_id = m.id and b.for_date = (now() at time zone u.timezone)::date)"""
    )
    for r in rows:
        await enqueue(conn, "briefing", {"member_id": r["id"]}, key=f"briefing:{r['id']}")


async def sync_mail(conn: asyncpg.Connection) -> None:
    if not llm.configured():
        return  # nothing would read it
    for r in await conn.fetch("""select i.id from integrations i join company_settings s on s.company_id = i.company_id where i.provider = 'gmail' and i.status = 'connected'
                                  and s.ai_enabled and s.commitment_detection <> 'off' and coalesce(i.last_synced_at, '-infinity') < now() - interval '5 minutes'"""):
        await enqueue(conn, "gmail_sync", {"id": r["id"]}, key=f"gmail_sync:{r['id']}")


async def tidy(conn: asyncpg.Connection) -> None:
    """Retention limits chosen by each company, and expiry of short-lived rows."""
    files = await conn.fetch(
        """delete from attachments a using messages m, company_settings s where m.id = a.message_id and s.company_id = m.company_id
             and m.created_at < now() - make_interval(days => s.message_retention_days) returning a.storage_key"""
    )
    for f in files:
        await enqueue(conn, "delete_file", {"key": f["storage_key"]})
    await conn.execute(
        "delete from messages m using company_settings s where s.company_id = m.company_id and m.created_at < now() - make_interval(days => s.message_retention_days)"
    )
    await conn.execute(
        "delete from external_messages m using company_settings s where s.company_id = m.company_id and m.sent_at < now() - make_interval(days => s.message_retention_days)"
    )
    await conn.execute(
        "delete from meeting_transcripts t using company_settings s where s.company_id = t.company_id and t.created_at < now() - make_interval(days => s.transcript_retention_days)"
    )
    await conn.execute("delete from oauth_states where created_at < now() - interval '1 hour'")
    await conn.execute(
        "update proposals set status = 'expired' where status = 'pending' and created_at < now() - interval '30 days'"
    )
    await conn.execute("delete from jobs where failed_at < now() - interval '30 days'")


RULES = (
    send_reminders,
    mark_overdue,
    follow_up,
    escalate,
    nudge_questions,
    upcoming_events,
    end_abandoned_meetings,
    morning_briefings,
    sync_mail,
    tidy,
)


async def tick() -> None:
    """Each rule commits on its own, so one failing rule doesn't undo the others."""
    for rule in RULES:
        try:
            async with db.as_system() as conn:
                if await conn.fetchval("select pg_try_advisory_xact_lock($1)", TICK_LOCK):
                    await rule(conn)
        except Exception:
            log.exception("rule %s failed", rule.__name__)


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    await db.connect(get_settings())
    stop = asyncio.Event()
    for s in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(s, stop.set)

    async def pause(seconds: float) -> None:
        try:
            await asyncio.wait_for(stop.wait(), seconds)
        except TimeoutError:
            pass

    async def scheduler() -> None:
        while not stop.is_set():
            await tick()
            await pause(60)

    async def runner() -> None:
        while not stop.is_set():
            try:
                busy = await run_next()
            except Exception:
                log.exception("queue unavailable")
                busy = False
            if not busy:
                await pause(1)

    log.info("worker started; AI %s", "on" if llm.configured() else "not set up")
    await asyncio.gather(scheduler(), *(runner() for _ in range(4)))
    await db.close()


if __name__ == "__main__":
    asyncio.run(main())
