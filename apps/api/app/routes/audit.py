from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel

from ..context import Ctx

router = APIRouter(prefix="/companies/{company_id}/audit-log", tags=["audit"])


class AuditEntry(BaseModel):
    id: UUID
    action: str
    summary: str
    entity_type: str
    actor_type: str
    actor_name: str | None
    created_at: datetime


class AuditPage(BaseModel):
    entries: list[AuditEntry]
    next_before: UUID | None


@router.get("")
async def list_audit(
    ctx: Ctx, before: UUID | None = None, limit: Annotated[int, Query(ge=1, le=100)] = 30
) -> AuditPage:
    ctx.require("audit.view")
    rows = await ctx.conn.fetch(
        """select a.id, a.action, a.summary, a.entity_type, a.actor_type, a.created_at,
                  coalesce(nullif(u.full_name, ''), u.email::text) as actor_name
             from audit_logs a left join users u on u.id = a.actor_user_id
            where a.company_id = $1
              and ($2::uuid is null or (a.created_at, a.id) <
                   (select b.created_at, b.id from audit_logs b where b.id = $2 and b.company_id = $1))
            order by a.created_at desc, a.id desc limit $3""",
        ctx.company_id,
        before,
        limit + 1,
    )
    page = [AuditEntry(**dict(r)) for r in rows[:limit]]
    return AuditPage(entries=page, next_before=page[-1].id if len(rows) > limit else None)
