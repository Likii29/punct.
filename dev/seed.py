"""LOCAL DEVELOPMENT ONLY: a demo company with realistic records, relative to now."""

import asyncio
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

import asyncpg
from auth_server import hash_password

DATABASE = os.environ.get("DATABASE_URL", "postgresql://punct:punct@localhost:5432/punct")
PASSWORD = "punct-demo"  # noqa: S105
ZONE = "Asia/Kolkata"

PEOPLE = [  # key, name, role, department, title, reports to
    ("asha", "Asha Menon", "owner", None, "Founder", None),
    ("dev", "Dev Patel", "admin", "Operations", "Operations lead", "asha"),
    ("mira", "Mira Shah", "manager", "Client services", "Account director", "asha"),
    ("tomas", "Tomas Reyes", "manager", "Engineering", "Engineering lead", "asha"),
    ("priya", "Priya Nair", "employee", "Client services", "Account manager", "mira"),
    ("jonas", "Jonas Weber", "employee", "Engineering", "Frontend developer", "tomas"),
    ("leila", "Leila Haddad", "employee", "Engineering", "Product designer", "tomas"),
]

COMMITMENTS = [  # title, owner, asked by, client, due in hours, status, priority, source
    ("Send the revised proposal to Kestrel Foods", "asha", "mira", "Kestrel Foods", -26, "confirmed", "high", "meeting"),
    ("Approve the January media budget", "asha", "dev", None, 5, "in_progress", "normal", "message"),
    ("Share last year's results with Harbour & Pine", "asha", "mira", "Harbour & Pine", None, "pending_confirmation", "normal", "message"),
    ("Review the retainer terms for Harbour & Pine", "asha", "mira", "Harbour & Pine", 52, "confirmed", "normal", "meeting"),
    ("Finish the analytics dashboard build", "jonas", "asha", "Kestrel Foods", 30, "in_progress", "high", "meeting"),
    ("Fix checkout tracking on the staging site", "jonas", "tomas", None, -50, "confirmed", "urgent", "message"),
    ("Share the final logo files", "leila", "priya", "Harbour & Pine", -4, "confirmed", "normal", "message"),
    ("Draft the Q1 content calendar", "priya", "asha", "Kestrel Foods", 75, "confirmed", "normal", "meeting"),
    ("Confirm the kickoff date with Harbour & Pine", "priya", "mira", "Harbour & Pine", 20, "pending_confirmation", "normal", "message"),
    ("Write the hosting migration plan", "tomas", "asha", None, 98, "in_progress", "normal", "manual"),
    ("Send December invoices", "asha", "dev", None, -60, "completed", "normal", "manual"),
    ("Publish the hiring post for a second designer", "asha", "leila", None, -30, "completed", "low", "message"),
]  # fmt: skip


