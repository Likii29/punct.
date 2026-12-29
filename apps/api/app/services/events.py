"""Live updates.

Events travel through Postgres NOTIFY, so they are delivered only when the transaction
commits and reach every API process. They carry ids, never content: clients refetch
through the API, which applies permissions.
"""

import asyncio
import json
import logging
from collections import defaultdict
from collections.abc import Iterable
from uuid import UUID

import asyncpg
from fastapi import WebSocket

from ..config import Settings
from ..db import db

log = logging.getLogger("punct.events")
CHANNEL = "punct_events"


async def emit(conn: asyncpg.Connection, members: Iterable[UUID | str], kind: str, **data) -> None:
    ids = [str(m) for m in dict.fromkeys(members)]
    for i in range(0, len(ids), 100):
        body = {
            "to": ids[i : i + 100],
            "event": {"type": kind, **{k: str(v) if v is not None else None for k, v in data.items()}},
        }
        await conn.execute("select pg_notify($1, $2)", CHANNEL, json.dumps(body))


async def company_members(conn: asyncpg.Connection, company_id: UUID) -> list[UUID]:
    rows = await conn.fetch(
        "select id from company_members where company_id = $1 and status = 'active'", company_id
    )
    return [r["id"] for r in rows]


class Hub:
    def __init__(self) -> None:
        self.sockets: dict[str, set[WebSocket]] = defaultdict(set)
        self.task: asyncio.Task | None = None

    def start(self, settings: Settings) -> None:
        self.task = asyncio.create_task(self._listen(settings.database_url.get_secret_value()))

    async def stop(self) -> None:
        if self.task:
            self.task.cancel()

    async def _listen(self, url: str) -> None:
        while True:
            conn = None
            try:
                conn = await asyncpg.connect(url)
                queue: asyncio.Queue[str] = asyncio.Queue()
                await conn.add_listener(CHANNEL, lambda _c, _p, _ch, payload, q=queue: q.put_nowait(payload))
                while not conn.is_closed():
                    try:
                        await self._deliver(json.loads(await asyncio.wait_for(queue.get(), 30)))
                    except TimeoutError:
                        await conn.execute("select 1")
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("live update listener dropped; reconnecting")
            finally:
                if conn:
                    conn.terminate()
            await asyncio.sleep(2)

    async def _deliver(self, body: dict) -> None:
        for member in body["to"]:
            for ws in list(self.sockets.get(member, ())):
                try:
                    if body["event"]["type"] == "access_ended":
                        await ws.close(4403)
                    else:
                        await asyncio.wait_for(ws.send_json(body["event"]), 5)
                except Exception:
                    self.sockets[member].discard(ws)

    async def seen(self, company_id: UUID, member_id: UUID, online: bool) -> None:
        """Records presence, telling the company only when it changes."""
        async with db.as_system() as conn:
            before = await conn.fetchval(
                "select last_seen_at > now() - interval '70 seconds' from member_presence where member_id = $1",
                member_id,
            )
            await conn.execute(
                """insert into member_presence (member_id, company_id, last_seen_at)
                   values ($1, $2, case when $3 then now() else now() - interval '1 hour' end)
                   on conflict (member_id) do update set last_seen_at = excluded.last_seen_at""",
                member_id, company_id, online,
            )  # fmt: skip
            if bool(before) != online:
                await emit(conn, await company_members(conn, company_id), "presence", member_id=member_id)


hub = Hub()
