"""LOCAL DEVELOPMENT ONLY: a small stand-in for Supabase Auth.

Speaks the subset of the protocol supabase-js uses, against the local database, so the
whole app runs without Docker or a Supabase account. Emails are printed to this terminal.
It listens on localhost only and refuses to start when ENVIRONMENT=production.
"""

import base64
import hashlib
import json
import os
import secrets
import sys
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import asyncpg
import jwt
import uvicorn
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import APIRouter, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

PORT = int(os.environ.get("AUTH_PORT", 9999))
SITE = os.environ.get("WEB_URL", "http://localhost:3000")
DATABASE = os.environ.get("DATABASE_URL", "postgresql://punct:punct@localhost:5432/punct")
CONFIRM = os.environ.get("AUTH_CONFIRM_EMAIL") == "true"
ISSUER = f"http://localhost:{PORT}/auth/v1"
KEY_FILE = Path(__file__).parent / ".auth-key.pem"


def load_key() -> ec.EllipticCurvePrivateKey:
    if not KEY_FILE.exists():
        pem = ec.generate_private_key(ec.SECP256R1()).private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
        KEY_FILE.touch(mode=0o600)
        KEY_FILE.write_bytes(pem)
    return serialization.load_pem_private_key(KEY_FILE.read_bytes(), None)


KEY = load_key()
JWK = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(KEY.public_key())) | {"alg": "ES256", "use": "sig"}
JWK["kid"] = hashlib.sha256(JWK["x"].encode()).hexdigest()[:16]


class AuthError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status, self.code, self.message = status, code, message


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"{salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str | None) -> bool:
    if not stored or "$" not in stored:
        return False
    return secrets.compare_digest(hash_password(password, bytes.fromhex(stored.split("$")[0])), stored)


def present(user) -> dict:
    confirmed = user["email_confirmed_at"]
    return {
        "id": str(user["id"]), "aud": "authenticated", "role": "authenticated", "email": user["email"],
        "email_confirmed_at": confirmed and confirmed.isoformat(), "phone": "",
        "app_metadata": {"provider": "email", "providers": ["email"]},
        "user_metadata": json.loads(user["raw_user_meta_data"]), "identities": [{"id": str(user["id"])}],
        "created_at": user["created_at"].isoformat(), "updated_at": user["updated_at"].isoformat(),
    }  # fmt: skip


async def session(conn, user) -> dict:
    now, refresh = int(time.time()), secrets.token_urlsafe(24)
    await conn.execute("insert into auth.dev_refresh_tokens values ($1, $2)", refresh, user["id"])
    token = jwt.encode(
        {"iss": ISSUER, "sub": str(user["id"]), "aud": "authenticated", "role": "authenticated",
         "email": user["email"], "iat": now, "exp": now + 3600, "session_id": str(uuid.uuid4())},
        KEY, "ES256", {"kid": JWK["kid"]},
    )  # fmt: skip
    return {"access_token": token, "token_type": "bearer", "expires_in": 3600, "expires_at": now + 3600,
            "refresh_token": refresh, "user": present(user)}  # fmt: skip


async def mail_link(conn, user, data: dict, redirect: str | None, subject: str) -> None:
    code = str(uuid.uuid4())
    await conn.execute(
        "insert into auth.dev_codes values ($1, $2, $3)", code, user["id"], data.get("code_challenge")
    )
    target = redirect if redirect and redirect.startswith(SITE) else f"{SITE}/auth/callback"
    link = f"{target}{'&' if '?' in target else '?'}code={code}"
    print(f"\n--- email to {user['email']} ---\n{subject}\n{link}\n---\n", flush=True)


api = APIRouter(prefix="/auth/v1")


@api.get("/.well-known/jwks.json")
async def jwks():
    return {"keys": [JWK]}


@api.post("/signup")
async def signup(request: Request, redirect_to: str | None = None):
    data = await request.json()
    email, password = (data.get("email") or "").strip().lower(), data.get("password") or ""
    if "@" not in email:
        raise AuthError(400, "validation_failed", "Unable to validate email address: invalid format")
    if len(password) < 8:
        raise AuthError(422, "weak_password", "Password should be at least 8 characters.")
    async with request.app.state.pool.acquire() as conn, conn.transaction():
        user = await conn.fetchrow(
            """insert into auth.users (email, encrypted_password, raw_user_meta_data, email_confirmed_at)
               values ($1, $2, $3, case when $4 then null else now() end)
               on conflict (email) do nothing returning *""",
            email, hash_password(password), json.dumps(data.get("data") or {}), CONFIRM,
        )  # fmt: skip
        if user is None:
            raise AuthError(422, "user_already_exists", "User already registered")
        if CONFIRM:
            await mail_link(conn, user, data, redirect_to, "Confirm your email")
            return present(user)
        return await session(conn, user)


