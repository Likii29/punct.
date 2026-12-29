from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel

from ..auth import User
from ..context import Ctx, open_workspace
from ..errors import ApiError, not_found
from ..services import proposals as service
from ..services.integrations.base import IntegrationError
from ..validation import Input

router = APIRouter(prefix="/companies/{company_id}/proposals", tags=["proposals"])


class Proposal(BaseModel):
    id: UUID
    kind: str
    agent: str
    status: str
    title: str
    reason: str
    payload: dict[str, Any]
    confidence: float | None
    conversation_id: UUID | None
    message_id: UUID | None
    meeting_id: UUID | None
    commitment_id: UUID | None
    result_type: str | None
    result_id: UUID | None
    error: str | None
    created_at: datetime


class AcceptInput(Input):
    edits: dict[str, Any] = {}


class Accepted(BaseModel):
    result_type: str
    result_id: UUID | None


@router.get("")
async def list_proposals(ctx: Ctx, meeting_id: UUID | None = None, status: str = "pending") -> list[Proposal]:
    rows = await ctx.conn.fetch(
        """select * from proposals where company_id = $1 and member_id = $2 and ($3::uuid is null or meeting_id = $3)
              and (status::text = $4 or ($4 = 'pending' and status = 'failed')) order by created_at desc limit 100""",
        ctx.company_id, ctx.member_id, meeting_id, status,
    )  # fmt: skip
    return [Proposal(**dict(r)) for r in rows]


@router.post("/{proposal_id}/accept")
async def accept(company_id: UUID, proposal_id: UUID, data: AcceptInput, user: User) -> Accepted:
    try:
        async with open_workspace(user.id, company_id) as ctx:
            kind, rid = await service.accept(ctx, proposal_id, data.edits)
    except IntegrationError as e:
        async with open_workspace(user.id, company_id) as ctx, ctx.elevated() as conn:
            await conn.execute(
                "update proposals set status = 'failed', error = $2 where id = $1 and member_id = $3",
                proposal_id,
                str(e),
                ctx.member_id,
            )
        raise ApiError(502, "send_failed", str(e)) from e
    return Accepted(result_type=kind, result_id=rid)


@router.post("/{proposal_id}/dismiss", status_code=204)
async def dismiss(proposal_id: UUID, ctx: Ctx) -> None:
    async with ctx.elevated() as conn:
        row = await conn.fetchrow(
            "update proposals set status = 'dismissed', decided_at = now() where id = $1 and member_id = $2 and status in ('pending', 'failed') returning conversation_id, meeting_id",
            proposal_id, ctx.member_id,
        )  # fmt: skip
        if row is None:
            raise not_found("That suggestion")
        await service.emit(conn, [ctx.member_id], "proposal", id=proposal_id, **dict(row))
