"""Finding an Ollama on the deployment's network, and saying what it can run."""

import asyncio
import json
import uuid
from collections.abc import Callable
from unittest.mock import patch

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.core.exceptions import BadRequestError, RateLimitError
from app.core.permissions import AuthContext, OrgRoleName
from app.main import app
from app.services import local_models, rate_limit
from app.services.local_models import find_local_models

pytestmark = pytest.mark.anyio

ORG = uuid.uuid4()
Answer = Callable[[httpx.Request], httpx.Response]


@pytest.fixture
def network(monkeypatch: pytest.MonkeyPatch):
    """Answer the search's requests with `respond`, and record what was asked."""

    def install(respond: Answer) -> list[str]:
        asked: list[str] = []

        def handle(request: httpx.Request) -> httpx.Response:
            asked.append(f"{request.method} {request.url}")
            return respond(request)

        real = httpx.AsyncClient
        monkeypatch.setattr(
            local_models.httpx,
            "AsyncClient",
            lambda **options: real(transport=httpx.MockTransport(handle), **options),
        )
        return asked

    return install


def _ollama(host: str) -> Answer:
    abilities = {
        "gemma3:12b": {"capabilities": ["completion"]},
        "qwen3:8b": {"capabilities": ["completion", "tools"]},
        "qwen3:32b": {"capabilities": ["completion", "tools"]},
        "nomic-embed-text": {"capabilities": ["embedding"]},
        "old:7b": {},
    }

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.host != host:
            raise httpx.ConnectError("refused", request=request)
        if request.url.path == "/api/tags":
            sizes = [8, 5, 20, 1, 4]
            return httpx.Response(
                200,
                json={
                    "models": [
                        {"name": name, "size": size * 10**9, "digest": "x"}
                        for name, size in zip(abilities, sizes, strict=True)
                    ]
                },
            )
        return httpx.Response(200, json=abilities[json.loads(request.content)["model"]])

    return respond


async def test_the_usual_places_are_tried_and_models_with_tools_come_first(network) -> None:
    network(_ollama("localhost"))
    found = await find_local_models(ORG)
    assert found is not None
    assert found.base_url == "http://localhost:11434/v1"
    assert [(model.id, model.tools) for model in found.models] == [
        ("qwen3:32b", True),
        ("qwen3:8b", True),
        ("gemma3:12b", False),
        ("old:7b", None),
    ]
    assert found.models[0].size_bytes == 20 * 10**9


async def test_a_named_address_is_the_only_one_asked(network) -> None:
    asked = network(_ollama("gpu.internal"))
    found = await find_local_models(ORG, "http://gpu.internal:11434/v1/")
    assert found is not None and found.base_url == "http://gpu.internal:11434/v1"
    assert all(line.split()[1].startswith("http://gpu.internal:11434/api/") for line in asked)


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(404),
        httpx.Response(302, headers={"location": "http://elsewhere.test/api/tags"}),
        httpx.Response(200, text="<html>"),
        httpx.Response(200, json={"models": [{"name": ""}]}),
        httpx.Response(200, content=b"x" * (local_models.MAX_ANSWER_BYTES + 1)),
    ],
)
async def test_a_server_that_is_no_ollama_is_not_one(network, answer: httpx.Response) -> None:
    network(lambda _request: answer)
    assert await find_local_models(ORG, "http://gpu.internal:11434") is None


async def test_a_model_the_server_will_not_describe_is_still_offered(network) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3:8b"}]})
        return httpx.Response(500)

    network(respond)
    found = await find_local_models(ORG, "http://gpu.internal:11434")
    assert found is not None
    assert found.models[0].model_dump() == {"id": "qwen3:8b", "size_bytes": None, "tools": None}


@pytest.mark.security
async def test_a_server_naming_many_models_is_asked_about_a_few_at_a_time(network) -> None:
    open_now = most = 0

    class Slow(httpx.AsyncByteStream):
        async def __aiter__(self):
            nonlocal open_now, most
            open_now += 1
            most = max(most, open_now)
            await asyncio.sleep(0.001)
            open_now -= 1
            yield b'{"capabilities": ["completion"]}'

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": f"m{i}"} for i in range(60)]})
        return httpx.Response(200, stream=Slow())

    network(respond)
    found = await find_local_models(ORG, "http://gpu.internal:11434")
    assert found is not None and len(found.models) == local_models.MAX_MODELS
    assert most == local_models.MAX_ASKED_AT_ONCE


