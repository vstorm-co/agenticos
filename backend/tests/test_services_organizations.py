"""Tests for OrganizationService."""

import uuid
from contextlib import ExitStack
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import ValidationError

from app.core.currency import CurrencySettings
from app.core.exceptions import (
    AlreadyExistsError,
    AuthorizationError,
    BadRequestError,
    NotFoundError,
)
from app.core.permissions import Perm
from app.db.models.deployment_settings import DeploymentSettings
from app.db.models.organization import Organization, OrganizationMember, OrgRole
from app.schemas.deployment_settings import DeploymentLimits
from app.schemas.organization import OrganizationCreate, OrganizationRead, OrganizationUpdate
from app.schemas.user import UserCreate
from app.services.deployment_settings import DeploymentSettingsService, NewAccountPlacement
from app.services.organization import OrganizationService, _org_read
from app.services.proactive import ProactiveService
from app.services.room import RoomService
from app.services.user import UserService

_SPEECH_KEY = uuid.uuid4()


def _placement(
    *, personal: bool = True, default: uuid.UUID | None = None, role: str = "member"
) -> NewAccountPlacement:
    return NewAccountPlacement(personal=personal, default_organization_id=default, role=role)


def _org_row(*, name: str) -> Organization:
    """A real ORM row, because this one goes through the response schema.

    A `MagicMock` answers every attribute, including `member_count` and `role`
    - which are not on the row at all - so the assertions below would hold
    against a response that never carried them.
    """
    return Organization(
        id=uuid.uuid4(),
        name=name,
        slug=name.lower(),
        is_personal=False,
        avatar_url=None,
        monthly_budget_usd=None,
        monetary_terms={},
        proactive_limit_usd=Decimal("1"),
        # Set explicitly: a column default is applied on flush, and this row was
        # never flushed - so an unset boolean reaches the response schema as None
        # and fails it, which is the honest failure rather than one to coerce away.
        chat_may_waive_approvals=False,
        routines_may_trust_agent=False,
        members_approve_own_accounts=True,
        ai_assistance_enabled=True,
        public_live_data=False,
        rooms_enabled=True,
        public_agenticos_attribution=True,
        proactive_enabled=False,
        proactive_days=[1, 2, 3, 4, 5],
        proactive_hour=5,
        proactive_timing="fixed",
        proactive_watches_enabled=True,
        proactive_watch_min_minutes=30,
        welcome_dm_enabled=False,
        dictation_max_seconds=300,
        max_agents_per_chat=6,
        attachment_reader="builtin",
        created_at=datetime(2026, 7, 31, tzinfo=UTC),
        updated_at=None,
    )


