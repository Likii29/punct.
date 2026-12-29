"""Connecting the Chrome extension to one workspace with its own limited, revocable token."""

import hashlib
import secrets
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel

from ..auth import EXTENSION_PREFIX
from ..config import get_settings
from ..context import Ctx
from ..errors import not_found

router = APIRouter(prefix="/companies/{company_id}/extension", tags=["extension"])


class ExtensionToken(BaseModel):
    token: str


class Connection(BaseModel):
    id: UUID
    last_used_at: datetime | None
    created_at: datetime


class ExtensionMe(BaseModel):
    company_name: str
    slug: str
    name: str
    member_id: UUID
    timezone: str
    web_url: str


@router.post("/connect")
async def connect(ctx: Ctx) -> ExtensionToken:
    token = EXTENSION_PREFIX + secrets.token_urlsafe(32)
    async with ctx.elevated() as conn:
        await conn.execute(
            "insert into extension_tokens (company_id, member_id, user_id, token_hash) values ($1, $2, $3, $4)",
            ctx.company_id,
            ctx.member_id,
            ctx.user_id,
            hashlib.sha256(token.encode()).hexdigest(),
        )
    await ctx.audit("extension.connected", "Connected the browser extension", "member", ctx.member_id)
    return ExtensionToken(token=token)


@router.get("/connections")
async def connections(ctx: Ctx) -> list[Connection]:
    rows = await ctx.conn.fetch(
        "select id, last_used_at, created_at from extension_tokens where company_id = $1 and member_id = $2 order by created_at desc",
        ctx.company_id,
        ctx.member_id,
    )
    return [Connection(**dict(r)) for r in rows]


@router.delete("/connections/{connection_id}", status_code=204)
async def disconnect(connection_id: UUID, ctx: Ctx) -> None:
    async with ctx.elevated() as conn:
        done = await conn.fetchval(
            "delete from extension_tokens where id = $1 and member_id = $2 returning id",
            connection_id,
            ctx.member_id,
        )
    if done is None:
        raise not_found("That connection")


@router.get("/me")
async def me(ctx: Ctx) -> ExtensionMe:
    c = await ctx.conn.fetchrow("select name, slug from companies where id = $1", ctx.company_id)
    return ExtensionMe(
        company_name=c["name"],
        slug=c["slug"],
        name=ctx.name,
        member_id=ctx.member_id,
        timezone=ctx.timezone,
        web_url=get_settings().web_url,
    )
