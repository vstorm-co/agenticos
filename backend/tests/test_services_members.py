"""Tests for MemberService and InvitationService."""

import contextlib
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.api import deps
from app.api.public_api import public_api
from app.api.routes.v1.members import router as members_router
from app.core.exceptions import (
    AlreadyExistsError,
    AuthorizationError,
    BadRequestError,
    NotFoundError,
)
from app.core.permissions import AuthContext, Perm
from app.db.models.organization import OrganizationMember
from app.db.models.user import User
from app.schemas.organization import OrganizationMemberUpdate
from app.services.email.providers.base import SendResult
from app.services.invitation import InvitationService
from app.services.member import MemberService


def _ctx(
    *,
    role: str = "owner",
    user_id: uuid.UUID | None = None,
    is_app_admin: bool = False,
    organization_id: uuid.UUID | None = None,
) -> AuthContext:
    return AuthContext(
        user_id=user_id or uuid.uuid4(),
        organization_id=organization_id or uuid.uuid4(),
        role=role,
        is_app_admin=is_app_admin,
    )


class TestMemberService:
    """Tests for MemberService (PostgreSQL async)."""

    @pytest.fixture
    def mock_db(self):
        db = MagicMock()
        db.execute = AsyncMock()
        db.get = AsyncMock()
        db.add = MagicMock()
        db.flush = AsyncMock()
        db.refresh = AsyncMock()
        db.delete = AsyncMock()
        return db

    @pytest.fixture
    def service(self, mock_db, monkeypatch):
        monkeypatch.setattr("app.services.member.user_repo.get_by_ids", AsyncMock(return_value=[]))
        return MemberService(mock_db)

    @pytest.fixture
    def member_client(self, service: MemberService) -> Callable[[AuthContext], AsyncClient]:
        async def get_service() -> MemberService:
            return service

        async def mark_public() -> None:
            """Keep the no-op public marker in the test's event loop."""

        def connect(requester: AuthContext) -> AsyncClient:
            async def get_context() -> AuthContext:
                return requester

            app = FastAPI()
            app.include_router(members_router, prefix="/api/v1/orgs")
            app.dependency_overrides.update(
                {
                    deps.get_path_org_context: get_context,
                    deps.get_member_service: get_service,
                    public_api: mark_public,
                }
            )
            return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")

        return connect

    @pytest.mark.anyio
    async def test_list_for_org_raises_if_not_member(self, service):
        org_id = uuid.uuid4()
        ctx = _ctx(role="not-a-member", organization_id=org_id)
        with pytest.raises(NotFoundError):
            await service.list_for_org(ctx)

    @pytest.mark.anyio
    async def test_list_reports_deployment_admins_and_changeable_roles(
        self, service: MemberService, member_client: Callable[[AuthContext], AsyncClient]
    ) -> None:
        org_id, requester_id = uuid.uuid4(), uuid.uuid4()
        requester = AuthContext(user_id=requester_id, organization_id=org_id, role="admin")
        accounts = [
            User(id=uuid.uuid4(), email="member@example.com", is_app_admin=True),
            User(id=uuid.uuid4(), email="admin@example.com", is_app_admin=False),
        ]
        members = [
            OrganizationMember(
                id=uuid.uuid4(),
                organization_id=org_id,
                user_id=account.id,
                role=role,
                joined_at=datetime(2026, 1, 1, tzinfo=UTC),
                source="manual",
            )
            for account, role in zip(accounts, ("member", "admin"), strict=True)
        ]
        with (
            patch("app.services.member.member_repo.get", new=AsyncMock(return_value=requester)),
            patch(
                "app.services.member.member_repo.list_for_org",
                new=AsyncMock(
                    return_value=[
                        (member, account.email, None, None, None)
                        for member, account in zip(members, accounts, strict=True)
                    ]
                ),
            ),
            patch("app.services.member.user_repo.get_by_ids", new=AsyncMock(return_value=accounts)),
            patch("app.services.member.member_repo.count_for_org", new=AsyncMock(return_value=2)),
            patch(
                "app.services.member.audit_log_repo.latest_member_actions",
                new=AsyncMock(return_value={}),
            ),
        ):
            rows, _ = await service.list_for_org(requester)
            async with member_client(requester) as client:
                response = await client.get(f"/api/v1/orgs/{org_id}/members")

        assert [
            (member.role, app_admin, can_change)
            for member, _, _, _, _, app_admin, _, _, can_change, _, _ in rows
        ] == [
            ("member", True, True),
            ("admin", False, False),
        ]
        assert response.status_code == 200
        assert [
            (item["role"], item["is_app_admin"], item["can_change_role"])
            for item in response.json()["items"]
        ] == [("member", True, True), ("admin", False, False)]

    @pytest.mark.anyio
    async def test_list_flags_nothing_changeable_for_a_member_without_roles_manage(self, service):
        """A viewer sees roles but may change none - the flag mirrors both of
        `change_role`'s checks, roles:manage and the outrank rule."""

        def _row(role: str) -> tuple:
            member = MagicMock()
            member.role = role
            member.user_id = uuid.uuid4()
            return (member, f"{role}@example.com", None, None, None)

        org_id = uuid.uuid4()
        ctx = _ctx(role="viewer", organization_id=org_id)
        with (
            patch(
                "app.services.member.member_repo.list_for_org",
                new=AsyncMock(return_value=[_row("member"), _row("viewer")]),
            ),
            patch("app.services.member.member_repo.count_for_org", new=AsyncMock(return_value=2)),
            patch(
                "app.services.member.audit_log_repo.latest_member_actions",
                new=AsyncMock(return_value={}),
            ),
        ):
            rows, _ = await service.list_for_org(ctx)

        assert all(row[8] is False for row in rows)

    @pytest.mark.anyio
    async def test_list_projects_only_the_requested_members_activity(self, service):
        organization_id, requester_id, quiet_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        requester = MagicMock(role="owner", user_id=requester_id)
        quiet = MagicMock(role="viewer", user_id=quiet_id)
        at = datetime(2026, 11, 15, tzinfo=UTC)
        with (
            patch("app.services.member.member_repo.get", new=AsyncMock(return_value=requester)),
            patch(
                "app.services.member.member_repo.list_for_org",
                new=AsyncMock(
                    return_value=[
                        (requester, "owner@example.com", None, None, None),
                        (quiet, "quiet@example.com", None, None, None),
                    ]
                ),
            ),
            patch("app.services.member.member_repo.count_for_org", new=AsyncMock(return_value=2)),
            patch(
                "app.services.member.audit_log_repo.latest_member_actions",
                new=AsyncMock(return_value={requester_id: at}),
            ) as activity,
        ):
            rows, total = await service.list_for_org(
                _ctx(role="owner", user_id=requester_id, organization_id=organization_id),
                include_activity=True,
            )
        activity.assert_awaited_once_with(
            service.db, organization_id=organization_id, user_ids=[requester_id, quiet_id]
        )
        assert total == 2
        assert rows[0][7] == at
        assert rows[1][7] is None

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_list_reads_no_activity_unless_asked(self, service):
        requester = MagicMock(role="viewer", user_id=uuid.uuid4())
        with (
            patch("app.services.member.member_repo.get", new=AsyncMock(return_value=requester)),
            patch(
                "app.services.member.member_repo.list_for_org",
                new=AsyncMock(return_value=[(requester, "viewer@example.com", None, None, None)]),
            ),
            patch("app.services.member.member_repo.count_for_org", new=AsyncMock(return_value=1)),
            patch(
                "app.services.member.audit_log_repo.latest_member_actions",
                new=AsyncMock(return_value={requester.user_id: datetime(2026, 11, 15, tzinfo=UTC)}),
            ) as activity,
        ):
            rows, _ = await service.list_for_org(_ctx(role="viewer", user_id=requester.user_id))
        activity.assert_not_awaited()
        assert rows[0][7] is None

    @pytest.mark.anyio
    @pytest.mark.security
    @pytest.mark.parametrize(
        ("role", "key_scopes", "sees_activity"),
        [
            ("viewer", None, False),
            ("member", None, False),
            ("owner", frozenset({Perm.MEMBERS_VIEW}), False),
            ("admin", None, True),
            ("owner", frozenset({Perm.MEMBERS_VIEW, Perm.AUDIT_READ}), True),
        ],
        ids=["viewer", "member", "members-view-key", "admin", "audit-read-key"],
    )
    async def test_members_last_action_is_listed_only_to_audit_readers(
        self,
        service: MemberService,
        member_client: Callable[[AuthContext], AsyncClient],
        role: str,
        key_scopes: frozenset[Perm] | None,
        sees_activity: bool,
    ) -> None:
        """Without `audit:read` nobody, session or key, learns when a colleague last acted."""
        org_id, requester_id = uuid.uuid4(), uuid.uuid4()
        colleague = OrganizationMember(
            id=uuid.uuid4(),
            organization_id=org_id,
            user_id=uuid.uuid4(),
            role="member",
            joined_at=datetime(2026, 1, 1, tzinfo=UTC),
            source="manual",
        )
        at = datetime(2026, 11, 15, 9, 30, tzinfo=UTC)
        requester = AuthContext(
            user_id=requester_id, organization_id=org_id, role=role, key_scopes=key_scopes
        )
        with (
            patch(
                "app.services.member.member_repo.get",
                new=AsyncMock(return_value=MagicMock(role=role, user_id=requester_id)),
            ),
            patch(
                "app.services.member.member_repo.list_for_org",
                new=AsyncMock(
                    return_value=[(colleague, "colleague@example.com", None, None, None)]
                ),
            ),
            patch("app.services.member.user_repo.get_by_ids", new=AsyncMock(return_value=[])),
            patch("app.services.member.member_repo.count_for_org", new=AsyncMock(return_value=1)),
            patch(
                "app.services.member.audit_log_repo.latest_member_actions",
                new=AsyncMock(return_value={colleague.user_id: at}),
            ),
        ):
            async with member_client(requester) as client:
                response = await client.get(f"/api/v1/orgs/{org_id}/members")

        assert response.status_code == 200
        [item] = response.json()["items"]
        assert item["last_action_at"] == (at.isoformat() if sees_activity else None)

    @pytest.mark.anyio
    async def test_change_role_raises_if_requester_not_admin_or_owner(self, service):
        mock_member = MagicMock()
        mock_member.role = "member"

        with (
            patch("app.services.member.member_repo.get", new=AsyncMock(return_value=mock_member)),
            pytest.raises(AuthorizationError),
        ):
            ctx = _ctx(role="member")
            await service.change_role(ctx.organization_id, uuid.uuid4(), "viewer", ctx=ctx)

    @pytest.mark.anyio
    async def test_change_role_is_gated_on_roles_manage_not_members_manage(
        self, service, monkeypatch
    ):
        """Assigning a role is `roles:manage`; adding and removing people is not.

        The built-in Owner and Admin hold both, so only a synthetic role can
        say which one the check reads - and a custom role (Phase 2) must be
        able to take one entitlement without the other.
        """
        from app.core.permissions import ROLE_PERMS, Perm, Scope

        monkeypatch.setitem(ROLE_PERMS, "test:members-only", {Perm.MEMBERS_MANAGE: Scope.ALL})
        requester = MagicMock()
        requester.role = "test:members-only"

        with (
            patch("app.services.member.member_repo.get", new=AsyncMock(return_value=requester)),
            pytest.raises(AuthorizationError),
        ):
            ctx = _ctx(role="test:members-only")
            await service.change_role(ctx.organization_id, uuid.uuid4(), "viewer", ctx=ctx)

    @pytest.mark.anyio
    async def test_change_role_raises_if_target_is_owner(self, service):
        mock_requester = MagicMock()
        mock_requester.role = "owner"
        mock_target = MagicMock()
        mock_target.role = "owner"

        call_count = 0

        async def mock_get(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            return mock_requester if call_count == 1 else mock_target

        with (
            patch("app.services.member.member_repo.get", new=mock_get),
            pytest.raises(BadRequestError),
        ):
            ctx = _ctx(role="owner")
            await service.change_role(ctx.organization_id, uuid.uuid4(), "admin", ctx=ctx)

    @pytest.mark.anyio
    async def test_change_role_admin_cannot_assign_admin_role(self, service):
        mock_requester = MagicMock()
        mock_requester.role = "admin"
        mock_target = MagicMock()
        mock_target.role = "member"

        call_count = 0

        async def mock_get(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            return mock_requester if call_count == 1 else mock_target

        with (
            patch("app.services.member.member_repo.get", new=mock_get),
            pytest.raises(AuthorizationError),
        ):
            ctx = _ctx(role="admin")
            await service.change_role(ctx.organization_id, uuid.uuid4(), "admin", ctx=ctx)

    @pytest.mark.anyio
    @pytest.mark.parametrize("requester_role", ["owner", "admin"])
    async def test_change_role_cannot_mint_an_owner(self, service, requester_role):
        """Nobody promotes to Owner through this route (#672).

        `transfer_ownership` demotes the outgoing Owner in the same breath, so
        a PATCH that only promotes leaves the organization with two - and an
        audit trail that says `member.role_changed` rather than that ownership
        moved.
        """
        requester = MagicMock(role=requester_role)
        target = MagicMock(role="member")
        update_role = AsyncMock()

        with (
            patch(
                "app.services.member.member_repo.get",
                new=AsyncMock(side_effect=[requester, target]),
            ),
            patch("app.services.member.member_repo.update_role", new=update_role),
            pytest.raises(AuthorizationError),
        ):
            await service.change_role(
                uuid.uuid4(), uuid.uuid4(), "owner", ctx=_ctx(role=requester_role)
            )

        update_role.assert_not_awaited()

    @pytest.mark.anyio
    async def test_a_custom_role_holding_roles_manage_cannot_mint_an_owner(
        self, service, monkeypatch
    ):
        """The ceiling is what the requester holds, not whether they are `admin`.

        Keyed on the literal role name, the check that stops an Admin promoting
        someone could not see a custom role (Phase 2) at all - and `roles:manage`
        is deliberately written to admit one.
        """
        from app.core.permissions import ROLE_PERMS, Perm, Scope

        monkeypatch.setitem(ROLE_PERMS, "test:role-admin", {Perm.ROLES_MANAGE: Scope.ALL})
        requester = MagicMock(role="test:role-admin")
        target = MagicMock(role="member")
        update_role = AsyncMock()

        with (
            patch(
                "app.services.member.member_repo.get",
                new=AsyncMock(side_effect=[requester, target]),
            ),
            patch("app.services.member.member_repo.update_role", new=update_role),
            pytest.raises(AuthorizationError),
        ):
            ctx = _ctx(role="test:role-admin")
            await service.change_role(ctx.organization_id, uuid.uuid4(), "owner", ctx=ctx)

        update_role.assert_not_awaited()

    @pytest.mark.anyio
    @pytest.mark.parametrize("is_app_admin", [True, False])
    async def test_an_owner_can_promote_a_member_to_admin_without_changing_the_account_flag(
        self,
        service: MemberService,
        member_client: Callable[[AuthContext], AsyncClient],
        is_app_admin: bool,
    ) -> None:
        org_id, requester_id, target_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        requester = AuthContext(user_id=requester_id, organization_id=org_id, role="owner")
        target = MagicMock(role="member")
        promoted = OrganizationMember(
            id=uuid.uuid4(),
            organization_id=org_id,
            user_id=target_id,
            role="admin",
            joined_at=datetime(2026, 1, 1, tzinfo=UTC),
            source="manual",
        )
        account = User(
            id=target_id, email="a@example.com", avatar_color=7, is_app_admin=is_app_admin
        )

        with (
            patch(
                "app.services.member.member_repo.get",
                new=AsyncMock(side_effect=[requester, target, requester, target]),
            ),
            patch(
                "app.services.member.member_repo.update_role",
                new=AsyncMock(return_value=promoted),
            ),
            patch("app.services.member.record_audit", new=AsyncMock()),
            patch(
                "app.services.member.user_repo.get_by_id",
                new=AsyncMock(return_value=account),
            ),
        ):
            member, _, _, _, avatar_color, account_admin, _ = await service.change_role(
                org_id, target_id, "admin", ctx=requester
            )
            async with member_client(requester) as client:
                response = await client.patch(
                    f"/api/v1/orgs/{org_id}/members/{target_id}", json={"role": "admin"}
                )

        assert member.role == "admin"
        # The row a listing redraws after a role change carries the member's
        # chosen colour, so their avatar does not flip to the auto one.
        assert avatar_color == 7
        assert account_admin is is_app_admin
        assert response.status_code == 200
        assert response.json()["role"] == "admin"
        assert response.json()["is_app_admin"] is is_app_admin

    @pytest.mark.anyio
    async def test_remove_raises_if_not_authorized(self, service):
        mock_member = MagicMock()
        mock_member.role = "viewer"

        with (
            patch("app.services.member.member_repo.get", new=AsyncMock(return_value=mock_member)),
            pytest.raises(AuthorizationError),
        ):
            ctx = _ctx(role="viewer")
            await service.remove(ctx.organization_id, uuid.uuid4(), ctx=ctx)

    @pytest.mark.anyio
    async def test_remove_admin_cannot_remove_admin(self, service):
        mock_requester = MagicMock()
        mock_requester.role = "admin"
        mock_target = MagicMock()
        mock_target.role = "admin"

        call_count = 0

        async def mock_get(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            return mock_requester if call_count == 1 else mock_target

        with (
            patch("app.services.member.member_repo.get", new=mock_get),
            pytest.raises(AuthorizationError),
        ):
            ctx = _ctx(role="admin")
            await service.remove(ctx.organization_id, uuid.uuid4(), ctx=ctx)

    @pytest.mark.anyio
    async def test_a_custom_role_that_does_not_outrank_an_admin_cannot_remove_one(
        self, service, monkeypatch
    ):
        """The hole the literal `admin`-vs-`admin` rule left, that `change_role`
        already closes with the catalog (#700, #1066). A custom role (Phase 2)
        holding `members:manage` whose set does not outrank an Admin's would pass
        the literal - `requester.role == "admin"` is false - and remove the Admin.
        The catalog bounds it by the same ceiling `change_role` uses."""
        from app.core.permissions import ROLE_PERMS, Perm, Scope

        monkeypatch.setitem(ROLE_PERMS, "test:members-only", {Perm.MEMBERS_MANAGE: Scope.ALL})
        mock_requester = MagicMock(role="test:members-only")
        mock_target = MagicMock(role="admin")

        call_count = 0

        async def mock_get(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            return mock_requester if call_count == 1 else mock_target

        with (
            patch("app.services.member.member_repo.get", new=mock_get),
            pytest.raises(AuthorizationError),
        ):
            ctx = _ctx(role="test:members-only")
            await service.remove(ctx.organization_id, uuid.uuid4(), ctx=ctx)

    @pytest.mark.anyio
    async def test_change_role_admin_cannot_demote_admin(self, service):
        """The other half of test_remove_admin_cannot_remove_admin: demoting a
        peer Admin to Viewer strips the same authority `remove` refuses to touch,
        so change_role must refuse it too (#700). The demotion target's role is
        `viewer`, which the assignment ceiling alone would allow."""
        mock_requester = MagicMock()
        mock_requester.role = "admin"
        mock_target = MagicMock()
        mock_target.role = "admin"

        call_count = 0

        async def mock_get(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            return mock_requester if call_count == 1 else mock_target

        with (
            patch("app.services.member.member_repo.get", new=mock_get),
            pytest.raises(AuthorizationError),
        ):
            ctx = _ctx(role="admin")
            await service.change_role(ctx.organization_id, uuid.uuid4(), "viewer", ctx=ctx)

    @pytest.mark.anyio
    async def test_leave_owner_blocked_if_others_exist(self, service):
        mock_membership = MagicMock()
        mock_membership.role = "owner"

        with (
            patch(
                "app.services.member.member_repo.get", new=AsyncMock(return_value=mock_membership)
            ),
            patch("app.services.member.member_repo.count_for_org", new=AsyncMock(return_value=3)),
            pytest.raises(BadRequestError),
        ):
            await service.leave(uuid.uuid4(), requester_id=uuid.uuid4())

    @pytest.mark.anyio
    async def test_transfer_ownership_only_owner_can_call(self, service):
        mock_requester = MagicMock()
        mock_requester.role = "admin"

        with (
            patch(
                "app.services.member.member_repo.get", new=AsyncMock(return_value=mock_requester)
            ),
            pytest.raises(AuthorizationError),
        ):
            await service.transfer_ownership(uuid.uuid4(), uuid.uuid4(), ctx=_ctx(role="admin"))

    @pytest.mark.anyio
    async def test_transfer_ownership_refuses_app_admin_who_is_not_owner(self, service):
        mock_requester = MagicMock()
        mock_requester.role = "viewer"

        with (
            patch(
                "app.services.member.member_repo.get", new=AsyncMock(return_value=mock_requester)
            ),
            pytest.raises(AuthorizationError),
        ):
            await service.transfer_ownership(
                uuid.uuid4(),
                uuid.uuid4(),
                ctx=_ctx(role="viewer", is_app_admin=True),
            )

    @pytest.mark.anyio
    async def test_transfer_ownership_to_self_raises(self, service):
        uid = uuid.uuid4()
        org_id = uuid.uuid4()
        mock_requester = MagicMock()
        mock_requester.role = "owner"

        with (
            patch(
                "app.services.member.member_repo.get", new=AsyncMock(return_value=mock_requester)
            ),
            pytest.raises(BadRequestError),
        ):
            await service.transfer_ownership(
                org_id,
                uid,
                ctx=AuthContext(user_id=uid, organization_id=org_id, role="owner"),
            )

    @pytest.mark.anyio
    async def test_transfer_ownership_refuses_a_personal_org(self, service):
        """A personal org is 1:1 with its creator; handing it to another member
        leaves a non-creator owner that account deletion cannot see and would
        orphan (#1136)."""
        org_id = uuid.uuid4()
        requester = MagicMock(role="owner")
        with (
            patch("app.services.member.member_repo.get", new=AsyncMock(return_value=requester)),
            patch(
                "app.services.member.organization_repo.get_by_id",
                new=AsyncMock(return_value=MagicMock(is_personal=True)),
            ),
            pytest.raises(BadRequestError),
        ):
            await service.transfer_ownership(
                org_id, uuid.uuid4(), ctx=_ctx(role="owner", organization_id=org_id)
            )

    @pytest.mark.anyio
    async def test_transfer_ownership_refuses_a_disabled_account_before_either_role_moves(
        self, service
    ):
        """The member list shows disabled accounts too, and an owner who cannot
        sign in leaves nobody able to administer the organization."""
        org_id = uuid.uuid4()
        requester, new_owner = MagicMock(role="owner"), MagicMock(role="admin")
        update_role = AsyncMock()
        with (
            patch(
                "app.services.member.member_repo.get",
                new=AsyncMock(side_effect=[requester, new_owner]),
            ),
            patch(
                "app.services.member.organization_repo.get_by_id",
                new=AsyncMock(return_value=MagicMock(is_personal=False)),
            ),
            patch(
                "app.services.member.user_repo.get_by_id_for_update",
                new=AsyncMock(return_value=MagicMock(is_active=False)),
            ),
            patch("app.services.member.member_repo.update_role", new=update_role),
            pytest.raises(BadRequestError, match="disabled account"),
        ):
            await service.transfer_ownership(
                org_id, uuid.uuid4(), ctx=_ctx(role="owner", organization_id=org_id)
            )

        update_role.assert_not_awaited()


class TestRoleAssigned:
    """The request schema refuses a role a role change may not grant (#672).

    The membership half of what `InvitationCreate` holds for invitations - and
    of what `InviteLinkCreate` is still missing on this base, which is #551.
    The service's ceiling depends on who is asking, so the schema is where "no
    owner by PATCH, no made-up roles" holds for every requester alike.
    """

    @pytest.mark.parametrize("role", ["owner", "ceo"])
    def test_an_ungrantable_role_is_refused(self, role):
        with pytest.raises(ValidationError):
            OrganizationMemberUpdate(role=role)

    @pytest.mark.parametrize("role", ["admin", "builder", "operator", "member", "viewer"])
    def test_a_grantable_role_passes(self, role):
        assert OrganizationMemberUpdate(role=role).role == role


class TestInvitationService:
    """Tests for InvitationService (PostgreSQL async)."""

    @pytest.fixture
    def mock_db(self):
        db = MagicMock()
        db.execute = AsyncMock()
        db.add = MagicMock()
        db.flush = AsyncMock()
        db.refresh = AsyncMock()
        return db

    @pytest.fixture
    def service(self, mock_db):
        return InvitationService(mock_db)

    @pytest.mark.anyio
    async def test_invite_raises_if_not_admin_or_owner(self, service):
        mock_member = MagicMock()
        mock_member.role = "member"

        with (
            patch(
                "app.services.invitation.member_repo.get", new=AsyncMock(return_value=mock_member)
            ),
            pytest.raises(AuthorizationError),
        ):
            ctx = _ctx(role="member")
            await service.invite(ctx.organization_id, "user@example.com", "member", ctx=ctx)

    @pytest.mark.anyio
    async def test_invite_admin_cannot_invite_as_admin(self, service):
        mock_requester = MagicMock()
        mock_requester.role = "admin"

        with (
            patch(
                "app.services.invitation.member_repo.get",
                new=AsyncMock(return_value=mock_requester),
            ),
            pytest.raises(AuthorizationError),
        ):
            ctx = _ctx(role="admin")
            await service.invite(ctx.organization_id, "user@example.com", "admin", ctx=ctx)

    @pytest.mark.anyio
    async def test_a_custom_role_holding_members_manage_cannot_invite_an_admin(
        self, service, monkeypatch
    ):
        """The ceiling is what the requester holds, not whether they are `admin`.

        Keyed on the literal role name, this let a custom role (Phase 2) composed
        with `members:manage` invite a new Admin unchecked - the invitation half of
        the defect #672 removed from `change_role` (#696). The membership half is
        `test_a_custom_role_holding_roles_manage_cannot_mint_an_owner`.
        """
        from app.core.permissions import ROLE_PERMS, Perm, Scope

        monkeypatch.setitem(ROLE_PERMS, "test:inviter", {Perm.MEMBERS_MANAGE: Scope.ALL})
        requester = MagicMock(role="test:inviter")

        with (
            patch("app.services.invitation.member_repo.get", new=AsyncMock(return_value=requester)),
            pytest.raises(AuthorizationError),
        ):
            ctx = _ctx(role="test:inviter")
            await service.invite(ctx.organization_id, "user@example.com", "admin", ctx=ctx)

    @pytest.mark.anyio
    async def test_a_custom_role_holding_members_manage_cannot_link_an_admin(
        self, service, monkeypatch
    ):
        """The same ceiling on the invite-link path, the second call site keyed on
        the literal `admin` (#696)."""
        from app.core.permissions import ROLE_PERMS, Perm, Scope

        monkeypatch.setitem(ROLE_PERMS, "test:inviter", {Perm.MEMBERS_MANAGE: Scope.ALL})
        requester = MagicMock(role="test:inviter")

        with (
            patch("app.services.invitation.member_repo.get", new=AsyncMock(return_value=requester)),
            pytest.raises(AuthorizationError),
        ):
            ctx = _ctx(role="test:inviter")
            await service.create_link(ctx.organization_id, "admin", ctx=ctx)

    @pytest.mark.anyio
    async def test_invite_raises_on_duplicate_pending(self, service):
        mock_requester = MagicMock()
        mock_requester.role = "owner"
        mock_pending = MagicMock()

        with (
            patch(
                "app.services.invitation.member_repo.get",
                new=AsyncMock(return_value=mock_requester),
            ),
            patch(
                "app.services.invitation.user_repo.get_by_email", new=AsyncMock(return_value=None)
            ),
            patch(
                "app.services.invitation.invitation_repo.get_pending_for_org_email",
                new=AsyncMock(return_value=mock_pending),
            ),
            pytest.raises(AlreadyExistsError),
        ):
            ctx = _ctx(role="owner")
            await service.invite(ctx.organization_id, "user@example.com", "member", ctx=ctx)

    def _invited(self, *, send, delivers: bool = True):
        """Every patch `invite` needs to reach the email, with `send` as the outcome.

        The repository, the organization and the requester are all mocked: what
        these four tests are about is the one boolean the caller gets back, which
        nothing was reporting. `delivers` is the provider's own answer to whether
        accepting a message means it leaves the deployment - false for the log
        provider a deployment with no `SMTP_*` falls back to.
        """
        requester = MagicMock()
        requester.role = "owner"
        email_service = MagicMock()
        email_service.send_invitation = send
        email_service.delivers = delivers
        return (
            patch(
                "app.services.invitation.member_repo.get",
                new=AsyncMock(return_value=requester),
            ),
            patch(
                "app.services.invitation.user_repo.get_by_email", new=AsyncMock(return_value=None)
            ),
            patch(
                "app.services.invitation.invitation_repo.get_pending_for_org_email",
                new=AsyncMock(return_value=None),
            ),
            patch(
                "app.services.invitation.invitation_repo.create",
                new=AsyncMock(return_value=MagicMock(token="tok")),
            ),
            patch(
                "app.services.invitation.organization_repo.get_by_id",
                new=AsyncMock(return_value=MagicMock(name="Acme")),
            ),
            patch(
                "app.services.invitation.user_repo.get_by_id",
                new=AsyncMock(return_value=MagicMock(full_name="Owner", email="o@example.com")),
            ),
            patch(
                "app.services.invitation.DeploymentSettingsService.effective_app_name",
                new=AsyncMock(return_value="AgenticOS"),
            ),
            patch(
                "app.services.invitation.get_email_service",
                new=MagicMock(return_value=email_service),
            ),
        )

    @pytest.mark.anyio
    async def test_a_delivered_invitation_says_it_was_delivered(self, service):
        accepted = AsyncMock(return_value=SendResult(provider_message_id="1", accepted=True))
        with contextlib.ExitStack() as stack:
            for context in self._invited(send=accepted):
                stack.enter_context(context)
            ctx = _ctx(role="owner")
            _invite, delivered = await service.invite(
                ctx.organization_id, "user@example.com", "member", ctx=ctx
            )

        assert delivered is True

    @pytest.mark.anyio
    async def test_the_email_says_what_the_invitee_joins_as_and_until_when(self, service):
        """The role and the expiry are the invitation's own, not the email's guess."""
        accepted = AsyncMock(return_value=SendResult(provider_message_id="1", accepted=True))
        with contextlib.ExitStack() as stack:
            for context in self._invited(send=accepted):
                stack.enter_context(context)
            ctx = _ctx(role="owner")
            invite, _delivered = await service.invite(
                ctx.organization_id, "user@example.com", "member", ctx=ctx
            )

        sent = accepted.await_args.kwargs
        assert sent["role"] is invite.role
        assert sent["expires_at"] is invite.expires_at

    @pytest.mark.anyio
    async def test_a_provider_that_only_logs_has_not_delivered_anything(self, service):
        """`accepted=True` from `LogProvider` means the message was written to the
        application log, which is not a delivery. Reading only `accepted` told a
        developer with no `SMTP_*` that their invitation had been emailed."""
        logged = AsyncMock(return_value=SendResult(provider_message_id="log", accepted=True))
        with contextlib.ExitStack() as stack:
            for context in self._invited(send=logged, delivers=False):
                stack.enter_context(context)
            ctx = _ctx(role="owner")
            _invite, delivered = await service.invite(
                ctx.organization_id, "user@example.com", "member", ctx=ctx
            )

        assert delivered is False

    @pytest.mark.anyio
    async def test_an_invitation_no_mail_server_accepted_says_so(self, service):
        """The whole point of the pair. The provider answering `accepted=False` -
        which is what a deployment with no `SMTP_*` does - used to be logged and
        discarded, and the inviter was told their invitation had been sent (#1484).
        """
        refused = AsyncMock(
            return_value=SendResult(provider_message_id="", accepted=False, error="no provider")
        )
        with contextlib.ExitStack() as stack:
            for context in self._invited(send=refused):
                stack.enter_context(context)
            ctx = _ctx(role="owner")
            invite, delivered = await service.invite(
                ctx.organization_id, "user@example.com", "member", ctx=ctx
            )

        assert delivered is False
        # And the invitation itself still exists: it is a row, the row was written,
        # and failing the request would leave a pending invitation nobody was told
        # about.
        assert invite.token == "tok"

    @pytest.mark.anyio
    async def test_an_email_that_raises_is_not_a_delivery_either(self, service):
        """A provider that raises on the way out reaches a different branch from one
        that answers `accepted=False`, and the caller must not be able to tell them
        apart - both mean the link is the only way in."""
        exploded = AsyncMock(side_effect=RuntimeError("connection refused"))
        with contextlib.ExitStack() as stack:
            for context in self._invited(send=exploded):
                stack.enter_context(context)
            ctx = _ctx(role="owner")
            invite, delivered = await service.invite(
                ctx.organization_id, "user@example.com", "member", ctx=ctx
            )

        assert delivered is False
        assert invite.token == "tok"

    @pytest.mark.anyio
    async def test_accept_raises_on_missing_token(self, service):
        with (
            patch(
                "app.services.invitation.invitation_repo.get_by_token",
                new=AsyncMock(return_value=None),
            ),
            pytest.raises(NotFoundError),
        ):
            await service.accept("bad-token", accepting_user_id=uuid.uuid4())

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        ("status", "code"),
        [
            ("accepted", "INVITATION_ALREADY_USED"),
            ("expired", "INVITATION_EXPIRED"),
            ("revoked", "INVITATION_REVOKED"),
            # Declined by its invitee: to whoever holds it, as gone as a withdrawn one.
            ("rejected", "INVITATION_REVOKED"),
        ],
    )
    async def test_accept_names_why_a_spent_invite_is_refused(self, service, status, code):
        mock_invite = MagicMock()
        mock_invite.status = status

        with (
            patch(
                "app.services.invitation.invitation_repo.get_by_token",
                new=AsyncMock(return_value=mock_invite),
            ),
            patch("app.services.invitation.member_repo.get", new=AsyncMock(return_value=None)),
            pytest.raises(BadRequestError) as refused,
        ):
            await service.accept("some-token", accepting_user_id=uuid.uuid4())

        assert refused.value.code == code
        assert refused.value.details == {"status": status}

    @pytest.mark.anyio
    @pytest.mark.parametrize("status", ["accepted", "pending"])
    async def test_a_member_is_pointed_at_the_organization_they_are_in(self, service, status):
        """Reopening the email after joining: the way on is the organization, not
        "no longer valid" - whether the invitation was spent by them or is a link."""
        invite = MagicMock(
            status=status,
            organization_id=uuid.uuid4(),
            email=None,
            max_uses=None,
            email_domain=None,
            reserved_emails=[],
            expires_at=datetime.now(UTC) + timedelta(days=1),
        )
        organization = MagicMock()
        organization.name = "Acme"
        with (
            patch(
                "app.services.invitation.invitation_repo.get_by_token",
                new=AsyncMock(return_value=invite),
            ),
            patch(
                "app.services.invitation.user_repo.get_by_id",
                new=AsyncMock(return_value=MagicMock(email="me@acme.test")),
            ),
            patch(
                "app.services.invitation.member_repo.get", new=AsyncMock(return_value=MagicMock())
            ),
            patch(
                "app.services.invitation.organization_repo.get_by_id",
                new=AsyncMock(return_value=organization),
            ),
            pytest.raises(AlreadyExistsError) as refused,
        ):
            await service.accept("some-token", accepting_user_id=uuid.uuid4())

        assert refused.value.code == "INVITATION_ALREADY_MEMBER"
        assert refused.value.details == {
            "organization_id": invite.organization_id,
            "organization_name": "Acme",
        }

    @pytest.mark.anyio
    async def test_a_member_of_an_organization_that_is_gone_is_told_without_a_name(self, service):
        invite = MagicMock(status="accepted", organization_id=uuid.uuid4())
        with (
            patch(
                "app.services.invitation.invitation_repo.get_by_token",
                new=AsyncMock(return_value=invite),
            ),
            patch(
                "app.services.invitation.member_repo.get", new=AsyncMock(return_value=MagicMock())
            ),
            patch(
                "app.services.invitation.organization_repo.get_by_id",
                new=AsyncMock(return_value=None),
            ),
            pytest.raises(AlreadyExistsError) as refused,
        ):
            await service.accept("some-token", accepting_user_id=uuid.uuid4())

        assert refused.value.details == {
            "organization_id": invite.organization_id,
            "organization_name": None,
        }

    @pytest.mark.anyio
    async def test_revoke_raises_if_not_pending(self, service):
        mock_invite = MagicMock()
        mock_invite.status = "expired"

        with (
            patch(
                "app.services.invitation.invitation_repo.get_by_token",
                new=AsyncMock(return_value=mock_invite),
            ),
            pytest.raises(BadRequestError),
        ):
            await service.revoke("some-token", requester_id=uuid.uuid4())

    @pytest.mark.anyio
    async def test_the_invitee_can_still_revoke_their_own_by_token(self, service):
        """The reason the token route exists at all.

        An invitee is not a member of the organization and has never seen its
        id - the invitation reached them by email and nothing else did. If this
        stops working, declining an invitation becomes impossible for the only
        person entitled to.
        """
        invite = _pending_invite(email="invitee@example.com")
        invitee = MagicMock(email="Invitee@Example.com")
        revoke = AsyncMock(return_value=invite)

        with (
            patch(
                "app.services.invitation.invitation_repo.get_by_token",
                new=AsyncMock(return_value=invite),
            ),
            # Not a member of the organization: only the matching email admits them.
            patch("app.services.invitation.member_repo.get", new=AsyncMock(return_value=None)),
            patch(
                "app.services.invitation.user_repo.get_by_id", new=AsyncMock(return_value=invitee)
            ),
            patch("app.services.invitation.invitation_repo.revoke", new=revoke),
        ):
            await service.revoke("the-token", requester_id=uuid.uuid4())

        revoke.assert_awaited_once_with(service.db, invite)


class TestRevokingAnInvitationByItsId:
    """The administrator's route, which never handles a token.

    A pending token is a bearer credential: whoever holds it joins the
    organization as the role offered to somebody else's address. Revoking from
    the members list therefore addresses the invitation by id, and these tests
    are mostly about who is refused.
    """

    @pytest.fixture
    def service(self):
        db = MagicMock()
        db.flush = AsyncMock()
        db.refresh = AsyncMock()
        return InvitationService(db)

    @pytest.mark.anyio
    async def test_an_admin_of_another_organization_is_told_it_does_not_exist(self, service):
        """Not "forbidden" - that would confirm the id names a real invitation.

        The lookup is by id alone, so the organization in the path is the only
        thing tying the row to the caller's tenant.
        """
        invite = _pending_invite(organization_id=uuid.uuid4())
        revoke = AsyncMock()

        with (
            patch(
                "app.services.invitation.invitation_repo.get_by_id",
                new=AsyncMock(return_value=invite),
            ),
            patch("app.services.invitation.invitation_repo.revoke", new=revoke),
            pytest.raises(NotFoundError),
        ):
            await service.revoke_by_id(uuid.uuid4(), invite.id, ctx=_ctx(role="member"))

        revoke.assert_not_awaited()

    @pytest.mark.anyio
    async def test_an_unknown_id_is_not_found(self, service):
        with (
            patch(
                "app.services.invitation.invitation_repo.get_by_id",
                new=AsyncMock(return_value=None),
            ),
            pytest.raises(NotFoundError),
        ):
            await service.revoke_by_id(uuid.uuid4(), uuid.uuid4(), ctx=_ctx(role="member"))

    @pytest.mark.anyio
    async def test_a_member_without_members_manage_is_refused(self, service):
        """Every member can see the organization; withdrawing an offer is not theirs."""
        organization_id = uuid.uuid4()
        invite = _pending_invite(organization_id=organization_id)
        member = MagicMock(role="member")
        revoke = AsyncMock()

        with (
            patch(
                "app.services.invitation.invitation_repo.get_by_id",
                new=AsyncMock(return_value=invite),
            ),
            patch("app.services.invitation.member_repo.get", new=AsyncMock(return_value=member)),
            patch("app.services.invitation.invitation_repo.revoke", new=revoke),
            pytest.raises(AuthorizationError),
        ):
            await service.revoke_by_id(organization_id, invite.id, ctx=_ctx(role="member"))

        revoke.assert_not_awaited()

    @pytest.mark.anyio
    async def test_an_already_accepted_invitation_cannot_be_revoked(self, service):
        """Revoking it would look like removing the member, and would not."""
        organization_id = uuid.uuid4()
        invite = _pending_invite(organization_id=organization_id)
        invite.status = "accepted"
        revoke = AsyncMock()

        with (
            patch(
                "app.services.invitation.invitation_repo.get_by_id",
                new=AsyncMock(return_value=invite),
            ),
            patch(
                "app.services.invitation.member_repo.get",
                new=AsyncMock(return_value=MagicMock(role="owner")),
            ),
            patch("app.services.invitation.invitation_repo.revoke", new=revoke),
            pytest.raises(BadRequestError) as raised,
        ):
            await service.revoke_by_id(organization_id, invite.id, ctx=_ctx(role="owner"))

        assert raised.value.details == {"status": "accepted"}
        revoke.assert_not_awaited()

    @pytest.mark.anyio
    async def test_an_admin_revokes_the_pending_invitation_in_their_own_organization(self, service):
        organization_id = uuid.uuid4()
        invite = _pending_invite(organization_id=organization_id)
        revoke = AsyncMock(return_value=invite)

        with (
            patch(
                "app.services.invitation.invitation_repo.get_by_id",
                new=AsyncMock(return_value=invite),
            ),
            patch(
                "app.services.invitation.member_repo.get",
                new=AsyncMock(return_value=MagicMock(role="admin")),
            ),
            patch("app.services.invitation.invitation_repo.revoke", new=revoke),
            patch("app.services.invitation.record_audit", new=AsyncMock()) as audit,
        ):
            revoked = await service.revoke_by_id(organization_id, invite.id, ctx=_ctx(role="admin"))

        assert revoked is invite
        revoke.assert_awaited_once_with(service.db, invite)
        assert audit.await_args.kwargs["action"] == "invitation.revoked"


def _pending_invite(*, organization_id=None, email="invitee@example.com"):
    invite = MagicMock()
    invite.id = uuid.uuid4()
    invite.organization_id = organization_id or uuid.uuid4()
    invite.email = email
    invite.status = "pending"
    return invite
