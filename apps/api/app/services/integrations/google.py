"""Gmail and Google Calendar through their official APIs."""

import base64
import html
import logging
import re
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from email.utils import getaddresses, parseaddr
from uuid import UUID

import asyncpg

from ...db import db
from ..jobs import enqueue, job
from . import base

log = logging.getLogger("punct.google")
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
CALENDAR = "https://www.googleapis.com/calendar/v3"


async def account_email(token: str) -> str:
    async with base.client() as c:
        res = await c.get(
            "https://openidconnect.googleapis.com/v1/userinfo", headers={"Authorization": f"Bearer {token}"}
        )
    if res.is_error or not res.json().get("email"):
        raise base.IntegrationError("Google didn't share the account's address. Try connecting again.")
    return res.json()["email"]


# ---------------------------------------------------------------- Gmail
def _decode(data: str) -> str:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")


def body_text(part: dict) -> str:
    """The plain-text part, or HTML with the markup removed."""
    found: dict[str, str] = {}

    def walk(x: dict) -> None:
        if x.get("filename"):
            return
        if data := x.get("body", {}).get("data"):
            found.setdefault(x.get("mimeType", ""), _decode(data))
        for y in x.get("parts", []):
            walk(y)

    walk(part)
    text = found.get("text/plain")
    if text is None:
        raw = re.sub(r"(?is)<(script|style).*?</\1>", "", found.get("text/html", ""))
        text = html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?i)<(br|/p|/div)[^>]*>", "\n", raw)))
    # Quoted history has been read already, in its own message.
    text = re.split(r"\n\s*(?:On .{5,200}wrote:|-{2,} ?Original Message|From: .+\nSent: )", text, maxsplit=1)[0]
    return "\n".join(line for line in text.splitlines() if not line.startswith(">")).strip()[:20000]


@job("gmail_sync")
async def gmail_sync(p: dict) -> None:
    iid = UUID(p["id"])
    async with db.as_system() as conn:
        i = await conn.fetchrow("select * from integrations where id = $1 and status = 'connected'", iid)
        if i is None:
            return
        known = {
            r[0]
            for r in await conn.fetch(
                "select external_id from external_messages where integration_id = $1 and sent_at > now() - interval '5 days'",
                iid,
            )
        }
    since = max(i["last_synced_at"] or i["connected_at"], datetime.now(UTC) - timedelta(days=3)) - timedelta(
        minutes=10
    )
    query = f"after:{int(since.timestamp())} -in:chats -in:drafts -category:promotions -category:social -category:forums"
    res = await base.call(iid, "GET", f"{GMAIL}/messages", params={"q": query, "maxResults": 50})
    if res.is_error:
        raise base.IntegrationError(f"Gmail answered {res.status_code}")
    threads: set[str] = set()
    for item in res.json().get("messages", []):
        if item["id"] in known:
            continue
        got = await base.call(iid, "GET", f"{GMAIL}/messages/{item['id']}", params={"format": "full"})
        if got.is_error:
            continue
        m = got.json()
        headers = {h["name"].lower(): h["value"] for h in m["payload"].get("headers", [])}
        outgoing = "SENT" in m.get("labelIds", [])
        name, address = parseaddr(headers.get("from", ""))
        if outgoing:
            to = getaddresses([headers.get("to", "")])
            name, address = to[0] if to else ("", "")
        # Automated mail makes no promises worth tracking.
        if (
            not address
            or re.search(r"no-?reply|notifications?@|mailer-daemon", address, re.I)
            or "list-unsubscribe" in headers
        ):
            continue
        async with db.as_system() as conn:
            added = await conn.fetchval(
                """insert into external_messages (company_id, integration_id, member_id, provider, external_id, thread_id, direction, contact, contact_name, subject, body, source_url, sent_at)
                   values ($1, $2, $3, 'gmail', $4, $5, $6, $7, $8, $9, $10, $11, $12) on conflict do nothing returning id""",
                i["company_id"], iid, i["member_id"], m["id"], m["threadId"], "out" if outgoing else "in", address.lower(), name or None, headers.get("subject"),
                body_text(m["payload"]), f"https://mail.google.com/mail/?authuser={i['account_label']}#all/{m['threadId']}", datetime.fromtimestamp(int(m["internalDate"]) / 1000, UTC),
            )  # fmt: skip
        if added:
            threads.add(m["threadId"])
    async with db.as_system() as conn:
        await conn.execute(
            "update integrations set last_synced_at = now(), last_error = null where id = $1", iid
        )
        for t in threads:
            await enqueue(
                conn,
                "analyze_external",
                {"integration_id": iid, "thread_id": t},
                key=f"analyze_external:{iid}:{t}",
            )


