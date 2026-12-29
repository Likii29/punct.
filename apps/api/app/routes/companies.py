import re
import secrets
from typing import Annotated, Literal
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, StringConstraints

from ..auth import User
from ..context import Ctx, Role, write_audit
from ..db import db
from ..rate_limit import limit
from ..validation import Input, JobTitle, PersonName, Timezone, Website

router = APIRouter(tags=["workspace"])

SizeBand = Literal["1-4", "5-10", "11-25", "26-50", "51+"]
CompanyName = Annotated[str, StringConstraints(min_length=2, max_length=80)]


class CompanyCreate(Input):
    name: CompanyName
    industry: Annotated[str, StringConstraints(max_length=80)] | None = None
    size_band: SizeBand | None = None
    timezone: Timezone = "UTC"
    full_name: PersonName | None = None
    job_title: JobTitle = None


class CompanyUpdate(Input):
    name: CompanyName | None = None
    industry: Annotated[str, StringConstraints(max_length=80)] | None = None
    size_band: SizeBand | None = None
    website: Website = None
    about: Annotated[str, StringConstraints(max_length=500)] | None = None
    timezone: Timezone | None = None


class Company(BaseModel):
    id: UUID
    name: str
    slug: str
    industry: str | None
    size_band: SizeBand | None
    website: str | None
    about: str | None
    timezone: str


class Viewer(BaseModel):
    member_id: UUID
    role: Role
    department_id: UUID | None
    job_title: str | None
    permissions: list[str]


class WorkspaceView(BaseModel):
    company: Company
    viewer: Viewer


class Policies(Input):
    directory_visibility: Literal["company", "department"]
    ai_enabled: bool
    commitment_detection: Literal["off", "suggest", "auto"]
    internal_messages: Literal["off", "ask", "auto"]
    external_messages: Literal["off", "ask"]
    message_retention_days: Annotated[int, Field(ge=30, le=3650)] | None
    transcript_retention_days: Annotated[int, Field(ge=30, le=3650)] | None
    escalation_enabled: bool
    escalation_after_hours: Annotated[int, Field(ge=1, le=720)]
    escalation_target: Literal["manager", "admins"]


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40].strip("-")
    return slug or "team"


@router.post("/companies", status_code=201, dependencies=[Depends(limit("company", 5, 3600))])
async def create_company(data: CompanyCreate, user: User) -> Company:
    """Creates the workspace, its settings, default role permissions and its owner together."""
    base = slugify(data.name)
    async with db.as_system() as conn:
        for attempt in range(5):
            slug = base if attempt == 0 else f"{base}-{secrets.token_hex(3)}"
            try:
                async with conn.transaction():
                    company = await conn.fetchrow(
                        """insert into companies (name, slug, industry, size_band, timezone, created_by)
                           values ($1, $2, $3, $4, $5, $6) returning *""",
                        data.name, slug, data.industry, data.size_band, data.timezone, user.id,
                    )  # fmt: skip
                break
            except asyncpg.UniqueViolationError:
                continue
        else:
            raise RuntimeError("could not find a free workspace address")
        cid = company["id"]
        if data.full_name:
            await conn.execute("update users set full_name = $2 where id = $1", user.id, data.full_name)
        await conn.execute("insert into company_settings (company_id) values ($1)", cid)
        await conn.execute(
            """insert into role_permissions (company_id, role, permission_key)
               select $1, role, permission_key from app.default_role_permissions()""",
            cid,
        )
        await conn.execute(
            """insert into company_members (company_id, user_id, role, job_title, onboarded_at)
               values ($1, $2, 'owner', $3, now())""",
            cid,
            user.id,
            data.job_title,
        )
        await write_audit(conn, cid, user.id, "workspace.created", f"Created {data.name}", "company", cid, {})
    return Company(**dict(company))


@router.get("/companies/{company_id}")
async def get_company(ctx: Ctx) -> WorkspaceView:
    company = await ctx.conn.fetchrow("select * from companies where id = $1", ctx.company_id)
    me = await ctx.conn.fetchrow("select * from company_members where id = $1", ctx.member_id)
    return WorkspaceView(
        company=dict(company),
        viewer=Viewer(
            member_id=ctx.member_id,
            role=ctx.role,
            department_id=me["department_id"],
            job_title=me["job_title"],
            permissions=sorted(ctx.permissions),
        ),
    )


@router.patch("/companies/{company_id}")
async def update_company(data: CompanyUpdate, ctx: Ctx) -> Company:
    ctx.require("workspace.manage")
    changes = data.model_dump(exclude_unset=True)
    for required in ("name", "timezone"):
        if changes.get(required, "") is None:
            del changes[required]
    if changes:
        # Column names come from the CompanyUpdate model, never from the request.
        sets = ", ".join(f"{col} = ${i}" for i, col in enumerate(changes, 2))
        await ctx.conn.execute(f"update companies set {sets} where id = $1", ctx.company_id, *changes.values())
        await ctx.audit(
            "workspace.updated", "Updated the company profile", "company", ctx.company_id,
            changed=sorted(changes),
        )  # fmt: skip
    row = await ctx.conn.fetchrow("select * from companies where id = $1", ctx.company_id)
    return Company(**dict(row))


POLICY_COLUMNS = ", ".join(
    f"{c}::text" if c in {
        "directory_visibility", "commitment_detection", "internal_messages",
        "external_messages", "escalation_target",
    } else c
    for c in Policies.model_fields
)  # fmt: skip


@router.get("/companies/{company_id}/policies")
async def get_policies(ctx: Ctx) -> Policies:
    row = await ctx.conn.fetchrow(
        f"select {POLICY_COLUMNS} from company_settings where company_id = $1", ctx.company_id
    )
    return Policies(**dict(row))


@router.put("/companies/{company_id}/policies")
async def update_policies(data: Policies, ctx: Ctx) -> Policies:
    ctx.require("workspace.manage")
    before = (await get_policies(ctx)).model_dump()
    after = data.model_dump()
    changed = {k: {"from": before[k], "to": v} for k, v in after.items() if before[k] != v}
    if changed:
        sets = ", ".join(f"{col} = ${i}" for i, col in enumerate(changed, 2))
        await ctx.conn.execute(
            f"update company_settings set {sets} where company_id = $1",
            ctx.company_id,
            *[c["to"] for c in changed.values()],
        )
        await ctx.audit(
            "workspace.policies_updated", "Updated workspace policies", "company", ctx.company_id,
            changes=changed,
        )  # fmt: skip
    return data