class TestOrganizationService:
    """Tests for OrganizationService (PostgreSQL async)."""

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

    @pytest.fixture(autouse=True)
    def _uncapped(self):
        """No deployment ceiling, which is what an installation that never set
        one has. Creating an organization reads it now, and a mocked session
        answers a `MagicMock` rather than a row."""
        with (
            patch(
                "app.services.organization.DeploymentSettingsService.limits",
                new=AsyncMock(return_value=DeploymentLimits()),
            ),
            patch(
                "app.services.currency.deployment_settings_repo.get",
                new=AsyncMock(return_value=None),
            ),
        ):
            yield

    @pytest.fixture(autouse=True)
    def global_room(self):
        """Its rows are proven in `tests/integration/test_global_room.py`."""
        with patch("app.services.organization.RoomService.join_global", new=AsyncMock()) as made:
            yield made

    @pytest.fixture(autouse=True)
    def seed_system_agents(self):
        """Seeding the system agents creates agents through the registry, which a
        mocked session cannot answer; what it writes is proven against a real
        database in `tests/integration/test_system_agents.py`."""
        with patch("app.services.system_agents.SystemAgentService.seed", new=AsyncMock()) as seed:
            yield seed

    @pytest.fixture(autouse=True)
    def seed_shipped_agents(self):
        """The Architect and AgenticOS install through the registry too; the
        install itself is `AssistantService`'s, tested in `test_assistant.py`."""
        with patch("app.services.assistant.AssistantService.seed", new=AsyncMock()) as seed:
            yield seed

    @pytest.fixture
    def service(self, mock_db):
        return OrganizationService(mock_db)

    @pytest.mark.anyio
    async def test_create_generates_slug_when_absent(self, service, mock_db):
        mock_org = MagicMock()
        mock_org.id = uuid.uuid4()
        mock_member = MagicMock()

        with (
            patch(
                "app.services.organization.organization_repo.slug_exists",
                new=AsyncMock(return_value=False),
            ),
            patch(
                "app.services.organization.organization_repo.generate_unique_slug",
                new=AsyncMock(return_value="my-org"),
            ),
            patch(
                "app.services.organization.organization_repo.create",
                new=AsyncMock(return_value=mock_org),
            ),
            patch(
                "app.services.organization.member_repo.create",
                new=AsyncMock(return_value=mock_member),
            ),
            patch("app.services.organization.skill_library.library", return_value=()),
        ):
            result = await service.create(
                OrganizationCreate(name="My Org"),
                owner_id=uuid.uuid4(),
            )

        assert result == mock_org

    @pytest.mark.anyio
    async def test_create_raises_if_slug_taken(self, service, mock_db):
        with (
            patch(
                "app.services.organization.organization_repo.slug_exists",
                new=AsyncMock(return_value=True),
            ),
            pytest.raises(AlreadyExistsError) as refused,
        ):
            await service.create(
                OrganizationCreate(name="Taken", slug="taken-slug"),
                owner_id=uuid.uuid4(),
            )

        # A slug is optional - leaving it blank derives a unique one - so the
        # refusal is only useful if it says so. "Slug already taken" left the
        # reader guessing at a field they never had to fill in.
        assert "taken-slug" in refused.value.message
        assert "leave it blank" in refused.value.message

    @pytest.mark.anyio
    async def test_create_personal_org(self, service, mock_db):
        mock_org = MagicMock()
        mock_org.id = uuid.uuid4()

        with (
            patch(
                "app.services.organization.organization_repo.generate_unique_slug",
                new=AsyncMock(return_value="alice"),
            ),
            patch(
                "app.services.organization.organization_repo.create",
                new=AsyncMock(return_value=mock_org),
            ),
            patch("app.services.organization.member_repo.create", new=AsyncMock()),
            patch("app.services.organization.skill_library.library", return_value=()),
        ):
            result = await service.create_personal_org(uuid.uuid4(), "alice@example.com")

        assert result == mock_org

    @pytest.mark.anyio
    async def test_a_new_team_org_starts_with_the_default_monthly_budget(self, service, mock_db):
        """A fresh org is not one runaway agent away from a surprise bill (#785)."""
        with (
            patch(
                "app.services.organization.organization_repo.generate_unique_slug",
                new=AsyncMock(return_value="acme"),
            ),
            patch(
                "app.services.organization.organization_repo.create",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ) as create,
            patch("app.services.organization.member_repo.create", new=AsyncMock()),
            patch("app.services.organization.skill_library.library", return_value=()),
        ):
            await service.create(OrganizationCreate(name="Acme"), owner_id=uuid.uuid4())

        assert create.await_args.kwargs["monthly_budget_usd"] == Decimal("100")

    @pytest.mark.anyio
    async def test_a_personal_org_starts_with_the_default_monthly_budget(self, service, mock_db):
        with (
            patch(
                "app.services.organization.organization_repo.generate_unique_slug",
                new=AsyncMock(return_value="alice"),
            ),
            patch(
                "app.services.organization.organization_repo.create",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ) as create,
            patch("app.services.organization.member_repo.create", new=AsyncMock()),
            patch("app.services.organization.skill_library.library", return_value=()),
        ):
            await service.create_personal_org(uuid.uuid4(), "alice@example.com")

        assert create.await_args.kwargs["monthly_budget_usd"] == Decimal("100")

    @pytest.mark.anyio
    async def test_the_default_budget_can_be_disabled(self, service, mock_db, monkeypatch):
        """`None` restores the older opt-in posture: a new org starts uncapped."""
        monkeypatch.setattr(
            "app.services.organization.settings.DEFAULT_ORG_MONTHLY_BUDGET_USD", None
        )
        with (
            patch(
                "app.services.organization.organization_repo.generate_unique_slug",
                new=AsyncMock(return_value="acme"),
            ),
            patch(
                "app.services.organization.organization_repo.create",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ) as create,
            patch("app.services.organization.member_repo.create", new=AsyncMock()),
            patch("app.services.organization.skill_library.library", return_value=()),
        ):
            await service.create(OrganizationCreate(name="Acme"), owner_id=uuid.uuid4())

        assert create.await_args.kwargs["monthly_budget_usd"] is None

    @pytest.mark.anyio
    async def test_a_new_organization_starts_with_the_bundled_skills(self, service, mock_db):
        """Seeded at creation, not installed by hand (#281).

        A spec binds a skill by row id, so a bundled skill has to be a row
        before the Builder can offer it - and the row is written as the owner,
        with organization visibility, exactly as `seed-skills` writes it.
        """
        mock_org = MagicMock()
        mock_org.id = uuid.uuid4()
        owner_id = uuid.uuid4()
        bundled = MagicMock()
        bundled.key = "code-review"

        with (
            patch(
                "app.services.organization.organization_repo.generate_unique_slug",
                new=AsyncMock(return_value="my-org"),
            ),
            patch(
                "app.services.organization.organization_repo.create",
                new=AsyncMock(return_value=mock_org),
            ),
            patch("app.services.organization.member_repo.create", new=AsyncMock()),
            patch("app.services.organization.skill_library.library", return_value=(bundled,)),
            patch("app.services.organization.SkillService") as skill_service,
        ):
            install = skill_service.return_value.install_from_library = AsyncMock()
            await service.create(OrganizationCreate(name="My Org"), owner_id=owner_id)

        install.assert_awaited_once()
        ctx, key = install.await_args.args
        assert key == "code-review"
        assert ctx.organization_id == mock_org.id
        assert ctx.user_id == owner_id

    @pytest.mark.anyio
    async def test_a_bundled_name_collision_skips_the_twin_rather_than_refusing_the_org(
        self, service, mock_db
    ):
        """Nothing validates the shipped library's own name uniqueness, and a
        packaging mistake there must not refuse every registration."""
        mock_org = MagicMock()
        mock_org.id = uuid.uuid4()
        first, twin = MagicMock(), MagicMock()
        first.key, twin.key = "refund-policy", "refund-policy-copy"

        with (
            patch(
                "app.services.organization.organization_repo.generate_unique_slug",
                new=AsyncMock(return_value="my-org"),
            ),
            patch(
                "app.services.organization.organization_repo.create",
                new=AsyncMock(return_value=mock_org),
            ),
            patch("app.services.organization.member_repo.create", new=AsyncMock()),
            patch("app.services.organization.skill_library.library", return_value=(first, twin)),
            patch("app.services.organization.SkillService") as skill_service,
        ):
            install = skill_service.return_value.install_from_library = AsyncMock(
                side_effect=[MagicMock(), AlreadyExistsError(message="taken")]
            )
            result = await service.create(OrganizationCreate(name="My Org"), owner_id=uuid.uuid4())

        assert result == mock_org
        assert install.await_count == 2

    @pytest.mark.anyio
    async def test_a_personal_organization_is_seeded_the_same_way(self, service, mock_db):
        mock_org = MagicMock()
        mock_org.id = uuid.uuid4()
        bundled = MagicMock()
        bundled.key = "refund-policy"

        with (
            patch(
                "app.services.organization.organization_repo.generate_unique_slug",
                new=AsyncMock(return_value="alice"),
            ),
            patch(
                "app.services.organization.organization_repo.create",
                new=AsyncMock(return_value=mock_org),
            ),
            patch("app.services.organization.member_repo.create", new=AsyncMock()),
            patch("app.services.organization.skill_library.library", return_value=(bundled,)),
            patch("app.services.organization.SkillService") as skill_service,
        ):
            install = skill_service.return_value.install_from_library = AsyncMock()
            await service.create_personal_org(uuid.uuid4(), "alice@example.com")

        install.assert_awaited_once()
        assert install.await_args.args[1] == "refund-policy"

    @pytest.mark.anyio
    async def test_a_new_organization_seeds_its_system_agents_as_its_owner(
        self, service, seed_system_agents, seed_shipped_agents
    ):
        mock_org = MagicMock()
        mock_org.id = uuid.uuid4()
        owner_id = uuid.uuid4()

        with (
            patch(
                "app.services.organization.organization_repo.generate_unique_slug",
                new=AsyncMock(return_value="alice"),
            ),
            patch(
                "app.services.organization.organization_repo.create",
                new=AsyncMock(return_value=mock_org),
            ),
            patch("app.services.organization.member_repo.create", new=AsyncMock()),
            patch("app.services.organization.skill_library.library", return_value=()),
        ):
            await service.create_personal_org(owner_id, "alice@example.com")

        seed_system_agents.assert_awaited_once_with(organization_id=mock_org.id, owner_id=owner_id)
        seed_shipped_agents.assert_awaited_once_with(mock_org.id)

    @pytest.mark.anyio
    async def test_delete_blocks_personal_org(self, service, mock_db):
        mock_org = MagicMock()
        mock_org.is_personal = True
        mock_membership = MagicMock()
        mock_membership.role = "owner"

        with (
            patch.object(
                service, "get_for_user", new=AsyncMock(return_value=(mock_org, mock_membership))
            ),
            pytest.raises(BadRequestError),
        ):
            await service.delete(uuid.uuid4(), uuid.uuid4())

    @pytest.mark.anyio
    async def test_delete_blocks_non_owner(self, service, mock_db):
        mock_org = MagicMock()
        mock_org.is_personal = False
        mock_membership = MagicMock()
        mock_membership.role = "admin"

        with (
            patch.object(
                service, "get_for_user", new=AsyncMock(return_value=(mock_org, mock_membership))
            ),
            pytest.raises(AuthorizationError),
        ):
            await service.delete(uuid.uuid4(), uuid.uuid4())

    @pytest.mark.anyio
    async def test_delete_succeeds_for_owner(self, service, mock_db):
        mock_org = _org_row(name="Acme")
        mock_membership = MagicMock()
        mock_membership.role = "owner"

        with (
            patch.object(
                service, "get_for_user", new=AsyncMock(return_value=(mock_org, mock_membership))
            ),
            patch(
                "app.services.organization.organization_repo.get_by_id_for_update",
                new=AsyncMock(),
            ),
            patch(
                "app.services.organization.knowledge_base_repo.list_org_scoped",
                new=AsyncMock(return_value=[]),
            ),
            patch(
                "app.repositories.telephony.organization_has_unfinished_calls",
                new=AsyncMock(return_value=False),
            ),
            patch("app.services.organization.organization_repo.delete", new=AsyncMock()),
            patch(
                "app.services.subscription_accounts.member_repo.list_user_ids",
                AsyncMock(return_value=[]),
            ),
            patch(
                "app.services.sandbox_workspace.SandboxWorkspaceService.purge_personal_coding",
                new=AsyncMock(return_value=0),
            ) as purge_coding,
            patch(
                "app.worker.tasks.teardown_tasks.queue_external_state_cleanup", new=AsyncMock()
            ) as cleanup,
        ):
            await service.delete(uuid.uuid4(), uuid.uuid4())

        purge_coding.assert_awaited_once_with(organization_id=mock_org.id)
        cleanup.assert_awaited_once()
        assert cleanup.await_args.kwargs["organization_id"] == mock_org.id

    @pytest.mark.anyio
    async def test_update_requires_admin_or_owner(self, service, mock_db):
        mock_org = MagicMock()
        mock_membership = MagicMock()
        mock_membership.role = "member"

        with (
            patch.object(
                service, "get_for_user", new=AsyncMock(return_value=(mock_org, mock_membership))
            ),
            pytest.raises(AuthorizationError),
        ):
            await service.update(
                uuid.uuid4(), OrganizationUpdate(name="New"), requester_id=uuid.uuid4()
            )

    @pytest.mark.anyio
    @pytest.mark.parametrize("role", ["owner", "admin"])
    async def test_an_owner_or_admin_switches_public_data_and_it_is_audited(
        self, service, mock_db, role
    ):
        org = _org_row(name="Acme")
        requester = uuid.uuid4()

        with (
            patch.object(
                service, "get_for_user", new=AsyncMock(return_value=(org, MagicMock(role=role)))
            ),
            patch("app.services.organization.organization_repo.update", new=AsyncMock()),
            patch("app.services.organization.record_audit", new=AsyncMock()) as audit,
        ):
            await service.update(
                org.id, OrganizationUpdate(public_live_data=True), requester_id=requester
            )
            assert org.public_live_data is True
            audit.assert_awaited_once()
            assert audit.await_args.kwargs["action"] == "organization.public_live_data_changed"
            assert audit.await_args.kwargs["details"] == {"from": False, "to": True}
            assert audit.await_args.kwargs["actor_user_id"] == requester

            # Naming the value it already has changes, and records, nothing.
            await service.update(
                org.id, OrganizationUpdate(public_live_data=True), requester_id=requester
            )
            assert audit.await_count == 1

    @pytest.mark.anyio
    @pytest.mark.parametrize("role", ["owner", "admin"])
    async def test_an_owner_or_admin_switches_rooms_and_it_is_audited(self, service, mock_db, role):
        org = _org_row(name="Acme")
        requester = uuid.uuid4()

        async def set_rooms(_db, row, *, enabled):
            row.rooms_enabled = enabled
            return row

        with (
            patch.object(
                service, "get_for_user", new=AsyncMock(return_value=(org, MagicMock(role=role)))
            ),
            patch("app.services.organization.organization_repo.update", new=AsyncMock()),
            patch(
                "app.services.organization.organization_repo.set_rooms_enabled",
                new=AsyncMock(side_effect=set_rooms),
            ),
            patch("app.services.organization.record_audit", new=AsyncMock()) as audit,
        ):
            await service.update(
                org.id, OrganizationUpdate(rooms_enabled=False), requester_id=requester
            )
            assert org.rooms_enabled is False
            audit.assert_awaited_once()
            assert audit.await_args.kwargs["action"] == "organization.rooms_changed"
            assert audit.await_args.kwargs["details"] == {"from": True, "to": False}
            assert audit.await_args.kwargs["actor_user_id"] == requester

            # Naming the value it already has changes, and records, nothing.
            await service.update(
                org.id, OrganizationUpdate(rooms_enabled=False), requester_id=requester
            )
            assert audit.await_count == 1

    @pytest.mark.security
    @pytest.mark.anyio
    @pytest.mark.parametrize("role", ["member", "builder", "operator", "viewer"])
    async def test_nobody_else_switches_public_data(self, service, mock_db, role):
        org = _org_row(name="Acme")

        with (
            patch.object(
                service, "get_for_user", new=AsyncMock(return_value=(org, MagicMock(role=role)))
            ),
            patch("app.services.organization.record_audit", new=AsyncMock()) as audit,
            pytest.raises(AuthorizationError),
        ):
            await service.update(
                org.id, OrganizationUpdate(public_live_data=True), requester_id=uuid.uuid4()
            )

        assert org.public_live_data is False
        audit.assert_not_awaited()

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_nobody_impersonating_an_owner_switches_it(self, service, mock_db):
        from app.core.audit import set_impersonator

        org = _org_row(name="Acme")
        set_impersonator(uuid.uuid4())
        try:
            with (
                patch.object(
                    service,
                    "get_for_user",
                    new=AsyncMock(return_value=(org, MagicMock(role="owner"))),
                ),
                pytest.raises(AuthorizationError),
            ):
                await service.update(
                    org.id, OrganizationUpdate(public_live_data=True), requester_id=uuid.uuid4()
                )
        finally:
            set_impersonator(None)

        assert org.public_live_data is False

    @pytest.mark.anyio
    @pytest.mark.parametrize("role", ["owner", "admin", "operator"])
    async def test_whoever_decides_approvals_lets_routines_trust_their_agent_and_it_is_audited(
        self, service, mock_db, role
    ):
        org = _org_row(name="Acme")
        requester = uuid.uuid4()

        with (
            patch.object(
                service, "get_for_user", new=AsyncMock(return_value=(org, MagicMock(role=role)))
            ),
            patch("app.services.organization.organization_repo.update", new=AsyncMock()),
            patch("app.services.organization.record_audit", new=AsyncMock()) as audit,
        ):
            await service.update(
                org.id, OrganizationUpdate(routines_may_trust_agent=True), requester_id=requester
            )
            assert org.routines_may_trust_agent is True
            audit.assert_awaited_once()
            assert audit.await_args.kwargs["action"] == "organization.routine_trust_changed"
            assert audit.await_args.kwargs["details"] == {"from": False, "to": True}
            assert audit.await_args.kwargs["actor_user_id"] == requester

            # Naming the value it already has changes, and records, nothing.
            await service.update(
                org.id, OrganizationUpdate(routines_may_trust_agent=True), requester_id=requester
            )
            assert audit.await_count == 1
        assert _org_read(org, member_count=1, role=role).routines_may_trust_agent is True

    @pytest.mark.security
    @pytest.mark.anyio
    @pytest.mark.parametrize("role", ["member", "builder", "viewer"])
    async def test_nobody_without_approvals_decide_lets_routines_trust_their_agent(
        self, service, mock_db, role
    ):
        org = _org_row(name="Acme")

        with (
            patch.object(
                service, "get_for_user", new=AsyncMock(return_value=(org, MagicMock(role=role)))
            ),
            patch("app.services.organization.record_audit", new=AsyncMock()) as audit,
            pytest.raises(AuthorizationError, match="approvals:decide"),
        ):
            await service.update(
                org.id, OrganizationUpdate(routines_may_trust_agent=True), requester_id=uuid.uuid4()
            )

        assert org.routines_may_trust_agent is False
        audit.assert_not_awaited()

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_turning_own_account_approvals_off_reserves_what_waits_and_is_audited(
        self, service, mock_db
    ):
        org = _org_row(name="Acme")
        reserve = AsyncMock()
        with (
            patch.object(
                service, "get_for_user", new=AsyncMock(return_value=(org, MagicMock(role="admin")))
            ),
            patch("app.services.organization.organization_repo.update", new=AsyncMock()),
            patch(
                "app.services.organization.agent_run_repo.reserve_own_account_approvals",
                new=reserve,
            ),
            patch("app.services.organization.record_audit", new=AsyncMock()) as audit,
        ):
            for allowed in (False, False, True):
                await service.update(
                    org.id,
                    OrganizationUpdate(members_approve_own_accounts=allowed),
                    requester_id=uuid.uuid4(),
                )

        # The repeated value changes nothing, and turning it on hands nothing over.
        reserve.assert_awaited_once_with(mock_db, organization_id=org.id)
        assert [call.kwargs["details"] for call in audit.await_args_list] == [
            {"from": True, "to": False},
            {"from": False, "to": True},
        ]
        assert {call.kwargs["action"] for call in audit.await_args_list} == {
            "organization.own_account_approvals_changed"
        }

    @pytest.mark.security
    @pytest.mark.anyio
    @pytest.mark.parametrize("role", ["member", "builder", "viewer"])
    async def test_nobody_without_approvals_decide_changes_own_account_approvals(
        self, service, mock_db, role
    ):
        org = _org_row(name="Acme")
        with (
            patch.object(
                service, "get_for_user", new=AsyncMock(return_value=(org, MagicMock(role=role)))
            ),
            pytest.raises(AuthorizationError, match="approvals:decide"),
        ):
            await service.update(
                org.id,
                OrganizationUpdate(members_approve_own_accounts=False),
                requester_id=uuid.uuid4(),
            )
        assert org.members_approve_own_accounts is True

    def test_a_new_organization_lets_routines_trust_their_agent(self):
        assert OrganizationUpdate().routines_may_trust_agent is None
        assert "routines_may_trust_agent" not in OrganizationUpdate().model_fields_set
        assert Organization.__table__.c.routines_may_trust_agent.server_default.arg == "true"
        assert Organization.__table__.c.routines_may_trust_agent.default.arg is True

    @pytest.mark.anyio
    async def test_saving_the_switch_it_already_has_passes_under_impersonation(
        self, service, mock_db
    ):
        from app.core.audit import set_impersonator

        org = _org_row(name="Acme")
        set_impersonator(uuid.uuid4())
        try:
            with patch.object(
                service,
                "get_for_user",
                new=AsyncMock(return_value=(org, MagicMock(role="owner"))),
            ):
                await service.update(
                    org.id, OrganizationUpdate(public_live_data=False), requester_id=uuid.uuid4()
                )
        finally:
            set_impersonator(None)

        assert org.public_live_data is False

    @pytest.mark.security
    @pytest.mark.anyio
    @pytest.mark.parametrize("role", ["member", "builder", "operator", "viewer"])
    async def test_setting_the_monthly_cap_needs_the_budgets_manage_permission(
        self, service, mock_db, role
    ):
        """The spending ceiling is gated on `budgets:manage`, held by Owner and Admin.

        A role that cannot configure the organization must not be able to
        raise what it may spend.
        """
        membership = MagicMock(role=role)

        with (
            patch.object(
                service, "get_for_user", new=AsyncMock(return_value=(MagicMock(), membership))
            ),
            patch(
                "app.services.organization.organization_repo.set_monthly_budget", new=AsyncMock()
            ) as write,
            pytest.raises(AuthorizationError),
        ):
            await service.update(
                uuid.uuid4(),
                OrganizationUpdate(monthly_budget_usd=Decimal("500")),
                requester_id=uuid.uuid4(),
            )

        write.assert_not_awaited()

    @pytest.mark.security
    @pytest.mark.anyio
    @pytest.mark.parametrize("role", ["member", "builder", "operator", "viewer"])
    async def test_the_proactivity_limit_needs_the_budgets_manage_permission(
        self, service, mock_db, role
    ):
        """#2301: what background work may spend per person is a spending limit too."""
        with (
            patch.object(
                service,
                "get_for_user",
                new=AsyncMock(return_value=(MagicMock(), MagicMock(role=role))),
            ),
            patch(
                "app.services.organization.organization_repo.set_proactive_limit", new=AsyncMock()
            ) as write,
            pytest.raises(AuthorizationError),
        ):
            await service.update(
                uuid.uuid4(),
                OrganizationUpdate(proactive_limit_usd=Decimal("2")),
                requester_id=uuid.uuid4(),
            )

        write.assert_not_awaited()

    @pytest.mark.anyio
    async def test_an_owner_sets_the_proactivity_limit_and_zero_switches_it_off(
        self, service, mock_db
    ):
        org = MagicMock()
        with (
            patch.object(
                service, "get_for_user", new=AsyncMock(return_value=(org, MagicMock(role="owner")))
            ),
            patch(
                "app.services.organization.organization_repo.set_proactive_limit",
                new=AsyncMock(return_value=org),
            ) as write,
            patch("app.services.organization.organization_repo.update", new=AsyncMock()),
        ):
            await service.update(
                uuid.uuid4(),
                OrganizationUpdate(proactive_limit_usd=Decimal("0")),
                requester_id=uuid.uuid4(),
            )

        assert write.await_args.kwargs == {"limit_usd": Decimal("0")}

    def test_a_negative_proactivity_limit_is_refused(self):
        with pytest.raises(ValidationError):
            OrganizationUpdate(proactive_limit_usd=Decimal("-1"))

    @pytest.mark.parametrize(
        "fields",
        [
            {"proactive_days": []},
            {"proactive_days": [0]},
            {"proactive_days": [8]},
            {"proactive_hour": 24},
            {"proactive_timing": "whenever"},
            {"welcome_dm_text": "x" * 1001},
        ],
    )
    def test_a_schedule_or_greeting_that_cannot_be_kept_is_refused(self, fields):
        with pytest.raises(ValidationError):
            OrganizationUpdate.model_validate(fields)

    def test_the_days_are_kept_once_each_in_order(self):
        assert OrganizationUpdate(proactive_days=[5, 1, 5]).proactive_days == [1, 5]

    @staticmethod
    def _stored(**overrides):
        values = {
            "id": uuid.uuid4(),
            "proactive_enabled": False,
            "proactive_model_profile_id": None,
            "proactive_days": [1, 2, 3, 4, 5],
            "proactive_hour": 5,
            "proactive_timing": "fixed",
            "welcome_dm_enabled": False,
            "welcome_dm_text": None,
            "proactive_watches_enabled": False,
            "proactive_watch_min_minutes": 60,
        }
        values.update(overrides)
        return MagicMock(**values)

    async def _update(self, service, org, data, *, profile=None, role="owner"):
        with (
            patch.object(
                service, "get_for_user", new=AsyncMock(return_value=(org, MagicMock(role=role)))
            ),
            patch(
                "app.services.organization.credential_repo.get_profile",
                new=AsyncMock(return_value=profile),
            ),
            patch(
                "app.services.organization.organization_repo.set_proactivity",
                new=AsyncMock(return_value=org),
            ) as proactivity,
            patch(
                "app.services.organization.organization_repo.set_welcome_dm",
                new=AsyncMock(return_value=org),
            ) as welcome,
            patch(
                "app.services.organization.organization_repo.set_watch_policy",
                new=AsyncMock(return_value=org),
            ) as watch_policy,
            patch("app.services.organization.organization_repo.update", new=AsyncMock()),
        ):
            await service.update(uuid.uuid4(), data, requester_id=uuid.uuid4())
        self.watch_policy = watch_policy
        return proactivity, welcome

    @pytest.mark.anyio
    async def test_monitoring_needs_no_nightly_suggestions_model(self, service, mock_db):
        proactivity, _ = await self._update(
            service, self._stored(), OrganizationUpdate(proactive_watches_enabled=True)
        )
        assert proactivity.await_args.kwargs["enabled"] is False
        assert proactivity.await_args.kwargs["model_profile_id"] is None
        assert self.watch_policy.await_args.kwargs["enabled"] is True

    @pytest.mark.anyio
    async def test_watches_on_with_a_floor_and_the_look_untouched(self, service, mock_db):
        org = self._stored(proactive_model_profile_id=uuid.uuid4())
        proactivity, _ = await self._update(
            service,
            org,
            OrganizationUpdate(proactive_watches_enabled=True, proactive_watch_min_minutes=30),
            profile=MagicMock(provider="openai", model="gpt-4.1", base_url=None),
        )

        assert proactivity.await_args.kwargs["enabled"] is False
        assert self.watch_policy.await_args.kwargs == {"enabled": True, "min_minutes": 30}

    @pytest.mark.anyio
    async def test_leaving_the_switch_out_keeps_it(self, service, mock_db):
        org = self._stored(proactive_watches_enabled=True, proactive_model_profile_id=uuid.uuid4())
        await self._update(
            service,
            org,
            OrganizationUpdate(proactive_watch_min_minutes=120),
            profile=MagicMock(provider="openai", model="gpt-4.1", base_url=None),
        )
        assert self.watch_policy.await_args.kwargs == {"enabled": True, "min_minutes": 120}

    @pytest.mark.anyio
    async def test_proactivity_is_on_without_a_model_until_somebody_chooses_one(
        self, service, mock_db
    ):
        """On in a new organization before anyone chose a model (#3959): nothing that
        calls a model runs until one is chosen, so on and model-less is allowed."""
        proactivity, _ = await self._update(
            service, self._stored(), OrganizationUpdate(proactive_enabled=True)
        )

        assert proactivity.await_args.kwargs["enabled"] is True
        assert proactivity.await_args.kwargs["model_profile_id"] is None

    @pytest.mark.anyio
    async def test_the_model_it_runs_on_may_be_cleared_while_it_is_on(self, service, mock_db):
        org = self._stored(proactive_enabled=True, proactive_model_profile_id=uuid.uuid4())

        proactivity, _ = await self._update(
            service, org, OrganizationUpdate(proactive_model_profile_id=None)
        )

        assert proactivity.await_args.kwargs["model_profile_id"] is None

    def test_a_new_organization_starts_with_proactivity_and_watches_on(self):
        for column in ("proactive_enabled", "proactive_watches_enabled"):
            assert Organization.__table__.c[column].server_default.arg.text == "true"
            assert Organization.__table__.c[column].default.arg is True

    @pytest.mark.anyio
    async def test_a_model_from_another_organization_is_refused(self, service, mock_db):
        with pytest.raises(BadRequestError) as refused:
            await self._update(
                service,
                self._stored(),
                OrganizationUpdate(proactive_enabled=True, proactive_model_profile_id=uuid.uuid4()),
                profile=None,
            )

        assert refused.value.details["fields"][0]["field"] == "proactive_model_profile_id"

    @pytest.mark.anyio
    @pytest.mark.parametrize("setting", ["proactive_enabled", "proactive_watches_enabled"])
    async def test_proactivity_refuses_a_non_chat_model(self, service, setting):
        model = uuid.uuid4()
        profile = MagicMock(
            provider="openai", model="gpt-4o-mini-tts", base_url=None, label="Voice"
        )
        with pytest.raises(BadRequestError, match="not a chat model") as refusal:
            await self._update(
                service,
                self._stored(),
                OrganizationUpdate.model_validate(
                    {setting: True, "proactive_model_profile_id": model}
                ),
                profile=profile,
            )
        assert refusal.value.details["fields"][0]["field"] == "proactive_model_profile_id"

    @pytest.mark.anyio
    @pytest.mark.parametrize("enabling", [False, True])
    async def test_a_non_chat_profile_is_refused_even_without_a_switch_or_model_change(
        self, service, enabling: bool
    ):
        model = uuid.uuid4()
        org = self._stored(proactive_model_profile_id=model if enabling else None)
        data = (
            OrganizationUpdate(proactive_enabled=True)
            if enabling
            else OrganizationUpdate(proactive_model_profile_id=model)
        )
        with pytest.raises(BadRequestError, match="not a chat model"):
            await self._update(
                service,
                org,
                data,
                profile=MagicMock(
                    provider="openai", model="gpt-4o-mini-tts", base_url=None, label="Voice"
                ),
            )

    @pytest.mark.anyio
    async def test_incompatible_proactivity_can_still_be_turned_off(self, service):
        model = uuid.uuid4()
        org = self._stored(proactive_enabled=True, proactive_model_profile_id=model)
        changed, _ = await self._update(
            service,
            org,
            OrganizationUpdate(proactive_enabled=False, proactive_model_profile_id=model),
            profile=MagicMock(
                provider="openai", model="gpt-4o-mini-tts", base_url=None, label="Voice"
            ),
        )
        assert changed.await_args.kwargs["enabled"] is False

    @pytest.mark.anyio
    async def test_turned_on_with_its_model_and_its_schedule_and_the_rest_kept(
        self, service, mock_db
    ):
        model = uuid.uuid4()
        proactivity, welcome = await self._update(
            service,
            self._stored(),
            OrganizationUpdate(
                proactive_enabled=True,
                proactive_model_profile_id=model,
                proactive_timing="before_work",
            ),
            profile=MagicMock(),
        )

        assert proactivity.await_args.kwargs == {
            "enabled": True,
            "model_profile_id": model,
            "days": [1, 2, 3, 4, 5],
            "hour": 5,
            "timing": "before_work",
        }
        welcome.assert_not_awaited()

    @pytest.mark.anyio
    async def test_a_new_hour_alone_keeps_it_as_it_was(self, service, mock_db):
        model = uuid.uuid4()
        org = self._stored(proactive_enabled=True, proactive_model_profile_id=model)
        proactivity, _ = await self._update(
            service,
            org,
            OrganizationUpdate(proactive_hour=7, proactive_days=[1]),
            profile=MagicMock(provider="openai", model="gpt-4.1", base_url=None),
        )

        assert proactivity.await_args.kwargs == {
            "enabled": True,
            "model_profile_id": model,
            "days": [1],
            "hour": 7,
            "timing": "fixed",
        }

    @pytest.mark.security
    @pytest.mark.anyio
    @pytest.mark.parametrize("role", ["member", "builder", "operator", "viewer"])
    async def test_turning_proactivity_on_needs_the_budgets_manage_permission(
        self, service, mock_db, role
    ):
        with pytest.raises(AuthorizationError):
            await self._update(
                service, self._stored(), OrganizationUpdate(proactive_enabled=True), role=role
            )

    @pytest.mark.anyio
    async def test_the_greeting_is_switched_and_worded_and_a_blank_one_is_the_built_in(
        self, service, mock_db
    ):
        _, welcome = await self._update(
            service,
            self._stored(),
            OrganizationUpdate(welcome_dm_enabled=True, welcome_dm_text="  Hi from {bot}  "),
        )
        assert welcome.await_args.kwargs == {"enabled": True, "text": "Hi from {bot}"}

        _, welcome = await self._update(
            service,
            self._stored(welcome_dm_enabled=True, welcome_dm_text="Old"),
            OrganizationUpdate(welcome_dm_text="   "),
        )
        assert welcome.await_args.kwargs == {"enabled": True, "text": None}

        _, welcome = await self._update(
            service,
            self._stored(welcome_dm_text="Kept"),
            OrganizationUpdate(welcome_dm_enabled=False),
        )
        assert welcome.await_args.kwargs == {"enabled": False, "text": "Kept"}

    @pytest.mark.anyio
    async def test_how_many_agents_one_chat_holds_is_set_for_the_organization(
        self, service, mock_db
    ):
        org = self._stored()
        with patch(
            "app.services.organization.organization_repo.set_max_agents_per_chat",
            new=AsyncMock(return_value=org),
        ) as cap:
            await self._update(service, org, OrganizationUpdate(max_agents_per_chat=3))

        assert cap.await_args.kwargs == {"limit": 3}

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_the_agents_per_chat_needs_the_organization_settings_permission(
        self, service, mock_db
    ):
        with pytest.raises(AuthorizationError):
            await self._update(
                service, self._stored(), OrganizationUpdate(max_agents_per_chat=3), role="member"
            )

    @pytest.mark.parametrize("limit", [0, 21])
    def test_the_agents_per_chat_stays_within_its_bounds(self, limit):
        with pytest.raises(ValidationError):
            OrganizationUpdate(max_agents_per_chat=limit)

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_the_greeting_needs_the_organization_settings_permission(self, service, mock_db):
        with pytest.raises(AuthorizationError):
            await self._update(
                service, self._stored(), OrganizationUpdate(welcome_dm_enabled=True), role="member"
            )

    @pytest.mark.anyio
    async def test_the_cap_and_the_metadata_are_separate_entitlements(
        self, service, mock_db, monkeypatch
    ):
        """`budgets:manage` moves the ceiling; `org:settings` renames. Not each other.

        The built-in Owner and Admin hold both, so only a synthetic role can
        prove the check reads the right permission for the right field - which
        is what makes the `budgets:manage` row in the catalog mean something.
        """
        from app.core.permissions import ROLE_PERMS, Perm, Scope

        monkeypatch.setitem(ROLE_PERMS, "test:budgets-only", {Perm.BUDGETS_MANAGE: Scope.ALL})
        membership = MagicMock(role="test:budgets-only")
        org = MagicMock()

        with (
            patch.object(service, "get_for_user", new=AsyncMock(return_value=(org, membership))),
            patch(
                "app.services.organization.organization_repo.set_monthly_budget",
                new=AsyncMock(return_value=org),
            ) as write,
            patch("app.services.organization.organization_repo.update", new=AsyncMock()),
        ):
            await service.update(
                uuid.uuid4(),
                OrganizationUpdate(monthly_budget_usd=Decimal("500")),
                requester_id=uuid.uuid4(),
            )
        write.assert_awaited_once()

        with (
            patch.object(service, "get_for_user", new=AsyncMock(return_value=(org, membership))),
            pytest.raises(AuthorizationError),
        ):
            await service.update(
                uuid.uuid4(), OrganizationUpdate(name="Renamed"), requester_id=uuid.uuid4()
            )

    @pytest.mark.anyio
    async def test_an_update_that_does_not_name_the_cap_leaves_it_alone(self, service, mock_db):
        """Renaming an organization must not uncap it.

        `None` is a legal value for this field - it is how the ceiling is
        removed - so a service keying on the value rather than on whether the
        client named it would lift the limit on every rename.
        """
        membership = MagicMock(role="owner")

        with (
            patch.object(
                service, "get_for_user", new=AsyncMock(return_value=(MagicMock(), membership))
            ),
            patch(
                "app.services.organization.organization_repo.set_monthly_budget", new=AsyncMock()
            ) as write,
            patch("app.services.organization.organization_repo.update", new=AsyncMock()),
        ):
            await service.update(
                uuid.uuid4(), OrganizationUpdate(name="Renamed"), requester_id=uuid.uuid4()
            )

        write.assert_not_awaited()

    @pytest.mark.anyio
    @pytest.mark.parametrize("limit", [Decimal("500"), None])
    async def test_naming_the_cap_writes_exactly_what_was_named(self, service, mock_db, limit):
        """Including an explicit `null`, which is how the ceiling is lifted."""
        membership = MagicMock(role="owner")
        org = MagicMock()

        with (
            patch.object(service, "get_for_user", new=AsyncMock(return_value=(org, membership))),
            patch(
                "app.services.organization.organization_repo.set_monthly_budget",
                new=AsyncMock(return_value=org),
            ) as write,
            patch("app.services.organization.organization_repo.update", new=AsyncMock()),
        ):
            await service.update(
                uuid.uuid4(),
                OrganizationUpdate.model_validate({"monthly_budget_usd": limit}),
                requester_id=uuid.uuid4(),
            )

        assert write.await_args.kwargs["limit_usd"] == limit

    @pytest.mark.anyio
    @pytest.mark.parametrize("slot", [5, None])
    async def test_naming_the_colour_writes_exactly_what_was_named(self, service, mock_db, slot):
        """Including an explicit `null`, which is how the colour resets to auto."""
        membership = MagicMock(role="owner")
        org = MagicMock()

        with (
            patch.object(service, "get_for_user", new=AsyncMock(return_value=(org, membership))),
            patch(
                "app.services.organization.organization_repo.set_avatar_color",
                new=AsyncMock(return_value=org),
            ) as write,
            patch("app.services.organization.organization_repo.update", new=AsyncMock()),
        ):
            await service.update(
                uuid.uuid4(),
                OrganizationUpdate.model_validate({"avatar_color": slot}),
                requester_id=uuid.uuid4(),
            )

        assert write.await_args.kwargs["color"] == slot

    @pytest.mark.anyio
    async def test_an_update_that_does_not_name_the_colour_leaves_it_alone(self, service, mock_db):
        """A rename must not reset the colour to auto, so the write only fires when
        the client named the field - `null` is a value here, not an absence."""
        membership = MagicMock(role="owner")

        with (
            patch.object(
                service, "get_for_user", new=AsyncMock(return_value=(MagicMock(), membership))
            ),
            patch(
                "app.services.organization.organization_repo.set_avatar_color", new=AsyncMock()
            ) as write,
            patch("app.services.organization.organization_repo.update", new=AsyncMock()),
        ):
            await service.update(
                uuid.uuid4(), OrganizationUpdate(name="Renamed"), requester_id=uuid.uuid4()
            )

        write.assert_not_awaited()

    @pytest.mark.anyio
    async def test_choosing_a_colour_is_metadata_and_needs_org_settings(self, service, mock_db):
        """A colour is org metadata, so a plain member cannot set it."""
        membership = MagicMock(role="member")

        with (
            patch.object(
                service, "get_for_user", new=AsyncMock(return_value=(MagicMock(), membership))
            ),
            pytest.raises(AuthorizationError),
        ):
            await service.update(
                uuid.uuid4(),
                OrganizationUpdate.model_validate({"avatar_color": 5}),
                requester_id=uuid.uuid4(),
            )

    @pytest.mark.anyio
    async def test_a_cap_of_zero_is_refused_before_it_reaches_the_database(self):
        """Zero is an organization whose agents can never answer.

        The column refuses it too; refusing it here is what turns a 500 into a
        422 that names the field.
        """
        with pytest.raises(ValidationError):
            OrganizationUpdate(monthly_budget_usd=Decimal("0"))

    @pytest.mark.anyio
    async def test_get_for_user_raises_if_not_member(self, service, mock_db):
        with (
            patch("app.services.organization.member_repo.get", new=AsyncMock(return_value=None)),
            pytest.raises(NotFoundError),
        ):
            await service.get_for_user(uuid.uuid4(), uuid.uuid4())

    @staticmethod
    def _speech_org(**fields: object) -> MagicMock:
        org = MagicMock()
        org.speech_to_text_provider = fields.get("provider")
        org.speech_to_text_model = fields.get("model")
        org.speech_to_text_secret_id = fields.get("secret_id")
        org.speech_to_text_service_id = fields.get("service_id")
        org.speech_to_text_language = fields.get("language")
        org.dictation_max_seconds = fields.get("max_seconds", 300)
        return org

    @pytest.fixture
    def key_check(self) -> Any:
        """The vault check on a named key, passing unless a test says otherwise."""
        with patch(
            "app.services.organization.SpeechToTextSettingsService.key_problem",
            new=AsyncMock(return_value=None),
        ) as checked:
            yield checked

    @staticmethod
    def _as_owner(org: MagicMock) -> AsyncMock:
        return AsyncMock(return_value=(org, MagicMock(role=OrgRole.OWNER.value)))

    @pytest.mark.anyio
    async def test_a_pair_the_catalog_does_not_offer_is_refused_on_the_model(self, service):
        with (
            patch.object(service, "get_for_user", new=self._as_owner(self._speech_org())),
            pytest.raises(BadRequestError) as raised,
        ):
            await service.update(
                uuid.uuid4(),
                OrganizationUpdate(speech_to_text_provider="openai", speech_to_text_model="nope"),
                requester_id=uuid.uuid4(),
            )
        assert raised.value.details["fields"][0]["field"] == "speech_to_text_model"

    @pytest.mark.anyio
    async def test_a_provider_without_a_model_is_refused(self, service):
        """Both or neither, as the column constraint says - refused here as a
        field rather than as a 500 from the database, and on the provider, the
        field the request sent."""
        with (
            patch.object(service, "get_for_user", new=self._as_owner(self._speech_org())),
            pytest.raises(BadRequestError) as raised,
        ):
            await service.update(
                uuid.uuid4(),
                OrganizationUpdate(speech_to_text_provider="openai"),
                requester_id=uuid.uuid4(),
            )
        assert raised.value.details["fields"][0]["field"] == "speech_to_text_provider"

    @pytest.mark.anyio
    async def test_clearing_the_pair_is_allowed(self, service):
        """Agents with their own pair keep dictating on it; the rest dictate in the browser."""
        org = self._speech_org(provider="openai", model="whisper-1")
        with (
            patch.object(service, "get_for_user", new=self._as_owner(org)),
            patch(
                "app.services.organization.organization_repo.set_speech_settings",
                new=AsyncMock(return_value=org),
            ) as written,
        ):
            await service.update(
                uuid.uuid4(),
                OrganizationUpdate(speech_to_text_provider=None, speech_to_text_model=None),
                requester_id=uuid.uuid4(),
            )
        assert written.await_args.kwargs["model"] is None

    @pytest.mark.anyio
    async def test_an_unknown_language_is_refused(self, service):
        with (
            patch.object(service, "get_for_user", new=self._as_owner(self._speech_org())),
            pytest.raises(BadRequestError) as raised,
        ):
            await service.update(
                uuid.uuid4(),
                OrganizationUpdate(speech_to_text_language="xx"),
                requester_id=uuid.uuid4(),
            )
        assert raised.value.details["fields"][0]["field"] == "speech_to_text_language"

    @pytest.mark.anyio
    async def test_a_valid_setup_writes_every_speech_setting(self, service, key_check):
        """The fields the request left out keep their stored values - here the
        language - and the ones it named replace them. The key is checked as
        the platform spends it: for everybody, so with no member's view."""
        org = self._speech_org(language="de")
        with (
            patch.object(service, "get_for_user", new=self._as_owner(org)),
            patch(
                "app.services.organization.organization_repo.set_speech_settings",
                new=AsyncMock(return_value=org),
            ) as write,
            patch(
                "app.services.organization.organization_repo.update",
                new=AsyncMock(return_value=org),
            ),
        ):
            await service.update(
                uuid.uuid4(),
                OrganizationUpdate(
                    speech_to_text_provider="openai",
                    speech_to_text_model="gpt-4o-transcribe",
                    speech_to_text_secret_id=_SPEECH_KEY,
                    dictation_max_seconds=120,
                ),
                requester_id=uuid.uuid4(),
            )
        assert write.await_args.kwargs == {
            "provider": "openai",
            "model": "gpt-4o-transcribe",
            "secret_id": _SPEECH_KEY,
            "service_id": None,
            "language": "de",
            "max_seconds": 120,
        }
        assert key_check.await_args.args == (_SPEECH_KEY,)
        assert key_check.await_args.kwargs["provider"] == "openai"
        assert key_check.await_args.kwargs["ctx"] is None

    @pytest.mark.anyio
    async def test_a_pair_named_without_a_key_is_asked_for_one(self, service):
        with (
            patch.object(service, "get_for_user", new=self._as_owner(self._speech_org())),
            pytest.raises(BadRequestError) as raised,
        ):
            await service.update(
                uuid.uuid4(),
                OrganizationUpdate(
                    speech_to_text_provider="openai", speech_to_text_model="whisper-1"
                ),
                requester_id=uuid.uuid4(),
            )
        assert raised.value.details["fields"][0]["field"] == "speech_to_text_model"
        assert "Choose a key" in raised.value.message

    @pytest.mark.anyio
    async def test_a_key_the_vault_check_refuses_is_refused_on_the_key(self, service, key_check):
        """A private key, another organization's, another kind or another
        provider's - whichever, the refusal marks the key field."""
        key_check.return_value = "'Mine' is not visible to the whole organization"
        org = self._speech_org(provider="openai", model="whisper-1", secret_id=_SPEECH_KEY)
        with (
            patch.object(service, "get_for_user", new=self._as_owner(org)),
            pytest.raises(BadRequestError) as raised,
        ):
            await service.update(
                uuid.uuid4(),
                OrganizationUpdate(speech_to_text_secret_id=uuid.uuid4()),
                requester_id=uuid.uuid4(),
            )
        assert raised.value.details["fields"][0] == {
            "field": "speech_to_text_secret_id",
            "message": "'Mine' is not visible to the whole organization",
        }

    @pytest.mark.anyio
    async def test_a_new_provider_is_checked_against_the_key_it_would_keep(
        self, service, key_check
    ):
        """A key never carries over: the stored one is checked against the new
        provider, which refuses it for its purpose."""
        key_check.return_value = "'Team OpenAI' is a key for openai, and this transcribes on groq"
        org = self._speech_org(provider="openai", model="whisper-1", secret_id=_SPEECH_KEY)
        with (
            patch.object(service, "get_for_user", new=self._as_owner(org)),
            pytest.raises(BadRequestError) as raised,
        ):
            await service.update(
                uuid.uuid4(),
                OrganizationUpdate(
                    speech_to_text_provider="groq", speech_to_text_model="whisper-large-v3"
                ),
                requester_id=uuid.uuid4(),
            )
        assert raised.value.details["fields"][0]["field"] == "speech_to_text_model"
        assert key_check.await_args.kwargs["provider"] == "groq"

    @pytest.mark.anyio
    async def test_a_key_with_no_pair_is_refused(self, service):
        with (
            patch.object(service, "get_for_user", new=self._as_owner(self._speech_org())),
            pytest.raises(BadRequestError) as raised,
        ):
            await service.update(
                uuid.uuid4(),
                OrganizationUpdate(speech_to_text_secret_id=_SPEECH_KEY),
                requester_id=uuid.uuid4(),
            )
        assert raised.value.details["fields"][0]["field"] == "speech_to_text_secret_id"

    @pytest.mark.anyio
    async def test_clearing_the_pair_and_the_language_with_null_clears_them(self, service):
        """`null` on a named field clears it; on the length, which cannot be
        empty, it leaves the stored value alone."""
        org = self._speech_org(
            provider="openai",
            model="whisper-1",
            secret_id=_SPEECH_KEY,
            language="pl",
            max_seconds=60,
        )
        with (
            patch.object(service, "get_for_user", new=self._as_owner(org)),
            patch(
                "app.services.organization.organization_repo.set_speech_settings",
                new=AsyncMock(return_value=org),
            ) as write,
            patch(
                "app.services.organization.organization_repo.update",
                new=AsyncMock(return_value=org),
            ),
        ):
            await service.update(
                uuid.uuid4(),
                OrganizationUpdate.model_validate(
                    {
                        "speech_to_text_provider": None,
                        "speech_to_text_model": None,
                        "speech_to_text_language": None,
                        "dictation_max_seconds": None,
                    }
                ),
                requester_id=uuid.uuid4(),
            )
        # The key goes with the pair it was chosen for.
        assert write.await_args.kwargs == {
            "provider": None,
            "model": None,
            "secret_id": None,
            "service_id": None,
            "language": None,
            "max_seconds": 60,
        }

    @pytest.mark.anyio
    async def test_a_rename_does_not_revalidate_a_dictation_setup_that_went_stale(self, service):
        """A default whose model was withdrawn must not block renaming the
        organization: the speech fields are checked only when one is named."""
        org = self._speech_org(provider="openai", model="withdrawn-model")
        with (
            patch.object(service, "get_for_user", new=self._as_owner(org)),
            patch(
                "app.services.organization.organization_repo.set_speech_settings",
                new=AsyncMock(),
            ) as write,
            patch(
                "app.services.organization.organization_repo.update",
                new=AsyncMock(return_value=org),
            ) as rename,
        ):
            await service.update(
                uuid.uuid4(), OrganizationUpdate(name="Renamed"), requester_id=uuid.uuid4()
            )
        write.assert_not_awaited()
        assert rename.await_args.kwargs["name"] == "Renamed"

    @pytest.mark.anyio
    async def test_speech_settings_need_org_settings(self, service):
        member = AsyncMock(return_value=(self._speech_org(), MagicMock(role=OrgRole.MEMBER.value)))
        with (
            patch.object(service, "get_for_user", new=member),
            patch(
                "app.services.organization.organization_repo.set_speech_settings",
                new=AsyncMock(),
            ) as write,
            pytest.raises(AuthorizationError),
        ):
            await service.update(
                uuid.uuid4(),
                OrganizationUpdate(dictation_max_seconds=60),
                requester_id=uuid.uuid4(),
            )
        write.assert_not_awaited()


