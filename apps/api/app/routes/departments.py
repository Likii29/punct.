from typing import Annotated
from uuid import UUID

import asyncpg
from fastapi import APIRouter
from pydantic import BaseModel, StringConstraints

from ..context import Ctx
from ..errors import conflict, not_found
from ..validation import Input

router = APIRouter(prefix="/companies/{company_id}/departments", tags=["departments"])


class DepartmentInput(Input):
    name: Annotated[str, StringConstraints(min_length=2, max_length=60)]


class Department(BaseModel):
    id: UUID
    name: str
    member_count: int = 0


@router.get("")
async def list_departments(ctx: Ctx) -> list[Department]:
    rows = await ctx.conn.fetch(
        """select d.id, d.name::text, count(m.id) as member_count
             from departments d
             left join company_members m on m.company_id = d.company_id
                  and m.department_id = d.id and m.status = 'active'
            where d.company_id = $1 group by d.id order by d.name""",
        ctx.company_id,
    )
    return [Department(**dict(r)) for r in rows]


@router.post("", status_code=201)
async def create_department(data: DepartmentInput, ctx: Ctx) -> Department:
    ctx.require("departments.manage")
    try:
        async with ctx.conn.transaction():
            row = await ctx.conn.fetchrow(
                "insert into departments (company_id, name) values ($1, $2) returning id, name::text",
                ctx.company_id,
                data.name,
            )
    except asyncpg.UniqueViolationError as e:
        raise conflict("name_taken", f"There is already a department called {data.name}.") from e
    await ctx.audit("department.created", f"Created the {data.name} department", "department", row["id"])
    return Department(**dict(row))


@router.patch("/{department_id}")
async def rename_department(department_id: UUID, data: DepartmentInput, ctx: Ctx) -> Department:
    ctx.require("departments.manage")
    try:
        async with ctx.conn.transaction():
            row = await ctx.conn.fetchrow(
                """update departments set name = $3 where company_id = $1 and id = $2
                   returning id, name::text""",
                ctx.company_id,
                department_id,
                data.name,
            )
    except asyncpg.UniqueViolationError as e:
        raise conflict("name_taken", f"There is already a department called {data.name}.") from e
    if row is None:
        raise not_found("That department")
    await ctx.audit("department.renamed", f"Renamed a department to {data.name}", "department", department_id)
    return Department(**dict(row))


@router.delete("/{department_id}", status_code=204)
async def delete_department(department_id: UUID, ctx: Ctx) -> None:
    """People in the department stay in the workspace, without a department."""
    ctx.require("departments.manage")
    name = await ctx.conn.fetchval(
        "delete from departments where company_id = $1 and id = $2 returning name::text",
        ctx.company_id,
        department_id,
    )
    if name is None:
        raise not_found("That department")
    await ctx.audit("department.deleted", f"Deleted the {name} department", "department", department_id)
