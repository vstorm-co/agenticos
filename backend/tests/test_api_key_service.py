"""ApiKeyService paths the end-to-end tests do not reach: presets, listing, revocation."""

import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import ANY, AsyncMock, MagicMock, patch

import pytest
from fastapi.routing import APIRoute

from app.api.public_api import INTERNAL, PUBLIC, is_public_route
from app.core.exceptions import (
    AuthenticationError,
    AuthorizationError,
    BadRequestError,
    NotFoundError,
)
from app.core.permissions import DEPLOYMENT_ADMIN_SCOPE, AuthContext, OrgRoleName, Perm
from app.db.locks import LockScope
from app.db.models.api_key import ApiKey
from app.db.models.user import User
from app.schemas.api_key import ApiKeyCreate
from app.services.api_key import ApiKeyService, is_api_key
from app.services.authz import PrincipalService

pytestmark = pytest.mark.anyio

PATH = "app.services.api_key"


def _ctx(role: str = OrgRoleName.MEMBER, user_id: uuid.UUID | None = None) -> AuthContext:
    return AuthContext(user_id=user_id or uuid.uuid4(), organization_id=uuid.uuid4(), role=role)


def _key(ctx: AuthContext, **overrides: Any) -> ApiKey:
    values: dict[str, Any] = {
        "id": uuid.uuid4(),
        "organization_id": ctx.organization_id,
        "user_id": ctx.user_id,
        "name": "script",
        "prefix": "aos_0123abcd",
        "key_hash": "0" * 64,
        "scopes": ["agents:view"],
        "expires_at": None,
        "last_used_at": None,
        "revoked_at": None,
        "created_at": datetime(2026, 10, 1, tzinfo=UTC),
    }
    values.update(overrides)
    return ApiKey(**values)