class TestOrganizationResponses:
    """What a route answers with: the row, the caller's role, the org's size.

    Two of the three come from queries rather than from the row, so a response
    that drops them is a response that still validates.
    """

    @pytest.fixture
    def mock_db(self):
        return MagicMock()

    @pytest.fixture
    def service(self, mock_db):
        return OrganizationService(mock_db)

    @pytest.fixture(autouse=True)
    def default_organization(self):
        """No default organization unless a test sets one."""
        with patch.object(
            DeploymentSettingsService,
            "new_account_placement",
            new=AsyncMock(return_value=_placement()),
        ) as placement:
            yield placement

    @pytest.mark.anyio
    async def test_the_listing_marks_the_deployments_default_organization(
        self, service, default_organization
    ):
        """The console selects it when nothing else is selected (#2156)."""
        company, personal = _org_row(name="Acme"), _org_row(name="Personal")
        default_organization.return_value = _placement(default=company.id)
        rows = [
            {"org": personal, "role": OrgRole.OWNER.value, "member_count": 1},
            {"org": company, "role": OrgRole.MEMBER.value, "member_count": 40},
        ]

        with patch.object(OrganizationService, "list_for_user", new=AsyncMock(return_value=rows)):
            listing = await service.list_readable_for_user(uuid.uuid4())

        assert [item.is_default for item in listing.items] == [False, True]

    @pytest.mark.anyio
    async def test_a_single_organization_carries_the_callers_own_role(self, service):
        """Not the row's role - there is none - but the membership row's.

        A response naming the wrong role is a UI showing an Owner the controls
        of a Viewer, or the reverse.
        """
        org = _org_row(name="Vstorm")
        membership = MagicMock()
        membership.role = OrgRole.ADMIN.value

        with (
            patch(
                "app.services.organization.member_repo.get",
                new=AsyncMock(return_value=membership),
            ),
            patch(
                "app.services.organization.organization_repo.get_by_id",
                new=AsyncMock(return_value=org),
            ),
            patch(
                "app.services.organization.organization_repo.count_members",
                new=AsyncMock(return_value=7),
            ),
        ):
            read = await service.read_for_user(org.id, uuid.uuid4())

        assert read.name == "Vstorm"
        assert read.role == OrgRole.ADMIN.value
        assert read.member_count == 7

    @pytest.mark.anyio
    async def test_reading_an_organization_the_caller_is_not_in_is_refused(self, service):
        """`read_for_user` is the whole answer for the single-org routes, so the
        membership check has to be inside it rather than beside it."""
        with (
            patch("app.services.organization.member_repo.get", new=AsyncMock(return_value=None)),
            pytest.raises(NotFoundError),
        ):
            await service.read_for_user(uuid.uuid4(), uuid.uuid4())

    @pytest.mark.anyio
    async def test_the_listing_gives_each_organization_its_own_role_and_size(self, service):
        """Both are per-row, and both come from a separate query per row."""
        first, second = _org_row(name="Vstorm"), _org_row(name="Personal")
        rows = [
            {"org": first, "role": OrgRole.MEMBER.value, "member_count": 12},
            {"org": second, "role": OrgRole.OWNER.value, "member_count": 1},
        ]

        with patch.object(OrganizationService, "list_for_user", new=AsyncMock(return_value=rows)):
            listing = await service.list_readable_for_user(uuid.uuid4())

        assert listing.total == 2
        assert [item.name for item in listing.items] == ["Vstorm", "Personal"]
        assert [item.role for item in listing.items] == [OrgRole.MEMBER.value, OrgRole.OWNER.value]
        assert [item.member_count for item in listing.items] == [12, 1]

    @pytest.mark.anyio
    async def test_belonging_to_nothing_is_an_empty_listing_not_an_error(self, service):
        with patch.object(OrganizationService, "list_for_user", new=AsyncMock(return_value=[])):
            listing = await service.list_readable_for_user(uuid.uuid4())

        assert listing.items == []
        assert listing.total == 0

    @pytest.mark.anyio
    async def test_the_listing_takes_the_role_and_the_count_in_grouped_queries(self, service):
        """#953: the role rides the membership join the listing already makes,
        and the sizes come back keyed by organization - so neither is a query
        per row. The old per-organization `member_repo.get` and `count_members`
        are gone."""
        first, second = _org_row(name="Vstorm"), _org_row(name="Personal")
        with (
            patch(
                "app.services.organization.organization_repo.list_for_user",
                new=AsyncMock(
                    return_value=[
                        (first, OrgRole.MEMBER.value),
                        (second, OrgRole.OWNER.value),
                    ]
                ),
            ),
            patch(
                "app.services.organization.organization_repo.member_counts_for",
                new=AsyncMock(return_value={first.id: 12, second.id: 1}),
            ) as counts,
            patch("app.services.organization.member_repo.get", new=AsyncMock()) as member_get,
            patch(
                "app.services.organization.organization_repo.count_members", new=AsyncMock()
            ) as count_members,
        ):
            rows = await service.list_for_user(uuid.uuid4())

        assert [row["role"] for row in rows] == [OrgRole.MEMBER.value, OrgRole.OWNER.value]
        assert [row["member_count"] for row in rows] == [12, 1]
        counts.assert_awaited_once()
        member_get.assert_not_awaited()
        count_members.assert_not_awaited()


