"""Request context: who is calling, in which workspace, with which permissions."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal
from uuid import UUID

import asyncpg
from fastapi import Depends

from .auth import User
from .db import db
from .errors import forbidden, not_found

Role = Literal["owner", "admin", "manager", "employee"]
RANK: dict[str, int] = {"owner": 4, "admin": 3, "manager": 2, "employee": 1}


@dataclass
class Workspace:
    conn: asyncpg.Connection
    user_id: UUID
    company_id: UUID
    member_id: UUID
    department_id: UUID | None
    role: Role
    name: str = ""
    timezone: str = "UTC"
    permissions: set[str] = field(default_factory=set)

    @property
    def rank(self) -> int:
        return RANK[self.role]

    def can(self, permission: str) -> bool:
        return permission in self.permissions

    def require(self, permission: str) -> None:
        if not self.can(permission):
            raise forbidden()

    @asynccontextmanager
    async def elevated(self) -> AsyncIterator[asyncpg.Connection]:
        """Lifts Row Level Security for a few statements in the same transaction.

        For effects on other people's rows: delivering a notification, creating a
        conversation, queueing a job. Check permission before entering.
        """
        await self.conn.execute("reset role")
        try:
            yield self.conn
        finally:
            with suppress(asyncpg.InFailedSQLTransactionError):
                await self.conn.execute("set local role punct_api")

    async def audit(
        self,
        action: str,
        summary: str,
        entity_type: str,
        entity_id: UUID | None = None,
        **details: Any,
    ) -> None:
        await write_audit(
            self.conn,
            self.company_id,
            self.user_id,
            action,
            summary,
            entity_type,
            entity_id,
            details,
        )


async def write_audit(conn, company_id, user_id, action, summary, entity_type, entity_id, details):
    await conn.execute(
        """insert into audit_logs
             (company_id, actor_user_id, action, summary, entity_type, entity_id, details)
           values ($1, $2, $3, $4, $5, $6, $7)""",
        company_id, user_id, action, summary, entity_type, entity_id, details,
    )  # fmt: skip


async def user_connection(user: User):
    async with db.as_user(user.id) as conn:
        yield conn


# scope="function" commits before the response leaves, so a client that immediately
# refetches always sees its own write, and a failed commit becomes a real error.
UserConn = Annotated[asyncpg.Connection, Depends(user_connection, scope="function")]


async def load_workspace(conn: asyncpg.Connection, user_id: UUID, company_id: UUID) -> Workspace:
    me = await conn.fetchrow(
        """select m.id, m.role::text, m.department_id, u.full_name, u.email::text, u.timezone
             from company_members m join users u on u.id = m.user_id
            where m.company_id = $1 and m.user_id = $2 and m.status = 'active'""",
        company_id,
        user_id,
    )
    if me is None:  # same answer whether it doesn't exist or isn't yours
        raise not_found("That workspace")
    keys = await conn.fetch("select key from permissions where app.has_permission($1, key)", company_id)
    return Workspace(
        conn=conn,
        user_id=user_id,
        company_id=company_id,
        member_id=me["id"],
        department_id=me["department_id"],
        role=me["role"],
        name=me["full_name"] or me["email"],
        timezone=me["timezone"],
        permissions={r["key"] for r in keys},
    )


async def workspace(company_id: UUID, user: User, conn: UserConn) -> Workspace:
    return await load_workspace(conn, user.id, company_id)


@asynccontextmanager
async def open_workspace(user_id: UUID, company_id: UUID) -> AsyncIterator[Workspace]:
    """A workspace context outside a request dependency: background jobs, and requests that
    talk to a slow service and shouldn't hold a transaction open meanwhile."""
    async with db.as_user(user_id) as conn:
        yield await load_workspace(conn, user_id, company_id)


Ctx = Annotated[Workspace, Depends(workspace)]
