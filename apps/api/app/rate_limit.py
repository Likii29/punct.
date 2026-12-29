"""Fixed-window rate limits. Redis when configured, otherwise per-process memory."""

import logging
import time

import redis.asyncio as redis
from fastapi import Request

from .config import get_settings
from .errors import ApiError

log = logging.getLogger("punct")


class Limiter:
    def __init__(self) -> None:
        self.redis: redis.Redis | None = None
        self.memory: dict[str, tuple[int, int]] = {}

    def connect(self, url: str | None) -> None:
        self.redis = redis.from_url(url, socket_timeout=1) if url else None

    async def close(self) -> None:
        if self.redis:
            await self.redis.aclose()

    async def hit(self, key: str, limit: int, seconds: int) -> None:
        window = int(time.time()) // seconds
        count = await self._count(f"rl:{key}:{seconds}", window, seconds)
        if count > limit:
            retry = seconds - int(time.time()) % seconds
            raise ApiError(
                429,
                "rate_limited",
                "Too many requests. Wait a moment and try again.",
                {"Retry-After": str(retry)},
            )

    async def _count(self, key: str, window: int, seconds: int) -> int:
        if self.redis:
            try:
                async with self.redis.pipeline() as p:
                    p.incr(f"{key}:{window}")
                    p.expire(f"{key}:{window}", seconds)
                    return (await p.execute())[0]
            except redis.RedisError:
                log.exception("rate limiter lost redis; using process memory")
        if len(self.memory) > 10_000:
            self.memory.clear()
        seen, count = self.memory.get(key, (window, 0))
        count = count + 1 if seen == window else 1
        self.memory[key] = (window, count)
        return count


limiter = Limiter()


def client_ip(request: Request) -> str:
    if get_settings().trust_proxy and (fwd := request.headers.get("x-forwarded-for")):
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def limit(name: str, times: int, seconds: int):
    """Per signed-in user when there is one, otherwise per IP address."""

    async def check(request: Request) -> None:
        who = getattr(request.state, "user_id", None) or client_ip(request)
        await limiter.hit(f"{name}:{who}", times, seconds)

    return check
