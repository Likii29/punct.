from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel

from ..context import RANK, Ctx, Role, write_audit
from ..db import db
from ..errors import ApiError, conflict, forbidden, not_found
from ..services.events import emit
from ..validation import Input, JobTitle
from .conversations import sync_department_channels

router = APIRouter(prefix="/companies/{company_id}/members", tags=["people"])


class Member(BaseModel):
    id: UUID
    user_id: UUID
    full_name: str
    email: str
    avatar_url: str | None
    timezone: str
    role: Role
    status: Literal["active", "suspended", "removed"]
    job_title: str | None
    department_id: UUID | None
    department_name: str | None
    manager_id: UUID | None
    joined_at: datetime
    open_commitments: int
    can_edit: bool


class MemberUpdate(Input):
    role: Literal["admin", "manager", "employee"] | None = None
    status: Literal["active", "suspended"] | None = None
    job_title: JobTitle = None
    department_id: UUID | None = None
    manager_id: UUID | None = None


class MyDetails(Input):
    job_title: JobTitle


SELECT = """
  select m.id, m.user_id, u.full_name, u.email::text, u.avatar_url, u.timezone, m.role::text,
         m.status::text, m.job_title, m.department_id, d.name::text as department_name, m.manager_id,
         m.joined_at,
         (select count(*) from commitments c where c.company_id = m.company_id
             and c.responsible_id = m.id and c.status not in ('completed', 'cancelled')) as open_commitments
    from company_members m
    join users u on u.id = m.user_id
    left join departments d on d.company_id = m.company_id and d.id = m.department_id
   where m.company_id = $1 and m.status <> 'removed'"""


def present(ctx: Ctx, row) -> Member:
    editable = ctx.can("members.manage") and (row["user_id"] == ctx.user_id or RANK[row["role"]] < ctx.rank)
    return Member(**dict(row), can_edit=editable)


async def load(ctx: Ctx, member_id: UUID) -> Member:
    row = await ctx.conn.fetchrow(f"{SELECT} and m.id = $2", ctx.company_id, member_id)
    if row is None:
        raise not_found("That person")
    return present(ctx, row)


@router.get("")
async def list_members(ctx: Ctx) -> list[Member]:
    rows = await ctx.conn.fetch(f"{SELECT} order by m.role, lower(u.full_name), u.email", ctx.company_id)
    return [present(ctx, r) for r in rows]


@router.patch("/me", status_code=204)
async def update_my_details(data: MyDetails, ctx: Ctx) -> None:
    """The one part of a membership people control themselves."""
    await ctx.conn.execute(
        "update company_members set job_title = $2 where id = $1", ctx.member_id, data.job_title
    )


@router.patch("/{member_id}")
async def update_member(member_id: UUID, data: MemberUpdate, ctx: Ctx) -> Member:
    ctx.require("members.manage")
    target = await load(ctx, member_id)
    changes = data.model_dump(exclude_unset=True)
    changes = {
        k: v for k, v in changes.items()
        if getattr(target, k) != v and not (k in ("role", "status") and v is None)
    }  # fmt: skip
    is_self = target.id == ctx.member_id
    if is_self and changes.keys() & {"role", "status"}:
        raise forbidden("You can't change your own role or access.")
    if not is_self and RANK[target.role] >= ctx.rank:
        raise forbidden("You can only manage people whose role is below yours.")
    if "role" in changes and RANK[changes["role"]] >= ctx.rank:
        raise forbidden("You can only assign roles below your own.")
    if changes.get("manager_id"):
        await check_manager(ctx, member_id, changes["manager_id"])
    if not changes:
        return target
    sets = ", ".join(f"{col} = ${i}" for i, col in enumerate(changes, 3))
    await ctx.conn.execute(
        f"update company_members set {sets} where company_id = $1 and id = $2",
        ctx.company_id,
        member_id,
        *changes.values(),
    )
    name = target.full_name or target.email
    summary = f"Updated {name}'s details"
    if "role" in changes:
        summary = f"Changed {name}'s role from {target.role} to {changes['role']}"
    elif "status" in changes:
        verb = "Suspended" if changes["status"] == "suspended" else "Restored"
        summary = f"{verb} {name}'s access"
    async with ctx.elevated() as conn:
        await sync_department_channels(conn, ctx.company_id)
        if changes.get("status") == "suspended":
            await emit(conn, [member_id], "access_ended")
    await ctx.audit(
        "member.updated", summary, "member", member_id,
        changes={k: str(v) if v is not None else None for k, v in changes.items()},
    )  # fmt: skip
    return await load(ctx, member_id)


