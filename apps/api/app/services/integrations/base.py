"""Shared plumbing: encrypted tokens and OAuth."""

import base64
import hashlib
import json
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode
from uuid import UUID

import asyncpg
import httpx
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from ...config import get_settings
from ...db import db
from ...errors import ApiError
from ..notify import notify


class IntegrationError(Exception):
    """Something the person should read: the other service refused or couldn't be reached."""


class NeedsReconnect(IntegrationError):
    pass


def client() -> httpx.AsyncClient:  # one place to swap in tests
    return httpx.AsyncClient(timeout=30)


def _key() -> bytes:
    return hashlib.sha256(
        b"integration-tokens:" + get_settings().app_secret.get_secret_value().encode()
    ).digest()


def encrypt(integration_id: UUID, data: dict) -> bytes:
    nonce = secrets.token_bytes(12)
    return nonce + AESGCM(_key()).encrypt(nonce, json.dumps(data).encode(), integration_id.bytes)


def decrypt(integration_id: UUID, blob: bytes) -> dict:
    try:
        return json.loads(AESGCM(_key()).decrypt(blob[:12], blob[12:], integration_id.bytes))
    except InvalidTag as e:
        raise NeedsReconnect("This connection can't be read any more. Connect it again.") from e


@dataclass(frozen=True)
class Provider:
    auth_url: str
    token_url: str
    scopes: tuple[str, ...]
    company_wide: bool
    extra: tuple[tuple[str, str], ...] = ()


OFFLINE = (("access_type", "offline"), ("prompt", "consent"))
OAUTH: dict[str, Provider] = {
    "gmail": Provider("https://accounts.google.com/o/oauth2/v2/auth", "https://oauth2.googleapis.com/token",
        ("openid", "email", "https://www.googleapis.com/auth/gmail.readonly", "https://www.googleapis.com/auth/gmail.send"), False, OFFLINE),
    "google_calendar": Provider("https://accounts.google.com/o/oauth2/v2/auth", "https://oauth2.googleapis.com/token",
        ("openid", "email", "https://www.googleapis.com/auth/calendar.events", "https://www.googleapis.com/auth/calendar.freebusy"), False, OFFLINE),
    "zoom": Provider("https://zoom.us/oauth/authorize", "https://zoom.us/oauth/token", (), True),
}  # fmt: skip


def credentials(provider: str) -> tuple[str, str] | None:
    s = get_settings()
    cid, secret = (
        (s.zoom_client_id, s.zoom_client_secret)
        if provider == "zoom"
        else (s.google_client_id, s.google_client_secret)
    )
    return (cid, secret.get_secret_value()) if cid and secret else None


def redirect_uri() -> str:
    """The provider returns to the web app, where the signed-in person finishes connecting."""
    return f"{get_settings().web_url.rstrip('/')}/integrations/callback"


async def start(conn: asyncpg.Connection, company_id: UUID, member_id: UUID, provider: str) -> str:
    creds = credentials(provider)
    if creds is None:
        raise ApiError(503, "not_configured", "This integration hasn't been set up on this server yet.")
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    await conn.execute(
        "insert into oauth_states (state_hash, company_id, member_id, provider, verifier) values ($1, $2, $3, $4::integration_provider, $5)",
        hashlib.sha256(state.encode()).hexdigest(), company_id, member_id, provider, verifier,
    )  # fmt: skip
    p = OAUTH[provider]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    query = {
        "client_id": creds[0],
        "redirect_uri": redirect_uri(),
        "response_type": "code",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        **dict(p.extra),
    }
    if p.scopes:
        query["scope"] = " ".join(p.scopes)
    return f"{p.auth_url}?{urlencode(query)}"


async def token_request(provider: str, form: dict) -> dict:
    cid, secret = credentials(provider) or ("", "")
    auth = (cid, secret) if provider == "zoom" else None
    if auth is None:
        form |= {"client_id": cid, "client_secret": secret}
    try:
        async with client() as c:
            res = await c.post(OAUTH[provider].token_url, data=form, **({"auth": auth} if auth else {}))
    except httpx.HTTPError as e:
        raise IntegrationError("The service couldn't be reached. Try again.") from e
    if res.status_code in (400, 401):
        raise NeedsReconnect("Access has expired or was removed. Connect it again.")
    if res.is_error:
        raise IntegrationError("The service is having trouble. Try again later.")
    t = res.json()
    return {
        "access_token": t["access_token"],
        "refresh_token": t.get("refresh_token"),
        "expires_at": (datetime.now(UTC) + timedelta(seconds=int(t.get("expires_in", 3600)) - 60)).isoformat(),
        "scope": t.get("scope", ""),
    }


