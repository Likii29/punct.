from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Depends, Query, Response, UploadFile
from pydantic import BaseModel, Field, StringConstraints

from ..context import Ctx, Workspace
from ..errors import ApiError, conflict, forbidden, not_found
from ..rate_limit import limit
from ..services import storage
from ..services.events import emit
from ..services.jobs import enqueue
from ..services.notify import notify
from ..validation import Input

router = APIRouter(prefix="/companies/{company_id}", tags=["messaging"])
public = APIRouter(tags=["files"])

Kind = Literal["direct", "group", "department", "project"]
Title = Annotated[str, StringConstraints(min_length=2, max_length=100)]


class Person(BaseModel):
    member_id: UUID
    name: str
    online: bool = False
    last_read_at: datetime | None = None


class Conversation(BaseModel):
    id: UUID
    kind: Kind
    title: str
    department_id: UUID | None
    project_id: UUID | None
    created_by: UUID | None
    members: list[Person]
    preview: str | None
    last_message_at: datetime | None
    unread: int
    muted: bool


class Attachment(BaseModel):
    id: UUID
    name: str
    content_type: str
    size_bytes: int
    url: str


class Reaction(BaseModel):
    emoji: str
    count: int
    mine: bool
    names: list[str]


class ReplyTo(BaseModel):
    id: UUID
    sender_name: str | None
    body: str


class LinkedCommitment(BaseModel):
    id: UUID
    ref_number: int
    title: str
    status: str


class MessageProposal(BaseModel):
    id: UUID
    kind: str
    title: str


class Message(BaseModel):
    id: UUID
    conversation_id: UUID
    sender_id: UUID | None
    sender_name: str
    kind: Literal["text", "image", "document", "voice", "system"]
    body: str
    deleted: bool
    edited_at: datetime | None
    created_at: datetime
    reply_to: ReplyTo | None
    attachments: list[Attachment]
    reactions: list[Reaction]
    commitments: list[LinkedCommitment]
    proposals: list[MessageProposal]


class MessagePage(BaseModel):
    messages: list[Message]
    more: bool


class ConversationCreate(Input):
    kind: Kind
    member_ids: Annotated[list[UUID], Field(max_length=200)] = []
    title: Title | None = None
    department_id: UUID | None = None
    project_id: UUID | None = None


class ConversationUpdate(Input):
    title: Title | None = None
    add_member_ids: Annotated[list[UUID], Field(max_length=100)] = []
    remove_member_ids: Annotated[list[UUID], Field(max_length=100)] = []
    muted: bool | None = None


class MessageCreate(Input):
    body: Annotated[str, StringConstraints(max_length=8000)] = ""
    reply_to_id: UUID | None = None
    attachment_ids: Annotated[list[UUID], Field(max_length=10)] = []
    voice: bool = False


class MessageEdit(Input):
    body: Annotated[str, StringConstraints(min_length=1, max_length=8000)]


NAME = "coalesce(nullif({0}.full_name, ''), {0}.email::text, 'Someone')"


