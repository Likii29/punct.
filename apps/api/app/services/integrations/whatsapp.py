"""WhatsApp Business Platform (Cloud API). Official API only; personal WhatsApp is never read."""

import hashlib
import hmac
from datetime import UTC, datetime, timedelta
from uuid import UUID

import asyncpg

from ...config import get_settings
from ...db import db
from ..jobs import enqueue
from . import base


def _url(path: str) -> str:
    return f"https://graph.facebook.com/{get_settings().whatsapp_graph_version}/{path}"


def verify(signature: str, raw: bytes) -> bool:
    secret = get_settings().whatsapp_app_secret
    if not secret:
        return False
    return hmac.compare_digest(
        "sha256=" + hmac.new(secret.get_secret_value().encode(), raw, hashlib.sha256).hexdigest(), signature
    )


async def connect(
    conn: asyncpg.Connection, company_id: UUID, member_id: UUID, phone_number_id: str, token: str
) -> UUID:
    """Proves the token controls the number before saving either."""
    async with base.client() as c:
        res = await c.get(
            _url(phone_number_id),
            params={"fields": "display_phone_number,verified_name"},
            headers={"Authorization": f"Bearer {token}"},
        )
    if res.is_error:
        raise base.IntegrationError("WhatsApp didn't accept that phone number ID and access token.")
    if await conn.fetchval(
        "select 1 from integrations where provider = 'whatsapp' and config ->> 'phone_number_id' = $1 and company_id <> $2 and status <> 'disconnected'",
        phone_number_id,
        company_id,
    ):
        raise base.IntegrationError("That number is already connected to another workspace.")
    info = res.json()
    label = f"{info.get('verified_name', 'WhatsApp')} {info.get('display_phone_number', '')}".strip()
    return await base.save(
        conn,
        company_id,
        None,
        "whatsapp",
        label,
        {"access_token": token},
        {"phone_number_id": phone_number_id, "owner_member_id": str(member_id)},
    )


async def on_event(body: dict) -> None:
    for change in (
        c for e in body.get("entry", []) for c in e.get("changes", []) if c.get("field") == "messages"
    ):
        value = change["value"]
        number = value.get("metadata", {}).get("phone_number_id")
        async with db.as_system() as conn:
            i = await conn.fetchrow(
                "select * from integrations where provider = 'whatsapp' and status = 'connected' and config ->> 'phone_number_id' = $1",
                number,
            )
            if i is None:
                continue
            names = {
                c.get("user_id") or c.get("wa_id"): c.get("profile", {}).get("name")
                for c in value.get("contacts", [])
            }
            for m in value.get("messages", []):
                # People with a username may hide their number; the business-scoped id is always there.
                sender = m.get("from_user_id") or m.get("from")
                address = m.get("from") or m.get("from_user_id")
                text = (
                    m.get("text", {}).get("body") or m.get("button", {}).get("text") or m.get("caption") or ""
                )
                if not sender or not text:
                    continue
                added = await conn.fetchval(
                    """insert into external_messages (company_id, integration_id, provider, external_id, thread_id, direction, contact, contact_name, body, sent_at)
                       values ($1, $2, 'whatsapp', $3, $4, 'in', $5, $6, $7, $8) on conflict do nothing returning id""",
                    i["company_id"], i["id"], m["id"], sender, address, names.get(sender) or names.get(m.get("from")), text[:8000], datetime.fromtimestamp(int(m["timestamp"]), UTC),
                )  # fmt: skip
                if added:
                    await enqueue(
                        conn,
                        "analyze_external",
                        {"integration_id": i["id"], "thread_id": sender},
                        key=f"analyze_external:{i['id']}:{sender}",
                        delay=10,
                    )
            await conn.execute("update integrations set last_synced_at = now() where id = $1", i["id"])


async def send(conn: asyncpg.Connection, ctx, data) -> UUID:
    i = await conn.fetchrow(
        "select * from integrations where id = $1 and company_id = $2 and provider = 'whatsapp' and status = 'connected'",
        data.integration_id,
        ctx.company_id,
    )
    if i is None:
        raise base.NeedsReconnect("WhatsApp isn't connected.")
    last = await conn.fetchval(
        "select max(sent_at) from external_messages where integration_id = $1 and direction = 'in' and contact = $2",
        i["id"],
        data.to,
    )
    # Phone numbers go in `to`, business-scoped user ids in `recipient`.
    target = {"to": data.to} if data.to.lstrip("+").isdigit() else {"recipient": data.to}
    if data.template:
        content = {
            "type": "template",
            "template": {"name": data.template, "language": {"code": data.template_language}},
        }
    elif last and last > datetime.now(UTC) - timedelta(hours=24):
        content = {"type": "text", "text": {"body": data.body}}
    else:
        raise base.IntegrationError(
            "WhatsApp only allows free-form replies within 24 hours of the customer's last message. Use an approved template instead."
        )
    res = await base.call(
        i["id"],
        "POST",
        _url(f"{i['config']['phone_number_id']}/messages"),
        json={"messaging_product": "whatsapp", **target, **content},
    )
    if res.is_error:
        raise base.IntegrationError("WhatsApp didn't accept the message.")
    return await conn.fetchval(
        """insert into external_messages (company_id, integration_id, provider, external_id, thread_id, direction, contact, body, sent_at, analyzed_at)
           values ($1, $2, 'whatsapp', $3, coalesce((select thread_id from external_messages where integration_id = $2 and contact = $4 limit 1), $4), 'out', $4, $5, now(), now()) returning id""",
        ctx.company_id, i["id"], res.json()["messages"][0]["id"], data.to, data.body if not data.template else f"[Template: {data.template}]",
    )  # fmt: skip
