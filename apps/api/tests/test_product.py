"""The product end to end at API level: messaging, commitments, scheduling, meetings, AI, integrations."""

import hashlib
import hmac
import json
import time
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


def iso(**delta) -> str:
    return (datetime.now(UTC) + timedelta(**delta)).isoformat()


@pytest.fixture
def chat():
    async def start(a, b) -> str:
        return (await a("POST", "~/conversations", 201, json={"kind": "direct", "member_ids": [b.member]}))[
            "id"
        ]

    return start


def extraction(commitments=(), appointments=(), questions=()):
    blank = {
        "description": "",
        "responsible": None,
        "requested_by": None,
        "outside_person_expecting_it": None,
        "deadline_local": None,
        "priority": "normal",
        "confidence": 0.95,
        "label": "promise",
    }
    return {
        "commitments": [blank | c for c in commitments],
        "appointments": list(appointments),
        "open_questions": list(questions),
    }


async def label_of(ai, name: str) -> str:
    """The label (P1, P2) the pipeline gave someone in the last prompt."""
    text = ai.requests[-1]["messages"][1]["content"]
    return next(line.split(":")[0] for line in text.splitlines() if line.endswith(f": {name}"))


# ---------------------------------------------------------------- messaging
async def test_messaging(owner, join, chat, sql):
    bea, eve = await join(owner, "Bea"), await join(owner, "Eve")
    cid = await chat(owner, bea)
    assert await chat(bea, owner) == cid  # one direct conversation per pair
    first = await owner("POST", f"~/conversations/{cid}/messages", 201, json={"body": "Hello <b>there</b>"})
    reply = await bea(
        "POST", f"~/conversations/{cid}/messages", 201, json={"body": "Hi", "reply_to_id": first["id"]}
    )
    assert reply["reply_to"]["body"].startswith("Hello") and reply["sender_name"] == "Bea"
    [mine] = await owner("GET", "~/conversations", 200)
    assert mine["title"] == "Bea" and mine["unread"] == 1
    await owner("POST", f"~/conversations/{cid}/read", 204)
    assert (await owner("GET", "~/conversations", 200))[0]["unread"] == 0

    await bea("PUT", f"~/messages/{first['id']}/reactions/👍", 204)
    page = await owner("GET", f"~/conversations/{cid}/messages", 200)
    assert page["messages"][0]["reactions"] == [{"emoji": "👍", "count": 1, "mine": False, "names": ["Bea"]}]
    await bea("PATCH", f"~/messages/{first['id']}", 403, json={"body": "Hacked"})
    assert (await owner("PATCH", f"~/messages/{first['id']}", 200, json={"body": "Hello again"}))["edited_at"]
    await owner("DELETE", f"~/messages/{first['id']}", 204)
    page = await bea("GET", f"~/conversations/{cid}/messages", 200)
    assert (
        page["messages"][0]["deleted"]
        and page["messages"][0]["body"] == ""
        and page["messages"][1]["reply_to"]["body"] == "Message deleted"
    )

    # Someone in the same company but not the conversation gets nothing.
    await eve("GET", f"~/conversations/{cid}/messages", 404)
    await eve("POST", f"~/conversations/{cid}/messages", 404, json={"body": "Hi"})
    await eve("PUT", f"~/messages/{reply['id']}/reactions/👍", 404)
    assert await eve("GET", "~/search?q=Hi", 200) == []
    assert [h["kind"] for h in await owner("GET", "~/search?q=hi", 200)] == ["message"]


async def test_paging(owner, join, chat, sql):
    bea = await join(owner, "Bea")
    cid = await chat(owner, bea)
    await sql.execute(
        "insert into messages (company_id, conversation_id, sender_id, body, created_at) select $1, $2, $3, 'm' || n, now() - make_interval(mins => 200 - n) from generate_series(1, 120) n",
        owner.company, cid, bea.member,
    )  # fmt: skip
    seen, before = [], ""
    while True:
        page = await owner("GET", f"~/conversations/{cid}/messages{before}", 200)
        seen = [m["body"] for m in page["messages"]] + seen
        if not page["more"]:
            break
        before = f"?before={page['messages'][0]['id']}"
    assert seen == [f"m{n}" for n in range(1, 121)]


async def test_files(owner, join, chat, client):
    bea, eve = await join(owner, "Bea"), await join(owner, "Eve")
    cid = await chat(owner, bea)
    up = await owner("POST", "~/attachments", 201, files={"file": ("logo.png", PNG, "image/png")})
    await eve(
        "POST", f"~/conversations/{await chat(eve, bea)}/messages", 422, json={"attachment_ids": [up["id"]]}
    )  # not hers
    m = await owner("POST", f"~/conversations/{cid}/messages", 201, json={"attachment_ids": [up["id"]]})
    assert m["kind"] == "image"
    path = m["attachments"][0]["url"].removeprefix("http://api.test/v1")
    got = await client.get(path)
    assert got.content == PNG and got.headers["content-type"] == "image/png"
    assert (await client.get(path[:-2] + "xx")).status_code == 403
    # A web page disguised as an image is never served as one.
    fake = await owner(
        "POST", "~/attachments", 201, files={"file": ("x.png", b"<script>alert(1)</script>", "image/png")}
    )
    got = await client.get(fake["url"].removeprefix("http://api.test/v1"))
    assert got.headers["content-type"] == "application/octet-stream" and got.headers[
        "content-disposition"
    ].startswith("attachment")
    await owner("POST", "~/attachments", 422, files={"file": ("run.exe", b"MZ", "application/x-msdownload")})
    await owner(
        "POST",
        "~/attachments",
        413,
        files={"file": ("big.bin", b"0" * (25 * 1024 * 1024 + 1), "application/zip")},
    )


