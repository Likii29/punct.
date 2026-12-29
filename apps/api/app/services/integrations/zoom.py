"""Zoom: cloud recording transcripts, delivered by Zoom's signed webhook."""

import hashlib
import hmac
import re
import time
from datetime import datetime, timedelta
from urllib.parse import urlsplit
from uuid import UUID

from ...config import get_settings
from ...db import db
from ..jobs import Permanent, enqueue, job
from . import base


def verify(timestamp: str, signature: str, raw: bytes) -> bool:
    secret = get_settings().zoom_webhook_secret
    if not secret or not timestamp.isdigit() or abs(time.time() - int(timestamp)) > 300:
        return False
    expected = (
        "v0="
        + hmac.new(
            secret.get_secret_value().encode(), b"v0:" + timestamp.encode() + b":" + raw, hashlib.sha256
        ).hexdigest()
    )
    return hmac.compare_digest(expected, signature)


def challenge(plain: str) -> dict:
    secret = get_settings().zoom_webhook_secret.get_secret_value()
    return {
        "plainToken": plain,
        "encryptedToken": hmac.new(secret.encode(), plain.encode(), hashlib.sha256).hexdigest(),
    }


async def account(token: str) -> dict:
    async with base.client() as c:
        res = await c.get("https://api.zoom.us/v2/users/me", headers={"Authorization": f"Bearer {token}"})
    if res.is_error:
        raise base.IntegrationError(
            "Zoom didn't share the account's details. Check the app's permissions and try again."
        )
    return res.json()


def parse_vtt(text: str) -> list[tuple[int, int, str, str]]:
    """(start ms, end ms, speaker, words), joining consecutive lines from one speaker."""

    def ms(t: str) -> int:
        h, m, s = t.split(":")
        return int((int(h) * 3600 + int(m) * 60 + float(s)) * 1000)

    out: list[tuple[int, int, str, str]] = []
    for block in re.split(r"\r?\n\r?\n", text):
        found = re.search(r"(\d+:\d\d:\d\d\.\d+) --> (\d+:\d\d:\d\d\.\d+)[^\n]*\n(.+)", block, re.S)
        if not found:
            continue
        words = " ".join(found[3].split())
        speaker, sep, rest = words.partition(": ")
        if not sep or len(speaker) > 80:
            speaker, rest = "Unknown speaker", words
        a, b = ms(found[1]), ms(found[2])
        if out and out[-1][2] == speaker and a - out[-1][1] < 3000 and len(out[-1][3]) < 600:
            out[-1] = (out[-1][0], b, speaker, f"{out[-1][3]} {rest}")
        else:
            out.append((a, b, speaker, rest))
    return out


async def on_event(event: dict) -> None:
    """Queues the work and returns quickly; Zoom retries anything slow."""
    if event.get("event") != "recording.transcript_completed":
        return
    p = event["payload"]
    obj = p["object"]
    file = next((f for f in obj.get("recording_files", []) if f.get("file_type") == "TRANSCRIPT"), None)
    if file is None:
        return
    async with db.as_system() as conn:
        iid = await conn.fetchval(
            "select id from integrations where provider = 'zoom' and status = 'connected' and config ->> 'account_id' = $1",
            p.get("account_id"),
        )
        if iid:
            await enqueue(conn, "zoom_transcript", {
                "id": iid, "uuid": obj["uuid"], "topic": obj.get("topic") or "Zoom meeting", "start": obj["start_time"], "minutes": obj.get("duration") or 1,
                "host": obj.get("host_email") or "", "url": file["download_url"], "token": event.get("download_token") or "",
            }, key=f"zoom:{obj['uuid']}")  # fmt: skip


@job("zoom_transcript")
async def zoom_transcript(p: dict) -> None:
    host = urlsplit(p["url"]).hostname or ""
    if urlsplit(p["url"]).scheme != "https" or not (host == "zoom.us" or host.endswith(".zoom.us")):
        raise Permanent("transcript address is not Zoom's")
    iid = UUID(p["id"])
    if p["token"]:
        async with base.client() as c:
            res = await c.get(
                p["url"], headers={"Authorization": f"Bearer {p['token']}"}, follow_redirects=True
            )
    else:
        res = await base.call(iid, "GET", p["url"], follow_redirects=True)
    if res.is_error or "WEBVTT" not in res.text[:200]:
        raise base.IntegrationError("Zoom's transcript isn't ready yet")
    lines = parse_vtt(res.text)
    start = datetime.fromisoformat(p["start"].replace("Z", "+00:00"))
    async with db.as_system() as conn:
        i = await conn.fetchrow("select * from integrations where id = $1", iid)
        cid = i["company_id"]
        owner = await conn.fetchval(
            "select m.id from company_members m join users u on u.id = m.user_id where m.company_id = $1 and m.status = 'active' and u.email = $2::citext", cid, p["host"]
        ) or UUID(i["config"]["owner_member_id"])  # fmt: skip
        mid = await conn.fetchval(
            """insert into meetings (company_id, title, host_id, status, starts_at, ends_at, started_at, ended_at, external_source, external_id, transcription_enabled)
               values ($1, $2, $3, 'ended', $4, $5, $4, $5, 'zoom', $6, true) on conflict do nothing returning id""",
            cid, p["topic"][:160], owner, start, start + timedelta(minutes=max(int(p["minutes"]), 1)), p["uuid"],
        )  # fmt: skip
        if mid is None:  # already imported
            return
        names = {name.lower() for *_, name, _ in lines}
        for r in await conn.fetch(
            "select m.id, lower(u.full_name) as name from company_members m join users u on u.id = m.user_id where m.company_id = $1 and m.status = 'active'",
            cid,
        ):
            if r["name"] in names or r["id"] == owner:
                await conn.execute(
                    "insert into meeting_participants (company_id, meeting_id, member_id, response) values ($1, $2, $3, 'accepted') on conflict do nothing",
                    cid,
                    mid,
                    r["id"],
                )
        await conn.executemany(
            "insert into meeting_transcripts (company_id, meeting_id, speaker_name, content, starts_ms, ends_ms) values ($1, $2, $3, $4, $5, $6)",
            [(cid, mid, who, words, a, max(a, b)) for a, b, who, words in lines],
        )
        await conn.execute("update integrations set last_synced_at = now() where id = $1", iid)
        await enqueue(conn, "summarize_meeting", {"id": mid}, key=f"summarize_meeting:{mid}")
        await enqueue(conn, "analyze_meeting", {"id": mid}, key=f"analyze_meeting:{mid}")
