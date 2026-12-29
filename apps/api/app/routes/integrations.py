import hashlib
import json
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Request, Response
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, SecretStr, StringConstraints

from ..auth import User
from ..config import get_settings
from ..context import Ctx, write_audit
from ..db import db
from ..errors import ApiError, not_found
from ..services.ai import llm
from ..services.integrations import base, google, whatsapp, zoom
from ..services.jobs import enqueue
from ..validation import Input

router = APIRouter(prefix="/companies/{company_id}/integrations", tags=["integrations"])
account = APIRouter(tags=["integrations"])
public = APIRouter(tags=["integrations"])

Provider = Literal["gmail", "google_calendar", "zoom", "whatsapp"]


class Integration(BaseModel):
    provider: Provider
    available: bool  # this server has the credentials to connect it
    company_wide: bool
    can_manage: bool
    id: UUID | None = None
    status: str | None = None
    account_label: str | None = None
    connected_at: datetime | None = None
    last_synced_at: datetime | None = None
    last_error: str | None = None


class ServerStatus(BaseModel):
    integrations: list[Integration]
    ai: bool
    video: bool
    recording: bool
    email: bool


class WhatsAppInput(Input):
    phone_number_id: Annotated[str, StringConstraints(pattern=r"^\d{5,30}$")]
    access_token: SecretStr


@router.get("")
async def list_integrations(ctx: Ctx) -> ServerStatus:
    s = get_settings()
    rows = await ctx.conn.fetch(
        "select *, provider::text as p from integrations where company_id = $1 and (member_id = $2 or member_id is null) and status <> 'disconnected'",
        ctx.company_id,
        ctx.member_id,
    )
    have = {r["p"]: r for r in rows}
    available = {p: base.credentials(p) is not None for p in base.OAUTH} | {
        "whatsapp": bool(s.whatsapp_app_secret and s.whatsapp_verify_token)
    }
    items = []
    for p in ("gmail", "google_calendar", "zoom", "whatsapp"):
        wide = p in ("zoom", "whatsapp")
        r = have.get(p)
        items.append(Integration(provider=p, available=available[p], company_wide=wide, can_manage=not wide or ctx.can("integrations.manage"),
                                 **({k: r[k] for k in ("id", "status", "account_label", "connected_at", "last_synced_at", "last_error")} if r else {})))  # fmt: skip
    return ServerStatus(
        integrations=items,
        ai=await llm.allowed(ctx.conn, ctx.company_id),
        video=s.livekit_configured,
        recording=s.recording_configured,
        email=s.email_configured,
    )


class StartUrl(BaseModel):
    url: str


@router.post("/{provider}/connect")
async def connect(provider: Literal["gmail", "google_calendar", "zoom"], ctx: Ctx) -> StartUrl:
    if base.OAUTH[provider].company_wide:
        ctx.require("integrations.manage")
    async with ctx.elevated() as conn:
        return StartUrl(url=await base.start(conn, ctx.company_id, ctx.member_id, provider))


@router.post("/whatsapp", status_code=204)
async def connect_whatsapp(data: WhatsAppInput, ctx: Ctx) -> None:
    ctx.require("integrations.manage")
    if not get_settings().whatsapp_app_secret:
        raise ApiError(503, "not_configured", "WhatsApp hasn't been set up on this server yet.")
    try:
        async with ctx.elevated() as conn:
            iid = await whatsapp.connect(
                conn, ctx.company_id, ctx.member_id, data.phone_number_id, data.access_token.get_secret_value()
            )
    except base.IntegrationError as e:
        raise ApiError(422, "refused", str(e)) from e
    await ctx.audit("integration.connected", "Connected WhatsApp", "integration", iid)


@router.delete("/{integration_id}", status_code=204)
async def disconnect(integration_id: UUID, ctx: Ctx) -> None:
    """Forgets the tokens and every message copied from the service. Commitments already made stay."""
    r = await ctx.conn.fetchrow(
        "select *, provider::text as p from integrations where company_id = $1 and id = $2",
        ctx.company_id,
        integration_id,
    )
    if r is None:
        raise not_found("That connection")
    if r["member_id"] is None:
        ctx.require("integrations.manage")
    if r["p"] in ("gmail", "google_calendar"):
        try:
            token = await base.access_token(integration_id)
            async with base.client() as c:
                await c.post("https://oauth2.googleapis.com/revoke", data={"token": token})
        except Exception:  # noqa: S110  disconnecting must work even when the other side is gone
            pass
    async with ctx.elevated() as conn:
        await conn.execute("delete from integrations where id = $1", integration_id)
    await ctx.audit(
        "integration.disconnected", f"Disconnected {r['p'].replace('_', ' ')}", "integration", integration_id
    )