async def test_channels_follow_departments(owner, join):
    dep = (await owner("POST", "~/departments", 201, json={"name": "Design"}))["id"]
    bea, max_ = await join(owner, "Bea", "employee", dep), await join(owner, "Max")
    ch = await owner("POST", "~/conversations", 201, json={"kind": "department", "department_id": dep})
    assert {m["name"] for m in ch["members"]} == {"Olive", "Bea"}
    await bea("POST", "~/conversations", 403, json={"kind": "department", "department_id": dep})
    await owner("PATCH", f"~/members/{max_.member}", 200, json={"department_id": dep})
    await owner("PATCH", f"~/members/{bea.member}", 200, json={"department_id": None})
    assert [c["id"] for c in await max_("GET", "~/conversations", 200)] == [ch["id"]] and await bea(
        "GET", "~/conversations", 200
    ) == []


# ---------------------------------------------------------------- commitments
async def test_commitment_lifecycle(owner, join, sql):
    bea, eve = await join(owner, "Bea"), await join(owner, "Eve")
    c = await owner(
        "POST",
        "~/commitments",
        201,
        json={
            "title": "Send the proposal",
            "responsible_id": bea.member,
            "due_at": iso(days=3),
            "expected_by_name": "Kestrel",
        },
    )
    path = f"~/commitments/{c['id']}"
    assert (
        c["status"] == "pending_confirmation"
        and c["ref_number"] == 1
        and c["actions"] == ["reschedule", "cancel"]
    )
    assert (await bea("GET", "~/notifications", 200))["items"][0][
        "title"
    ] == "Please confirm: Send the proposal"
    await owner(
        "POST", f"{path}/actions", 403, json={"action": "confirm"}
    )  # nobody agrees on someone else's behalf
    await eve("GET", path, 404)
    await eve("POST", f"{path}/actions", 404, json={"action": "complete"})
    assert (await bea("POST", f"{path}/actions", 200, json={"action": "confirm"}))["status"] == "confirmed"
    assert await sql.fetchval("select count(*) from reminders where commitment_id = $1", c["id"]) == 2
    await bea("POST", f"{path}/actions", 422, json={"action": "dispute"})
    await bea("POST", f"{path}/actions", 422, json={"action": "reschedule", "due_at": iso(days=-1)})
    moved = await bea(
        "POST",
        f"{path}/actions",
        200,
        json={"action": "reschedule", "due_at": iso(days=5), "note": "Waiting on numbers"},
    )
    assert moved["status"] == "rescheduled"
    await bea("POST", f"{path}/evidence", 201, json={"kind": "link", "url": "https://docs.example.com/p"})
    await bea("POST", f"{path}/evidence", 422, json={"kind": "link", "url": "javascript:alert(1)"})
    done = await bea("POST", f"{path}/actions", 200, json={"action": "complete"})
    assert done["status"] == "completed" and done["completed_at"] and done["actions"] == ["reopen"]
    await bea("POST", f"{path}/actions", 409, json={"action": "complete"})
    assert [e["kind"] for e in done["events"]] == [
        "created",
        "status",
        "status",
        "due_date",
        "note",
        "evidence",
        "status",
    ]
    assert (
        await sql.fetchval(
            "select count(*) from reminders where commitment_id = $1 and sent_at is null", c["id"]
        )
        == 0
    )


async def test_reassigning_asks_the_new_person(owner, join):
    bea, max_ = await join(owner, "Bea"), await join(owner, "Max")
    c = await owner("POST", "~/commitments", 201, json={"title": "Fix it", "responsible_id": bea.member})
    await bea("POST", f"~/commitments/{c['id']}/actions", 200, json={"action": "confirm"})
    c = await owner("PATCH", f"~/commitments/{c['id']}", 200, json={"responsible_id": max_.member})
    assert c["status"] == "pending_confirmation" and c["responsible_name"] == "Max"
    await bea("GET", f"~/commitments/{c['id']}", 404)  # no longer hers to see


async def test_overdue_follow_up_and_escalation(owner, join, sql, work, chat):
    boss, bea = await join(owner, "Max", "manager"), await join(owner, "Bea")
    await owner("PATCH", f"~/members/{bea.member}", 200, json={"manager_id": boss.member})
    c = await owner(
        "POST",
        "~/commitments",
        201,
        json={"title": "Ship it", "responsible_id": bea.member, "due_at": iso(hours=1)},
    )
    await bea("POST", f"~/commitments/{c['id']}/actions", 200, json={"action": "confirm"})
    await sql.execute("update commitments set due_at = now() - interval '1 minute' where id = $1", c["id"])
    assert (await bea("GET", "~/commitments?status=overdue", 200))[0]["id"] == c[
        "id"
    ]  # right before the worker has run
    assert await work(tick=True) == []
    assert "Overdue: Ship it" in [n["title"] for n in (await bea("GET", "~/notifications", 200))["items"]]
    await sql.execute(
        "update commitments set overdue_notified_at = now() - interval '5 hours', due_at = now() - interval '25 hours' where id = $1",
        c["id"],
    )
    await work(tick=True)
    await work(tick=True)  # running again repeats nothing
    [p] = await owner("GET", "~/proposals", 200)
    assert p["kind"] == "internal_message" and p["agent"] == "follow_up"
    assert [n["title"] for n in (await boss("GET", "~/notifications", 200))["items"]] == [
        "Still overdue: Ship it"
    ]
    assert await bea("GET", "~/conversations", 200) == []  # nothing goes out until the owner approves
    accepted = await owner("POST", f"~/proposals/{p['id']}/accept", 200, json={"edits": {"body": "Any news?"}})
    msgs = (await bea("GET", f"~/conversations/{accepted['result_id']}/messages", 200))["messages"]
    assert [(m["sender_name"], m["body"]) for m in msgs] == [("Olive", "Any news?")]
    await owner("POST", f"~/proposals/{p['id']}/accept", 409, json={})
    kinds = [e["kind"] for e in (await bea("GET", f"~/commitments/{c['id']}", 200))["events"]]
    assert "escalation" in kinds