async def main() -> None:
    if urlsplit(DATABASE).hostname not in ("localhost", "127.0.0.1"):
        sys.exit("dev/seed.py only runs against a local database.")
    db = await asyncpg.connect(DATABASE)
    if await db.fetchval("select 1 from companies where slug = 'northbeam'"):
        print("Demo data is already there.")
        return
    now = datetime.now(UTC).replace(second=0, microsecond=0)

    def at(hours: float) -> datetime:
        t = now + timedelta(hours=hours)
        # Upcoming things happen on the half hour; past ones keep their exact time.
        return t + (datetime.min.replace(tzinfo=UTC) - t) % timedelta(minutes=30) if hours > 0 else t

    async with db.transaction():
        users, members, departments = {}, {}, {}
        for key, name, *_ in PEOPLE:
            users[key] = await db.fetchval(
                """insert into auth.users (email, encrypted_password, raw_user_meta_data, email_confirmed_at)
                   values ($1, $2, $3, now()) returning id""",
                f"{key}@northbeam.example", hash_password(PASSWORD), json.dumps({"full_name": name}),
            )  # fmt: skip
        await db.execute("update users set timezone = $1 where id = any($2)", ZONE, list(users.values()))
        cid = await db.fetchval(
            """insert into companies (name, slug, industry, size_band, website, timezone, created_by)
               values ('Northbeam Studio', 'northbeam', 'Marketing agency', '5-10',
                       'https://northbeam.example', $1, $2) returning id""",
            ZONE, users["asha"],
        )  # fmt: skip
        await db.execute("insert into company_settings (company_id) values ($1)", cid)
        await db.execute("insert into role_permissions select $1, * from app.default_role_permissions()", cid)
        for d in sorted({p[3] for p in PEOPLE if p[3]}):
            departments[d] = await db.fetchval(
                "insert into departments (company_id, name) values ($1, $2) returning id", cid, d
            )
        for key, _, role, dep, title, boss in PEOPLE:
            members[key] = await db.fetchval(
                """insert into company_members
                     (company_id, user_id, role, department_id, job_title, manager_id, onboarded_at, joined_at)
                   values ($1, $2, $3::member_role, $4, $5, $6, now(), now() - interval '40 days') returning id""",
                cid, users[key], role, departments.get(dep), title, members.get(boss),
            )  # fmt: skip

        for title, host, start, length, people in [
            ("Kestrel Foods weekly review", "mira", 2, 0.75, ["asha", "priya", "jonas"]),
            ("Engineering planning", "tomas", 26, 1, ["asha", "jonas", "leila"]),
            ("Harbour & Pine kickoff", "mira", 74, 1, ["asha", "priya", "leila"]),
        ]:
            mid = await db.fetchval(
                """insert into meetings (company_id, title, host_id, starts_at, ends_at)
                   values ($1, $2, $3, $4, $5) returning id""",
                cid, title, members[host], at(start), at(start + length),
            )  # fmt: skip
            await db.executemany(
                "insert into meeting_participants (company_id, meeting_id, member_id) values ($1, $2, $3)",
                [(cid, mid, members[p]) for p in [host, *people]],
            )
        # A finished meeting, with what the meeting agent would have saved.
        mid = await db.fetchval(
            """insert into meetings (company_id, title, host_id, starts_at, ends_at, started_at, ended_at, status, transcription_enabled)
               values ($1, 'Kestrel Foods campaign review', $2, $3, $4, $3, $4, 'ended', true) returning id""",
            cid, members["mira"], at(-30), at(-29.4),
        )  # fmt: skip
        await db.executemany(
            "insert into meeting_participants (company_id, meeting_id, member_id, response) values ($1, $2, $3, 'accepted')",
            [(cid, mid, members[p]) for p in ("mira", "asha", "priya", "jonas")],
        )
        script = [
            (
                "mira",
                "Kestrel liked the direction, but they want pricing broken out per channel before they sign.",
            ),
            ("asha", "I'll send them the revised proposal with that by tomorrow."),
            ("jonas", "The analytics dashboard needs two more days. I'll have it finished this week."),
            ("priya", "Do we know who signs off on their side now that Kay has moved?"),
            ("mira", "Not yet. Asha, could you introduce me to the Harbour & Pine team as well?"),
        ]
        for n, (who, text) in enumerate(script):
            await db.execute(
                "insert into meeting_transcripts (company_id, meeting_id, speaker_id, speaker_name, content, starts_ms, ends_ms) values ($1, $2, $3, $4, $5, $6, $7)",
                cid, mid, members[who], next(p[1] for p in PEOPLE if p[0] == who), text, n * 41000, n * 41000 + 9000,
            )  # fmt: skip
        await db.execute(
            "insert into meeting_summaries (company_id, meeting_id, overview, model) values ($1, $2, $3, 'demo data')", cid, mid,
            "Kestrel Foods likes the campaign direction and will sign once pricing is broken out per channel. The analytics dashboard is running about two days late.",
        )  # fmt: skip
        await db.executemany(
            "insert into meeting_notes (company_id, meeting_id, kind, content) values ($1, $2, $3, $4)",
            [
                (cid, mid, "decision", "Pricing goes into the proposal per channel."),
                (cid, mid, "question", "Who signs off at Kestrel Foods now that Kay has moved?"),
            ],
        )
        aid = await db.fetchval(
            """insert into appointments (company_id, title, organizer_id, status, starts_at, ends_at)
               values ($1, 'Portfolio review with Leila', $2, 'awaiting_confirmation', $3, $4) returning id""",
            cid, members["leila"], at(49), at(50),
        )  # fmt: skip
        await db.execute(
            "insert into appointment_participants (company_id, appointment_id, member_id) values ($1, $2, $3)",
            cid, aid, members["asha"],
        )  # fmt: skip

        for kind, title, people, lines in [
            ("group", "Kestrel Foods", ["asha", "mira", "priya", "jonas"], [
                ("mira", -5, "They liked the direction. They want pricing broken out per channel."),
                ("priya", -1.2, "I can have the per-channel numbers ready before the review."),
            ]),
            ("direct", None, ["asha", "dev"], [
                ("asha", -3, "Can you send me the media budget once finance has checked it?"),
                ("dev", -2.5, "It's in your inbox. I need your approval today to book the slots."),
            ]),
            ("department", "Engineering", ["asha", "tomas", "jonas", "leila"], [
                ("tomas", -20, "Staging is back up. Checkout tracking still needs a fix."),
            ]),
        ]:  # fmt: skip
            vid = await db.fetchval(
                """insert into conversations (company_id, kind, title, last_message_at)
                   values ($1, $2::conversation_kind, $3, $4) returning id""",
                cid, kind, title, at(lines[-1][1]),
            )  # fmt: skip
            await db.executemany(
                """insert into conversation_members (company_id, conversation_id, member_id, last_read_at)
                   values ($1, $2, $3, $4)""",
                [(cid, vid, members[p], at(-10)) for p in people],
            )
            await db.executemany(
                """insert into messages (company_id, conversation_id, sender_id, body, created_at)
                   values ($1, $2, $3, $4, $5)""",
                [(cid, vid, members[who], text, at(h)) for who, h, text in lines],
            )

        for title, who, asked, client, due, status, priority, source in COMMITMENTS:
            await db.execute(
                """insert into commitments (company_id, title, responsible_id, requested_by_id, expected_by_name,
                     due_at, status, priority, source, completed_at, created_at)
                   values ($1, $2, $3, $4, $5, $6, $7::commitment_status, $8::commitment_priority,
                           $9::commitment_source, case when $7 = 'completed' then now() - interval '1 day' end,
                           now() - interval '6 days')""",
                cid, title, members[who], members[asked], client, at(due) if due is not None else None,
                status, priority, source,
            )  # fmt: skip
        payload = {"title": "Introduce Mira to the Harbour & Pine team", "responsible_id": str(members["asha"]), "requested_by_id": str(members["mira"]),
                   "source": "meeting", "quote": script[-1][1]}  # fmt: skip
        await db.execute(
            """insert into proposals (company_id, member_id, kind, agent, title, reason, payload, confidence, meeting_id)
               values ($1, $2, 'commitment', 'meeting', $3, $4, $5, 0.86, $6)""",
            cid, members["asha"], payload["title"], f"You, from “{script[-1][1]}”", json.dumps(payload), mid,
        )  # fmt: skip
    await db.close()
    print(f"Demo company ready. Sign in as asha@northbeam.example with password {PASSWORD}")


asyncio.run(main())
