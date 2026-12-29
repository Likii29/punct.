from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, StringConstraints

from ..auth import User
from ..context import Ctx, open_workspace
from ..errors import ApiError, not_found
from ..rate_limit import limit
from ..services.ai import assistant, llm
from ..validation import Input
from .proposals import Proposal

router = APIRouter(prefix="/companies/{company_id}/assistant", tags=["assistant"])

Question = Annotated[str, StringConstraints(min_length=1, max_length=4000)]


class Thread(BaseModel):
    id: UUID
    title: str
    updated_at: datetime


class AssistantMessage(BaseModel):
    id: UUID
    role: Literal["user", "assistant"]
    content: str
    sources: list[dict[str, Any]]
    created_at: datetime
    proposals: list[Proposal] = []


class AskInput(Input):
    question: Question
    thread_id: UUID | None = None


class Answer(BaseModel):
    thread_id: UUID
    message: AssistantMessage


@router.get("/threads")
async def list_threads(ctx: Ctx) -> list[Thread]:
    return [
        Thread(**dict(r))
        for r in await ctx.conn.fetch(
            "select * from assistant_threads where member_id = $1 order by updated_at desc limit 50",
            ctx.member_id,
        )
    ]


@router.get("/threads/{thread_id}")
async def get_thread(thread_id: UUID, ctx: Ctx) -> list[AssistantMessage]:
    rows = await ctx.conn.fetch(
        "select * from assistant_messages where thread_id = $1 order by created_at", thread_id
    )
    if not rows:
        raise not_found("That chat")
    found = await ctx.conn.fetch(
        "select * from proposals where assistant_message_id = any($1) order by created_at",
        [r["id"] for r in rows],
    )
    return [
        AssistantMessage(**dict(r), proposals=[dict(p) for p in found if p["assistant_message_id"] == r["id"]])
        for r in rows
    ]


@router.delete("/threads/{thread_id}", status_code=204)
async def delete_thread(thread_id: UUID, ctx: Ctx) -> None:
    if await ctx.conn.fetchval("delete from assistant_threads where id = $1 returning id", thread_id) is None:
        raise not_found("That chat")


@router.post("/ask", dependencies=[Depends(limit("ask", 20, 60))])
async def ask(company_id: UUID, data: AskInput, user: User) -> Answer:
    async with open_workspace(user.id, company_id) as ctx:
        history: list[dict] = []
        if data.thread_id:
            rows = await ctx.conn.fetch(
                "select role, content from (select * from assistant_messages where thread_id = $1 order by created_at desc limit 20) x order by created_at",
                data.thread_id,
            )
            if not rows:
                raise not_found("That chat")
            history = [dict(r) for r in rows]
    try:
        text, sources, proposals = await assistant.ask(
            user.id, company_id, [*history, {"role": "user", "content": data.question}]
        )
    except llm.AiUnavailable as e:
        raise ApiError(503, "ai_unavailable", str(e)) from e
    except llm.AiFailed as e:
        raise ApiError(502, "ai_failed", "The AI service didn't answer. Nothing was changed. Try again.") from e
    # Saved only once there is a real answer, so a failure leaves no half-finished chat.
    async with open_workspace(user.id, company_id) as ctx:
        thread = data.thread_id or await ctx.conn.fetchval(
            "insert into assistant_threads (company_id, member_id, title) values ($1, $2, $3) returning id",
            company_id,
            ctx.member_id,
            data.question[:80],
        )
        await ctx.conn.execute(
            "insert into assistant_messages (company_id, thread_id, role, content, created_at) values ($1, $2, 'user', $3, now() - interval '1 millisecond')",
            company_id,
            thread,
            data.question,
        )
        row = await ctx.conn.fetchrow(
            "insert into assistant_messages (company_id, thread_id, role, content, sources) values ($1, $2, 'assistant', $3, $4) returning *",
            company_id,
            thread,
            text,
            sources,
        )
        await ctx.conn.execute("update assistant_threads set updated_at = now() where id = $1", thread)
        async with ctx.elevated() as conn:
            await conn.execute(
                "update proposals set assistant_message_id = $2 where id = any($1)", proposals, row["id"]
            )
        found = await ctx.conn.fetch(
            "select * from proposals where id = any($1) order by created_at", proposals
        )
        return Answer(
            thread_id=thread, message=AssistantMessage(**dict(row), proposals=[dict(p) for p in found])
        )