async def test_automatic_follow_up_follows_policy(owner, join, sql, work):
    bea = await join(owner, "Bea")
    policies = await owner("GET", "~/policies", 200)
    await owner("PUT", "~/policies", 200, json=policies | {"internal_messages": "auto"})
    c = await owner(
        "POST",
        "~/commitments",
        201,
        json={"title": "Ship it", "responsible_id": bea.member, "due_at": iso(hours=1)},
    )
    await bea("POST", f"~/commitments/{c['id']}/actions", 200, json={"action": "confirm"})
    await sql.execute(
        "update commitments set status = 'overdue', due_at = now() - interval '5 hours', overdue_notified_at = now() - interval '5 hours' where id = $1",
        c["id"],
    )
    await owner("PUT", "~/policies", 200, json=policies | {"internal_messages": "auto", "ai_enabled": False})
    assert await work(tick=True) == []
    [conv] = await bea("GET", "~/conversations", 200)
    assert (
        "Sent automatically"
        in (await bea("GET", f"~/conversations/{conv['id']}/messages", 200))["messages"][0]["body"]
    )


async def test_personal_reminder(owner, sql, work):
    await owner("POST", "~/reminders", 422, json={"body": "x", "remind_at": iso(hours=-1)})
    r = await owner("POST", "~/reminders", 201, json={"body": "Call the client", "remind_at": iso(hours=1)})
    await sql.execute("update reminders set remind_at = now() where id = $1", r["id"])
    await work(tick=True)
    assert (await owner("GET", "~/notifications", 200))["items"][0]["title"] == "Call the client"


async def test_stats_only_count_what_you_can_see(owner, join, sql):
    bea, max_ = await join(owner, "Bea"), await join(owner, "Max")
    for who, title in ((bea, "One"), (bea, "Two"), (max_, "Three")):
        await owner(
            "POST",
            "~/commitments",
            201,
            json={
                "title": title,
                "responsible_id": who.member,
                "expected_by_name": "Kestrel",
                "due_at": iso(days=1),
            },
        )
    await sql.execute(
        "update commitments set status = 'completed', completed_at = due_at + interval '2 days' where company_id = $1 and title in ('One', 'Two')",
        owner.company,
    )
    s = await owner("GET", "~/commitments/stats", 200)
    assert (s["total"], s["completed"], s["pending"], s["on_time_rate"]) == (3, 2, 1, 0) and round(
        s["average_days_late"]
    ) == 2
    assert {d["label"]: (d["late"], d["total"]) for d in s["recurring_delays"]} == {
        "Bea": (2, 2),
        "Kestrel": (2, 3),
    }
    assert sum(w["completed_late"] for w in s["weeks"]) in (0, 2)  # completion dates here are in the future
    assert (await max_("GET", "~/commitments/stats", 200))["total"] == 1


# ---------------------------------------------------------------- AI: messages
async def test_message_becomes_commitment(owner, join, chat, ai, work):
    bea = await join(owner, "Bea")
    cid = await chat(owner, bea)
    await owner(
        "POST",
        f"~/conversations/{cid}/messages",
        201,
        json={"body": "Can you send the client the updated quotation tomorrow before 3 PM?"},
    )
    msg = await bea("POST", f"~/conversations/{cid}/messages", 201, json={"body": "Sure, I'll send it"})
    tomorrow = (datetime.now(UTC) + timedelta(days=1)).strftime("%Y-%m-%dT15:00")
    ai.says(500, 500, 500)  # the provider is down for the first attempt
    await work()
    assert await bea("GET", "~/proposals", 200) == []
    names = {}
    for who in ("Olive", "Bea"):
        names[who] = await label_of(ai, who)
    ai.says(extraction([
        {"line": 2, "title": "Send the updated quotation", "responsible": names["Bea"], "requested_by": names["Olive"], "label": "accepted_request", "deadline_local": tomorrow},
        {"line": 2, "title": "Maybe redesign", "responsible": names["Bea"], "label": "tentative"},
        {"line": 2, "title": "Unsure thing", "responsible": names["Bea"], "confidence": 0.3},
        {"line": 99, "title": "Not a real line", "responsible": names["Bea"]},
    ]))  # fmt: skip
    await work()
    [p] = await bea("GET", "~/proposals", 200)
    assert (
        p["title"] == "Send the updated quotation"
        and p["payload"]["due_at"].startswith(tomorrow)
        and p["message_id"] == msg["id"]
    )
    assert await owner("GET", "~/proposals", 200) == []
    page = await bea("GET", f"~/conversations/{cid}/messages", 200)
    assert page["messages"][1]["proposals"][0]["id"] == p["id"]
    got = await bea(
        "POST", f"~/proposals/{p['id']}/accept", 200, json={"edits": {"title": "Send the revised quotation"}}
    )
    c = await bea("GET", f"~/commitments/{got['result_id']}", 200)
    assert (c["title"], c["status"], c["requested_by_name"], c["source"]) == (
        "Send the revised quotation",
        "confirmed",
        "Olive",
        "message",
    )
    assert c["source_link"]["path"] == f"/messages/{cid}?m={msg['id']}" and c["ai_confidence"] == 0.95


async def test_detection_respects_every_off_switch(owner, join, chat, ai, work):
    bea = await join(owner, "Bea")
    cid = await chat(owner, bea)

    async def says(who, text):
        await who("POST", f"~/conversations/{cid}/messages", 201, json={"body": text})
        return await work()

    prefs = await bea("GET", "~/preferences", 200)
    await bea("PUT", "~/preferences", 200, json=prefs | {"detect_commitments": False})
    await says(bea, "My private promise")
    assert ai.requests == []
    ai.says(extraction())
    await says(owner, "I will do it")
    assert (
        "My private promise" not in ai.sent() and "I will do it" in ai.sent()
    )  # an opted-out person's words never leave
    policies = await owner("GET", "~/policies", 200)
    for off in ({"ai_enabled": False}, {"commitment_detection": "off"}):
        await owner("PUT", "~/policies", 200, json=policies | off)
        ai.requests.clear()
        await says(owner, "Another promise")
        assert ai.requests == []


