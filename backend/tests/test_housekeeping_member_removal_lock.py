"""Removing a member from Housekeeping decides from the locked, freshly read membership.

The review's member is read without a lock, so a member who acted again, or whose
membership moved to the directory, after that read must still be refused: the checks
run on the row `MemberService.remove` locks, taken before them and held through removal.
"""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.core.exceptions import BadRequestError, NotFoundError
from app.core.permissions import AuthContext
from app.db.models.organization import MembershipSource, OrgRole
from app.services.housekeeping import service as housekeeping_service
from app.services.housekeeping.service import HousekeepingService

pytestmark = pytest.mark.anyio

NOW = datetime(2026, 12, 14, 12, tzinfo=UTC)
SINCE = NOW - timedelta(days=60)
ORG = uuid4()
CALLER = uuid4()
SETTINGS = {"member_removal": {"enabled": True, "days": 90}}


def _member(**changes: object) -> SimpleNamespace:
    row = {
        "user_id": uuid4(),
        "role": OrgRole.MEMBER.value,
        "source": MembershipSource.MANUAL.value,
        "last_active_at": NOW - timedelta(days=120),
        "joined_at": NOW - timedelta(days=400),
        "user": SimpleNamespace(full_name="Ada Byron"),
    }
    return SimpleNamespace(**{**row, **changes})


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    order: list[str] = []
    remove = AsyncMock(side_effect=lambda *_: order.append("remove"))
    monkeypatch.setattr(
        housekeeping_service.user_repo,
        "hold_key_share",
        AsyncMock(side_effect=lambda *_: order.append("hold")),
    )
    monkeypatch.setattr(
        housekeeping_service.organization_repo,
        "get_by_id",
        AsyncMock(return_value=SimpleNamespace(housekeeping_settings=SETTINGS)),
    )
    monkeypatch.setattr(
        housekeeping_service, "MemberService", MagicMock(return_value=MagicMock(remove=remove))
    )
    monkeypatch.setattr(housekeeping_service, "record_audit", AsyncMock())
    return order


def _service(
    monkeypatch: pytest.MonkeyPatch,
    stale: SimpleNamespace,
    locked: SimpleNamespace | None,
    order: list[str],
) -> HousekeepingService:
    service = HousekeepingService(MagicMock())
    review = SimpleNamespace(id=uuid4(), params={"since": SINCE.isoformat()})
    service._inactive_member = AsyncMock(return_value=(stale, review))  # type: ignore[method-assign]

    async def get(*_: object, user_id: object, for_update: bool = False, **__: object):
        assert for_update and user_id == stale.user_id
        order.append("lock")
        return locked

    monkeypatch.setattr(housekeeping_service.member_repo, "get", get)
    return service


CTX = AuthContext(user_id=CALLER, organization_id=ORG, role=OrgRole.ADMIN.value)


async def test_a_member_who_acted_after_the_review_was_read_is_not_removed(
    calls: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    stale = _member()
    service = _service(
        monkeypatch, stale, _member(user_id=stale.user_id, last_active_at=NOW), calls
    )

    with pytest.raises(BadRequestError, match="acted here again"):
        await service.remove_member(CTX, uuid4(), now=NOW)

    assert calls == ["hold", "lock"]


async def test_a_member_moved_to_the_directory_meanwhile_is_not_removed(
    calls: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    stale = _member()
    locked = _member(user_id=stale.user_id, source=MembershipSource.DIRECTORY.value)
    service = _service(monkeypatch, stale, locked, calls)

    with pytest.raises(BadRequestError, match="directory or Discord"):
        await service.remove_member(CTX, uuid4(), now=NOW)

    assert "remove" not in calls


async def test_a_member_gone_by_the_time_it_is_locked_is_not_found(
    calls: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    service = _service(monkeypatch, _member(), None, calls)

    with pytest.raises(NotFoundError):
        await service.remove_member(CTX, uuid4(), now=NOW)

    assert "remove" not in calls


async def test_the_lock_is_taken_before_the_checks_and_held_through_removal(
    calls: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    stale = _member()
    service = _service(monkeypatch, stale, _member(user_id=stale.user_id), calls)

    await service.remove_member(CTX, uuid4(), now=NOW)

    assert calls == ["hold", "lock", "remove"]


async def test_a_key_with_no_person_behind_it_is_refused_without_holding_a_user(
    calls: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    stale = _member()
    service = _service(monkeypatch, stale, _member(user_id=stale.user_id), calls)
    key = AuthContext(
        user_id=None, organization_id=ORG, role=OrgRole.ADMIN.value, api_key_id=uuid4()
    )

    with pytest.raises(BadRequestError, match="person signed in"):
        await service.remove_member(key, uuid4(), now=NOW)

    assert calls == ["lock"]