class TestUserServiceRegistrationWithOrg:
    """Tests that UserService.register creates a Personal Org."""

    @pytest.fixture
    def mock_db(self):
        db = MagicMock()
        # No deployment settings row, which is "every default" and so `open`
        # sign-up. Left to answer with a bare mock the policy reads a truthy row
        # whose `allowed_email_domains` is also truthy, and refuses registration for
        # a rule nobody configured.
        result = MagicMock()
        result.scalar_one_or_none.return_value = None
        db.execute = AsyncMock(return_value=result)
        db.scalar = AsyncMock(return_value=False)
        db.add = MagicMock()
        db.flush = AsyncMock()
        db.refresh = AsyncMock()
        return db

    @pytest.mark.anyio
    async def test_register_creates_personal_org(self, mock_db):
        mock_user = MagicMock()
        mock_user.id = uuid.uuid4()

        with (
            patch.object(UserService, "_queue_welcome", new=AsyncMock()),
            patch("app.services.user.user_repo.get_by_email", new=AsyncMock(return_value=None)),
            patch("app.services.user.user_repo.create", new=AsyncMock(return_value=mock_user)),
            patch(
                "app.services.user.OrganizationService.create_personal_org", new=AsyncMock()
            ) as mock_create_org,
        ):
            svc = UserService(mock_db)
            await svc.register(UserCreate(email="new@example.com", password="password123"))

        mock_create_org.assert_called_once()


