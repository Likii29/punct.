"""Tests run against a real Postgres with the real migrations: RLS is the point."""

import json
import os
import subprocess
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

import asyncpg
import httpx
import jwt
import pytest

SECRET = "test-secret-that-is-long-enough-for-hs256"
ADMIN = os.environ.get("PG_ADMIN_URL", "postgresql://punct:punct@localhost:5432/postgres")
os.environ.update(
    ENVIRONMENT="test",
    DATABASE_URL=f"{ADMIN.rsplit('/', 1)[0]}/punct_test",
    SUPABASE_URL="http://auth.test",
    SUPABASE_JWT_SECRET=SECRET,
    WEB_URL="http://web.test",
    REDIS_URL="",
    STORAGE_PATH=tempfile.mkdtemp(),
    API_URL="http://api.test",
    OPENAI_API_KEY="test",
    OPENAI_BASE_URL="http://127.0.0.1:8099/v1",
    LIVEKIT_URL="ws://livekit.test",
    LIVEKIT_API_KEY="devkey",
    LIVEKIT_API_SECRET="secret-secret-secret-secret-secret",
    GOOGLE_CLIENT_ID="google-id",
    GOOGLE_CLIENT_SECRET="google-secret",
    ZOOM_CLIENT_ID="zoom-id",
    ZOOM_CLIENT_SECRET="zoom-secret",
    ZOOM_WEBHOOK_SECRET="zoom-hook",
    WHATSAPP_APP_SECRET="wa-secret",
    WHATSAPP_VERIFY_TOKEN="wa-verify",
)
ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="session")
async def client():
    subprocess.run(  # noqa: ASYNC221
        [ROOT / "dev/db.sh", "punct_test"], check=True, env=os.environ | {"PG_ADMIN_URL": ADMIN}
    )
    from app.main import app, lifespan

    async with lifespan(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://api.test/v1") as c:
            yield c


@pytest.fixture(autouse=True)
def fresh_limits():
    from app.rate_limit import limiter

    limiter.memory.clear()


@pytest.fixture
async def sql(client):
    conn = await asyncpg.connect(os.environ["DATABASE_URL"])
    yield conn
    await conn.close()


def make_token(user_id, **overrides) -> str:
    claims = {
        "sub": str(user_id),
        "aud": "authenticated",
        "iss": "http://auth.test/auth/v1",
        "exp": int(time.time()) + 600,
    } | overrides
    return jwt.encode(claims, overrides.pop("key", SECRET), "HS256")


@dataclass
class Person:
    client: httpx.AsyncClient
    id: uuid.UUID
    email: str
    company: str = ""
    member: str = ""

    async def __call__(self, method: str, path: str, expect: int | None = None, **kw):
        res = await self.client.request(
            method,
            path.replace("~", f"/companies/{self.company}"),
            headers={"Authorization": f"Bearer {make_token(self.id)}"},
            **kw,
        )
        if expect is not None:
            assert res.status_code == expect, res.text
        return res.json() if res.content else None


@pytest.fixture
def person(client, sql):
    async def make(name: str) -> Person:
        email = f"{name.lower()}-{uuid.uuid4().hex[:8]}@example.com"
        uid = await sql.fetchval(
            """insert into auth.users (email, raw_user_meta_data)
               values ($1, jsonb_build_object('full_name', $2::text)) returning id""",
            email,
            name,
        )
        return Person(client, uid, email)

    return make


@pytest.fixture
def join(person):
    """Invites and accepts through the real API."""

    async def go(inviter: Person, name: str, role: str = "employee", department: str | None = None):
        p = await person(name)
        [res] = await inviter(
            "POST", "~/invitations", 200, json={"emails": [p.email], "role": role, "department_id": department}
        )
        accepted = await p("POST", "/invitations/accept", 200, json={"token": res["link"].rsplit("/", 1)[1]})
        p.company = accepted["company_id"]
        p.member = (await p("GET", "~", 200))["viewer"]["member_id"]
        return p

    return go


@pytest.fixture
async def owner(person):
    p = await person("Olive")
    p.company = (await p("POST", "/companies", 201, json={"name": "Acme Studio"}))["id"]
    p.member = (await p("GET", "~", 200))["viewer"]["member_id"]
    return p


class FakeOpenAI:
    """Speaks the provider's HTTP protocol, so the real SDK and our parsing are exercised.
    Answers only what a test queued; anything unexpected fails."""

    def __init__(self):
        self.replies: list = []
        self.requests: list = []

    def says(self, *replies):
        self.replies += replies

    def sent(self, i=-1) -> str:
        return json.dumps(self.requests[i])


@pytest.fixture(scope="session")
def openai_server():
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    fake = FakeOpenAI()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            raw = self.rfile.read(int(self.headers["Content-Length"]))
            audio = self.path.endswith("/transcriptions")
            fake.requests.append({"audio": len(raw)} if audio else json.loads(raw))
            reply = fake.replies.pop(0) if fake.replies else None
            if reply is None or isinstance(reply, int):
                self.send_response(reply or 400)
                self.end_headers()
                self.wfile.write(b"{}")
                return
            if audio:
                body = {"text": reply}
            else:
                calls = reply.get("__calls__") if isinstance(reply, dict) else None
                message = {
                    "role": "assistant",
                    "content": None if calls else reply if isinstance(reply, str) else json.dumps(reply),
                }
                if calls:
                    message["tool_calls"] = [
                        {"id": f"c{i}", "type": "function", "function": {"name": n, "arguments": json.dumps(a)}}
                        for i, (n, a) in enumerate(calls)
                    ]
                body = {"id": "x", "object": "chat.completion", "created": 0, "model": "m", "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
                        "choices": [{"index": 0, "finish_reason": "tool_calls" if calls else "stop", "message": message}]}  # fmt: skip
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 8099), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield fake
    server.shutdown()


@pytest.fixture
def ai(openai_server):
    openai_server.replies.clear()
    openai_server.requests.clear()
    return openai_server


@pytest.fixture
def work(client, sql):
    """Runs everything queued, as the worker would, ignoring delays. Returns jobs that failed."""
    import app.worker  # noqa: F401
    from app.services.jobs import drain

    async def go(tick: bool = False):
        if tick:
            await app.worker.tick()
        await sql.execute("update jobs set run_at = now() where failed_at is null")
        await drain()
        return [
            r["last_error"] for r in await sql.fetch("select last_error from jobs where last_error is not null")
        ]

    return go


@pytest.fixture(autouse=True)
async def no_leftover_jobs(client):
    from app.db import db

    async with db.as_system() as conn:
        await conn.execute("delete from jobs")