async def save(
    conn: asyncpg.Connection,
    company_id: UUID,
    member_id: UUID | None,
    provider: str,
    label: str,
    tokens: dict,
    config: dict | None = None,
) -> UUID:
    iid = await conn.fetchval(
        """insert into integrations (company_id, member_id, provider, account_label, scopes, config)
           values ($1, $2, $3::integration_provider, $4, $5, $6)
           on conflict (company_id, provider, member_id) do update set account_label = excluded.account_label, scopes = excluded.scopes,
             config = excluded.config, status = 'connected', connected_at = now(), last_error = null returning id""",
        company_id, member_id, provider, label, tokens.get("scope", "").split(), config or {},
    )  # fmt: skip
    await store_tokens(conn, company_id, iid, tokens)
    return iid


async def store_tokens(conn: asyncpg.Connection, company_id: UUID, integration_id: UUID, tokens: dict) -> None:
    await conn.execute(
        """insert into integration_secrets (integration_id, company_id, ciphertext, expires_at) values ($1, $2, $3, $4)
           on conflict (integration_id) do update set ciphertext = excluded.ciphertext, expires_at = excluded.expires_at""",
        integration_id, company_id, encrypt(integration_id, tokens), datetime.fromisoformat(tokens["expires_at"]) if tokens.get("expires_at") else None,
    )  # fmt: skip


async def access_token(integration_id: UUID) -> str:
    """A current access token, refreshed under a lock so two workers don't race a rotating refresh token."""
    failure: NeedsReconnect | None = None
    async with db.as_system() as conn:
        row = await conn.fetchrow(
            """select s.*, i.provider::text, i.member_id, i.config, i.company_id as company from integration_secrets s
                 join integrations i on i.id = s.integration_id where s.integration_id = $1 for update of s""",
            integration_id,
        )
        if row is None:
            raise NeedsReconnect("This account isn't connected.")
        tokens = decrypt(integration_id, row["ciphertext"])
        if not tokens.get("expires_at") or datetime.fromisoformat(tokens["expires_at"]) > datetime.now(UTC):
            return tokens["access_token"]
        try:
            fresh = await token_request(
                row["provider"], {"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"]}
            )
        except NeedsReconnect as e:
            failure = e
            await mark_broken(conn, integration_id, str(e))
        else:
            fresh["refresh_token"] = fresh["refresh_token"] or tokens["refresh_token"]
            await store_tokens(conn, row["company"], integration_id, fresh)
            return fresh["access_token"]
    raise failure


async def mark_broken(conn: asyncpg.Connection, integration_id: UUID, error: str) -> None:
    row = await conn.fetchrow(
        "update integrations set status = 'needs_attention', last_error = $2 where id = $1 and status = 'connected' returning company_id, member_id, provider::text, config",
        integration_id,
        error,
    )
    if row:
        owner = row["member_id"] or row["config"].get("owner_member_id")
        await notify(
            conn,
            row["company_id"],
            [UUID(str(owner))] if owner else [],
            "integration",
            f"{row['provider'].replace('_', ' ').title()} needs to be connected again",
            error,
            "integration",
            integration_id,
        )


async def call(integration_id: UUID, method: str, url: str, **kw) -> httpx.Response:
    token = await access_token(integration_id)
    try:
        async with client() as c:
            res = await c.request(method, url, headers={"Authorization": f"Bearer {token}"}, **kw)
    except httpx.HTTPError as e:
        raise IntegrationError("The service couldn't be reached. Try again.") from e
    if res.status_code == 401:
        async with db.as_system() as conn:
            await mark_broken(conn, integration_id, "Access was removed.")
        raise NeedsReconnect("Access was removed. Connect it again.")
    return res


async def find(
    conn: asyncpg.Connection, company_id: UUID, provider: str, member_id: UUID | None
) -> asyncpg.Record | None:
    return await conn.fetchrow(
        "select * from integrations where company_id = $1 and provider = $2::integration_provider and member_id is not distinct from $3 and status = 'connected'",
        company_id, provider, member_id,
    )  # fmt: skip
