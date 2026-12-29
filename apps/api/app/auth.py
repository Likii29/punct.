"""Verifies Supabase access tokens."""

import asyncio
import hashlib
import re
import time
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

import httpx
import jwt
from fastapi import Depends, Request

from .config import Settings, get_settings
from .db import db
from .errors import ApiError

ASYMMETRIC = {"ES256", "RS256", "EdDSA"}


class KeyStore:
    """Caches the project's public signing keys, refetching when an unknown key appears."""

    TTL = 600
    MIN_REFETCH = 10

    def __init__(self) -> None:
        self.keys: dict[str, jwt.PyJWK] = {}
        self.fetched_at = float("-inf")
        self.lock = asyncio.Lock()

    async def get(self, kid: str, settings: Settings) -> jwt.PyJWK | None:
        age = time.monotonic() - self.fetched_at
        if (kid in self.keys and age < self.TTL) or age < self.MIN_REFETCH:
            return self.keys.get(kid)
        async with self.lock:
            if time.monotonic() - self.fetched_at >= self.MIN_REFETCH:
                try:
                    async with httpx.AsyncClient(timeout=5) as client:
                        res = await client.get(f"{settings.issuer}/.well-known/jwks.json")
                        res.raise_for_status()
                except httpx.HTTPError as e:
                    if kid in self.keys:  # keep working through a brief outage
                        return self.keys[kid]
                    raise ApiError(
                        503, "auth_unavailable", "Sign-in can't be verified right now. Try again."
                    ) from e
                self.keys = {k.key_id: k for k in jwt.PyJWKSet.from_dict(res.json()).keys}
                self.fetched_at = time.monotonic()
        return self.keys.get(kid)


key_store = KeyStore()


@dataclass(frozen=True)
class CurrentUser:
    id: UUID


def _unauthorized(message: str = "Sign in to continue.") -> ApiError:
    return ApiError(401, "unauthorized", message, {"WWW-Authenticate": "Bearer"})


async def verify_token(token: str, settings: Settings) -> UUID:
    try:
        header = jwt.get_unverified_header(token)
        alg = header.get("alg")
        if alg in ASYMMETRIC:
            jwk = await key_store.get(header.get("kid", ""), settings)
            if jwk is None:
                raise _unauthorized()
            key = jwk.key
        elif alg == "HS256" and settings.supabase_jwt_secret:
            key = settings.supabase_jwt_secret.get_secret_value()
        else:
            raise _unauthorized()
        claims = jwt.decode(
            token,
            key,
            algorithms=[alg],
            audience="authenticated",
            issuer=settings.issuer,
            leeway=10,
            options={"require": ["exp", "sub"]},
        )
        return UUID(claims["sub"])
    except (jwt.PyJWTError, ValueError) as e:
        raise _unauthorized("Your session has expired. Sign in again.") from e


EXTENSION_PREFIX = "punct_ext_"
# The browser extension gets a narrow slice of one workspace, not the whole account.
EXTENSION_PATHS = re.compile(
    r"^/v1/companies/(?P<company>[0-9a-f-]{36})(/commitments(/[0-9a-f-]{36}/actions)?|/reminders(/[0-9a-f-]{36})?"
    r"|/notifications(/read)?|/members|/integrations|/assistant/ask|/extension/me)?$"
)


async def extension_user(token: str, path: str) -> UUID:
    match = EXTENSION_PATHS.match(path)
    async with db.as_system() as conn:
        row = await conn.fetchrow(
            """update extension_tokens t set last_used_at = now() from company_members m
                where t.token_hash = $1 and m.id = t.member_id and m.status = 'active'
                returning t.user_id, t.company_id""",
            hashlib.sha256(token.encode()).hexdigest(),
        )
    if row is None:
        raise _unauthorized("This browser extension is no longer connected.")
    if match is None or match["company"] != str(row["company_id"]):
        raise ApiError(403, "forbidden", "The browser extension can't do that.")
    return row["user_id"]


async def current_user(request: Request, settings: Annotated[Settings, Depends(get_settings)]) -> CurrentUser:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise _unauthorized()
    if token.startswith(EXTENSION_PREFIX):
        user = CurrentUser(id=await extension_user(token, request.url.path))
    else:
        user = CurrentUser(id=await verify_token(token, settings))
    request.state.user_id = user.id
    return user


User = Annotated[CurrentUser, Depends(current_user)]
