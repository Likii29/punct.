from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from ..context import RANK, Ctx
from ..errors import ApiError, forbidden
from ..validation import Input

router = APIRouter(prefix="/companies/{company_id}/roles", tags=["roles"])

EditableRole = Literal["admin", "manager", "employee"]


class Permission(BaseModel):
    key: str
    area: str
    label: str
    description: str


class RoleMatrix(BaseModel):
    permissions: list[Permission]
    grants: dict[EditableRole, list[str]]
    editable_roles: list[EditableRole]
    grantable: list[str]


class RolePermissions(Input):
    permissions: list[str]


@router.get("")
async def get_roles(ctx: Ctx) -> RoleMatrix:
    catalogue = await ctx.conn.fetch("select * from permissions order by sort_order")
    rows = await ctx.conn.fetch(
        "select role::text, permission_key from role_permissions where company_id = $1",
        ctx.company_id,
    )
    grants: dict[str, list[str]] = {"admin": [], "manager": [], "employee": []}
    for r in rows:
        grants[r["role"]].append(r["permission_key"])
    manage = ctx.can("roles.manage")
    return RoleMatrix(
        permissions=[dict(p) for p in catalogue],
        grants=grants,
        editable_roles=[r for r in grants if manage and RANK[r] < ctx.rank],
        grantable=sorted(ctx.permissions) if manage else [],
    )


@router.put("/{role}")
async def set_role_permissions(role: EditableRole, data: RolePermissions, ctx: Ctx) -> RoleMatrix:
    ctx.require("roles.manage")
    if RANK[role] >= ctx.rank:
        raise forbidden("You can only change roles below your own.")
    known = {r["key"] for r in await ctx.conn.fetch("select key from permissions")}
    wanted = set(data.permissions)
    if wanted - known:
        raise ApiError(422, "unknown_permission", "One of those permissions doesn't exist.")
    current = {
        r["permission_key"]
        for r in await ctx.conn.fetch(
            "select permission_key from role_permissions where company_id = $1 and role = $2::member_role",
            ctx.company_id,
            role,
        )
    }
    added, removed = wanted - current, current - wanted
    if (added | removed) - ctx.permissions:
        raise forbidden("You can only change permissions you hold yourself.")
    if removed:
        await ctx.conn.execute(
            """delete from role_permissions where company_id = $1 and role = $2::member_role
                and permission_key = any($3)""",
            ctx.company_id,
            role,
            list(removed),
        )
    if added:
        await ctx.conn.execute(
            """insert into role_permissions (company_id, role, permission_key)
               select $1, $2::member_role, unnest($3::text[])""",
            ctx.company_id,
            role,
            list(added),
        )
    if added or removed:
        await ctx.audit(
            "role.permissions_updated", f"Changed what the {role} role can do", "role", None,
            role=role, added=sorted(added), removed=sorted(removed),
        )  # fmt: skip
    return await get_roles(ctx)
