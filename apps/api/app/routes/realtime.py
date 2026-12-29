import asyncio
import json
from uuid import UUID

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..auth import verify_token
from ..config import get_settings
from ..context import open_workspace
from ..db import db
from ..errors import ApiError
from ..services.events import emit, hub

router = APIRouter()


@router.websocket("/realtime")
async def realtime(ws: WebSocket) -> None:
    """The first message carries the token, so it never appears in a URL or access log."""
    await ws.accept()
    try:
        hello = json.loads(await asyncio.wait_for(ws.receive_text(), 10))
        user_id = await verify_token(hello["token"], get_settings())
        async with open_workspace(user_id, UUID(hello["company_id"])) as w:
            company_id, member_id, name = w.company_id, w.member_id, w.name
    except (ApiError, KeyError, TypeError, ValueError, TimeoutError, WebSocketDisconnect):
        await _close(ws, 4401)
        return
    key = str(member_id)
    hub.sockets[key].add(ws)
    await hub.seen(company_id, member_id, True)
    try:
        await ws.send_json({"type": "ready"})
        while True:
            # Clients ping every 30 seconds; a silent one has gone.
            msg = json.loads(await asyncio.wait_for(ws.receive_text(), 75))
            if msg.get("type") == "ping":
                await hub.seen(company_id, member_id, True)
            elif msg.get("type") == "typing":
                async with db.as_user(user_id) as conn:
                    rows = await conn.fetch(
                        "select member_id from conversation_members where conversation_id = $1",
                        UUID(msg["conversation_id"]),
                    )
                    others = [r["member_id"] for r in rows if r["member_id"] != member_id]
                    await emit(
                        conn,
                        others,
                        "typing",
                        conversation_id=msg["conversation_id"],
                        member_id=member_id,
                        name=name,
                    )
    except (WebSocketDisconnect, TimeoutError, ValueError, KeyError, AttributeError):
        pass
    finally:
        hub.sockets[key].discard(ws)
        if not hub.sockets[key]:
            hub.sockets.pop(key, None)
            await hub.seen(company_id, member_id, False)
        await _close(ws, 1000)


async def _close(ws: WebSocket, code: int) -> None:
    try:
        await ws.close(code)
    except (RuntimeError, WebSocketDisconnect):  # already gone
        pass