async def list_for(ctx: Workspace, only: UUID | None = None) -> list[Conversation]:
    rows = await ctx.conn.fetch(
        f"""select v.id, v.kind::text, v.title, v.department_id, v.project_id, v.created_by, mine.muted,
                  last.created_at as last_message_at,
                  case when last.id is null then null when last.deleted_at is not null then 'Message deleted'
                       when last.body <> '' then left(last.body, 140)
                       when last.kind = 'voice' then 'Voice message' else 'Attachment' end as preview,
                  (select count(*) from messages x where x.conversation_id = v.id and x.deleted_at is null
                      and x.sender_id is distinct from $2 and x.created_at > coalesce(mine.last_read_at, '-infinity')) as unread,
                  (select jsonb_agg(jsonb_build_object('member_id', cm.member_id, 'name', {NAME.format("u")},
                      'last_read_at', cm.last_read_at, 'online', coalesce(p.last_seen_at > now() - interval '70 seconds', false)) order by u.full_name)
                     from conversation_members cm left join company_members m on m.id = cm.member_id
                     left join users u on u.id = m.user_id left join member_presence p on p.member_id = cm.member_id
                    where cm.conversation_id = v.id) as members
             from conversations v
             join conversation_members mine on mine.conversation_id = v.id and mine.member_id = $2
             left join lateral (select * from messages m where m.conversation_id = v.id order by m.created_at desc limit 1) last on true
            where v.company_id = $1 and ($3::uuid is null or v.id = $3)
            order by coalesce(last.created_at, v.created_at) desc""",
        ctx.company_id, ctx.member_id, only,
    )  # fmt: skip
    out = []
    for r in rows:
        d = dict(r)
        others = [m["name"] for m in d["members"] if m["member_id"] != str(ctx.member_id)]
        d["title"] = d["title"] or ", ".join(others) or "Notes to self"
        out.append(Conversation(**d))
    return out


async def one(ctx: Workspace, conversation_id: UUID) -> Conversation:
    found = await list_for(ctx, conversation_id)
    if not found:
        raise not_found("That conversation")
    return found[0]


@router.get("/conversations")
async def list_conversations(ctx: Ctx) -> list[Conversation]:
    return await list_for(ctx)


@router.get("/conversations/{conversation_id}")
async def get_conversation(conversation_id: UUID, ctx: Ctx) -> Conversation:
    return await one(ctx, conversation_id)


async def visible_members(ctx: Workspace, ids: list[UUID]) -> list[UUID]:
    """Only people the caller can see in the directory can be added to things."""
    rows = await ctx.conn.fetch(
        "select id from company_members where company_id = $1 and id = any($2) and status = 'active'",
        ctx.company_id,
        ids,
    )
    if len(rows) != len(set(ids)):
        raise ApiError(422, "bad_reference", "One of those people is not in this workspace.")
    return [r["id"] for r in rows]


async def find_or_create_direct(ctx: Workspace, other: UUID) -> UUID:
    [other] = await visible_members(ctx, [other])
    key = ":".join(sorted({str(ctx.member_id), str(other)}))
    async with ctx.elevated() as conn:
        cid = await conn.fetchval(
            """insert into conversations (company_id, kind, direct_key, created_by) values ($1, 'direct', $2, $3)
               on conflict (company_id, direct_key) where direct_key is not null do update set direct_key = excluded.direct_key returning id""",
            ctx.company_id, key, ctx.member_id,
        )  # fmt: skip
        await join_members(conn, ctx.company_id, cid, {ctx.member_id, other})
    return cid


async def join_members(conn: asyncpg.Connection, company_id: UUID, conversation_id: UUID, members) -> None:
    await conn.executemany(
        "insert into conversation_members (company_id, conversation_id, member_id, last_read_at) values ($1, $2, $3, now()) on conflict do nothing",
        [(company_id, conversation_id, m) for m in members],
    )


async def sync_department_channels(conn: asyncpg.Connection, company_id: UUID) -> None:
    """Department channels always contain exactly the department, plus whoever created them."""
    await conn.execute(
        """delete from conversation_members cm using conversations v, company_members m
            where v.id = cm.conversation_id and v.company_id = $1 and v.kind = 'department' and m.id = cm.member_id
              and m.id is distinct from v.created_by and (m.department_id is distinct from v.department_id or m.status <> 'active')""",
        company_id,
    )
    await conn.execute(
        """insert into conversation_members (company_id, conversation_id, member_id, last_read_at)
           select v.company_id, v.id, m.id, now() from conversations v
             join company_members m on m.company_id = v.company_id and m.department_id = v.department_id and m.status = 'active'
            where v.company_id = $1 and v.kind = 'department' on conflict do nothing""",
        company_id,
    )