@api.post("/token")
async def token(request: Request, grant_type: str):
    data = await request.json()
    async with request.app.state.pool.acquire() as conn, conn.transaction():
        if grant_type == "password":
            user = await conn.fetchrow(
                "select * from auth.users where email = $1", (data.get("email") or "").strip().lower()
            )
            if user is None or not check_password(data.get("password") or "", user["encrypted_password"]):
                raise AuthError(400, "invalid_credentials", "Invalid login credentials")
            if user["email_confirmed_at"] is None:
                raise AuthError(400, "email_not_confirmed", "Email not confirmed")
        elif grant_type == "refresh_token":
            # Tokens stay valid for a short while after rotation, as Supabase does, so two
            # requests refreshing at once don't sign each other out.
            user = await conn.fetchrow(
                """select u.* from auth.dev_refresh_tokens t join auth.users u on u.id = t.user_id
                    where t.token = $1""",
                data.get("refresh_token"),
            )
            if user is None:
                raise AuthError(
                    400, "refresh_token_not_found", "Invalid Refresh Token: Refresh Token Not Found"
                )
        elif grant_type == "pkce":
            row = await conn.fetchrow(
                "delete from auth.dev_codes where code = $1 and created_at > now() - interval '1 hour' returning *",
                data.get("auth_code"),
            )
            digest = hashlib.sha256((data.get("code_verifier") or "").encode()).digest()
            challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
            if row is None or row["code_challenge"] != challenge:
                raise AuthError(400, "bad_code_verifier", "This link is invalid or has expired")
            user = await conn.fetchrow(
                "update auth.users set email_confirmed_at = coalesce(email_confirmed_at, now()) where id = $1 returning *",
                row["user_id"],
            )
        else:
            raise AuthError(400, "unsupported_grant_type", "Unsupported grant type")
        return await session(conn, user)


@api.post("/recover")
async def recover(request: Request, redirect_to: str | None = None):
    data = await request.json()
    async with request.app.state.pool.acquire() as conn:
        user = await conn.fetchrow(
            "select * from auth.users where email = $1", (data.get("email") or "").lower()
        )
        if user:
            await mail_link(conn, user, data, redirect_to, "Reset your password")
    return {}


async def bearer(request: Request, conn):
    try:
        raw = request.headers.get("authorization", "").removeprefix("Bearer ")
        claims = jwt.decode(raw, KEY.public_key(), ["ES256"], audience="authenticated", issuer=ISSUER)
    except jwt.PyJWTError as e:
        raise AuthError(403, "bad_jwt", "invalid JWT") from e
    user = await conn.fetchrow("select * from auth.users where id = $1", uuid.UUID(claims["sub"]))
    if user is None:
        raise AuthError(403, "user_not_found", "User from sub claim in JWT does not exist")
    return user


@api.get("/user")
async def get_user(request: Request):
    async with request.app.state.pool.acquire() as conn:
        return present(await bearer(request, conn))


@api.put("/user")
async def update_user(request: Request):
    data = await request.json()
    async with request.app.state.pool.acquire() as conn, conn.transaction():
        user = await bearer(request, conn)
        if password := data.get("password"):
            if len(password) < 8:
                raise AuthError(422, "weak_password", "Password should be at least 8 characters.")
            await conn.execute(
                "update auth.users set encrypted_password = $2 where id = $1",
                user["id"],
                hash_password(password),
            )
        return present(await conn.fetchrow("select * from auth.users where id = $1", user["id"]))


@api.post("/logout", status_code=204)
async def logout(request: Request):
    async with request.app.state.pool.acquire() as conn:
        user = await bearer(request, conn)
        await conn.execute("delete from auth.dev_refresh_tokens where user_id = $1", user["id"])


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.pool = await asyncpg.create_pool(DATABASE, min_size=1, max_size=5)
    yield
    await app.state.pool.close()


app = FastAPI(lifespan=lifespan, docs_url=None, openapi_url=None)
app.include_router(api)
app.add_middleware(CORSMiddleware, allow_origins=[SITE], allow_methods=["*"], allow_headers=["*"])


@app.exception_handler(AuthError)
async def on_error(_: Request, e: AuthError):
    return JSONResponse({"code": e.status, "error_code": e.code, "msg": e.message}, e.status,
                        headers={"x-sb-error-code": e.code})  # fmt: skip


if __name__ == "__main__":
    if os.environ.get("ENVIRONMENT") == "production":
        sys.exit("dev/auth_server.py is for local development only.")
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
