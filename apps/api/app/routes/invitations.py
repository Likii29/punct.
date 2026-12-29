import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Depends
from pydantic import BaseModel, EmailStr, Field, StringConstraints

from .. import email
from ..auth import User
from ..config import get_settings
from ..context import RANK, Ctx, Role, write_audit
from ..db import db
from ..errors import ApiError, conflict, forbidden, not_found
from ..rate_limit import limit
from ..validation import Input, JobTitle
from .conversations import sync_department_channels

router = APIRouter(tags=["invitations"])
public = APIRouter(tags=["invitations"])

LIFETIME = timedelta(days=7)


class InvitationCreate(Input):
    emails: Annotated[list[EmailStr], Field(min_length=1, max_length=20)]
    role: Literal["admin", "manager", "employee"] = "employee"
    department_id: UUID | None = None


class Invitation(BaseModel):
    id: UUID
    email: str
    role: Role
    department_name: str | None
    invited_by_name: str | None
    expires_at: datetime
    expired: bool
    created_at: datetime


class InviteResult(BaseModel):
    email: str
    ok: bool
    error: str | None = None
    # Shown once. Only a hash is stored, so a lost link has to be renewed.
    link: str | None = None
    email_status: email.EmailStatus | None = None


class TokenInput(Input):
    token: Annotated[str, StringConstraints(min_length=20, max_length=100)]


class AcceptInput(TokenInput):
    job_title: JobTitle = None


class InvitationPreview(BaseModel):
    company_name: str
    invited_by_name: str | None
    email: str
    role: Role
    expires_at: datetime


class Accepted(BaseModel):
    company_id: UUID
    slug: str


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_link() -> tuple[str, str]:
    token = secrets.token_urlsafe(32)
    return hash_token(token), f"{get_settings().web_url.rstrip('/')}/invite/{token}"


async def deliver(ctx: Ctx, to: str, link: str) -> email.EmailStatus:
    names = await ctx.conn.fetchrow(
        """select c.name as company, coalesce(nullif(u.full_name, ''), u.email::text) as inviter
             from companies c, users u where c.id = $1 and u.id = $2""",
        ctx.company_id,
        ctx.user_id,
    )
    return await email.send(
        to,
        f"{names['inviter']} invited you to {names['company']} on Punct.",
        f"{names['inviter']} invited you to join {names['company']} on Punct., where the team "
        f"keeps track of its conversations and commitments.\n\n"
        f"Accept the invitation:\n{link}\n\n"
        f"The link works for 7 days and only for {to}. "
        f"If you weren't expecting this, you can ignore it.\n",
    )


@router.get("/companies/{company_id}/invitations")
async def list_invitations(ctx: Ctx) -> list[Invitation]:
    ctx.require("members.invite")
    rows = await ctx.conn.fetch(
        """select i.id, i.email::text, i.role::text, i.expires_at, i.created_at,
                  i.expires_at < now() as expired, d.name::text as department_name,
                  coalesce(nullif(u.full_name, ''), u.email::text) as invited_by_name
             from invitations i
             left join departments d on d.company_id = i.company_id and d.id = i.department_id
             left join users u on u.id = i.invited_by
            where i.company_id = $1 and i.accepted_at is null and i.revoked_at is null
            order by i.created_at desc""",
        ctx.company_id,
    )
    return [Invitation(**dict(r)) for r in rows]


@router.post("/companies/{company_id}/invitations", dependencies=[Depends(limit("invite", 30, 3600))])
async def create_invitations(data: InvitationCreate, ctx: Ctx) -> list[InviteResult]:
    """Each address succeeds or fails on its own, so one typo doesn't sink the batch."""
    ctx.require("members.invite")
    if RANK[data.role] >= ctx.rank:
        raise forbidden("You can only invite people to roles below your own.")
    results = []
    for address in dict.fromkeys(e.lower() for e in data.emails):
        is_member = await ctx.conn.fetchval(
            """select 1 from company_members m join users u on u.id = m.user_id
                where m.company_id = $1 and u.email = $2::citext and m.status <> 'removed'""",
            ctx.company_id,
            address,
        )
        if is_member:
            results.append(InviteResult(email=address, ok=False, error="Already in this workspace"))
            continue
        token_hash, link = new_link()
        try:
            async with ctx.conn.transaction():
                invitation_id = await ctx.conn.fetchval(
                    """insert into invitations
                         (company_id, email, role, department_id, token_hash, invited_by, expires_at)
                       values ($1, $2, $3::member_role, $4, $5, $6, $7) returning id""",
                    ctx.company_id, address, data.role, data.department_id, token_hash,
                    ctx.user_id, datetime.now(UTC) + LIFETIME,
                )  # fmt: skip
        except asyncpg.UniqueViolationError:
            results.append(InviteResult(email=address, ok=False, error="Already invited"))
            continue
        await ctx.audit("invitation.created", f"Invited {address} as {data.role}", "invitation", invitation_id)
        status = await deliver(ctx, address, link)
        results.append(InviteResult(email=address, ok=True, link=link, email_status=status))
    return results