@router.post("/conversations", status_code=201)
async def create_conversation(data: ConversationCreate, ctx: Ctx) -> Conversation:
    if data.kind == "direct":
        if len(data.member_ids) != 1:
            raise ApiError(422, "one_person", "Choose one person to message.")
        return await one(ctx, await find_or_create_direct(ctx, data.member_ids[0]))
    if data.kind in ("department", "project"):
        ctx.require("conversations.create_channels")
    if data.kind == "department":
        title = await ctx.conn.fetchval(
            "select name::text from departments where company_id = $1 and id = $2",
            ctx.company_id,
            data.department_id,
        )
        if title is None:
            raise ApiError(422, "department_required", "Choose a department.")
    else:
        title = data.title
        if not title:
            raise ApiError(422, "title_required", "Give it a name.")
        if data.kind == "project" and not data.project_id:
            raise ApiError(422, "project_required", "Choose a project.")
    members = await visible_members(ctx, data.member_ids)
    async with ctx.elevated() as conn:
        try:
            async with conn.transaction():
                cid = await conn.fetchval(
                    """insert into conversations (company_id, kind, title, department_id, project_id, created_by)
                       values ($1, $2::conversation_kind, $3, $4, $5, $6) returning id""",
                    ctx.company_id, data.kind, title, data.department_id if data.kind == "department" else None,
                    data.project_id if data.kind == "project" else None, ctx.member_id,
                )  # fmt: skip
        except asyncpg.UniqueViolationError as e:
            raise conflict("exists", "That department already has a channel.") from e
        await join_members(
            conn,
            ctx.company_id,
            cid,
            {*members, ctx.member_id} if data.kind != "department" else {ctx.member_id},
        )
        await sync_department_channels(conn, ctx.company_id)
        await broadcast(conn, cid, "conversation")
    return await one(ctx, cid)


@router.patch("/conversations/{conversation_id}")
async def update_conversation(conversation_id: UUID, data: ConversationUpdate, ctx: Ctx) -> Conversation:
    current = await one(ctx, conversation_id)
    if data.muted is not None:
        await ctx.conn.execute(
            "update conversation_members set muted = $3 where conversation_id = $1 and member_id = $2",
            conversation_id,
            ctx.member_id,
            data.muted,
        )
    if data.title or data.add_member_ids or data.remove_member_ids:
        if current.kind in ("direct", "department"):
            raise ApiError(422, "fixed", "The people in this conversation can't be changed.")
        others = set(data.remove_member_ids) - {ctx.member_id}
        if others and current.created_by != ctx.member_id and not ctx.can("conversations.create_channels"):
            raise forbidden("Only the person who created this can remove people.")
        added = await visible_members(ctx, data.add_member_ids)
        async with ctx.elevated() as conn:
            if data.title:
                await conn.execute(
                    "update conversations set title = $2 where id = $1", conversation_id, data.title
                )
            await broadcast(conn, conversation_id, "conversation")  # people being removed need to hear it too
            await conn.execute(
                "delete from conversation_members where conversation_id = $1 and member_id = any($2)",
                conversation_id,
                data.remove_member_ids,
            )
            await join_members(conn, ctx.company_id, conversation_id, added)
            await broadcast(conn, conversation_id, "conversation")
    if ctx.member_id in data.remove_member_ids:
        return current
    return await one(ctx, conversation_id)


async def broadcast(conn: asyncpg.Connection, conversation_id: UUID, kind: str) -> None:
    rows = await conn.fetch(
        "select member_id from conversation_members where conversation_id = $1", conversation_id
    )
    await emit(conn, [r["member_id"] for r in rows], kind, conversation_id=conversation_id)