async def test_auto_mode_creates_but_still_asks(owner, join, chat, ai, work, sql):
    bea = await join(owner, "Bea")
    await owner(
        "PUT", "~/policies", 200, json=await owner("GET", "~/policies", 200) | {"commitment_detection": "auto"}
    )
    cid = await chat(owner, bea)
    await owner(
        "POST",
        f"~/conversations/{cid}/messages",
        201,
        json={"body": "Please send the report. When is it ready?"},
    )
    ai.says(extraction())
    await work()
    a, b = await label_of(ai, "Olive"), await label_of(ai, "Bea")
    await owner(
        "POST",
        f"~/conversations/{cid}/messages",
        201,
        json={"body": "Please send the report today. When is it ready?"},
    )
    ai.says(extraction([{"line": 2, "title": "Send the report", "responsible": b, "requested_by": a, "label": "direct_request"}],
                       questions=[{"line": 2, "asked_by": a, "asked_of": b, "summary": "When is the report ready?"}]))  # fmt: skip
    assert await work() == []
    [c] = await bea("GET", "~/commitments", 200)
    assert c["status"] == "pending_confirmation" and c["source"] == "message"
    dash = await bea("GET", "~/dashboard", 200)
    assert [(q["summary"], q["mine_to_answer"]) for q in dash["questions"]] == [
        ("When is the report ready?", True)
    ]
    await sql.execute(
        "update open_requests set created_at = now() - interval '25 hours' where company_id = $1", owner.company
    )
    await work(tick=True)
    assert "Olive is waiting for an answer" in [
        n["title"] for n in (await bea("GET", "~/notifications", 200))["items"]
    ]
    await bea("POST", f"~/conversations/{cid}/messages", 201, json={"body": "At five"})
    assert (await bea("GET", "~/dashboard", 200))["questions"] == []


# ---------------------------------------------------------------- scheduling
def test_slots_are_deterministic():
    from app.services.scheduling import free_slots

    tz = ZoneInfo("Asia/Kolkata")
    now = datetime(2027, 1, 1, 9, 0, tzinfo=tz)  # a Friday
    taken = [(datetime(2027, 1, 1, 10, 0, tzinfo=tz), datetime(2027, 1, 1, 17, 30, tzinfo=tz))]
    got = free_slots(taken, now, now + timedelta(days=4), 30, "Asia/Kolkata", now=now)
    local = [a.astimezone(tz) for a, _ in got]
    assert local[:2] == [datetime(2027, 1, 1, 9, 30, tzinfo=tz), datetime(2027, 1, 1, 17, 30, tzinfo=tz)]
    assert all(d.weekday() < 5 for d in local) and len(got) == 6


async def test_appointment_with_guest(client, owner, join):
    bea = await join(owner, "Bea")
    made = await owner(
        "POST",
        "~/appointments",
        201,
        json={
            "title": "Kickoff",
            "starts_at": iso(days=2),
            "member_ids": [bea.member],
            "guest_emails": ["client@example.com"],
        },
    )
    a, guest = made["appointment"], made["guest_invites"][0]
    assert a["status"] == "awaiting_confirmation" and guest["email_status"] == "not_configured"
    assert (await bea("GET", "~/dashboard", 200))["appointments"][0]["title"] == "Kickoff"
    await bea("POST", f"~/appointments/{a['id']}/respond", 200, json={"response": "accepted"})
    token = {"token": guest["link"].rsplit("/", 1)[1]}
    assert (await client.post("/rsvp/preview", json=token)).json()["company_name"] == "Acme Studio"
    assert (await client.post("/rsvp/answer", json=token | {"response": "accepted"})).json()[
        "status"
    ] == "confirmed"
    clash = await owner("POST", "~/appointments", 201, json={"title": "Other", "starts_at": a["starts_at"]})
    assert clash["conflict"]
    moved = await owner("POST", f"~/appointments/{a['id']}/reschedule", 200, json={"starts_at": iso(days=3)})
    assert moved["status"] == "awaiting_confirmation" and {p["response"] for p in moved["participants"]} == {
        "pending"
    }
    assert (await client.post("/rsvp/preview", json=token)).status_code == 404  # the old link is dead
    await bea("POST", f"~/appointments/{a['id']}/cancel", 403)
    await owner("POST", f"~/appointments/{a['id']}/cancel", 200)
    await owner(
        "PUT", "~/policies", 200, json=await owner("GET", "~/policies", 200) | {"external_messages": "off"}
    )
    await owner(
        "POST",
        "~/appointments",
        403,
        json={"title": "Nope", "starts_at": iso(days=2), "guest_emails": ["client@example.com"]},
    )