class TestTeardownWiring:
    """The delete route is the only place a vector store reaches org deletion."""

    @pytest.mark.anyio
    async def test_the_delete_route_wires_the_store_so_vector_tables_are_dropped(self):
        """A revert to the plain service would delete the org rows and orphan every
        `rag_<collection>` table with no test noticing - this is that test (#9)."""
        from app.api.deps import get_organization_teardown_service
        from app.api.routes.v1 import organizations as org_routes

        store = MagicMock()
        service = get_organization_teardown_service(db=MagicMock(), vector_store=store)
        assert service._vector_store is store

        annotation = org_routes.delete_organization.__annotations__["service"]
        wired = [
            meta.dependency
            for meta in getattr(annotation, "__metadata__", ())
            if hasattr(meta, "dependency")
        ]
        assert get_organization_teardown_service in wired


class TestWhereANewAccountStarts:
    """Personal organizations on or off, and a default organization (#2156)."""

    @pytest.fixture
    def service(self):
        return OrganizationService(MagicMock())

    @pytest.fixture
    def placed(self):
        """Patch the reads `settle_new_account` makes; yields the two writes."""

        def place(
            placement: NewAccountPlacement,
            *,
            invitation: MagicMock | None = None,
            pending: MagicMock | None = None,
            live: bool = True,
        ):
            stack = ExitStack()
            stack.enter_context(patch("app.services.organization.admits", return_value=live))
            stack.enter_context(
                patch.object(
                    DeploymentSettingsService,
                    "new_account_placement",
                    new=AsyncMock(return_value=placement),
                )
            )
            stack.enter_context(
                patch(
                    "app.services.organization.invitation_repo.get_by_token",
                    new=AsyncMock(return_value=invitation),
                )
            )
            stack.enter_context(
                patch(
                    "app.services.organization.invitation_repo.get_pending_for_org_email",
                    new=AsyncMock(return_value=pending),
                )
            )
            personal = stack.enter_context(
                patch.object(OrganizationService, "create_personal_org", new=AsyncMock())
            )
            joined = stack.enter_context(
                patch("app.services.organization.member_repo.create", new=AsyncMock())
            )
            self.in_global = stack.enter_context(
                patch.object(RoomService, "join_global", new=AsyncMock())
            )
            self.welcomed = stack.enter_context(
                patch.object(ProactiveService, "queue_welcome", new=AsyncMock())
            )
            return stack, personal, joined

        return place

    @pytest.mark.anyio
    async def test_an_unconfigured_deployment_gives_an_organization_of_ones_own(
        self, service, placed
    ):
        stack, personal, joined = placed(_placement())
        with stack:
            await service.settle_new_account(uuid.uuid4(), "ada@acme.com")

        personal.assert_awaited_once()
        joined.assert_not_awaited()

    @pytest.mark.anyio
    async def test_joining_the_default_organization_queues_a_welcome_in_the_chat_apps(
        self, service, placed
    ):
        """#2301: queued with the membership, sent by the worker - never in this request."""
        company = uuid.uuid4()
        user = uuid.uuid4()
        stack, _personal, _joined = placed(_placement(personal=False, default=company))
        with stack:
            await service.settle_new_account(user, "ada@acme.com")

        self.welcomed.assert_awaited_once_with(company, user)
        self.in_global.assert_awaited_once_with(company, user)

    @pytest.mark.anyio
    async def test_a_company_deployment_joins_the_default_organization_only(self, service, placed):
        company = uuid.uuid4()
        user = uuid.uuid4()
        stack, personal, joined = placed(_placement(personal=False, default=company, role="viewer"))
        with stack:
            await service.settle_new_account(user, "ada@acme.com")

        personal.assert_not_awaited()
        assert joined.await_args.kwargs == {
            "organization_id": company,
            "user_id": user,
            "role": "viewer",
            "custom_role_id": None,
        }

    @pytest.mark.anyio
    async def test_personal_organizations_off_and_no_default_joins_nothing(self, service, placed):
        stack, personal, joined = placed(_placement(personal=False))
        with stack:
            await service.settle_new_account(uuid.uuid4(), "ada@acme.com")

        personal.assert_not_awaited()
        joined.assert_not_awaited()

    @pytest.mark.anyio
    @pytest.mark.parametrize("by", ["token", "email"])
    async def test_an_invitation_to_the_default_organization_joins_it_instead(
        self, service, placed, by
    ):
        """The invitation names its own role, and accepting into an organization the
        person already joined is refused - so the default stands aside for it."""
        company = uuid.uuid4()
        invitation = MagicMock(organization_id=company)
        stack, _, joined = placed(
            _placement(default=company),
            invitation=invitation if by == "token" else None,
            pending=invitation if by == "email" else None,
        )
        with stack:
            await service.settle_new_account(
                uuid.uuid4(), "ada@acme.com", invitation_token="tok" if by == "token" else None
            )

        joined.assert_not_awaited()

    @pytest.mark.anyio
    async def test_an_invitation_that_can_no_longer_be_accepted_does_not_stand_in(
        self, service, placed
    ):
        """Expired, used up or revoked: deferring to it would leave the account in
        no organization at all."""
        company = uuid.uuid4()
        stack, _, joined = placed(
            _placement(personal=False, default=company),
            pending=MagicMock(organization_id=company),
            live=False,
        )
        with stack:
            await service.settle_new_account(uuid.uuid4(), "ada@acme.com")

        assert joined.await_args.kwargs["organization_id"] == company

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_an_account_another_organization_vouched_for_is_not_joined(self, service, placed):
        """Admitted only by another organization's invitation or directory mapping:
        joining the default one would let that organization's managers add people
        to an organization they cannot manage."""
        stack, personal, joined = placed(_placement(default=uuid.uuid4()))
        with stack:
            await service.settle_new_account(uuid.uuid4(), "ada@acme.com", admitted_by_policy=False)

        personal.assert_awaited_once()
        joined.assert_not_awaited()

    @pytest.mark.anyio
    async def test_an_invitation_elsewhere_still_joins_the_default(self, service, placed):
        company = uuid.uuid4()
        stack, _, joined = placed(
            _placement(default=company), invitation=MagicMock(organization_id=uuid.uuid4())
        )
        with stack:
            await service.settle_new_account(uuid.uuid4(), "ada@acme.com", invitation_token="tok")

        assert joined.await_args.kwargs["organization_id"] == company


