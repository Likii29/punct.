"""File storage: local disk in development, a private Supabase Storage bucket in production."""

import secrets
import time
from pathlib import Path
from uuid import UUID

import httpx
import jwt

from ..config import get_settings
from ..errors import ApiError

MAX_BYTES = 25 * 1024 * 1024
INLINE = {"image/png", "image/jpeg", "image/gif", "image/webp", "audio/webm", "audio/mp4", "audio/mpeg", "audio/ogg", "video/mp4", "application/pdf"}  # fmt: skip
BLOCKED = (".exe", ".msi", ".bat", ".cmd", ".com", ".scr", ".js", ".vbs", ".ps1", ".jar", ".app", ".dmg", ".sh", ".html", ".htm", ".svg", ".xhtml")  # fmt: skip


def check(name: str, data: bytes) -> None:
    if not data:
        raise ApiError(422, "empty_file", "That file is empty.")
    if len(data) > MAX_BYTES:
        raise ApiError(413, "too_large", "Files can be up to 25 MB.")
    if name.lower().endswith(BLOCKED):
        raise ApiError(422, "blocked_type", "That type of file can't be shared here.")


def sniff(data: bytes, claimed: str) -> str:
    """Trust the bytes over the browser for anything we would show inline."""
    signatures = [
        (b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg"), (b"GIF8", "image/gif"), (b"%PDF-", "application/pdf"),
        (b"\x1aE\xdf\xa3", "audio/webm"), (b"OggS", "audio/ogg"), (b"ID3", "audio/mpeg"),
    ]  # fmt: skip
    for magic, kind in signatures:
        if data.startswith(magic):
            return kind
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[4:8] == b"ftyp":
        return "audio/mp4" if claimed.startswith("audio/") else "video/mp4"
    base = claimed.split(";")[0].strip().lower()
    return (
        "application/octet-stream"
        if base in INLINE or not base or base.startswith(("text/html", "image/svg"))
        else base
    )


def _supabase() -> tuple[str, dict]:
    s = get_settings()
    key = s.supabase_service_key.get_secret_value()
    return f"{s.supabase_url.rstrip('/')}/storage/v1/object/{s.storage_bucket}", {
        "Authorization": f"Bearer {key}",
        "apikey": key,
    }


async def save(company_id: UUID, data: bytes, content_type: str) -> str:
    s, key = get_settings(), f"{company_id}/{secrets.token_hex(16)}"
    if s.storage_backend == "local":
        path = Path(s.storage_path) / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    else:
        base, headers = _supabase()
        async with httpx.AsyncClient(timeout=60) as c:
            res = await c.post(f"{base}/{key}", content=data, headers=headers | {"Content-Type": content_type})
        if res.is_error:
            raise ApiError(502, "storage_failed", "The file couldn't be stored. Try again.")
    return key


async def load(key: str) -> bytes:
    s = get_settings()
    if s.storage_backend == "local":
        path = Path(s.storage_path) / key
        if not path.is_file():
            raise ApiError(404, "not_found", "That file no longer exists.")
        return path.read_bytes()
    base, headers = _supabase()
    async with httpx.AsyncClient(timeout=60) as c:
        res = await c.get(f"{base}/{key}", headers=headers)
    if res.is_error:
        raise ApiError(404, "not_found", "That file no longer exists.")
    return res.content


async def delete(keys: list[str]) -> None:
    s = get_settings()
    if s.storage_backend == "local":
        for key in keys:
            (Path(s.storage_path) / key).unlink(missing_ok=True)
        return
    base, headers = _supabase()
    async with httpx.AsyncClient(timeout=60) as c:
        for key in keys:
            await c.delete(f"{base}/{key}", headers=headers)


def sign(purpose: str, seconds: int, **claims) -> str:
    return jwt.encode(
        {"p": purpose, "exp": int(time.time()) + seconds, **claims},
        get_settings().app_secret.get_secret_value(),
        "HS256",
    )


def unsign(purpose: str, token: str) -> dict:
    try:
        claims = jwt.decode(token, get_settings().app_secret.get_secret_value(), ["HS256"])
    except jwt.PyJWTError as e:
        raise ApiError(403, "link_expired", "This link has expired. Reload the page.") from e
    if claims.get("p") != purpose:
        raise ApiError(403, "link_expired", "This link isn't valid.")
    return claims


def file_url(row) -> str:
    """A link that works for an hour, handed out only to people allowed to see the file."""
    # Rounded so the link stays the same between refetches and the browser can cache it.
    now = int(time.time())
    token = sign("file", 7200 - now % 3600, k=row["storage_key"], n=row["name"], t=row["content_type"])
    return f"{get_settings().api_url.rstrip('/')}/v1/files/{token}"