async def send_email(conn: asyncpg.Connection, ctx, data) -> UUID:
    """Sends from the person's own Gmail. Only ever called when they approve a specific email."""
    i = await base.find(conn, ctx.company_id, "gmail", ctx.member_id)
    if i is None:
        raise base.NeedsReconnect("Connect Gmail first to send this email.")
    msg = EmailMessage()
    msg["To"], msg["From"], msg["Subject"] = data.to, i["account_label"], " ".join(data.subject.split())
    msg.set_content(data.body)
    payload: dict = {"raw": base64.urlsafe_b64encode(msg.as_bytes()).decode()}
    if data.thread_id:
        payload["threadId"] = data.thread_id
    res = await base.call(i["id"], "POST", f"{GMAIL}/messages/send", json=payload)
    if res.is_error:
        raise base.IntegrationError("Gmail didn't accept the email. Check the address and try again.")
    sent = res.json()
    return await conn.fetchval(
        """insert into external_messages (company_id, integration_id, member_id, provider, external_id, thread_id, direction, contact, subject, body, sent_at, analyzed_at)
           values ($1, $2, $3, 'gmail', $4, $5, 'out', $6, $7, $8, now(), now()) on conflict (integration_id, external_id) do update set body = excluded.body returning id""",
        ctx.company_id, i["id"], ctx.member_id, sent["id"], sent["threadId"], data.to.lower(), data.subject, data.body,
    )  # fmt: skip


# ---------------------------------------------------------------- Calendar
async def busy(
    conn: asyncpg.Connection, company_id: UUID, members: list[UUID], start: datetime, end: datetime
) -> list[tuple[datetime, datetime]]:
    """Busy times from connected calendars: when, never what. An unreachable calendar is skipped and logged."""
    rows = await conn.fetch(
        "select id, account_label from integrations where company_id = $1 and provider = 'google_calendar' and status = 'connected' and member_id = any($2)",
        company_id,
        members,
    )
    out = []
    for r in rows:
        try:
            res = await base.call(
                r["id"],
                "POST",
                f"{CALENDAR}/freeBusy",
                json={"timeMin": start.isoformat(), "timeMax": end.isoformat(), "items": [{"id": "primary"}]},
            )
            res.raise_for_status()
            for b in res.json()["calendars"]["primary"].get("busy", []):
                out.append((datetime.fromisoformat(b["start"]), datetime.fromisoformat(b["end"])))
        except Exception:
            log.warning("calendar %s couldn't be checked", r["id"], exc_info=True)
    return out


async def events(integration_id: UUID, start: datetime, end: datetime) -> list[dict]:
    res = await base.call(integration_id, "GET", f"{CALENDAR}/calendars/primary/events",
                          params={"timeMin": start.isoformat(), "timeMax": end.isoformat(), "singleEvents": "true", "orderBy": "startTime", "maxResults": 250})  # fmt: skip
    if res.is_error:
        raise base.IntegrationError("Google Calendar couldn't be read.")
    return [
        e
        for e in res.json().get("items", [])
        if e.get("status") != "cancelled" and "dateTime" in e.get("start", {})
    ]


@job("push_appointment")
async def push_appointment(p: dict) -> None:
    """Keeps the organizer's Google Calendar in step: created on confirmation, moved, or removed."""
    async with db.as_system() as conn:
        a = await conn.fetchrow(
            "select *, status::text as status_text from appointments where id = $1", UUID(p["id"])
        )
        i = a and await base.find(conn, a["company_id"], "google_calendar", a["organizer_id"])
        if not i:
            return
        people = await conn.fetch(
            """select coalesce(u.email::text, p.guest_email::text) as email from appointment_participants p left join company_members m on m.id = p.member_id
                 left join users u on u.id = m.user_id where p.appointment_id = $1 and p.response = 'accepted'""",
            a["id"],
        )
    url = f"{CALENDAR}/calendars/primary/events"
    event = {
        "summary": a["title"], "description": a["description"], "location": a["location"] or "",
        "start": {"dateTime": a["starts_at"].isoformat()}, "end": {"dateTime": a["ends_at"].isoformat()},
        "attendees": [{"email": r["email"], "responseStatus": "accepted"} for r in people if r["email"]],
    }  # fmt: skip
    if a["status_text"] == "confirmed":
        if a["google_event_id"]:
            res = await base.call(i["id"], "PATCH", f"{url}/{a['google_event_id']}", json=event)
        else:
            # A chosen id makes a retry harmless: Google refuses the duplicate.
            res = await base.call(i["id"], "POST", url, json=event | {"id": a["id"].hex})
        if res.is_error and res.status_code != 409:
            raise base.IntegrationError(f"Google Calendar answered {res.status_code}")
        async with db.as_system() as conn:
            await conn.execute(
                "update appointments set google_event_id = coalesce(google_event_id, $2) where id = $1",
                a["id"],
                a["id"].hex,
            )
    elif a["google_event_id"] and a["status_text"] in ("cancelled", "declined"):
        await base.call(i["id"], "DELETE", f"{url}/{a['google_event_id']}")