@pytest.mark.security
class TestWhereARequestNamingNoOrganizationLands:
    """A session without `X-Organization-Id` acts somewhere; this is where (#2156)."""

    @pytest.fixture
    def service(self):
        return OrganizationService(MagicMock())

    def _patches(self, *, default=None, member_of_default=False, personal=None, memberships=()):
        stack = ExitStack()
        stack.enter_context(
            patch.object(
                DeploymentSettingsService,
                "new_account_placement",
                new=AsyncMock(return_value=_placement(default=default.id if default else None)),
            )
        )
        stack.enter_context(
            patch(
                "app.services.organization.member_repo.get",
                new=AsyncMock(return_value=MagicMock() if member_of_default else None),
            )
        )
        stack.enter_context(
            patch(
                "app.services.organization.organization_repo.get_by_id",
                new=AsyncMock(return_value=default),
            )
        )
        stack.enter_context(
            patch(
                "app.services.organization.organization_repo.get_personal_for_user",
                new=AsyncMock(return_value=personal),
            )
        )
        stack.enter_context(
            patch(
                "app.services.organization.organization_repo.list_for_user",
                new=AsyncMock(return_value=[(org, "member") for org in memberships]),
            )
        )
        return stack

    @pytest.mark.anyio
    async def test_the_default_organization_comes_before_a_personal_one(self, service):
        company, personal = _org_row(name="Acme"), _org_row(name="Personal")
        with self._patches(default=company, member_of_default=True, personal=personal):
            assert await service.fallback_for(uuid.uuid4()) is company

    @pytest.mark.anyio
    async def test_a_default_the_person_is_not_in_is_passed_over(self, service):
        company, personal = _org_row(name="Acme"), _org_row(name="Personal")
        with self._patches(default=company, personal=personal):
            assert await service.fallback_for(uuid.uuid4()) is personal

    @pytest.mark.anyio
    async def test_with_no_personal_organization_the_only_one_is_used(self, service):
        only = _org_row(name="Acme")
        with self._patches(memberships=[only]):
            assert await service.fallback_for(uuid.uuid4()) is only

    @pytest.mark.anyio
    async def test_a_choice_is_never_guessed(self, service):
        """Two organizations, neither default nor personal: a script that forgot the
        header must not quietly act in one of them."""
        with self._patches(memberships=[_org_row(name="A"), _org_row(name="B")]):
            assert await service.fallback_for(uuid.uuid4()) is None


def test_every_setting_the_row_holds_reaches_the_response():
    """The response is built field by field, so a column added to both the row and
    the schema but not to the builder reads as its default forever - watches were
    switched on in the database and off in every console (#2301)."""
    row = _org_row(name="Acme")
    row.require_mfa = True
    row.chat_cost_visibility = "spend_privileged"
    row.console_role_defaults = {}
    row.console_notices = {"desktop_install_prompt": False, "product_notices": False}
    read = _org_read(row, member_count=1, role="owner", is_default=False)
    columns = set(Organization.__table__.columns.keys())
    shared = [name for name in OrganizationRead.model_fields if name in columns]

    assert shared
    serialized = read.model_dump()
    assert {name: serialized[name] for name in shared} == {
        name: getattr(row, name) for name in shared
    }


@pytest.mark.anyio
@pytest.mark.parametrize("role", ["owner", "admin", "builder", "member", "viewer"])
@pytest.mark.parametrize("enabled", [True, False])
async def test_public_attribution_setting_requires_org_settings(role: str, enabled: bool) -> None:
    org = _org_row(name="Acme")
    db = MagicMock(flush=AsyncMock(), refresh=AsyncMock())
    service = OrganizationService(db)
    with (
        patch.object(
            service, "get_for_user", new=AsyncMock(return_value=(org, MagicMock(role=role)))
        ),
        patch(
            "app.services.organization.organization_repo.update", new=AsyncMock(return_value=org)
        ),
    ):
        if role in {"owner", "admin"}:
            result = await service.update(
                org.id,
                OrganizationUpdate(public_agenticos_attribution=enabled),
                requester_id=uuid.uuid4(),
            )
            assert result.public_agenticos_attribution is enabled
            db.flush.assert_awaited_once()
            db.refresh.assert_awaited_once_with(org)
        else:
            with pytest.raises(AuthorizationError):
                await service.update(
                    org.id,
                    OrganizationUpdate(public_agenticos_attribution=enabled),
                    requester_id=uuid.uuid4(),
                )
            db.flush.assert_not_awaited()


@pytest.mark.anyio
async def test_api_key_cannot_change_attribution_outside_its_scopes() -> None:
    org = _org_row(name="Acme")
    service = OrganizationService(MagicMock())
    with (
        patch.object(
            service, "get_for_user", new=AsyncMock(return_value=(org, MagicMock(role="owner")))
        ),
        pytest.raises(AuthorizationError),
    ):
        await service.update(
            org.id,
            OrganizationUpdate(public_agenticos_attribution=False),
            requester_id=uuid.uuid4(),
            key_scopes=set(),
        )
    assert org.public_agenticos_attribution is True


@pytest.mark.anyio
@pytest.mark.parametrize("currency", ["PLN", None])
async def test_saving_the_same_currency_preserves_the_frozen_quote_without_reading_rates(
    mock_db_session, currency: str | None
) -> None:
    org = _org_row(name="Retained quote")
    org.currency = currency
    org.reporting_quote = {"currency": "PLN", "units_per_usd": "4"}
    requester = uuid.uuid4()
    membership = OrganizationMember(
        organization_id=org.id, user_id=requester, role=OrgRole.OWNER.value
    )
    changed_rates = DeploymentSettings(
        currency_settings=CurrencySettings(
            default_currency="PLN", rates={"USD": "1", "PLN": "9"}
        ).model_dump(mode="json")
    )
    with (
        patch("app.services.organization.organization_repo.get_by_id", AsyncMock(return_value=org)),
        patch("app.services.organization.member_repo.get", AsyncMock(return_value=membership)),
        patch("app.services.organization.organization_repo.update", AsyncMock(return_value=org)),
        patch("app.services.organization.organization_repo.set_currency", AsyncMock()) as save,
        patch(
            "app.services.currency.deployment_settings_repo.get",
            AsyncMock(return_value=changed_rates),
        ) as rates,
    ):
        result = await OrganizationService(mock_db_session).update(
            org.id, OrganizationUpdate(currency=currency), requester_id=requester
        )
    assert result is org
    assert result.currency == currency
    assert result.reporting_quote == {"currency": "PLN", "units_per_usd": "4"}
    save.assert_not_awaited()
    rates.assert_not_awaited()


