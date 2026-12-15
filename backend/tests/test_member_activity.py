"""Recording a member's own activity: when a stamp is queued, and that a failed one stays quiet."""

import logging
import uuid
from collections.abc import AsyncIterator, Coroutine
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.audit import set_impersonator
from app.services import member_activity
from app.services.member_activity import STAMP_EVERY, note_member_activity

pytestmark = pytest.mark.anyio

ORG = uuid.uuid4()
USER = uuid.uuid4()


def _queued(last_active_at: datetime | None) -> list[str]:
    names: list[str] = []

    def spawn(_db: object, coro: Coroutine[Any, Any, Any], *, name: str) -> None:
        coro.close()
        names.append(name)

    with patch.object(member_activity, "spawn_after_commit", side_effect=spawn):
        note_member_activity(
            MagicMock(), organization_id=ORG, user_id=USER, last_active_at=last_active_at
        )
    return names


def test_a_member_never_seen_is_stamped() -> None:
    assert _queued(None) == ["member-activity-stamp"]


def test_a_stamp_older_than_the_window_is_renewed() -> None:
    assert _queued(datetime.now(UTC) - STAMP_EVERY - timedelta(minutes=1))


def test_a_stamp_inside_the_window_costs_nothing() -> None:
    assert _queued(datetime.now(UTC) - timedelta(minutes=5)) == []


def test_an_impersonated_request_is_not_the_members_activity() -> None:
    set_impersonator(uuid.uuid4())
    try:
        assert _queued(None) == []
    finally:
        set_impersonator(None)


async def test_the_stamp_writes_with_the_windows_cutoff() -> None:
    session = MagicMock()

    @asynccontextmanager
    async def context() -> AsyncIterator[MagicMock]:
        yield session

    at = datetime.now(UTC)
    with (
        patch.object(member_activity, "get_db_context", context),
        patch.object(member_activity.member_repo, "stamp_active", new=AsyncMock()) as stamp,
    ):
        await member_activity._stamp(organization_id=ORG, user_id=USER, at=at)

    stamp.assert_awaited_once_with(
        session, organization_id=ORG, user_id=USER, at=at, stale_before=at - STAMP_EVERY
    )


async def test_a_failed_stamp_is_logged_and_swallowed(caplog: pytest.LogCaptureFixture) -> None:
    @asynccontextmanager
    async def broken() -> AsyncIterator[MagicMock]:
        raise ConnectionError("database unavailable")
        yield MagicMock()

    with (
        patch.object(member_activity, "get_db_context", broken),
        caplog.at_level(logging.WARNING, logger=member_activity.__name__),
    ):
        await member_activity._stamp(organization_id=ORG, user_id=USER, at=datetime.now(UTC))

    assert [record.message for record in caplog.records] == ["member_activity_stamp_failed"]
    assert caplog.records[0].exc_info is not None
