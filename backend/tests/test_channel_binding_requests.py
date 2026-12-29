"""Who may file and decide a request to bind an agent to a public line, without a database.

The refusals that must hold before anything is read: only a holder of `channels:manage`
lists or decides requests, and filing counts against the hourly allowance of requests.
`tests/integration/test_channel_binding_requests.py` drives the same service on real rows.
"""

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from app.core.exceptions import AuthorizationError, ConcurrentChangeError, RateLimitError
from app.core.permissions import OrgRoleName, Perm
from app.db.models.channel_binding_request import BindingRequestKind
from app.services import channel_binding_requests as requests_module
from app.services.authz.types import Credential, Execution, Principal
from app.services.channel_binding_requests import (
    ChannelBindingRequestService,
    deciders,
    file_request,
)
from app.services.rate_limit import Decision

pytestmark = pytest.mark.anyio


def _ctx(role: OrgRoleName) -> Principal:
    return Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role=role.value,
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
    )


def _untouched_db() -> MagicMock:
    db = MagicMock()
    db.execute = AsyncMock()
    db.flush = AsyncMock()
    return db


class TestWhoDecides:
    @pytest.mark.security
    async def test_deciders_are_selected_by_permission(self) -> None:
        db = _untouched_db()
        org_id = uuid4()
        managers = [uuid4(), uuid4()]
        with patch.object(
            requests_module.member_repo, "list_member_ids_holding", return_value=managers
        ) as holders:
            assert await deciders(db, org_id) == managers
        holders.assert_awaited_once_with(db, organization_id=org_id, perm=Perm.CHANNELS_MANAGE)

    @pytest.mark.security
    @pytest.mark.parametrize("role", [OrgRoleName.BUILDER, OrgRoleName.VIEWER])
    async def test_only_a_channels_manager_decides(self, role: OrgRoleName) -> None:
        db = _untouched_db()
        service = ChannelBindingRequestService(db)
        ctx = _ctx(role)
        with pytest.raises(AuthorizationError):
            await service.approve(ctx, uuid4())
        with pytest.raises(AuthorizationError):
            await service.decline(ctx, uuid4())
        with pytest.raises(AuthorizationError):
            await service.list_pending(ctx, 0, 50)
        db.execute.assert_not_called()


class TestTheHourlyAllowance:
    @pytest.mark.security
    async def test_filing_past_the_allowance_is_refused_before_anything_is_read(self) -> None:
        db = _untouched_db()
        refused = Decision(allowed=False, retry_after_seconds=120)
        with (
            patch.object(
                requests_module.rate_limit,
                "consume_with_local_floor",
                AsyncMock(return_value=refused),
            ) as consume,
            pytest.raises(RateLimitError) as error,
        ):
            await file_request(
                db,
                _ctx(OrgRoleName.BUILDER),
                bot_id=uuid4(),
                agent_id=uuid4(),
                kind=BindingRequestKind.BIND,
            )
        assert error.value.details == {"retry_after_seconds": 120}
        assert consume.await_args.kwargs["surface"] == "channel_binding_request"
        db.execute.assert_not_called()


@pytest.mark.security
@pytest.mark.parametrize("removed", ["agent", "bot", "exposure", "request"])
async def test_a_request_whose_source_disappears_before_decision_is_a_concurrent_change(
    removed,
) -> None:
    found = MagicMock(agent_id=uuid4(), channel_bot_id=uuid4(), exposure_id=uuid4())
    with (
        patch.object(requests_module, "channel_binding_request_repo") as repo,
        patch.object(requests_module, "agent_repo") as agents,
        patch.object(requests_module, "channel_bot_repo") as bots,
        patch.object(requests_module, "agent_exposure_repo") as exposures,
    ):
        repo.get = AsyncMock(return_value=found)
        repo.lock = AsyncMock(return_value=None if removed == "request" else found)
        agents.get = AsyncMock(return_value=None if removed == "agent" else MagicMock())
        bots.get_for_org = AsyncMock(return_value=None if removed == "bot" else MagicMock())
        exposures.get = AsyncMock(return_value=None if removed == "exposure" else MagicMock())
        with pytest.raises(ConcurrentChangeError):
            await ChannelBindingRequestService(MagicMock()).approve(
                _ctx(OrgRoleName.OWNER), uuid4()
            )