@pytest.mark.anyio
@pytest.mark.parametrize(
    "previous,selected,expected_currency,expected_rate",
    [(None, "PLN", "PLN", "9"), ("PLN", "EUR", "EUR", "2"), ("PLN", None, "EUR", "2")],
)
async def test_a_real_currency_preference_change_freezes_one_current_quote(
    mock_db_session,
    previous: str | None,
    selected: str | None,
    expected_currency: str,
    expected_rate: str,
) -> None:
    org = _org_row(name="Changed preference")
    org.currency = previous
    org.reporting_quote = {"currency": "PLN", "units_per_usd": "4"}
    requester = uuid.uuid4()
    membership = OrganizationMember(
        organization_id=org.id, user_id=requester, role=OrgRole.OWNER.value
    )
    changed_rates = DeploymentSettings(
        currency_settings=CurrencySettings(
            default_currency="PLN" if previous is None else "EUR",
            rates={"USD": "1", "PLN": "9", "EUR": "2"},
        ).model_dump(mode="json")
    )
    with (
        patch("app.services.organization.organization_repo.get_by_id", AsyncMock(return_value=org)),
        patch("app.services.organization.member_repo.get", AsyncMock(return_value=membership)),
        patch("app.services.organization.organization_repo.update", AsyncMock(return_value=org)),
        patch(
            "app.services.organization.organization_repo.set_currency", AsyncMock(return_value=org)
        ) as save,
        patch(
            "app.services.currency.deployment_settings_repo.get",
            AsyncMock(return_value=changed_rates),
        ) as rates,
    ):
        result = await OrganizationService(mock_db_session).update(
            org.id, OrganizationUpdate(currency=selected), requester_id=requester
        )
    assert result is org
    save.assert_awaited_once_with(
        mock_db_session,
        org,
        currency=selected,
        reporting_quote={"currency": expected_currency, "units_per_usd": expected_rate},
    )
    rates.assert_awaited_once_with(mock_db_session)


@pytest.mark.anyio
async def test_a_new_unsupported_currency_is_refused_without_replacing_the_frozen_quote(
    mock_db_session,
) -> None:
    org = _org_row(name="Unsupported preference")
    org.currency = "PLN"
    org.reporting_quote = {"currency": "PLN", "units_per_usd": "4"}
    requester = uuid.uuid4()
    membership = OrganizationMember(
        organization_id=org.id, user_id=requester, role=OrgRole.OWNER.value
    )
    changed_rates = DeploymentSettings(
        currency_settings=CurrencySettings(
            default_currency="PLN", rates={"USD": "1", "PLN": "9"}
        ).model_dump(mode="json")
    )
    with (
        patch("app.services.organization.organization_repo.get_by_id", AsyncMock(return_value=org)),
        patch("app.services.organization.member_repo.get", AsyncMock(return_value=membership)),
        patch("app.services.organization.organization_repo.set_currency", AsyncMock()) as save,
        patch(
            "app.services.currency.deployment_settings_repo.get",
            AsyncMock(return_value=changed_rates),
        ) as rates,
        pytest.raises(BadRequestError),
    ):
        await OrganizationService(mock_db_session).update(
            org.id, OrganizationUpdate(currency="NOK"), requester_id=requester
        )
    assert org.currency == "PLN"
    assert org.reporting_quote == {"currency": "PLN", "units_per_usd": "4"}
    save.assert_not_awaited()
    rates.assert_awaited_once_with(mock_db_session)


@pytest.mark.anyio
@pytest.mark.parametrize("visibility", ["org", "team", "private", None])
async def test_member_setup_can_only_target_a_published_shared_agent(
    mock_db_session, visibility: str | None
) -> None:
    from app.db.models.agent import Agent
    from app.schemas.onboarding import MemberSetupPolicy

    org = _org_row(name="Acme")
    agent_id = uuid.uuid4()
    requester = uuid.uuid4()
    membership = OrganizationMember(organization_id=org.id, user_id=requester, role="admin")
    service = OrganizationService(mock_db_session)
    policy = MemberSetupPolicy(hide_models=True, hide_first_task=True, start_agent_id=agent_id)
    candidate = (
        None
        if visibility is None
        else Agent(id=agent_id, status="published", visibility=visibility, kind="agent")
    )
    with (
        patch.object(service, "get_for_user", AsyncMock(return_value=(org, membership))),
        patch(
            "app.services.organization.agent_repo.get", AsyncMock(return_value=candidate)
        ) as lookup,
    ):
        if visibility not in ("org", "team"):
            with pytest.raises(BadRequestError, match="Choose a published shared agent"):
                await service.update(
                    org.id, OrganizationUpdate(member_setup=policy), requester_id=requester
                )
            assert org.member_setup is None
        else:
            updated = await service.update(
                org.id, OrganizationUpdate(member_setup=policy), requester_id=requester
            )
            assert _org_read(updated, 1, "admin").member_setup == policy
            cleared = await service.update(
                org.id, OrganizationUpdate(member_setup=None), requester_id=requester
            )
            assert _org_read(cleared, 1, "admin").member_setup is None
        lookup.assert_awaited_once_with(mock_db_session, agent_id, organization_id=org.id)


@pytest.mark.anyio
@pytest.mark.parametrize("available", [True, False])
async def test_member_setup_validates_the_default_against_the_same_organizations_models(
    mock_db_session, available: bool
) -> None:
    from app.db.models.credential import ModelProfile
    from app.schemas.onboarding import MemberSetupPolicy

    org = _org_row(name="Acme")
    requester = uuid.uuid4()
    membership = OrganizationMember(organization_id=org.id, user_id=requester, role="admin")
    service = OrganizationService(mock_db_session)
    model = ModelProfile(
        id=uuid.uuid4(),
        organization_id=org.id,
        provider="openai",
        model="gpt-4.1",
        secret_id=uuid.uuid4(),
        fallback_profile_ids=[],
    )
    policy = MemberSetupPolicy(hide_models=True, default_model_profile_id=model.id)
    scoped = AsyncMock(return_value=[model] if available else [])
    with (
        patch.object(service, "get_for_user", AsyncMock(return_value=(org, membership))),
        patch("app.services.organization.credential_repo.list_profiles", scoped),
    ):
        update = OrganizationUpdate(member_setup=policy)
        if available:
            result = await service.update(org.id, update, requester_id=requester)
            assert _org_read(result, 1, "admin").member_setup == policy
        else:
            with pytest.raises(
                BadRequestError, match="Choose a chat model the organization can use"
            ):
                await service.update(org.id, update, requester_id=requester)
            assert org.member_setup is None
    scoped.assert_awaited_once_with(mock_db_session, organization_id=org.id)


class TestTheAttachmentReader:
    """What reads documents attached to the organization's chats (#3986)."""

    @staticmethod
    async def _update(
        org: Organization,
        data: OrganizationUpdate,
        *,
        parser: AsyncMock,
        key_scopes: frozenset[Perm] | None = None,
    ):
        db = MagicMock(flush=AsyncMock(), refresh=AsyncMock())
        service = OrganizationService(db)
        audit = AsyncMock()
        with (
            patch.object(
                service, "get_for_user", new=AsyncMock(return_value=(org, MagicMock(role="owner")))
            ),
            patch(
                "app.services.organization.IngestionConfigService.document_parser_service",
                new=parser,
            ),
            patch("app.services.organization.record_audit", new=audit),
        ):
            result = await service.update(
                org.id, data, requester_id=uuid.uuid4(), key_scopes=key_scopes
            )
        return result, audit

    @pytest.mark.anyio
    async def test_a_connection_is_checked_stored_and_audited(self) -> None:
        org = _org_row(name="Acme")
        connection = uuid.uuid4()
        parser = AsyncMock()

        result, audit = await self._update(
            org,
            OrganizationUpdate(
                attachment_reader="connection", attachment_reader_connection_id=connection
            ),
            parser=parser,
        )

        assert (result.attachment_reader, result.attachment_reader_connection_id) == (
            "connection",
            connection,
        )
        assert parser.await_args.args[1] == connection
        assert parser.await_args.kwargs == {"field": "attachment_reader_connection_id"}
        details = audit.await_args.kwargs["details"]
        assert audit.await_args.kwargs["action"] == "organization.attachment_reader_changed"
        assert details == {"from": "builtin", "to": "connection", "connection_id": str(connection)}

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_a_keyed_connection_needs_connections_view(self) -> None:
        """Its key does the reading, as a collection's parser's does (Codex on #3991)."""
        settings_only = frozenset({Perm.ORG_SETTINGS})
        keyed = uuid.uuid4()
        choose = OrganizationUpdate(
            attachment_reader="connection", attachment_reader_connection_id=keyed
        )
        parser = AsyncMock(return_value=MagicMock(id=keyed, secret_id=uuid.uuid4()))

        with pytest.raises(AuthorizationError, match="connections:view"):
            await self._update(
                _org_row(name="Acme"), choose, parser=parser, key_scopes=settings_only
            )

        already = _org_row(name="Acme")
        already.attachment_reader = "connection"
        already.attachment_reader_connection_id = keyed
        kept, _ = await self._update(already, choose, parser=parser, key_scopes=settings_only)
        assert kept.attachment_reader_connection_id == keyed

        keyless = AsyncMock(return_value=MagicMock(id=keyed, secret_id=None))
        chosen, _ = await self._update(
            _org_row(name="Acme"), choose, parser=keyless, key_scopes=settings_only
        )
        assert chosen.attachment_reader_connection_id == keyed

    @pytest.mark.anyio
    async def test_a_connection_reader_must_name_its_connection(self) -> None:
        with pytest.raises(BadRequestError) as refused:
            await self._update(
                _org_row(name="Acme"),
                OrganizationUpdate(attachment_reader="connection"),
                parser=AsyncMock(),
            )

        assert refused.value.details["fields"][0]["field"] == "attachment_reader_connection_id"

    @pytest.mark.anyio
    async def test_leaving_a_connection_forgets_it(self) -> None:
        org = _org_row(name="Acme")
        org.attachment_reader = "connection"
        org.attachment_reader_connection_id = uuid.uuid4()
        parser = AsyncMock()

        result, audit = await self._update(
            org,
            OrganizationUpdate(
                attachment_reader="none", attachment_reader_connection_id=uuid.uuid4()
            ),
            parser=parser,
        )

        assert (result.attachment_reader, result.attachment_reader_connection_id) == ("none", None)
        parser.assert_not_awaited()
        audit.assert_awaited_once()

    @pytest.mark.anyio
    async def test_choosing_what_is_already_chosen_records_nothing(self) -> None:
        result, audit = await self._update(
            _org_row(name="Acme"),
            OrganizationUpdate(attachment_reader="builtin"),
            parser=AsyncMock(),
        )

        assert result.attachment_reader == "builtin"
        audit.assert_not_awaited()


