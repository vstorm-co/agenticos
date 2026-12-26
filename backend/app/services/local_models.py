"""Which Ollama answers on the deployment's own network, and what it can run.

Asked when somebody chooses a local model, so they pick from what is there
instead of typing an address and a model id. The server is asked, not the
browser: runs go from here, so an address only the browser reaches is no use.

Ollama's own API rather than its OpenAI-shaped one, because only that says how
large a model is and whether it can call tools.
"""

import asyncio
import json
import logging
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager

import httpx
from pydantic import BaseModel, Field

from app.schemas.model_profile import LocalModelRead, LocalModelServer
from app.services.model_profile import validate_endpoint_url

logger = logging.getLogger(__name__)

CANDIDATES = (
    "http://ollama:11434",
    "http://localhost:11434",
    "http://host.docker.internal:11434",
)
"""Where an Ollama usually is: a Compose service, this machine, the container's host."""
PROBE_TIMEOUT_SECONDS = 2.0
ANSWER_TIMEOUT_SECONDS = 6.0
MAX_ANSWER_BYTES = 2 * 1024 * 1024
MAX_MODELS = 40
MAX_ASKED_AT_ONCE = 8
"""How many models are described at once: each answer may be `MAX_ANSWER_BYTES` long."""


_ABILITIES = frozenset({"completion", "tools"})


class _Tag(BaseModel):
    name: str = Field(min_length=1, max_length=256)
    size: int | None = Field(default=None, ge=0)


class _Tags(BaseModel):
    models: list[_Tag]


class _Shown(BaseModel):
    # Absent before Ollama 0.6, which is not the same as "can do nothing".
    capabilities: list[str] | None = None


@asynccontextmanager
async def _client() -> AsyncGenerator[httpx.AsyncClient]:
    # No redirects: a model server has no reason to send the platform elsewhere.
    async with httpx.AsyncClient(follow_redirects=False, trust_env=False) as client:
        yield client


async def _ask(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    timeout: float,
    body: dict[str, str] | None = None,
) -> object:
    # httpx times each read, so a server sending a byte at a time needs the whole bounded.
    async with (
        asyncio.timeout(timeout),
        client.stream(
            method, url, json=body, headers={"Accept-Encoding": "identity"}, timeout=timeout
        ) as response,
    ):
        response.raise_for_status()
        answer = bytearray()
        async for chunk in response.aiter_bytes(chunk_size=65536):
            if len(answer) + len(chunk) > MAX_ANSWER_BYTES:
                raise ValueError("The model server's answer is too large")
            answer.extend(chunk)
    parsed: object = json.loads(answer)
    return parsed


async def _tags(client: httpx.AsyncClient, address: str, timeout: float) -> list[_Tag] | None:
    """The models at one address, or None where no Ollama answers there."""
    try:
        answer = await _ask(client, "GET", f"{address}/api/tags", timeout=timeout)
        return _Tags.model_validate(answer).models[:MAX_MODELS]
    except httpx.HTTPError, ValueError, TimeoutError:
        # Nothing there is the ordinary answer for a guessed address.
        logger.debug("no_ollama_at_address", exc_info=True)
        return None


async def _capabilities(
    client: httpx.AsyncClient, address: str, model: str, gate: asyncio.Semaphore
) -> frozenset[str] | None:
    """Which of the abilities a model is chosen by it has, or None where the server does not say."""
    try:
        async with gate:
            answer = await _ask(
                client,
                "POST",
                f"{address}/api/show",
                timeout=ANSWER_TIMEOUT_SECONDS,
                body={"model": model},
            )
            able = _Shown.model_validate(answer).capabilities
            return None if able is None else _ABILITIES.intersection(able)
    except httpx.HTTPError, ValueError, TimeoutError:
        logger.warning("ollama_model_not_described", exc_info=True)
        return None


def _root(address: str) -> str:
    """The server's own root: a profile's address ends in `/v1`, Ollama's API does not."""
    return address.rstrip("/").removesuffix("/v1").rstrip("/")


async def find_local_models(address: str | None = None) -> LocalModelServer | None:
    """The first Ollama that answers, with the models that can hold a chat.

    `address` asks one server and no other; without it the usual places are tried
    together and the first of them in order wins.

    Raises:
        BadRequestError: The address is not one a model may be served from.
    """
    asked: Sequence[str] = CANDIDATES
    if address is not None:
        asked = (_root(await validate_endpoint_url(address)),)
    timeout = PROBE_TIMEOUT_SECONDS if address is None else ANSWER_TIMEOUT_SECONDS
    async with _client() as client:
        answers = await asyncio.gather(*(_tags(client, place, timeout) for place in asked))
        found = next(
            ((place, tags) for place, tags in zip(asked, answers, strict=True) if tags is not None),
            None,
        )
        if found is None:
            return None
        place, tags = found
        gate = asyncio.Semaphore(MAX_ASKED_AT_ONCE)
        described = await asyncio.gather(
            *(_capabilities(client, place, tag.name, gate) for tag in tags)
        )
    models = [
        LocalModelRead(
            id=tag.name,
            size_bytes=tag.size,
            tools=None if can is None else "tools" in can,
        )
        for tag, can in zip(tags, described, strict=True)
        # An embedding model answers no question.
        if can is None or "completion" in can
    ]
    # Tools first, since an agent without them only talks; then the largest.
    models.sort(key=lambda model: (model.tools is not True, -(model.size_bytes or 0), model.id))
    return LocalModelServer(base_url=f"{place}/v1", models=models)