MESSAGES = f"""
  select m.id, m.conversation_id, m.sender_id, m.kind::text, m.edited_at, m.created_at, m.deleted_at is not null as deleted,
         case when m.deleted_at is null then m.body else '' end as body,
         case when m.kind = 'system' then 'Punct.' else {NAME.format("u")} end as sender_name,
         case when r.id is not null then jsonb_build_object('id', r.id, 'sender_name', nullif(ru.full_name, ''),
              'body', case when r.deleted_at is null then left(coalesce(nullif(r.body, ''), 'Attachment'), 140) else 'Message deleted' end) end as reply_to,
         case when m.deleted_at is null then (select jsonb_agg(to_jsonb(a) order by a.created_at) from attachments a where a.message_id = m.id) end as files,
         (select jsonb_agg(x) from (select e.emoji, count(*) as count, bool_or(e.member_id = $2) as mine,
              array_agg({NAME.format("eu")}) as names from message_reactions e
              left join company_members em on em.id = e.member_id left join users eu on eu.id = em.user_id
              where e.message_id = m.id group by e.emoji order by min(e.created_at)) x) as reactions,
         (select jsonb_agg(jsonb_build_object('id', c.id, 'ref_number', c.ref_number, 'title', c.title, 'status', c.status)) from commitments c where c.message_id = m.id) as commitments,
         (select jsonb_agg(jsonb_build_object('id', p.id, 'kind', p.kind, 'title', p.title)) from proposals p where p.message_id = m.id and p.status = 'pending') as proposals
    from messages m left join company_members s on s.id = m.sender_id left join users u on u.id = s.user_id
    left join messages r on r.id = m.reply_to_id left join company_members rs on rs.id = r.sender_id left join users ru on ru.id = rs.user_id
   where m.conversation_id = $1"""


def present(row) -> Message:
    d = dict(row)
    files = [Attachment(**f, url=storage.file_url(f)) for f in d.pop("files") or []]
    return Message(
        **{
            **d,
            "reactions": d["reactions"] or [],
            "commitments": d["commitments"] or [],
            "proposals": d["proposals"] or [],
        },
        attachments=files,
    )


@router.get("/conversations/{conversation_id}/messages")
async def list_messages(
    conversation_id: UUID, ctx: Ctx, before: UUID | None = None, around: UUID | None = None
) -> MessagePage:
    """Newest page first; `before` pages back. `around` loads everything since just before a given message."""
    await one(ctx, conversation_id)
    size = 50
    clause = "and ($3::uuid is null or (m.created_at, m.id) < (select b.created_at, b.id from messages b where b.id = $3))"
    if around:
        clause = """and m.created_at >= coalesce((select min(o.created_at) from (select x.created_at from messages x where x.conversation_id = $1
                     and x.created_at <= (select b.created_at from messages b where b.id = $3) order by x.created_at desc limit 20) o), now())"""
        size = 400
    rows = await ctx.conn.fetch(
        f"{MESSAGES} {clause} order by m.created_at desc, m.id desc limit {size + 1}",
        conversation_id,
        ctx.member_id,
        around or before,
    )
    more = len(rows) > size or (around is not None and bool(rows) and await ctx.conn.fetchval(
        "select exists (select 1 from messages where conversation_id = $1 and created_at < $2)", conversation_id, rows[-1]["created_at"]))  # fmt: skip
    return MessagePage(messages=[present(r) for r in reversed(rows[:size])], more=more)


