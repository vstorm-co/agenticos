"""Rotating a signed page address cannot multiply upstream sessions or byte reservations."""

import asyncio
from collections.abc import Iterator
from contextlib import AsyncExitStack
from datetime import timedelta
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest

from app.api.deps import limit_mcp_app_page
from app.core import security
from app.core.exceptions import NotFoundError, RateLimitError
from app.core.security import create_mcp_app_view_token, read_mcp_app_page_identity
from app.services import rate_limit

pytestmark = [pytest.mark.anyio, pytest.mark.security]


@pytest.fixture(autouse=True)
def clean_limits(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    rate_limit.configure(None)
    monkeypatch.setattr(rate_limit, "_mcp_page_floor", rate_limit.LocalWindows())
    monkeypatch.setattr(rate_limit, "_mcp_page_active", 0)
    yield
    rate_limit.configure(None)


def address(identity: tuple[UUID, UUID, UUID], *, expired: bool = False) -> str:
    organization, member, call = identity
    return create_mcp_app_view_token(
        call,
        user_id=member,
        organization_id=organization,
        bridge_nonce=uuid4().hex + "n" * 11,
        expires_in=timedelta(seconds=-1 if expired else 300),
    )


async def test_new_tokens_for_one_member_and_call_share_the_local_byte_budget() -> None:
    identity = (uuid4(), uuid4(), uuid4())
    first, second = address(identity), address(identity)
    assert first != second
    assert read_mcp_app_page_identity(first) == read_mcp_app_page_identity(second) == identity
    for _ in range(rate_limit.MCP_APP_PAGE_LOADS_PER_MINUTE):
        dependency = limit_mcp_app_page(address(identity))
        await anext(dependency)
        await dependency.aclose()
    with pytest.raises(RateLimitError):
        await anext(limit_mcp_app_page(second))
    assert rate_limit._mcp_page_active == 0


async def test_changing_calls_does_not_evade_the_members_byte_budget() -> None:
    organization, member = uuid4(), uuid4()
    maximum = rate_limit.MCP_APP_PAGE_MEMBER_BYTES_PER_MINUTE // rate_limit.MCP_APP_PAGE_MAX_BYTES
    for _ in range(maximum):
        async with rate_limit.mcp_app_page_load(organization, member, uuid4()):
            pass
    with pytest.raises(RateLimitError):
        async with rate_limit.mcp_app_page_load(organization, member, uuid4()):
            pytest.fail("Exhausted member was admitted")
    async with rate_limit.mcp_app_page_load(organization, uuid4(), uuid4()):
        pass


@pytest.mark.parametrize("token", ["invalid", "expired"])
async def test_invalid_addresses_never_consume_budget(
    token: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    admission = AsyncMock()
    monkeypatch.setattr(rate_limit, "mcp_app_page_load", admission)
    if token == "expired":
        token = address((uuid4(), uuid4(), uuid4()), expired=True)
    with pytest.raises(NotFoundError):
        await anext(limit_mcp_app_page(token))
    admission.assert_not_called()


async def test_outage_floor_counts_healthy_requests_before_redis_disappears(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    identity = (uuid4(), uuid4(), uuid4())
    client = AsyncMock()
    client.count_in_window.return_value = 1
    rate_limit.configure(client)
    for _ in range(rate_limit.MCP_APP_PAGE_LOADS_PER_MINUTE - 1):
        assert (await rate_limit.mcp_app_page_allowed(*identity)).allowed
    client.count_in_window.side_effect = OSError("Redis unavailable")
    assert (await rate_limit.mcp_app_page_allowed(*identity)).allowed
    assert not (await rate_limit.mcp_app_page_allowed(*identity)).allowed
    rate_limit.configure(None)


@pytest.mark.parametrize("redis_mode", ["absent", "down", "healthy"])
async def test_same_page_cannot_open_two_sessions_and_cancellation_releases_it(
    redis_mode: str,
) -> None:
    identity = (uuid4(), uuid4(), uuid4())
    if redis_mode != "absent":
        redis = AsyncMock()
        redis.count_in_window.return_value = 1
        redis.set.return_value = True
        if redis_mode == "down":
            redis.set.side_effect = OSError("Redis unavailable")
        rate_limit.configure(redis)
    entered, finish = asyncio.Event(), asyncio.Event()

    async def hold() -> None:
        async with rate_limit.mcp_app_page_load(*identity):
            entered.set()
            await finish.wait()

    task = asyncio.create_task(hold())
    await entered.wait()
    with pytest.raises(RateLimitError):
        async with rate_limit.mcp_app_page_load(*identity):
            pytest.fail("Parallel page admitted")
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert rate_limit._mcp_page_active == 0
    async with rate_limit.mcp_app_page_load(*identity):
        pass


async def test_process_capacity_is_bounded_and_restored_after_failure() -> None:
    async with AsyncExitStack() as held:
        for _ in range(rate_limit.MCP_APP_PAGE_PROCESS_CONCURRENCY):
            await held.enter_async_context(rate_limit.mcp_app_page_load(uuid4(), uuid4(), uuid4()))
        with pytest.raises(RateLimitError):
            async with rate_limit.mcp_app_page_load(uuid4(), uuid4(), uuid4()):
                pytest.fail("Process ceiling exceeded")
    assert rate_limit._mcp_page_active == 0
    with pytest.raises(RuntimeError):
        async with rate_limit.mcp_app_page_load(uuid4(), uuid4(), uuid4()):
            raise RuntimeError("upstream failed")
    assert rate_limit._mcp_page_active == 0


async def test_expired_local_windows_release_old_identity_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = 0.0
    windows = rate_limit.LocalWindows(clock=lambda: now)
    monkeypatch.setattr(rate_limit, "_mcp_page_floor", windows)
    assert (await rate_limit.mcp_app_page_allowed(uuid4(), uuid4(), uuid4())).allowed
    assert len(windows) == 2
    now = 61.0
    assert (await rate_limit.mcp_app_page_allowed(uuid4(), uuid4(), uuid4())).allowed
    assert len(windows) == 2


@pytest.mark.parametrize(
    ("claim", "value"),
    [
        ("org", None),
        ("uid", "invalid"),
        ("sub", "invalid"),
        ("bridge_nonce", None),
        ("bridge_nonce", "short"),
        ("bridge_nonce", "/" * 43),
    ],
)
def test_signed_but_incomplete_identity_is_refused_before_budget(
    monkeypatch: pytest.MonkeyPatch,
    claim: str,
    value: object,
) -> None:
    payload = {
        "org": str(uuid4()),
        "uid": str(uuid4()),
        "sub": str(uuid4()),
        "bridge_nonce": "n" * 43,
    }
    payload[claim] = value
    monkeypatch.setattr(security, "verify_special_token", lambda *_: payload)
    assert read_mcp_app_page_identity("signed") is None


async def test_relay_polling_has_a_local_floor_during_redis_outage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(rate_limit, "_floor", rate_limit.LocalWindows())
    organization, member = uuid4(), uuid4()
    for _ in range(rate_limit.MCP_APP_RELAYS_PER_MINUTE):
        assert (await rate_limit.mcp_app_relay_allowed(organization, member)).allowed
    assert not (await rate_limit.mcp_app_relay_allowed(organization, member)).allowed
