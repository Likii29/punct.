"""Database access.

`as_user` is the normal path: it assumes the restricted punct_api role and the caller's
identity for one transaction, so Row Level Security applies to every statement.
`as_system` bypasses RLS and is reserved for operations that have no member yet
(creating a workspace, accepting an invitation) or must act above any role.
"""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

import asyncpg

from .config import Settings


class Database:
    pool: asyncpg.Pool

    async def connect(self, settings: Settings) -> None:
        async def init(conn: asyncpg.Connection) -> None:
            await conn.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")

        self.pool = await asyncpg.create_pool(
            settings.database_url.get_secret_value(),
            min_size=1,
            max_size=10,
            command_timeout=15,
            init=init,
            statement_cache_size=0 if settings.database_pooled else 100,
        )

    async def close(self) -> None:
        await self.pool.close()

    @asynccontextmanager
    async def as_user(self, user_id: UUID) -> AsyncIterator[asyncpg.Connection]:
        async with self.pool.acquire() as conn, conn.transaction():
            claims = json.dumps({"sub": str(user_id), "role": "authenticated"})
            await conn.execute("select set_config('request.jwt.claims', $1, true)", claims)
            await conn.execute("set local role punct_api")
            yield conn

    @asynccontextmanager
    async def as_system(self) -> AsyncIterator[asyncpg.Connection]:
        async with self.pool.acquire() as conn, conn.transaction():
            yield conn


db = Database()