async def post_message(ctx: Workspace, conversation_id: UUID, data: MessageCreate) -> UUID:
    """The one way a person's message is created, whether typed, or approved from a suggestion."""
    if not data.body and not data.attachment_ids:
        raise ApiError(422, "empty", "Write a message or add a file.")
    files = await ctx.conn.fetch(
        "select id, content_type from attachments where company_id = $1 and id = any($2) and uploaded_by = $3 and message_id is null",
        ctx.company_id, data.attachment_ids, ctx.member_id,
    )  # fmt: skip
    if len(files) != len(set(data.attachment_ids)):
        raise ApiError(422, "bad_attachment", "One of those files is no longer available. Add it again.")
    kind = "text"
    if files:
        kind = (
            "voice"
            if data.voice
            else "image"
            if all(f["content_type"].startswith("image/") for f in files)
            else "document"
        )
    mid = await ctx.conn.fetchval(
        """insert into messages (company_id, conversation_id, sender_id, kind, body, reply_to_id)
           values ($1, $2, $3, $4::message_kind, $5, $6) returning id""",
        ctx.company_id, conversation_id, ctx.member_id, kind, data.body, data.reply_to_id,
    )  # fmt: skip
    async with ctx.elevated() as conn:
        if files:
            await conn.execute(
                "update attachments set message_id = $2 where id = any($1)", data.attachment_ids, mid
            )
        await conn.execute("update conversations set last_message_at = now() where id = $1", conversation_id)
        await conn.execute(
            "update conversation_members set last_read_at = now() where conversation_id = $1 and member_id = $2",
            conversation_id,
            ctx.member_id,
        )
        await conn.execute(
            "update open_requests set resolved_at = now() where conversation_id = $1 and asked_of = $2 and resolved_at is null",
            conversation_id,
            ctx.member_id,
        )
        # A badge for everyone; a notification only for people who aren't looking right now.
        away = await conn.fetch(
            """select cm.member_id from conversation_members cm left join member_presence p on p.member_id = cm.member_id
                where cm.conversation_id = $1 and cm.member_id <> $2 and not cm.muted
                  and coalesce(p.last_seen_at < now() - interval '70 seconds', true)
                  and not exists (select 1 from notifications n where n.member_id = cm.member_id and n.kind = 'message'
                                   and n.entity_id = $1 and n.read_at is null)""",
            conversation_id, ctx.member_id,
        )  # fmt: skip
        await notify(
            conn,
            ctx.company_id,
            [r["member_id"] for r in away],
            "message",
            f"New message from {ctx.name}",
            data.body[:200] or "Sent a file",
            "conversation",
            conversation_id,
        )
        await broadcast(conn, conversation_id, "message")
        if data.body:
            await enqueue(
                conn,
                "analyze_conversation",
                {"id": conversation_id},
                key=f"analyze_conversation:{conversation_id}",
                delay=5,
            )
    return mid


async def load_message(ctx: Workspace, conversation_id: UUID, message_id: UUID) -> Message:
    row = await ctx.conn.fetchrow(f"{MESSAGES} and m.id = $3", conversation_id, ctx.member_id, message_id)
    if row is None:
        raise not_found("That message")
    return present(row)


@router.post(
    "/conversations/{conversation_id}/messages",
    status_code=201,
    dependencies=[Depends(limit("message", 60, 60))],
)
async def send_message(conversation_id: UUID, data: MessageCreate, ctx: Ctx) -> Message:
    await one(ctx, conversation_id)
    return await load_message(ctx, conversation_id, await post_message(ctx, conversation_id, data))


async def own_message(ctx: Workspace, message_id: UUID) -> asyncpg.Record:
    row = await ctx.conn.fetchrow(
        "select * from messages where company_id = $1 and id = $2 and deleted_at is null",
        ctx.company_id,
        message_id,
    )
    if row is None:
        raise not_found("That message")
    if row["sender_id"] != ctx.member_id:
        raise forbidden("You can only change your own messages.")
    return row


@router.patch("/messages/{message_id}")
async def edit_message(message_id: UUID, data: MessageEdit, ctx: Ctx) -> Message:
    row = await own_message(ctx, message_id)
    await ctx.conn.execute(
        "update messages set body = $2, edited_at = now() where id = $1", message_id, data.body
    )
    async with ctx.elevated() as conn:
        await broadcast(conn, row["conversation_id"], "message")
    return await load_message(ctx, row["conversation_id"], message_id)


