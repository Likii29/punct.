"""A durable job queue in Postgres.

Chosen over Celery because a job is written in the same transaction as the change that
causes it: no lost jobs when a broker is down, no jobs for changes that rolled back.
"""

import logging
from collections.abc import Awaitable, Callable
from typing import Any

import asyncpg

from ..db import db

log = logging.getLogger("punct.jobs")
Handler = Callable[[dict[str, Any]], Awaitable[None]]
HANDLERS: dict[str, Handler] = {}
MAX_ATTEMPTS = 5


class Permanent(Exception):
    """Retrying won't help."""


def job(kind: str) -> Callable[[Handler], Handler]:
    def register(fn: Handler) -> Handler:
        HANDLERS[kind] = fn
        return fn

    return register


async def enqueue(
    conn: asyncpg.Connection,
    kind: str,
    payload: dict | None = None,
    *,
    key: str | None = None,
    delay: float = 0,
) -> None:
    """With a key, at most one waiting job of that key exists."""
    await conn.execute(
        """insert into jobs (kind, payload, unique_key, run_at)
           values ($1, $2, $3, now() + make_interval(secs => $4))
           on conflict (unique_key) where unique_key is not null and locked_at is null and failed_at is null
           do nothing""",
        kind,
        {k: str(v) for k, v in (payload or {}).items()},
        key,
        delay,
    )


async def run_next() -> bool:
    """Runs one ready job. Returns False when there is nothing to do."""
    async with db.as_system() as conn:
        row = await conn.fetchrow(
            """update jobs set locked_at = now(), attempts = attempts + 1
                where id = (select id from jobs
                             where failed_at is null and run_at <= now()
                               and (locked_at is null or locked_at < now() - interval '15 minutes')
                             order by run_at for update skip locked limit 1)
                returning *"""
        )
    if row is None:
        return False
    try:
        await HANDLERS[row["kind"]](row["payload"])
    except Exception as e:
        final = isinstance(e, Permanent) or row["attempts"] >= MAX_ATTEMPTS
        log.log(
            logging.ERROR if final else logging.WARNING, "job %s failed: %r", row["kind"], e, exc_info=final
        )
        async with db.as_system() as conn:
            try:
                async with conn.transaction():
                    await conn.execute(
                        """update jobs set last_error = $2, failed_at = case when $3 then now() end,
                                  locked_at = case when $3 then locked_at end,
                                  run_at = now() + make_interval(secs => $4) where id = $1""",
                        row["id"], repr(e)[:1000], final, 15 * 4 ** (row["attempts"] - 1),
                    )  # fmt: skip
            except asyncpg.UniqueViolationError:  # a newer job already covers this one
                await conn.execute("delete from jobs where id = $1", row["id"])
    else:
        async with db.as_system() as conn:
            await conn.execute("delete from jobs where id = $1", row["id"])
    return True


async def drain(limit: int = 200) -> int:
    done = 0
    while done < limit and await run_next():
        done += 1
    return done