@pytest.fixture(autouse=True)
def _no_housekeeping(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    """No open housekeeping suggestion to judge again; `integration/test_housekeeping_reconsider` covers that."""
    reconsider = AsyncMock(return_value=0)
    monkeypatch.setattr("app.services.housekeeping.HousekeepingService.reconsider", reconsider)
    return reconsider


class TestGrantable:
    def test_key_scopes_narrow_role_grantable_for_run_credentials(self) -> None:
        ctx = replace(
            _ctx(OrgRoleName.OWNER),
            key_scopes=frozenset({Perm.AGENTS_VIEW}),
        )
        grantable = ApiKeyService._grantable(ctx)
        assert Perm.AGENTS_VIEW.value in grantable
        assert Perm.RUNS_VIEW.value not in grantable


class TestPresets:
    def test_a_member_s_presets_hold_only_what_a_member_holds(self) -> None:
        catalog = ApiKeyService(MagicMock()).scope_catalog(_ctx(OrgRoleName.MEMBER))

        presets = {preset.id: set(preset.scopes) for preset in catalog.presets}
        assert "runs:view" not in presets["read_only"]
        assert presets["knowledge_ingest"] == {
            "collections:view",
            "collections:edit",
            "collections:create",
        }
        assert presets["full_access"] == set(catalog.scopes) - {
            "personal:consent",
            "mcp:personal:use",
        }
        assert "mcp:personal:use" in catalog.scopes
        assert all("mcp:personal:use" not in scopes for scopes in presets.values())
        assert "personal:consent" in catalog.scopes
        assert all("personal:consent" not in scopes for scopes in presets.values())
        # Keys never manage keys.
        assert "api_keys:create" not in catalog.scopes

    def test_a_preset_left_with_nothing_is_not_offered(self) -> None:
        catalog = ApiKeyService(MagicMock()).scope_catalog(_ctx(OrgRoleName.OPERATOR))

        assert "knowledge_ingest" not in {preset.id for preset in catalog.presets}

    def test_a_viewer_catalog_is_refused_without_api_keys_create(self) -> None:
        with pytest.raises(AuthorizationError):
            ApiKeyService(MagicMock()).scope_catalog(_ctx(OrgRoleName.VIEWER))

    def test_a_role_that_holds_nothing_is_refused_at_catalog(self) -> None:
        with pytest.raises(AuthorizationError):
            ApiKeyService(MagicMock()).scope_catalog(_ctx("departed"))

    def test_viewer_app_admin_catalog_lists_only_viewer_role_scopes(self) -> None:
        """Bypass admits; F-901 keeps grantable scopes on the member role."""
        ctx = AuthContext(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            role=OrgRoleName.VIEWER,
            is_app_admin=True,
        )
        catalog = ApiKeyService(MagicMock()).scope_catalog(ctx)
        assert "runs:view" not in catalog.scopes
        assert "api_keys:create" not in catalog.scopes


class TestCreating:
    async def test_an_expiry_in_the_past_is_refused_on_its_field(self) -> None:
        with pytest.raises(BadRequestError) as refused:
            await ApiKeyService(MagicMock()).create(
                _ctx(),
                ApiKeyCreate(
                    name="x",
                    scopes=[Perm.AGENTS_VIEW],
                    expires_at=datetime.now(UTC) - timedelta(days=1),
                ),
            )
        assert refused.value.details["fields"][0]["field"] == "expires_at"


class TestListing:
    async def test_a_manager_lists_every_key_and_a_member_their_own(self) -> None:
        listed = AsyncMock(return_value=[])
        with patch(f"{PATH}.api_key_repo.list_for_organization", new=listed):
            await ApiKeyService(MagicMock()).list_keys(_ctx(OrgRoleName.ADMIN))
            member = _ctx(OrgRoleName.MEMBER)
            await ApiKeyService(MagicMock()).list_keys(member)

        assert listed.await_args_list[0].kwargs["user_id"] is None
        assert listed.await_args_list[1].kwargs["user_id"] == member.user_id


class TestRevoking:
    @pytest.mark.security
    async def test_somebody_else_s_key_reads_as_missing_without_manage(self) -> None:
        ctx = _ctx(OrgRoleName.MEMBER)
        other = _key(_ctx(), organization_id=ctx.organization_id)
        with (
            patch(f"{PATH}.api_key_repo.get", new=AsyncMock(return_value=other)),
            pytest.raises(NotFoundError),
        ):
            await ApiKeyService(MagicMock()).revoke(ctx, other.id)

    async def test_an_unknown_key_reads_as_missing(self) -> None:
        with (
            patch(f"{PATH}.api_key_repo.get", new=AsyncMock(return_value=None)),
            pytest.raises(NotFoundError),
        ):
            await ApiKeyService(MagicMock()).revoke(_ctx(), uuid.uuid4())

    async def test_a_manager_revokes_anybody_s_and_a_second_revoke_records_nothing(
        self, _no_housekeeping: AsyncMock
    ) -> None:
        ctx = _ctx(OrgRoleName.ADMIN)
        revoked = _key(_ctx(), organization_id=ctx.organization_id)

        async def update(_db: object, *, key: ApiKey, update_data: dict[str, Any]) -> ApiKey:
            for name, value in update_data.items():
                setattr(key, name, value)
            return key

        audit = AsyncMock()
        issuer = User(id=revoked.user_id, email="ada@example.com", hashed_password="x")
        with (
            patch(f"{PATH}.api_key_repo.get", new=AsyncMock(return_value=revoked)),
            patch(f"{PATH}.api_key_repo.update", new=update),
            patch(f"{PATH}.user_repo.get_by_id", new=AsyncMock(side_effect=[issuer, None])),
            patch(f"{PATH}.record_audit", new=audit),
            patch(f"{PATH}.hold_housekeeping_then_audit", new=AsyncMock()) as hold,
            patch(f"{PATH}.hold_subject", new=AsyncMock()) as before_the_row,
        ):
            first = await ApiKeyService(MagicMock()).revoke(ctx, revoked.id)
            second = await ApiKeyService(MagicMock()).revoke(ctx, revoked.id)

        assert first.status == "revoked"
        assert first.issuer_email == "ada@example.com"
        assert second.issuer_email == ""
        audit.assert_awaited_once()
        hold.assert_awaited_once()
        before_the_row.assert_awaited_once_with(
            ANY, LockScope.HOUSEKEEPING_PER_ORGANIZATION, ctx.organization_id
        )
        _no_housekeeping.assert_awaited_once_with(
            ctx.organization_id,
            resource_type="api_key",
            resource_id=revoked.id,
            actor_user_id=ctx.subject_id,
            change=None,
        )


class TestDrawingAPrefix:
    """The visible prefix is unique across every key, OAuth token and run credential (Codex review of #2062)."""

    async def test_a_taken_prefix_is_drawn_again(self) -> None:
        with (
            patch(f"{PATH}.api_key_repo.prefix_taken", new=AsyncMock(side_effect=[True, False])),
            patch(f"{PATH}.secrets.token_hex", side_effect=["0000aaaa", "1111bbbb"]),
        ):
            prefix = await ApiKeyService(MagicMock())._free_prefix()

        assert prefix == "aos_1111bbbb"

    async def test_a_namespace_with_no_room_is_a_defect_not_a_loop(self) -> None:
        from app.core.exceptions import InternalError

        taken = AsyncMock(return_value=True)
        with (
            patch(f"{PATH}.api_key_repo.prefix_taken", new=taken),
            pytest.raises(InternalError),
        ):
            await ApiKeyService(MagicMock())._free_prefix()

        assert taken.await_count == 5


class TestAuthenticating:
    async def test_an_unknown_prefix_is_refused(self) -> None:
        with (
            patch(f"{PATH}.api_key_repo.get_by_prefix", new=AsyncMock(return_value=None)),
            pytest.raises(AuthenticationError),
        ):
            await ApiKeyService(MagicMock()).authenticate("aos_00000000secret")

    @pytest.mark.security
    async def test_a_deactivated_issuer_is_refused(self) -> None:
        import hashlib

        raw = "aos_0123abcdsecret"
        ctx = _ctx()
        key = _key(ctx, key_hash=hashlib.sha256(raw.encode()).hexdigest())
        issuer = User(id=ctx.user_id, email="a@example.com", hashed_password="x", is_active=False)
        with (
            patch(f"{PATH}.api_key_repo.get_by_prefix", new=AsyncMock(return_value=key)),
            patch(f"{PATH}.member_repo.get_active", new=AsyncMock(return_value=MagicMock())),
            patch(f"{PATH}.user_repo.get_by_id", new=AsyncMock(return_value=issuer)),
            patch(f"{PATH}.organization_repo.get_by_id", new=AsyncMock(return_value=MagicMock())),
            pytest.raises(AuthenticationError),
        ):
            await ApiKeyService(MagicMock()).authenticate(raw)

    def test_a_key_is_told_apart_from_a_session_token_by_its_prefix(self) -> None:
        assert is_api_key("aos_0123abcdsecret")
        assert not is_api_key("eyJhbGciOiJIUzI1NiJ9.e30.x")


class TestThePublicSurface:
    def test_a_route_is_public_only_through_its_router_and_can_opt_out(self) -> None:
        async def endpoint() -> None:
            return None

        public = APIRoute("/x", endpoint, dependencies=[PUBLIC])
        internal = APIRoute("/y", endpoint, dependencies=[PUBLIC], openapi_extra=INTERNAL)
        console = APIRoute("/z", endpoint)

        assert is_public_route(public)
        assert not is_public_route(internal)
        assert not is_public_route(console)
        assert not is_public_route(None)

    def test_every_public_route_authorizes_through_the_auth_context(self) -> None:
        """A public route reading `CurrentUser` alone would take a key's issuer at
        their full role, past the key's scopes. So every authenticated public route
        must reach `get_auth_context` or `get_path_org_context`, which are where the
        narrowed context is returned, reject delegated callers at the explicit
        personal-session boundary, or hold a key to its scopes through
        `personal_key_needs` (a person's own display settings)."""
        from app.api.deps import (
            get_auth_context,
            get_current_user,
            get_path_org_context,
            require_personal_onboarding_session,
        )
        from app.main import app

        def calls(dependant: Any) -> set[Any]:
            found = {dependant.call}
            for child in dependant.dependencies:
                found |= calls(child)
            return found

        def routes(entries: Any) -> Any:
            for entry in entries:
                if hasattr(entry, "effective_route_contexts"):
                    for context in entry.effective_route_contexts():
                        yield context.original_route
                else:
                    yield entry

        public = [route for route in routes(app.routes) if is_public_route(route)]
        assert public
        for route in public:
            reached = calls(route.dependant)
            if get_current_user in reached:
                key_checked = any(
                    getattr(call, "__qualname__", "").startswith("personal_key_needs.")
                    for call in reached
                )
                assert key_checked or reached & {
                    get_auth_context,
                    get_path_org_context,
                    require_personal_onboarding_session,
                }, route.path


class TestRunAgent:
    @pytest.mark.security
    async def test_a_session_names_no_run_agent(self) -> None:
        with patch(f"{PATH}.api_key_repo.get", new=AsyncMock()) as get_key:
            assert await ApiKeyService(MagicMock()).run_agent_id(_ctx()) is None

        get_key.assert_not_awaited()

    @pytest.mark.security
    async def test_a_person_issued_key_or_oauth_token_names_no_run_agent(self) -> None:
        ctx = replace(_ctx(), api_key_id=uuid.uuid4(), key_internal=False)
        with patch(f"{PATH}.api_key_repo.get", new=AsyncMock()) as get_key:
            assert await ApiKeyService(MagicMock()).run_agent_id(ctx) is None

        get_key.assert_not_awaited()

    @pytest.mark.security
    async def test_a_row_that_is_not_internal_names_no_run_agent(self) -> None:
        ctx = replace(_ctx(), api_key_id=uuid.uuid4(), key_internal=True)
        row = _key(ctx, internal=False, source_agent_id=uuid.uuid4())
        with patch(f"{PATH}.api_key_repo.get", new=AsyncMock(return_value=row)):
            assert await ApiKeyService(MagicMock()).run_agent_id(ctx) is None

    @pytest.mark.security
    async def test_a_run_agent_outside_the_callers_organization_is_not_named(self) -> None:
        ctx = replace(_ctx(), api_key_id=uuid.uuid4(), key_internal=True)
        row = _key(ctx, internal=True, source_agent_id=uuid.uuid4())
        with (
            patch(f"{PATH}.api_key_repo.get", new=AsyncMock(return_value=row)),
            patch(f"{PATH}.agent_repo.get", new=AsyncMock(return_value=None)) as get_agent,
        ):
            assert await ApiKeyService(MagicMock()).run_agent_id(ctx) is None

        assert get_agent.await_args.kwargs["organization_id"] == ctx.organization_id

    async def test_a_run_credential_without_an_agent_names_none(self) -> None:
        ctx = replace(_ctx(), api_key_id=uuid.uuid4(), key_internal=True)
        row = _key(ctx, internal=True, source_agent_id=None)
        with patch(f"{PATH}.api_key_repo.get", new=AsyncMock(return_value=row)):
            assert await ApiKeyService(MagicMock()).run_agent_id(ctx) is None

    async def test_a_run_credential_names_the_agent_it_was_minted_for(self) -> None:
        ctx = replace(_ctx(), api_key_id=uuid.uuid4(), key_internal=True)
        agent_id = uuid.uuid4()
        row = _key(ctx, internal=True, source_agent_id=agent_id)
        with (
            patch(f"{PATH}.api_key_repo.get", new=AsyncMock(return_value=row)),
            patch(f"{PATH}.agent_repo.get", new=AsyncMock(return_value=MagicMock(id=agent_id))),
        ):
            assert await ApiKeyService(MagicMock()).run_agent_id(ctx) == agent_id


class TestContextForKey:
    @pytest.mark.security
    async def test_deferred_rebuild_drops_deployment_admin_even_for_app_admin_issuer(
        self,
    ) -> None:
        """F-108: context_for_key must not re-admit deployment-admin bypass."""
        ctx = _ctx(OrgRoleName.OWNER)
        row = _key(
            ctx,
            scopes=[Perm.AGENTS_RUN.value, DEPLOYMENT_ADMIN_SCOPE],
            oauth_grant_id=uuid.uuid4(),
            internal=False,
        )
        issuer = User(
            id=ctx.user_id,
            email="admin@example.com",
            hashed_password="x",
            is_active=True,
            is_app_admin=True,
        )
        membership = MagicMock(role=OrgRoleName.OWNER.value)
        organization = MagicMock(id=ctx.organization_id)
        with (
            patch(f"{PATH}.api_key_repo.get", new=AsyncMock(return_value=row)),
            patch(f"{PATH}.member_repo.get_active", new=AsyncMock(return_value=membership)),
            patch(f"{PATH}.user_repo.get_by_id", new=AsyncMock(return_value=issuer)),
            patch(f"{PATH}.organization_repo.get_by_id", new=AsyncMock(return_value=organization)),
            patch(f"{PATH}.require_confirmed_address", new=AsyncMock()),
        ):
            rebuilt = await ApiKeyService(MagicMock()).context_for_key(
                row.id, organization_id=ctx.organization_id
            )

        assert rebuilt.is_app_admin is True
        assert rebuilt.deployment_admin_granted is False
        assert PrincipalService.app_admin_bypass_for(rebuilt) is False


def test_an_unexpected_scope_catalog_denial_never_returns_scopes() -> None:
    from app.services.authz.types import Decision, Reason

    with (
        patch(f"{PATH}.AuthorizationService.decide", return_value=Decision(Reason.PERSON_ONLY)),
        pytest.raises(AuthorizationError) as refused,
    ):
        ApiKeyService(MagicMock()).scope_catalog(_ctx())
    assert refused.value.details == {"reason": "person_only"}