@pytest.mark.security
async def test_searches_running_at_once_are_bounded_per_organization_and_in_all(network) -> None:
    release = asyncio.Event()

    class Held(httpx.AsyncByteStream):
        async def __aiter__(self):
            await release.wait()
            yield b'{"models": []}'

    network(lambda _request: httpx.Response(200, stream=Held()))

    def search(org: uuid.UUID) -> asyncio.Task:
        return asyncio.create_task(find_local_models(org, "http://gpu.internal:11434"))

    running = [search(ORG) for _ in range(local_models.MAX_SEARCHES_PER_ORG)]
    await asyncio.sleep(0.01)
    with pytest.raises(RateLimitError):
        await search(ORG)
    running += [
        search(uuid.uuid4())
        for _ in range(local_models.MAX_SEARCHES - local_models.MAX_SEARCHES_PER_ORG)
    ]
    await asyncio.sleep(0.01)
    with pytest.raises(RateLimitError):
        await search(uuid.uuid4())

    release.set()
    assert all(found is not None for found in await asyncio.gather(*running))
    assert await search(ORG) is not None


@pytest.mark.security
async def test_models_a_slow_server_never_got_to_are_offered_undescribed(
    network, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Never(httpx.AsyncByteStream):
        async def __aiter__(self):
            await asyncio.Event().wait()
            yield b""

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": f"m{i}"} for i in range(9)]})
        return httpx.Response(200, stream=Never())

    monkeypatch.setattr(local_models, "DESCRIBE_TIMEOUT_SECONDS", 0.05)
    asked = network(respond)
    found = await find_local_models(ORG, "http://gpu.internal:11434")
    assert found is not None
    assert [model.tools for model in found.models] == [None] * 9
    assert len(asked) == 1 + local_models.MAX_ASKED_AT_ONCE


@pytest.mark.security
async def test_a_server_that_answers_a_byte_at_a_time_is_given_up_on(
    network, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Trickle(httpx.AsyncByteStream):
        async def __aiter__(self):
            while True:
                await asyncio.sleep(0.005)
                yield b" "

    monkeypatch.setattr(local_models, "ANSWER_TIMEOUT_SECONDS", 0.05)
    network(lambda _request: httpx.Response(200, stream=Trickle()))
    assert await find_local_models(ORG, "http://gpu.internal:11434") is None


@pytest.mark.security
async def test_an_address_with_credentials_is_refused_before_anything_is_asked(network) -> None:
    asked = network(_ollama("gpu.internal"))
    with pytest.raises(BadRequestError):
        await find_local_models(ORG, "http://user:secret@gpu.internal:11434")
    assert asked == []


@pytest.mark.security
async def test_only_somebody_who_manages_models_may_send_the_server_looking() -> None:
    def acting(role: OrgRoleName) -> None:
        app.dependency_overrides[deps.get_auth_context] = lambda: AuthContext(
            user_id=uuid.uuid4(), organization_id=uuid.uuid4(), role=role
        )

    try:
        with patch(
            "app.api.routes.v1.model_providers.find_local_models", return_value=None
        ) as search:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test/api/v1"
            ) as http:
                acting(OrgRoleName.MEMBER)
                refused = await http.get("/providers/local-models")
                search.assert_not_awaited()
                acting(OrgRoleName.BUILDER)
                allowed = await http.get("/providers/local-models")
                over = rate_limit.Decision(allowed=False, retry_after_seconds=9)
                with patch.object(rate_limit, "consume", return_value=over):
                    limited = await http.get("/providers/local-models")
    finally:
        app.dependency_overrides.clear()
    assert refused.status_code == 403
    assert limited.status_code == 429
    search.assert_awaited_once()
    assert (allowed.status_code, allowed.json()) == (200, {"server": None})