@router.delete("/messages/{message_id}", status_code=204)
async def delete_message(message_id: UUID, ctx: Ctx) -> None:
    """Clears the text and files for good. A marker stays so replies still make sense."""
    row = await own_message(ctx, message_id)
    await ctx.conn.execute("update messages set body = '', deleted_at = now() where id = $1", message_id)
    async with ctx.elevated() as conn:
        files = await conn.fetch(
            "delete from attachments where message_id = $1 returning storage_key", message_id
        )
        await conn.execute("delete from proposals where message_id = $1 and status = 'pending'", message_id)
        await conn.execute("delete from open_requests where message_id = $1", message_id)
        for f in files:
            await enqueue(conn, "delete_file", {"key": f["storage_key"]})
        await broadcast(conn, row["conversation_id"], "message")


@router.put("/messages/{message_id}/reactions/{emoji}", status_code=204)
async def react(
    message_id: UUID, emoji: Annotated[str, StringConstraints(min_length=1, max_length=16)], ctx: Ctx
) -> None:
    cid = await ctx.conn.fetchval(
        "select conversation_id from messages where company_id = $1 and id = $2 and deleted_at is null",
        ctx.company_id,
        message_id,
    )
    if cid is None or emoji.isascii():
        raise not_found("That message")
    await ctx.conn.execute(
        "insert into message_reactions (company_id, message_id, member_id, emoji) values ($1, $2, $3, $4) on conflict do nothing",
        ctx.company_id, message_id, ctx.member_id, emoji,
    )  # fmt: skip
    async with ctx.elevated() as conn:
        await broadcast(conn, cid, "message")


@router.delete("/messages/{message_id}/reactions/{emoji}", status_code=204)
async def unreact(message_id: UUID, emoji: str, ctx: Ctx) -> None:
    cid = await ctx.conn.fetchval(
        "select conversation_id from messages where company_id = $1 and id = $2", ctx.company_id, message_id
    )
    await ctx.conn.execute(
        "delete from message_reactions where message_id = $1 and member_id = $2 and emoji = $3",
        message_id,
        ctx.member_id,
        emoji,
    )
    if cid:
        async with ctx.elevated() as conn:
            await broadcast(conn, cid, "message")


@router.post("/conversations/{conversation_id}/read", status_code=204)
async def mark_read(conversation_id: UUID, ctx: Ctx) -> None:
    await ctx.conn.execute(
        "update conversation_members set last_read_at = now() where conversation_id = $1 and member_id = $2",
        conversation_id,
        ctx.member_id,
    )
    await ctx.conn.execute(
        "update notifications set read_at = now() where member_id = $1 and entity_id = $2 and read_at is null",
        ctx.member_id,
        conversation_id,
    )
    async with ctx.elevated() as conn:
        await broadcast(conn, conversation_id, "read")


# ---------------------------------------------------------------- files
@router.post("/attachments", status_code=201, dependencies=[Depends(limit("upload", 60, 600))])
async def upload(file: UploadFile, ctx: Ctx) -> Attachment:
    data = await file.read(storage.MAX_BYTES + 1)
    name = (file.filename or "file").replace("/", "_").replace("\\", "_").strip()[-200:] or "file"
    storage.check(name, data)
    kind = storage.sniff(data, file.content_type or "")
    key = await storage.save(ctx.company_id, data, kind)
    async with ctx.elevated() as conn:
        row = await conn.fetchrow(
            """insert into attachments (company_id, uploaded_by, name, content_type, size_bytes, storage_key)
               values ($1, $2, $3, $4, $5, $6) returning *""",
            ctx.company_id, ctx.member_id, name, kind, len(data), key,
        )  # fmt: skip
        await enqueue(conn, "discard_unused_file", {"id": row["id"]}, delay=86400)
    return Attachment(**dict(row), url=storage.file_url(row))


@public.get("/files/{token}", include_in_schema=False)
async def get_file(token: str) -> Response:
    from urllib.parse import quote

    claims = storage.unsign("file", token)
    inline = claims["t"] in storage.INLINE
    return Response(
        await storage.load(claims["k"]),
        media_type=claims["t"] if inline else "application/octet-stream",
        headers={
            "Content-Disposition": f"{'inline' if inline else 'attachment'}; filename*=UTF-8''{quote(claims['n'])}",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "Cross-Origin-Resource-Policy": "cross-origin",
            "Cache-Control": "private, max-age=3600",
        },
    )