# ---------------------------------------------------------------- meetings
async def test_meeting_consent_transcript_and_summary(client, owner, join, ai, work, sql):
    bea, eve = await join(owner, "Bea"), await join(owner, "Eve")
    m = await owner(
        "POST", "~/meetings", 201, json={"title": "Weekly", "member_ids": [bea.member], "transcription": True}
    )
    path = f"~/meetings/{m['id']}"
    await eve("GET", path, 404)
    await eve("POST", f"{path}/join", 404, json={"acknowledge_ai": True})
    await owner("POST", f"{path}/join", 428, json={})  # no entry without agreeing to transcription
    joined = await owner("POST", f"{path}/join", 200, json={"acknowledge_ai": True})
    assert joined["url"] == "ws://livekit.test"
    await bea("POST", f"{path}/join", 200, json={"acknowledge_ai": True})

    detail = await owner("GET", path, 200)
    code = detail["guest_link"].rsplit("/", 1)[1]
    assert (await client.post("/guest/join", json={"code": code, "name": "Gil"})).status_code == 428
    guest = (
        await client.post("/guest/join", json={"code": code, "name": "Gil", "acknowledge_ai": True})
    ).json()
    head = {"X-Guest-Session": guest["session"]}
    assert (await client.post("/guest/chat", json={"body": "Hello"}, headers=head)).status_code == 204
    assert [c["sender_name"] for c in await bea("GET", f"{path}/chat", 200)] == ["Gil (guest)"]
    assert (
        await client.get(f"/companies/{owner.company}", headers=head)
    ).status_code == 401  # a guest session opens nothing else

    clip = {"file": ("a.webm", b"\x1aE\xdf\xa3" + b"0" * 500, "audio/webm")}
    await owner("POST", f"{path}/audio", 204, files=clip, data={"starts_ms": 0, "ends_ms": 4000})
    await bea("POST", f"{path}/audio", 204, files=clip, data={"starts_ms": 5000, "ends_ms": 9000})
    ai.says("Bea, can you finish the dashboard by Thursday?", "Yes, I'll finish it by Thursday evening.")
    ai.says(extraction())
    await work()
    await work()
    labels = {n: await label_of(ai, n) for n in ("Olive", "Bea")}
    detail = await owner("GET", path, 200)
    assert [(t["speaker_name"], t["content"][:3]) for t in detail["transcript"]] == [
        ("Olive", "Bea"),
        ("Bea", "Yes"),
    ]
    await sql.execute("update meetings set analyzed_until_ms = 0 where id = $1", m["id"])

    await owner("POST", f"{path}/end", 204)
    ai.says(
        {
            "overview": "They agreed the dashboard date.",
            "decisions": ["Ship Thursday"],
            "unresolved_questions": [],
            "follow_ups": ["Tell the client"],
        }
    )
    ai.says(extraction([{"line": 2, "title": "Finish the dashboard", "responsible": labels["Bea"], "requested_by": labels["Olive"], "label": "accepted_request",
                         "deadline_local": (datetime.now(UTC) + timedelta(days=3)).strftime("%Y-%m-%dT18:00")}]))  # fmt: skip
    await sql.execute("delete from jobs where kind = 'close_room'")  # no LiveKit server here
    assert await work() == []
    detail = await bea("GET", path, 200)
    assert detail["overview"] == "They agreed the dashboard date." and {n["kind"] for n in detail["notes"]} == {
        "decision",
        "follow_up",
    }
    [p] = await bea("GET", f"~/proposals?meeting_id={m['id']}", 200)
    got = await bea("POST", f"~/proposals/{p['id']}/accept", 200, json={})
    assert (await owner("GET", f"~/commitments/{got['result_id']}", 200))["source_link"]["label"] == "Weekly"
    await bea("POST", f"{path}/join", 410, json={"acknowledge_ai": True})


async def test_no_transcription_without_agreement(owner, join, ai, work):
    bea = await join(owner, "Bea")
    m = await owner("POST", "~/meetings", 201, json={"title": "Chat", "member_ids": [bea.member]})
    path = f"~/meetings/{m['id']}"
    for p in (owner, bea):
        await p("POST", f"{path}/join", 200, json={})
    await bea("POST", f"{path}/transcription", 403, json={"on": True})
    await owner("POST", f"{path}/transcription", 204, json={"on": True})
    clip = {"file": ("a.webm", b"\x1aE\xdf\xa3" + b"0" * 500, "audio/webm")}
    await bea("POST", f"{path}/audio", 409, files=clip, data={"starts_ms": 0, "ends_ms": 4000})
    await bea("POST", f"{path}/acknowledge", 204)
    await bea("POST", f"{path}/audio", 204, files=clip, data={"starts_ms": 0, "ends_ms": 4000})


# ---------------------------------------------------------------- assistant and briefing
async def test_assistant_reads_as_you_and_only_proposes(owner, join, chat, ai):
    bea, eve = await join(owner, "Bea"), await join(owner, "Eve")
    cid = await chat(owner, bea)
    await owner("POST", f"~/conversations/{cid}/messages", 201, json={"body": "The Kestrel budget is 40k"})
    ai.says({"__calls__": [("search", {"query": "Kestrel"})]}, "The Kestrel budget is 40k [1].")
    a = await owner("POST", "~/assistant/ask", 200, json={"question": "What's the Kestrel budget?"})
    assert a["message"]["sources"][0]["path"].startswith(f"/messages/{cid}?m=")
    assert "40k" in ai.sent()
    ai.says({"__calls__": [("search", {"query": "Kestrel"})]}, "I couldn't find anything.")
    await eve("POST", "~/assistant/ask", 200, json={"question": "What's the Kestrel budget?"})
    assert "40k" not in ai.sent()  # Eve isn't in that conversation, so neither is her assistant

    start = (datetime.now(UTC) + timedelta(days=2)).strftime("%Y-%m-%dT10:00")
    ai.says(
        {
            "__calls__": [
                (
                    "propose_appointment",
                    {"title": "Marketing sync", "member_ids": [bea.member], "start_options_local": [start]},
                ),
                ("draft_message", {"to_member_id": "nonsense", "body": "x"}),
            ]
        },
        "It's ready to approve.",
    )
    b = await owner("POST", "~/assistant/ask", 200, json={"question": "Book it", "thread_id": a["thread_id"]})
    assert "error" in json.loads(ai.requests[-1]["messages"][-1]["content"])
    [p] = b["message"]["proposals"]
    assert (await bea("GET", "~/dashboard", 200))["appointments"] == []
    await bea("POST", f"~/proposals/{p['id']}/accept", 404, json={})
    await owner("POST", f"~/proposals/{p['id']}/accept", 200, json={})
    assert (await bea("GET", "~/dashboard", 200))["appointments"][0]["title"] == "Marketing sync"
    assert len(await owner("GET", f"~/assistant/threads/{a['thread_id']}", 200)) == 4
    await eve("GET", f"~/assistant/threads/{a['thread_id']}", 404)