async def check_manager(ctx: Ctx, member_id: UUID, manager_id: UUID) -> None:
    """A reporting line must stay in the workspace and must not loop back on itself."""
    chain = await ctx.conn.fetch(
        """with recursive up as (
             select id, manager_id, status from company_members where company_id = $1 and id = $2
             union
             select m.id, m.manager_id, m.status from company_members m join up on m.id = up.manager_id
              where m.company_id = $1)
           select id, status::text from up""",
        ctx.company_id,
        manager_id,
    )
    if not chain or not any(r["id"] == manager_id and r["status"] == "active" for r in chain):
        raise not_found("That manager")
    if any(r["id"] == member_id for r in chain):
        raise conflict("reporting_loop", "That would make this person report to themselves.")


@router.delete("/{member_id}", status_code=204)
async def remove_member(member_id: UUID, ctx: Ctx) -> None:
    """Ends access immediately. Their history and commitments stay for the record."""
    ctx.require("members.manage")
    target = await load(ctx, member_id)
    if target.id == ctx.member_id:
        raise forbidden("You can't remove yourself.")
    if RANK[target.role] >= ctx.rank:
        raise forbidden("You can only remove people whose role is below yours.")
    await ctx.conn.execute(
        "update company_members set status = 'removed' where company_id = $1 and id = $2",
        ctx.company_id,
        member_id,
    )
    async with ctx.elevated() as conn:
        await end_access(conn, ctx.company_id, member_id)
    await ctx.audit("member.removed", f"Removed {target.full_name or target.email}", "member", member_id)


async def end_access(conn, company_id: UUID, member_id: UUID) -> None:
    """Closes live connections and forgets personal accounts, tokens and pending suggestions."""
    await sync_department_channels(conn, company_id)
    await conn.execute(
        "delete from integrations where company_id = $1 and member_id = $2", company_id, member_id
    )
    await conn.execute("delete from extension_tokens where member_id = $1", member_id)
    await conn.execute(
        "update proposals set status = 'expired' where member_id = $1 and status = 'pending'", member_id
    )
    await conn.execute("delete from reminders where member_id = $1 and sent_at is null", member_id)
    await emit(conn, [member_id], "access_ended")


@router.post("/{member_id}/make-owner", status_code=204)
async def transfer_ownership(member_id: UUID, ctx: Ctx) -> None:
    """Hands the workspace over. The current owner becomes an administrator."""
    if ctx.role != "owner":
        raise forbidden("Only the owner can transfer ownership.")
    if member_id == ctx.member_id:
        raise conflict("already_owner", "You already own this workspace.")
    async with db.as_system() as conn:
        rows = await conn.fetch(
            """select m.id, m.role::text, m.status::text, m.user_id,
                      coalesce(nullif(u.full_name, ''), u.email::text) as name
                 from company_members m join users u on u.id = m.user_id
                where m.company_id = $1 and m.id = any($2) order by m.id for update of m""",
            ctx.company_id,
            [ctx.member_id, member_id],
        )
        people = {r["id"]: r for r in rows}
        target = people.get(member_id)
        if people[ctx.member_id]["role"] != "owner":
            raise forbidden("Only the owner can transfer ownership.")
        if target is None or target["status"] != "active":
            raise ApiError(422, "not_active", "Ownership can only go to an active member.")
        await conn.execute("update company_members set role = 'admin' where id = $1", ctx.member_id)
        await conn.execute("update company_members set role = 'owner' where id = $1", member_id)
        await write_audit(
            conn, ctx.company_id, ctx.user_id, "workspace.ownership_transferred",
            f"Transferred ownership to {target['name']}", "member", member_id, {},
        )  # fmt: skip