# ---------------------------------------------------------------- projects
class ProjectInput(Input):
    name: Title
    client_name: Annotated[str, StringConstraints(max_length=100)] | None = None


class Project(BaseModel):
    id: UUID
    name: str
    client_name: str | None


@router.get("/projects")
async def list_projects(ctx: Ctx) -> list[Project]:
    rows = await ctx.conn.fetch(
        "select id, name, client_name from projects where company_id = $1 and archived_at is null order by name",
        ctx.company_id,
    )
    return [Project(**dict(r)) for r in rows]


@router.post("/projects", status_code=201)
async def create_project(data: ProjectInput, ctx: Ctx) -> Project:
    ctx.require("conversations.create_channels")
    async with ctx.elevated() as conn:
        row = await conn.fetchrow(
            "insert into projects (company_id, name, client_name, lead_id) values ($1, $2, $3, $4) returning id, name, client_name",
            ctx.company_id, data.name, data.client_name, ctx.member_id,
        )  # fmt: skip
    return Project(**dict(row))


# ---------------------------------------------------------------- search across everything the caller may see
class SearchHit(BaseModel):
    kind: Literal["message", "meeting", "transcript", "commitment", "email"]
    id: UUID
    parent_id: UUID | None
    title: str
    snippet: str
    at: datetime


async def search_workspace(ctx: Workspace, q: str, count: int = 20) -> list[SearchHit]:
    """Row Level Security decides what each query can see, so search never leaks."""
    rows = await ctx.conn.fetch(
        f"""with q as (select websearch_to_tsquery('simple', $2) as t)
           (select 'message' as kind, m.id, m.conversation_id as parent_id, {NAME.format("u")} as title, left(m.body, 300) as snippet, m.created_at as at
              from messages m cross join q left join company_members s on s.id = m.sender_id left join users u on u.id = s.user_id
             where m.company_id = $1 and m.search @@ q.t and m.deleted_at is null order by m.created_at desc limit $3)
           union all
           (select 'transcript', t.id, t.meeting_id, m.title, t.speaker_name || ': ' || left(t.content, 300), coalesce(m.started_at, m.starts_at)
              from meeting_transcripts t cross join q join meetings m on m.id = t.meeting_id
             where t.company_id = $1 and t.search @@ q.t order by m.starts_at desc limit $3)
           union all
           (select 'meeting', m.id, m.id, m.title, coalesce(left(s.overview, 300), m.agenda, ''), m.starts_at
              from meetings m cross join q left join meeting_summaries s on s.meeting_id = m.id
             where m.company_id = $1 and (s.search @@ q.t or m.title ilike '%' || $4 || '%') order by m.starts_at desc limit $3)
           union all
           (select 'commitment', c.id, c.id, c.title, coalesce(nullif(c.description, ''), c.source_quote, ''), c.created_at
              from commitments c where c.company_id = $1 and (c.title ilike '%' || $4 || '%' or c.description ilike '%' || $4 || '%'
                or c.expected_by_name ilike '%' || $4 || '%') order by c.created_at desc limit $3)
           union all
           (select 'email', e.id, e.id, coalesce(e.subject, e.contact_name, e.contact), left(e.body, 300), e.sent_at from external_messages e
             where e.company_id = $1 and (e.body ilike '%' || $4 || '%' or e.subject ilike '%' || $4 || '%') order by e.sent_at desc limit $3)
           order by at desc limit $3""",
        ctx.company_id, q, count, q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_"),
    )  # fmt: skip
    return [SearchHit(**dict(r)) for r in rows]


@router.get("/search")
async def search(ctx: Ctx, q: Annotated[str, Query(min_length=2, max_length=200)]) -> list[SearchHit]:
    return await search_workspace(ctx, q)