async def test_assistant_cannot_offer_busy_times(owner, ai):
    at = datetime.now(UTC).replace(minute=0, second=0, microsecond=0) + timedelta(days=2)
    await owner("POST", "~/appointments", 201, json={"title": "Busy", "starts_at": at.isoformat()})
    options = [(at + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M") for h in (0, 2)]
    ai.says(
        {"__calls__": [("propose_appointment", {"title": "Sync", "start_options_local": options})]}, "Ready."
    )
    [p] = (await owner("POST", "~/assistant/ask", 200, json={"question": "Book"}))["message"]["proposals"]
    assert [x[:16] for x in p["payload"]["slots"]] == options[1:]
    ai.says(
        {"__calls__": [("propose_appointment", {"title": "Sync", "start_options_local": options[:1]})]},
        "They're busy then.",
    )
    assert (await owner("POST", "~/assistant/ask", 200, json={"question": "Book"}))["message"][
        "proposals"
    ] == []


async def test_assistant_failure_is_reported_not_faked(owner, ai, sql):
    ai.says(500, 500, 500)
    res = await owner("POST", "~/assistant/ask", 502, json={"question": "Hello?"})
    assert res["error"]["code"] == "ai_failed"
    assert await owner("GET", "~/assistant/threads", 200) == []
    assert (
        await sql.fetchval("select status::text from ai_agent_runs where company_id = $1", owner.company)
        == "failed"
    )


async def test_assistant_loop_always_ends(owner, ai):
    ai.says(*[{"__calls__": [("find_people", {})]}] * 6, "Done.")
    assert (await owner("POST", "~/assistant/ask", 200, json={"question": "Loop"}))["message"][
        "content"
    ] == "Done."


async def test_briefing(owner, ai, work, sql):
    hour = datetime.now(UTC).hour
    prefs = await owner("GET", "~/preferences", 200)
    await sql.execute(
        "update member_preferences set daily_briefing = false where company_id <> $1", owner.company
    )
    await owner("PUT", "~/preferences", 200, json=prefs | {"briefing_hour": hour})
    await owner("POST", "~/commitments", 201, json={"title": "Send invoices", "due_at": iso(hours=30)})
    ai.says(400)  # the provider fails, so the plain facts are used and labelled as such
    await work(tick=True)
    b = (await owner("GET", "~/dashboard", 200))["briefing"]
    assert b["written_by"] == "records" and "Send invoices" in b["body"]
    await sql.execute("delete from briefings where company_id = $1", owner.company)
    ai.says({"briefing": "You owe the invoices tomorrow."})
    await work(tick=True)
    assert (await owner("GET", "~/dashboard", 200))["briefing"] == {
        "body": "You owe the invoices tomorrow.",
        "written_by": "ai",
    }


# ---------------------------------------------------------------- integrations
@pytest.fixture
def web(monkeypatch):
    """Stands in for Google, Zoom and Meta. Unlisted addresses fail the test."""
    from app.services.integrations import base

    routes, seen = {}, []

    def handle(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        for (method, start), answer in routes.items():
            if req.method == method and str(req.url).startswith(start):
                return answer(req) if callable(answer) else httpx.Response(200, json=answer)
        raise AssertionError(f"unexpected {req.method} {req.url}")

    monkeypatch.setattr(base, "client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handle)))
    routes["_"] = None
    routes.pop("_")
    return routes, seen


async def connect(p, web, provider, scope):
    routes, _ = web
    routes[("POST", "https://oauth2.googleapis.com/token")] = {
        "access_token": "at",
        "refresh_token": "rt",
        "expires_in": 3600,
        "scope": scope,
    }
    routes[("GET", "https://openidconnect.googleapis.com/v1/userinfo")] = {"email": "olive@gmail.test"}
    url = httpx.URL((await p("POST", f"~/integrations/{provider}/connect", 200))["url"])
    return {"state": url.params["state"], "code": "abc"}


GMAIL_SCOPE = (
    "openid email https://www.googleapis.com/auth/gmail.readonly https://www.googleapis.com/auth/gmail.send"
)


async def test_only_the_person_who_started_can_finish(owner, join, web, sql):
    bea = await join(owner, "Bea")
    form = await connect(bea, web, "gmail", GMAIL_SCOPE)
    await owner("POST", "/oauth/finish", 410, json=form)  # someone else opening the link connects nothing
    assert (await bea("POST", "/oauth/finish", 200, json=form))["provider"] == "gmail"
    await bea("POST", "/oauth/finish", 410, json=form)  # single use
    blob = await sql.fetchval(
        "select s.ciphertext from integration_secrets s join integrations i on i.id = s.integration_id where i.company_id = $1",
        owner.company,
    )
    assert b"rt" not in blob or b"refresh" not in blob
    partial = await connect(owner, web, "gmail", "openid email")
    assert "unticked" in (await owner("POST", "/oauth/finish", 502, json=partial))["error"]["message"]


async def test_gmail_finds_promises_and_sends_only_when_approved(owner, join, web, ai, work, sql):
    import base64

    routes, seen = web
    bea = await join(owner, "Bea")
    await owner("POST", "/oauth/finish", 200, json=await connect(owner, web, "gmail", GMAIL_SCOPE))
    text = base64.urlsafe_b64encode(
        b"I'll send the contract tomorrow.\n\nOn Mon, Kay wrote:\n> old stuff"
    ).decode()
    api = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
    routes[("GET", f"{api}/")] = lambda r: httpx.Response(200, json={
        "id": r.url.path.rsplit("/", 1)[1], "threadId": "t1", "labelIds": ["SENT"] if r.url.path.endswith("m1") else [], "internalDate": str(int(time.time() * 1000)),
        "payload": {"mimeType": "text/plain", "body": {"data": text}, "headers": [
            {"name": "From", "value": "Olive <olive@gmail.test>" if r.url.path.endswith("m1") else "Shop <no-reply@shop.test>"}, {"name": "To", "value": "Kay <kay@example.com>"}, {"name": "Subject", "value": "Contract"}]},
    })  # fmt: skip
    routes[("GET", api)] = {"messages": [{"id": "m1"}, {"id": "m2"}]}
    ai.says(
        extraction(
            [
                {
                    "line": 1,
                    "title": "Send the contract",
                    "responsible": "P1",
                    "outside_person_expecting_it": "E1",
                    "deadline_local": (datetime.now(UTC) + timedelta(days=1)).strftime("%Y-%m-%dT18:00"),
                }
            ]
        )
    )
    assert await work() == []
    assert (
        await sql.fetchval("select count(*) from external_messages where company_id = $1", owner.company) == 1
    )  # the no-reply mail is ignored
    assert "old stuff" not in ai.sent()
    [p] = await owner("GET", "~/proposals", 200)
    assert p["payload"]["expected_by_name"] == "Kay" and p["payload"]["source_url"].startswith(
        "https://mail.google.com/"
    )
    assert await bea("GET", "~/search?q=contract", 200) == []  # a mailbox is private

    ai.says(
        {
            "__calls__": [
                ("draft_email", {"to": "kay@example.com", "subject": "Contract", "body": "Here it is"})
            ]
        },
        "Ready to approve.",
    )
    d = (await owner("POST", "~/assistant/ask", 200, json={"question": "Email Kay"}))["message"]["proposals"][0]
    send = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
    assert not [r for r in seen if str(r.url) == send]
    routes[("POST", send)] = lambda r: httpx.Response(400)
    await owner("POST", f"~/proposals/{d['id']}/accept", 502, json={})
    assert [x for x in await owner("GET", "~/proposals", 200) if x["id"] == d["id"]][0]["error"]
    routes[("POST", send)] = {"id": "m9", "threadId": "t1"}
    await owner("POST", f"~/proposals/{d['id']}/accept", 200, json={})
    raw = base64.urlsafe_b64decode(json.loads(seen[-1].content)["raw"]).decode()
    assert "To: kay@example.com" in raw and "Here it is" in raw


async def test_calendar_busy_and_push(owner, web, work, sql):
    routes, seen = web
    scope = "openid email https://www.googleapis.com/auth/calendar.events https://www.googleapis.com/auth/calendar.freebusy"
    await owner("POST", "/oauth/finish", 200, json=await connect(owner, web, "google_calendar", scope))
    day = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=7)
    day += timedelta(days=(7 - day.weekday()) % 7)  # a Monday
    busy = {"start": day.replace(hour=9).isoformat(), "end": day.replace(hour=17).isoformat()}
    routes[("POST", "https://www.googleapis.com/calendar/v3/freeBusy")] = {
        "calendars": {"primary": {"busy": [busy]}}
    }
    slots = await owner(
        "POST",
        "~/calendar/slots",
        200,
        json={"start": day.isoformat(), "end": (day + timedelta(hours=23)).isoformat(), "duration_minutes": 60},
    )
    assert [s[11:16] for s in slots] == ["17:00"]
    routes[("POST", "https://www.googleapis.com/calendar/v3/calendars/primary/events")] = {"id": "x"}
    a = (await owner("POST", "~/appointments", 201, json={"title": "Focus", "starts_at": slots[0]}))[
        "appointment"
    ]
    assert await work() == []
    assert json.loads(seen[-1].content)["summary"] == "Focus"
    # An expired token refreshes; a revoked one asks the person to reconnect.
    from app.services.integrations import base

    iid = await sql.fetchval("select id from integrations where company_id = $1", owner.company)
    await sql.execute(
        "update integration_secrets set ciphertext = $2 where integration_id = $1",
        iid,
        base.encrypt(
            iid, {"access_token": "old", "refresh_token": "rt", "expires_at": "2020-01-01T00:00:00+00:00"}
        ),
    )
    routes[("POST", "https://oauth2.googleapis.com/token")] = lambda r: httpx.Response(
        400, json={"error": "invalid_grant"}
    )
    await owner("POST", f"~/appointments/{a['id']}/cancel", 200)
    await work()
    status = next(
        i
        for i in (await owner("GET", "~/integrations", 200))["integrations"]
        if i["provider"] == "google_calendar"
    )
    assert status["status"] == "needs_attention"


VTT = "WEBVTT\n\n1\n00:00:01.000 --> 00:00:03.000\nOlive: Can you send the deck?\n\n2\n00:00:04.000 --> 00:00:06.000\nKay West: Yes, by Friday.\n"


async def test_zoom_webhook(client, owner, web, ai, work, sql):
    routes, _ = web
    routes[("POST", "https://zoom.us/oauth/token")] = {
        "access_token": "at",
        "refresh_token": "rt",
        "expires_in": 3600,
    }
    routes[("GET", "https://api.zoom.us/v2/users/me")] = {
        "email": "olive@zoom.test",
        "account_id": "acc-" + owner.company,
    }
    url = httpx.URL((await owner("POST", "~/integrations/zoom/connect", 200))["url"])
    await owner("POST", "/oauth/finish", 200, json={"state": url.params["state"], "code": "abc"})

    async def hook(body: dict, secret="zoom-hook"):
        raw, ts = json.dumps(body), str(int(time.time()))
        sig = "v0=" + hmac.new(secret.encode(), f"v0:{ts}:{raw}".encode(), hashlib.sha256).hexdigest()
        return await client.post(
            "/webhooks/zoom", content=raw, headers={"x-zm-request-timestamp": ts, "x-zm-signature": sig}
        )

    assert (await hook({"event": "x"}, "wrong")).status_code == 401
    assert (await hook({"event": "endpoint.url_validation", "payload": {"plainToken": "abc"}})).json()[
        "encryptedToken"
    ] == hmac.new(b"zoom-hook", b"abc", hashlib.sha256).hexdigest()
    event = {"event": "recording.transcript_completed", "download_token": "dt", "payload": {"account_id": "acc-" + owner.company, "object": {
        "uuid": "u1==", "topic": "Client call", "start_time": "2026-12-20T10:00:00Z", "duration": 30, "host_email": owner.email,
        "recording_files": [{"file_type": "TRANSCRIPT", "download_url": "https://us02web.zoom.us/rec/webhook_download/x"}]}}}  # fmt: skip
    routes[("GET", "https://us02web.zoom.us/rec/")] = lambda r: httpx.Response(200, text=VTT)
    ai.says(
        {"overview": "A call.", "decisions": [], "unresolved_questions": [], "follow_ups": []},
        extraction(),
        extraction(),
    )
    assert (await hook(event)).status_code == 204
    assert (await hook(event)).status_code == 204  # Zoom delivers more than once
    assert await work() == []
    [m] = await owner("GET", "~/meetings?when=past", 200)
    detail = await owner("GET", f"~/meetings/{m['id']}", 200)
    assert (
        m["source"] == "zoom"
        and detail["overview"] == "A call."
        and [t["speaker_name"] for t in detail["transcript"]] == ["Olive", "Kay West"]
    )
    evil = json.loads(json.dumps(event))
    evil["payload"]["object"] |= {
        "uuid": "u2",
        "recording_files": [{"file_type": "TRANSCRIPT", "download_url": "https://zoom.us.evil.test/x"}],
    }
    await hook(evil)
    assert "not Zoom's" in (await work())[0]


async def test_whatsapp(client, owner, join, web, ai, work, sql):
    routes, seen = web
    bea = await join(owner, "Bea")
    number = str(int(time.time() * 1000))
    creds = {"phone_number_id": number, "access_token": "tok"}
    await bea("POST", "~/integrations/whatsapp", 403, json=creds)
    routes[("GET", "https://graph.facebook.com/v26.0/")] = {
        "display_phone_number": "+1 555",
        "verified_name": "Acme",
    }
    await owner("POST", "~/integrations/whatsapp", 204, json=creds)
    assert (
        await client.get("/webhooks/whatsapp?hub.mode=subscribe&hub.verify_token=wa-verify&hub.challenge=42")
    ).text == "42"
    assert (
        await client.get("/webhooks/whatsapp?hub.mode=subscribe&hub.verify_token=no&hub.challenge=42")
    ).status_code == 403
    # This customer hides their number behind a username, so only the scoped id is present.
    body = {"entry": [{"changes": [{"field": "messages", "value": {"metadata": {"phone_number_id": number}, "contacts": [{"user_id": "US.99", "profile": {"name": "Kay"}}],
            "messages": [{"id": "wamid.1", "from_user_id": "US.99", "timestamp": str(int(time.time())), "type": "text", "text": {"body": "Can you call me tomorrow?"}}]}}]}]}  # fmt: skip
    raw = json.dumps(body)
    assert (
        await client.post("/webhooks/whatsapp", content=raw, headers={"x-hub-signature-256": "sha256=bad"})
    ).status_code == 401
    sig = "sha256=" + hmac.new(b"wa-secret", raw.encode(), hashlib.sha256).hexdigest()
    ai.says(extraction([{"line": 1, "title": "Call Kay", "requested_by": "E1", "label": "direct_request"}]))
    assert (
        await client.post("/webhooks/whatsapp", content=raw, headers={"x-hub-signature-256": sig})
    ).status_code == 200
    assert await work() == []
    [p] = await owner("GET", "~/proposals", 200)
    assert p["payload"]["expected_by_name"] == "Kay" and p["payload"]["source"] == "whatsapp"

    from app.context import open_workspace
    from app.services.integrations import base, whatsapp
    from app.services.proposals import WhatsAppPayload

    iid = await sql.fetchval("select id from integrations where company_id = $1", owner.company)
    routes[("POST", f"https://graph.facebook.com/v26.0/{number}/messages")] = {"messages": [{"id": "wamid.2"}]}
    async with open_workspace(owner.id, owner.company) as ctx, ctx.elevated() as conn:
        await whatsapp.send(conn, ctx, WhatsAppPayload(integration_id=iid, to="US.99", body="Yes"))
        assert json.loads(seen[-1].content)["recipient"] == "US.99"
        with pytest.raises(base.IntegrationError, match="24 hours"):
            await whatsapp.send(conn, ctx, WhatsAppPayload(integration_id=iid, to="15550001111", body="Hi"))


async def test_extension_token_is_narrow(client, owner, person):
    token = (await owner("POST", "~/extension/connect", 200))["token"]
    head = {"Authorization": f"Bearer {token}"}
    base = f"/companies/{owner.company}"
    assert (await client.get(f"{base}/extension/me", headers=head)).json()["name"] == "Olive"
    made = await client.post(
        f"{base}/commitments",
        headers=head,
        json={"title": "From a page", "source_url": "https://example.com/a", "from_extension": True},
    )
    assert made.status_code == 201 and made.json()["source_link"]["url"] == "https://example.com/a"
    for path in ("/me", f"{base}/policies", f"{base}/conversations", f"{base}/audit-log"):
        assert (await client.get(path, headers=head)).status_code == 403
    [c] = await owner("GET", "~/extension/connections", 200)
    await owner("DELETE", f"~/extension/connections/{c['id']}", 204)
    assert (await client.get(f"{base}/extension/me", headers=head)).status_code == 401


async def test_retention(owner, join, chat, sql, work):
    bea = await join(owner, "Bea")
    cid = await chat(owner, bea)
    await owner("POST", f"~/conversations/{cid}/messages", 201, json={"body": "old"})
    await sql.execute(
        "update messages set created_at = now() - interval '40 days' where conversation_id = $1", cid
    )
    await owner("POST", f"~/conversations/{cid}/messages", 201, json={"body": "new"})
    await owner(
        "PUT",
        "~/policies",
        200,
        json=await owner("GET", "~/policies", 200) | {"message_retention_days": 30, "ai_enabled": False},
    )
    await work(tick=True)
    assert [m["body"] for m in (await owner("GET", f"~/conversations/{cid}/messages", 200))["messages"]] == [
        "new"
    ]


async def test_leaving_cleans_up(owner, join, web, sql):
    bea = await join(owner, "Bea")
    await bea("POST", "/oauth/finish", 200, json=await connect(bea, web, "gmail", GMAIL_SCOPE))
    await owner("DELETE", f"~/members/{bea.member}", 204)
    assert await sql.fetchval("select count(*) from integrations where company_id = $1", owner.company) == 0