class FinishInput(Input):
    state: Annotated[str, StringConstraints(min_length=20, max_length=100)]
    code: Annotated[str, StringConstraints(min_length=1, max_length=4000)]


class Finished(BaseModel):
    slug: str
    provider: Provider


@account.post("/oauth/finish")
async def finish(data: FinishInput, user: User) -> Finished:
    """Only the person who started connecting can finish, so nobody can be tricked into
    linking their account to someone else's workspace."""
    async with db.as_system() as conn:
        s = await conn.fetchrow(
            """delete from oauth_states o using companies c, company_members m
                where o.state_hash = $1 and c.id = o.company_id and m.id = o.member_id and m.user_id = $2 and m.status = 'active'
                  and o.created_at > now() - interval '15 minutes'
               returning o.*, o.provider::text as p, c.slug""",
            hashlib.sha256(data.state.encode()).hexdigest(), user.id,
        )  # fmt: skip
    if s is None:
        raise ApiError(410, "expired", "This connection attempt has expired. Start again from Integrations.")
    try:
        tokens = await base.token_request(
            s["p"],
            {
                "grant_type": "authorization_code",
                "code": data.code,
                "redirect_uri": base.redirect_uri(),
                "code_verifier": s["verifier"],
            },
        )
        config: dict = {}
        if s["p"] == "zoom":
            who = await zoom.account(tokens["access_token"])
            label, config = (
                who["email"],
                {"account_id": who["account_id"], "owner_member_id": str(s["member_id"])},
            )
        else:
            # People can untick permissions on Google's screen.
            if any(
                x.startswith("https://") and x not in tokens["scope"].split() for x in base.OAUTH[s["p"]].scopes
            ):
                raise base.IntegrationError(
                    "Some permissions were left unticked. Connect again and allow all of them."
                )
            label = await google.account_email(tokens["access_token"])
    except base.IntegrationError as e:
        raise ApiError(502, "connect_failed", str(e)) from e
    async with db.as_system() as conn:
        if s["p"] == "zoom" and await conn.fetchval(
            "select 1 from integrations where provider = 'zoom' and config ->> 'account_id' = $1 and company_id <> $2",
            config["account_id"],
            s["company_id"],
        ):
            raise ApiError(409, "in_use", "That Zoom account is already connected to another workspace.")
        iid = await base.save(
            conn, s["company_id"], None if s["p"] == "zoom" else s["member_id"], s["p"], label, tokens, config
        )
        if s["p"] == "gmail":
            await enqueue(conn, "gmail_sync", {"id": iid}, key=f"gmail_sync:{iid}")
        await write_audit(
            conn,
            s["company_id"],
            user.id,
            "integration.connected",
            f"Connected {s['p'].replace('_', ' ')}",
            "integration",
            iid,
            {},
        )
    return Finished(slug=s["slug"], provider=s["p"])


# ---------------------------------------------------------------- webhooks: verified by signature, not by login
@public.post("/webhooks/zoom", include_in_schema=False)
async def zoom_webhook(request: Request) -> Response:
    raw = await request.body()
    if not zoom.verify(
        request.headers.get("x-zm-request-timestamp", ""), request.headers.get("x-zm-signature", ""), raw
    ):
        raise ApiError(401, "bad_signature", "Signature check failed.")
    event = json.loads(raw)
    if event.get("event") == "endpoint.url_validation":
        return Response(
            json.dumps(zoom.challenge(event["payload"]["plainToken"])), media_type="application/json"
        )
    await zoom.on_event(event)
    return Response(status_code=204)


@public.get("/webhooks/whatsapp", include_in_schema=False)
async def whatsapp_verify(request: Request) -> Response:
    q, expected = request.query_params, get_settings().whatsapp_verify_token
    if (
        expected
        and q.get("hub.mode") == "subscribe"
        and q.get("hub.verify_token") == expected.get_secret_value()
    ):
        return PlainTextResponse(q.get("hub.challenge", ""))
    raise ApiError(403, "bad_token", "Verification failed.")


@public.post("/webhooks/whatsapp", include_in_schema=False)
async def whatsapp_webhook(request: Request) -> Response:
    raw = await request.body()
    if not whatsapp.verify(request.headers.get("x-hub-signature-256", ""), raw):
        raise ApiError(401, "bad_signature", "Signature check failed.")
    await whatsapp.on_event(json.loads(raw))
    return Response(status_code=200)
