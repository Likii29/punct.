"""The only module that talks to a language model. Failures raise; nothing is ever made up."""

import logging
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import asyncpg
import openai
from pydantic import BaseModel

from ...config import get_settings
from ...db import db

log = logging.getLogger("punct.ai")


class AiUnavailable(Exception):
    """AI is switched off or not set up."""


class AiFailed(Exception):
    """The provider was asked and did not give a usable answer."""


@dataclass
class Usage:
    input: int = 0
    output: int = 0

    def add(self, usage: Any) -> None:
        if usage:
            self.input += usage.prompt_tokens or 0
            self.output += usage.completion_tokens or 0


@dataclass
class Reply:
    text: str
    calls: list[dict] = field(default_factory=list)
    raw: dict = field(default_factory=dict)


def configured() -> bool:
    return get_settings().openai_api_key is not None


async def allowed(conn: asyncpg.Connection, company_id: UUID) -> bool:
    return configured() and bool(
        await conn.fetchval("select ai_enabled from company_settings where company_id = $1", company_id)
    )


def _client() -> openai.AsyncOpenAI:
    s = get_settings()
    if not s.openai_api_key:
        raise AiUnavailable("No AI provider is set up on this server.")
    return openai.AsyncOpenAI(
        api_key=s.openai_api_key.get_secret_value(), base_url=s.openai_base_url, timeout=90, max_retries=2
    )


async def structured[T: BaseModel](schema: type[T], system: str, user: str, usage: Usage) -> T:
    try:
        res = await _client().chat.completions.parse(
            model=get_settings().openai_model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format=schema,
        )
    except openai.OpenAIError as e:
        raise AiFailed(f"{type(e).__name__}: {e}") from e
    except ValueError as e:  # the reply didn't match the schema
        raise AiFailed("The model returned something that doesn't fit the expected format.") from e
    usage.add(res.usage)
    parsed = res.choices[0].message.parsed
    if parsed is None:
        raise AiFailed(res.choices[0].message.refusal or "The model returned nothing.")
    return parsed


async def chat(messages: list[dict], tools: list[dict], usage: Usage) -> Reply:
    try:
        res = await _client().chat.completions.create(
            model=get_settings().openai_model, messages=messages, **({"tools": tools} if tools else {})
        )
    except openai.OpenAIError as e:
        raise AiFailed(f"{type(e).__name__}: {e}") from e
    usage.add(res.usage)
    m = res.choices[0].message
    calls = [
        {"id": c.id, "name": c.function.name, "arguments": c.function.arguments} for c in m.tool_calls or []
    ]
    return Reply(
        text=m.content or "",
        calls=calls,
        raw=m.model_dump(exclude_none=True, include={"role", "content", "tool_calls"}),
    )


async def transcribe(name: str, data: bytes, content_type: str) -> str:
    try:
        res = await _client().audio.transcriptions.create(
            model=get_settings().openai_transcribe_model, file=(name, data, content_type)
        )
    except openai.OpenAIError as e:
        raise AiFailed(f"{type(e).__name__}: {e}") from e
    return res.text.strip()


class Run:
    """Records an agent run: what triggered it, what it cost, how it ended."""

    def __init__(
        self,
        company_id: UUID,
        agent: str,
        trigger_type: str,
        trigger_id: UUID | None = None,
        member_id: UUID | None = None,
    ):
        self.args = (company_id, member_id, agent, trigger_type, trigger_id)
        self.usage = Usage()
        self.result: dict = {}

    async def __aenter__(self) -> "Run":
        async with db.as_system() as conn:
            self.id = await conn.fetchval(
                """insert into ai_agent_runs (company_id, member_id, agent, trigger_type, trigger_id, model, status, attempts, started_at)
                   values ($1, $2, $3::agent_name, $4, $5, $6, 'running', 1, now()) returning id""",
                *self.args, get_settings().openai_model,
            )  # fmt: skip
        return self

    async def __aexit__(self, kind, error, _tb) -> None:
        async with db.as_system() as conn:
            await conn.execute(
                """update ai_agent_runs set status = $2::agent_run_status, input_tokens = $3, output_tokens = $4, result = $5, error = $6,
                          finished_at = now() where id = $1""",
                self.id, "failed" if error else "succeeded", self.usage.input, self.usage.output, self.result, repr(error)[:1000] if error else None,
            )  # fmt: skip
