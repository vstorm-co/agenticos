"""The unused-key policy's lock order, and a key revoked by somebody else while it runs."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.services import api_key as api_key_service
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
        user_id=uuid4(),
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
    monkeypatch.setattr(api_key_policy, "hold_subject", AsyncMock())
    monkeypatch.setattr(api_key_policy.user_repo, "hold_key_share", AsyncMock())
    update = AsyncMock()
    monkeypatch.setattr(api_key_policy.api_key_repo, "update", update)

    result = await ApiKeyRevocationPolicy(MagicMock()).apply(uuid4(), now=NOW)

    assert (result.warned, result.revoked) == (0, 0)
    update.assert_not_awaited()


async def test_every_row_is_locked_and_written_before_the_first_audit_entry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`record_audit` holds the audit chain lock to commit, so nothing may be locked after it."""
    organization = SimpleNamespace(
        housekeeping_settings={"key_auto_revoke_policy": {"enabled": True, "days": 30}}
    )
    keys = [
        SimpleNamespace(
            id=uuid4(),
            user_id=uuid4(),
            organization_id=uuid4(),
            name=f"key-{index}",
            prefix=f"p{index}",
            auto_revoke_warned_at=NOW - timedelta(days=8),
            last_used_at=NOW - timedelta(days=300),
            created_at=NOW - timedelta(days=400),
            revoked_at=None,
        )
        for index in range(2)
    ]
    order: list[tuple[str, object]] = []

    def step(name: str, result: object = None) -> AsyncMock:
        async def record(*args: object, **kwargs: object) -> object:
            subject = kwargs.get("key") or (args[1] if len(args) > 1 else None)
            order.append((name, getattr(subject, "id", subject)))
            return subject if result is None else result

        return AsyncMock(side_effect=record)

    monkeypatch.setattr(
        api_key_policy.organization_repo, "get_by_id", AsyncMock(return_value=organization)
    )
    monkeypatch.setattr(api_key_policy.housekeeping_repo, "active_keeps", step("read keeps", []))
    monkeypatch.setattr(api_key_policy, "hold_subject", step("hold housekeeping"))
    monkeypatch.setattr(api_key_policy.api_key_repo, "live_issued", AsyncMock(return_value=keys))
    by_id = {key.id: key for key in keys}

    async def locked(_db: object, key_id: object) -> object:
        order.append(("lock", key_id))
        return by_id[key_id]

    monkeypatch.setattr(api_key_policy.api_key_repo, "get_unrevoked_for_update", locked)
    monkeypatch.setattr(api_key_policy.api_key_repo, "update", step("write"))
    monkeypatch.setattr(api_key_policy.user_repo, "hold_key_share", step("hold users"))
    monkeypatch.setattr(api_key_service, "record_audit", step("audit", result=MagicMock()))
    monkeypatch.setattr(api_key_policy.NotificationService, "api_key_revocation", step("notify"))

    result = await ApiKeyRevocationPolicy(MagicMock()).apply(uuid4(), now=NOW)

    assert result.revoked == 2
    names = [name for name, _ in order]
    assert names[:3] == ["hold housekeeping", "read keeps", "hold users"]
    first_audit = names.index("audit")
    assert {"lock", "write"} >= set(names[3:first_audit])
    assert names[3:first_audit].count("write") == 2
    assert set(names[first_audit:]) == {"audit", "notify"}
