"""The unused-key policy when a key is revoked by somebody else while it runs."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.services.housekeeping import api_key_policy
from app.services.housekeeping.api_key_policy import ApiKeyRevocationPolicy

pytestmark = pytest.mark.anyio

NOW = datetime(2026, 12, 7, 3, 0, tzinfo=UTC)


async def test_a_key_revoked_before_its_row_is_locked_is_left_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    organization = SimpleNamespace(
        housekeeping_settings={"key_auto_revoke_policy": {"enabled": True, "days": 30}}
    )
    listed = SimpleNamespace(
        id=uuid4(),
        auto_revoke_warned_at=None,
        last_used_at=NOW - timedelta(days=300),
        created_at=NOW - timedelta(days=400),
    )
    monkeypatch.setattr(
        api_key_policy.organization_repo, "get_by_id", AsyncMock(return_value=organization)
    )
    monkeypatch.setattr(
        api_key_policy.housekeeping_repo, "active_keeps", AsyncMock(return_value=[])
    )
    monkeypatch.setattr(
        api_key_policy.api_key_repo, "live_issued", AsyncMock(return_value=[listed])
    )
    monkeypatch.setattr(
        api_key_policy.api_key_repo, "get_unrevoked_for_update", AsyncMock(return_value=None)
    )
    update = AsyncMock()
    monkeypatch.setattr(api_key_policy.api_key_repo, "update", update)

    result = await ApiKeyRevocationPolicy(MagicMock()).apply(uuid4(), now=NOW)

    assert (result.warned, result.revoked) == (0, 0)
    update.assert_not_awaited()