class TestASelfHostedTranscriptionServer:
    """The organization's speech-to-text default sent to a `speech` connection.

    A pair on `openai_compatible` names the server in place of a vendor key; the
    two never sit side by side, and switching between them clears whichever the
    new pair does not take.
    """

    _SERVER = uuid.uuid4()

    @classmethod
    def _connection(cls, **overrides: object) -> MagicMock:
        row = MagicMock(
            id=cls._SERVER,
            kind="speech",
            provider="openai_compatible",
            is_active=True,
            requires_key=False,
        )
        row.name = "Whisper"
        for key, value in overrides.items():
            setattr(row, key, value)
        return row

    @staticmethod
    async def _update(
        org: Organization,
        data: OrganizationUpdate,
        *,
        connection: MagicMock | None,
        key_scopes: frozenset[Perm] | None = None,
        audit: AsyncMock | None = None,
        found: AsyncMock | None = None,
    ) -> tuple[Organization, AsyncMock]:
        db = MagicMock(flush=AsyncMock(), refresh=AsyncMock())
        service = OrganizationService(db)
        found = found or AsyncMock(return_value=connection)
        with (
            patch.object(
                service, "get_for_user", new=AsyncMock(return_value=(org, MagicMock(role="owner")))
            ),
            patch("app.services.organization.service_connection_repo.get_visible", new=found),
            patch(
                "app.repositories.organization.get_by_id_for_no_key_update",
                new=AsyncMock(return_value=org),
            ),
            patch("app.services.organization.record_audit", new=audit or AsyncMock()),
            patch(
                "app.services.organization.SpeechToTextSettingsService.key_problem",
                new=AsyncMock(return_value=None),
            ),
        ):
            result = await service.update(
                org.id, data, requester_id=uuid.uuid4(), key_scopes=key_scopes
            )
        return result, found

    def _choose(self, **overrides: object) -> OrganizationUpdate:
        fields: dict[str, object] = {
            "speech_to_text_provider": "openai_compatible",
            "speech_to_text_model": "whisper-large-v3",
            "speech_to_text_service_id": self._SERVER,
        }
        fields.update(overrides)
        return OrganizationUpdate(**fields)

    @pytest.mark.anyio
    async def test_a_server_is_named_in_place_of_the_key(self) -> None:
        org = _org_row(name="Acme")
        org.speech_to_text_provider, org.speech_to_text_model = "openai", "whisper-1"
        org.speech_to_text_secret_id = _SPEECH_KEY

        result, found = await self._update(org, self._choose(), connection=self._connection())

        assert (result.speech_to_text_provider, result.speech_to_text_model) == (
            "openai_compatible",
            "whisper-large-v3",
        )
        assert result.speech_to_text_service_id == self._SERVER
        assert result.speech_to_text_secret_id is None
        assert found.await_args.args[1] == self._SERVER
        # Locked, so a move of the same server waits for this choice to commit,
        # and not against a transcription's usage row naming it.
        assert found.await_args.kwargs == {"organization_id": org.id, "for_no_key_update": True}

    @pytest.mark.anyio
    async def test_a_server_pair_without_a_server_is_refused(self) -> None:
        with pytest.raises(BadRequestError) as refused:
            await self._update(
                _org_row(name="Acme"),
                self._choose(speech_to_text_service_id=None),
                connection=None,
            )

        assert refused.value.details["fields"][0]["field"] == "speech_to_text_service_id"

    @pytest.mark.anyio
    async def test_a_key_named_beside_a_server_is_refused(self) -> None:
        with pytest.raises(BadRequestError) as refused:
            await self._update(
                _org_row(name="Acme"),
                self._choose(speech_to_text_secret_id=_SPEECH_KEY),
                connection=self._connection(),
            )

        assert refused.value.details["fields"][0]["field"] == "speech_to_text_secret_id"

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        ("connection", "says"),
        [
            pytest.param(None, "not one this may name", id="not-visible"),
            pytest.param({"kind": "ocr"}, "not a transcription server", id="another-kind"),
            pytest.param(
                {"provider": "ollama"}, "not a transcription server", id="another-provider"
            ),
            pytest.param({"is_active": False}, "turned off", id="turned-off"),
        ],
    )
    async def test_a_server_that_may_not_be_named_is_refused_on_its_field(
        self, connection: dict[str, object] | None, says: str
    ) -> None:
        row = None if connection is None else self._connection(**connection)

        with pytest.raises(BadRequestError) as refused:
            await self._update(_org_row(name="Acme"), self._choose(), connection=row)

        field = refused.value.details["fields"][0]
        assert field["field"] == "speech_to_text_service_id"
        assert says in field["message"]

    @pytest.mark.anyio
    @pytest.mark.security
    @pytest.mark.parametrize(
        "connection",
        [
            pytest.param({"kind": "ocr"}, id="another-kind"),
            pytest.param({"is_active": False}, id="turned-off"),
        ],
    )
    async def test_a_refusal_names_the_server_only_to_who_may_list_connections(
        self, connection: dict[str, object]
    ) -> None:
        """`GET /service-connections` is refused without `connections:view`; so is its name."""
        row = self._connection(**connection)
        row.name = "Hidden Whisper"

        with pytest.raises(BadRequestError) as blind:
            await self._update(
                _org_row(name="Acme"),
                self._choose(),
                connection=row,
                key_scopes=frozenset({Perm.ORG_SETTINGS}),
            )
        with pytest.raises(BadRequestError) as seen:
            await self._update(_org_row(name="Acme"), self._choose(), connection=row)

        assert "Hidden Whisper" not in str(blind.value.details)
        assert "Hidden Whisper" not in blind.value.message
        assert "That connection" in blind.value.details["fields"][0]["message"]
        assert "'Hidden Whisper'" in seen.value.details["fields"][0]["message"]

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_a_keyed_server_needs_connections_view(self) -> None:
        """Its key pays for every recording, as a keyed parser's does for every read."""
        settings_only = frozenset({Perm.ORG_SETTINGS})
        keyed = self._connection(requires_key=True)

        with pytest.raises(AuthorizationError, match="connections:view"):
            await self._update(
                _org_row(name="Acme"), self._choose(), connection=keyed, key_scopes=settings_only
            )

        already = _org_row(name="Acme")
        already.speech_to_text_provider = "openai_compatible"
        already.speech_to_text_model = "whisper-1"
        already.speech_to_text_service_id = self._SERVER
        kept, _ = await self._update(
            already, self._choose(), connection=keyed, key_scopes=settings_only
        )
        assert kept.speech_to_text_model == "whisper-large-v3"

    @pytest.mark.anyio
    async def test_a_server_named_for_a_vendor_is_refused(self) -> None:
        with pytest.raises(BadRequestError) as refused:
            await self._update(
                _org_row(name="Acme"),
                OrganizationUpdate(
                    speech_to_text_provider="openai",
                    speech_to_text_model="whisper-1",
                    speech_to_text_secret_id=_SPEECH_KEY,
                    speech_to_text_service_id=self._SERVER,
                ),
                connection=self._connection(),
            )

        assert refused.value.details["fields"][0]["field"] == "speech_to_text_service_id"

    @pytest.mark.anyio
    async def test_moving_to_a_vendor_forgets_the_server(self) -> None:
        """The server left behind is held, as a move of it would be, but not
        checked: one switched off since does not stop the organization leaving it."""
        org = _org_row(name="Acme")
        org.speech_to_text_provider = "openai_compatible"
        org.speech_to_text_model = "whisper-1"
        org.speech_to_text_service_id = self._SERVER

        result, found = await self._update(
            org,
            OrganizationUpdate(
                speech_to_text_provider="openai",
                speech_to_text_model="whisper-1",
                speech_to_text_secret_id=_SPEECH_KEY,
            ),
            connection=self._connection(is_active=False),
        )

        assert result.speech_to_text_service_id is None
        assert result.speech_to_text_secret_id == _SPEECH_KEY
        assert found.await_count == 1
        assert found.await_args.kwargs == {"organization_id": org.id, "for_no_key_update": True}

    @pytest.mark.anyio
    async def test_the_servers_are_locked_before_anything_is_written_or_audited(self) -> None:
        """A move or a deletion of a server locks it, then the organizations naming
        it, then their audit chains. The PATCH takes the server first too - the one
        it names and the one it leaves, in one order - or the two close a cycle."""
        org = _org_row(name="Acme")
        org.public_live_data = False
        org.speech_to_text_provider = "openai_compatible"
        org.speech_to_text_model = "whisper-1"
        # Stored above the server named, so its own order is not the sorted one.
        org.speech_to_text_service_id = uuid.UUID(int=2**128 - 1)
        servers = sorted([org.speech_to_text_service_id, self._SERVER])
        steps: list[str] = []
        named = self._connection()
        audit = AsyncMock(side_effect=lambda *_, **kwargs: steps.append(kwargs["action"]))

        async def locked(_db: object, service_id: uuid.UUID, **_: object) -> MagicMock:
            steps.append(f"lock {service_id}")
            return named

        with patch(
            "app.services.organization.organization_repo.hold_speech_settings",
            new=AsyncMock(side_effect=lambda *_: steps.append("hold organization") or org),
        ):
            await self._update(
                org,
                self._choose(public_live_data=True),
                connection=named,
                audit=audit,
                found=AsyncMock(side_effect=locked),
            )

        assert steps[:3] == [f"lock {servers[0]}", f"lock {servers[1]}", "hold organization"]
        assert "organization.public_live_data_changed" in steps[3:]

    @pytest.mark.anyio
    async def test_an_organization_deleted_while_its_server_was_awaited_is_not_found(
        self,
    ) -> None:
        org = _org_row(name="Acme")
        audit = AsyncMock()

        with (
            patch(
                "app.services.organization.organization_repo.hold_speech_settings",
                new=AsyncMock(return_value=None),
            ),
            pytest.raises(NotFoundError),
        ):
            await self._update(
                org, self._choose(public_live_data=True), connection=self._connection(), audit=audit
            )

        audit.assert_not_awaited()

    @pytest.mark.anyio
    async def test_clearing_the_pair_clears_the_server(self) -> None:
        org = _org_row(name="Acme")
        org.speech_to_text_provider = "openai_compatible"
        org.speech_to_text_model = "whisper-1"
        org.speech_to_text_service_id = self._SERVER

        result, _ = await self._update(
            org,
            OrganizationUpdate(speech_to_text_provider=None, speech_to_text_model=None),
            connection=None,
        )

        assert result.speech_to_text_service_id is None

    @pytest.mark.anyio
    async def test_a_server_without_a_pair_is_refused(self) -> None:
        with pytest.raises(BadRequestError) as refused:
            await self._update(
                _org_row(name="Acme"),
                OrganizationUpdate(speech_to_text_service_id=self._SERVER),
                connection=self._connection(),
            )

        assert refused.value.details["fields"][0]["field"] == "speech_to_text_service_id"

    @staticmethod
    def _server_changes(audit: AsyncMock) -> list[dict[str, object]]:
        return [
            call.kwargs
            for call in audit.await_args_list
            if call.kwargs["action"] == "organization.speech_server_changed"
        ]

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        ("before", "after"),
        [
            pytest.param(None, "server", id="named"),
            pytest.param("other", "server", id="changed"),
            pytest.param("server", None, id="cleared"),
        ],
    )
    async def test_choosing_where_recordings_go_is_audited(
        self, before: str | None, after: str | None
    ) -> None:
        """Choosing the server decides where every recording of the organization
        goes, visitors' included, so whoever changed it and from what to what is
        recorded - as ids, never the address or a key."""
        other = uuid.uuid4()
        ids = {"server": self._SERVER, "other": other, None: None}
        org = _org_row(name="Acme")
        if before is not None:
            org.speech_to_text_provider, org.speech_to_text_model = "openai_compatible", "w"
            org.speech_to_text_service_id = ids[before]
        data = (
            self._choose()
            if after is not None
            else OrganizationUpdate(speech_to_text_provider=None, speech_to_text_model=None)
        )
        audit = AsyncMock()

        await self._update(org, data, connection=self._connection(), audit=audit)

        (entry,) = self._server_changes(audit)
        assert entry["organization_id"] == org.id
        assert (entry["target_type"], entry["target_id"]) == ("organization", str(org.id))
        assert entry["details"] == {
            "from": None if ids[before] is None else str(ids[before]),
            "to": None if ids[after] is None else str(ids[after]),
        }

    @pytest.mark.anyio
    async def test_keeping_the_same_server_records_no_change(self) -> None:
        org = _org_row(name="Acme")
        org.speech_to_text_provider, org.speech_to_text_model = "openai_compatible", "w"
        org.speech_to_text_service_id = self._SERVER
        audit = AsyncMock()

        await self._update(org, self._choose(), connection=self._connection(), audit=audit)

        assert self._server_changes(audit) == []

    def test_the_response_names_the_server(self) -> None:
        org = _org_row(name="Acme")
        org.speech_to_text_provider = "openai_compatible"
        org.speech_to_text_model = "whisper-1"
        org.speech_to_text_service_id = self._SERVER

        assert _org_read(org, 1, "owner").speech_to_text_service_id == self._SERVER