async def open_invitation(ctx: Ctx, invitation_id: UUID) -> asyncpg.Record:
    ctx.require("members.invite")
    row = await ctx.conn.fetchrow(
        """select id, email::text, role::text from invitations
            where company_id = $1 and id = $2 and accepted_at is null and revoked_at is null""",
        ctx.company_id,
        invitation_id,
    )
    if row is None:
        raise not_found("That invitation")
    if RANK[row["role"]] >= ctx.rank:
        raise forbidden("You can only manage invitations to roles below your own.")
    return row


@router.post(
    "/companies/{company_id}/invitations/{invitation_id}/renew",
    dependencies=[Depends(limit("invite", 30, 3600))],
)
async def renew_invitation(invitation_id: UUID, ctx: Ctx) -> InviteResult:
    """Issues a new link and invalidates the previous one."""
    row = await open_invitation(ctx, invitation_id)
    token_hash, link = new_link()
    await ctx.conn.execute(
        "update invitations set token_hash = $2, expires_at = $3 where id = $1",
        invitation_id,
        token_hash,
        datetime.now(UTC) + LIFETIME,
    )
    await ctx.audit(
        "invitation.renewed",
        f"Renewed the invitation for {row['email']}",
        "invitation",
        invitation_id,
    )
    status = await deliver(ctx, row["email"], link)
    return InviteResult(email=row["email"], ok=True, link=link, email_status=status)


@router.delete("/companies/{company_id}/invitations/{invitation_id}", status_code=204)
async def revoke_invitation(invitation_id: UUID, ctx: Ctx) -> None:
    row = await open_invitation(ctx, invitation_id)
    await ctx.conn.execute("update invitations set revoked_at = now() where id = $1", invitation_id)
    await ctx.audit(
        "invitation.revoked",
        f"Revoked the invitation for {row['email']}",
        "invitation",
        invitation_id,
    )


FIND = """
  select i.*, i.email::text as email_text, i.role::text as role_text, c.name as company_name, c.slug,
         coalesce(nullif(u.full_name, ''), u.email::text) as invited_by_name
    from invitations i join companies c on c.id = i.company_id
    left join users u on u.id = i.invited_by
   where i.token_hash = $1"""


def check_usable(row: asyncpg.Record | None) -> asyncpg.Record:
    if row is None or row["revoked_at"]:
        raise ApiError(404, "invitation_invalid", "This invitation link isn't valid any more.")
    if row["accepted_at"]:
        raise ApiError(410, "invitation_used", "This invitation has already been accepted.")
    if row["expires_at"] < datetime.now(UTC):
        raise ApiError(410, "invitation_expired", "This invitation has expired.")
    return row


@public.post("/invitations/preview", dependencies=[Depends(limit("preview", 30, 60))])
async def preview_invitation(data: TokenInput) -> InvitationPreview:
    """No sign-in needed. The token travels in the body so it stays out of access logs."""
    async with db.as_system() as conn:
        row = check_usable(await conn.fetchrow(FIND, hash_token(data.token)))
    return InvitationPreview(
        company_name=row["company_name"],
        invited_by_name=row["invited_by_name"],
        email=row["email_text"],
        role=row["role_text"],
        expires_at=row["expires_at"],
    )


@router.post("/invitations/accept", dependencies=[Depends(limit("accept", 20, 60))])
async def accept_invitation(data: AcceptInput, user: User) -> Accepted:
    async with db.as_system() as conn:
        row = check_usable(await conn.fetchrow(f"{FIND} for update of i", hash_token(data.token)))
        me = await conn.fetchrow("select email::text, full_name from users where id = $1", user.id)
        if me is None or me["email"].lower() != row["email_text"].lower():
            raise ApiError(
                403, "wrong_account",
                f"This invitation is for {row['email_text']}. Sign in with that address to accept it.",
            )  # fmt: skip
        company_id = row["company_id"]
        status = await conn.fetchval(
            "select status::text from company_members where company_id = $1 and user_id = $2",
            company_id,
            user.id,
        )
        if status == "suspended":
            raise forbidden("Your access to this workspace is suspended. Contact an administrator.")
        if status == "active":
            raise conflict("already_member", "You're already in this workspace.")
        member_id = await conn.fetchval(
            """insert into company_members
                 (company_id, user_id, role, department_id, job_title, onboarded_at)
               values ($1, $2, $3::member_role, $4, $5, now())
               on conflict (company_id, user_id) do update
                 set role = excluded.role, department_id = excluded.department_id, manager_id = null,
                     job_title = excluded.job_title, status = 'active', joined_at = now()
               returning id""",
            company_id, user.id, row["role_text"], row["department_id"],
            data.job_title or row["job_title"],
        )  # fmt: skip
        await conn.execute("update invitations set accepted_at = now() where id = $1", row["id"])
        await sync_department_channels(conn, company_id)
        await write_audit(
            conn, company_id, user.id, "member.joined", f"{me['full_name'] or me['email']} joined",
            "member", member_id, {"role": row["role_text"]},
        )  # fmt: skip
    return Accepted(company_id=company_id, slug=row["slug"])
