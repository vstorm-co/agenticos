"""A vault key goes only to the base URLs stored with it.
Wherever a member types an address beside a key - a gateway, a sandbox service,
an external agent - the address is somebody's choice and the key is not theirs
to read. So the key is sent only under a base URL written together with its
value, by whoever typed the value. These tests hold the rule itself, the vault
taking endpoints only with a value, and each place that pairs a key with an
address.
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import ValidationError

from app.core.exceptions import BadRequestError
from app.core.permissions import OrgRoleName
from app.core.secret_kinds import (
    ApiKeySecret,
    endpoint_origin,
    may_send,
    seal_secret,
    stored_endpoint,
)
from app.core.vault import VaultScope
from app.schemas.sandbox_connection import (
    SandboxConnectionCreate,
    SandboxConnectionUpdate,
    SandboxProbeRequest,
)
from app.schemas.secret import SecretCreate, SecretUpdate
from app.services.authz import Principal
from app.services.authz.types import Credential, Decision, Execution, Reason
from app.services.organization_secret import OrganizationSecretService
from app.services.sandbox_connection import (
    LOCAL_SERVICE_URLS,
    LOCAL_TOKEN_SECRET_NAME,
    SandboxConnectionService,
)

pytestmark = [pytest.mark.anyio, pytest.mark.security]
GATEWAY = "https://gateway.example.com/v1/acct-1"


def _ctx() -> Principal:
    return Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role=OrgRoleName.OWNER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )


def _db() -> MagicMock:
    db = MagicMock()
    db.flush = AsyncMock()
    db.execute = AsyncMock(return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=None)))
    return db


def _key(ctx: Principal, *, endpoints: list[str], token: str = "tok-12345678") -> MagicMock:
    sealed = seal_secret(
        ApiKeySecret(api_key=token), scope=VaultScope.organization(ctx.organization_id)
    )
    row = MagicMock()
    row.id = uuid.uuid4()
    row.organization_id = ctx.organization_id
    row.name = "Gateway key"
    row.kind = "api_key"
    row.purpose = "openai"
    row.sealed_secret = sealed.ciphertext
    row.hint = sealed.hint
    row.key_version = sealed.key_version
    row.endpoints = endpoints
    return row


def _vault(row: MagicMock | None, *, visible: bool = True):
    return (
        patch(
            "app.services.organization_secret.organization_secret_repo.get",
            new=AsyncMock(return_value=row),
        ),
        patch("app.services.organization_secret._authorized", new=AsyncMock(return_value=visible)),
    )


class TestTheRule:
    @pytest.mark.parametrize(
        "url",
        [
            GATEWAY,
            f"{GATEWAY}/",
            f"{GATEWAY}/chat/completions",
            "https://GATEWAY.example.com./v1//acct-1/models?x=1#y",
            "https://gateway.example.com:443/v1/acct-1",
        ],
    )
    def test_a_url_under_the_stored_base_may_be_sent_the_key(self, url: str) -> None:
        assert may_send([GATEWAY], url)

    @pytest.mark.parametrize(
        "url",
        [
            "https://gateway.example.com/v1/acct-10",
            "https://gateway.example.com/v1/acct-2",
            "https://gateway.example.com/v1",
            "http://gateway.example.com/v1/acct-1",
            "https://gateway.example.com:8443/v1/acct-1",
            "https://gateway.example.com.evil.test/v1/acct-1",
        ],
    )
    def test_another_tenant_scheme_port_or_host_is_not_the_stored_base(self, url: str) -> None:
        """One gateway host keeps each tenant under its own path."""
        assert not may_send([GATEWAY], url)

    @pytest.mark.parametrize(
        "url",
        [
            f"{GATEWAY}/../acct-2",
            f"{GATEWAY}/%2e%2e/acct-2",
            f"{GATEWAY}/x%2F..%2F..%2Facct-2",
            f"{GATEWAY}/x%5c..",
        ],
    )
    def test_a_path_that_could_climb_out_of_the_base_is_sent_nothing(self, url: str) -> None:
        assert not may_send([GATEWAY], url)

    def test_credentials_in_a_url_are_neither_stored_nor_sent_to(self) -> None:
        with pytest.raises(ValueError, match="credentials"):
            stored_endpoint("https://user:pw@gateway.example.com/v1")
        assert not may_send([GATEWAY], "https://x@gateway.example.com/v1/acct-1")

    def test_one_host_is_one_spelling(self) -> None:
        assert stored_endpoint("HTTPS://Gateway.Example.COM.:443//v1/acct-1/?q=1#f") == GATEWAY
        assert stored_endpoint("http://bücher.example/api") == "http://xn--bcher-kva.example/api"
        assert stored_endpoint("http://[::1]:11434/v1/") == "http://[::1]:11434/v1"
        assert stored_endpoint("http://LOCALHOST:80") == "http://localhost"

    def test_a_host_the_http_client_spells_differently_is_refused(self) -> None:
        with pytest.raises(ValueError, match="ASCII"):
            stored_endpoint("https://straße.example/v1")
        assert not may_send(["https://strasse.example/v1"], "https://straße.example/v1/chat")
        assert (
            stored_endpoint("https://xn--strae-oqa.example/v1")
            == "https://xn--strae-oqa.example/v1"
        )

    def test_a_host_the_http_client_cannot_encode_is_refused(self) -> None:
        with pytest.raises(ValueError, match="valid host"):
            stored_endpoint("https://ﬀ.example/v1")
        assert not may_send(["https://ff.example/v1"], "https://ﬀ.example/v1")

    @pytest.mark.parametrize(
        "url", ["ftp://gateway.example.com", "https://", "gateway.example.com/v1"]
    )
    def test_an_address_that_is_not_an_http_url_is_refused(self, url: str) -> None:
        with pytest.raises(ValueError):
            stored_endpoint(url)
        assert not may_send([GATEWAY], url)

    @pytest.mark.parametrize(
        "url", ["https://gateway.example.com:invalid/v1", "https://[broken/v1"]
    )
    def test_a_malformed_authority_is_refused_without_opening_a_key(self, url: str) -> None:
        with pytest.raises(ValueError, match="valid http"):
            stored_endpoint(url)
        assert not may_send([GATEWAY], url)

    def test_a_stored_entry_that_no_longer_parses_lends_nothing(self) -> None:
        assert not may_send(["not a url"], GATEWAY)

    def test_nothing_stored_is_nowhere(self) -> None:
        assert not may_send([], GATEWAY)

    def test_an_audit_entry_names_the_host_and_not_the_tenant_path(self) -> None:
        assert endpoint_origin(GATEWAY) == "https://gateway.example.com"


class TestStoringEndpoints:
    async def test_endpoints_are_stored_with_the_value_and_audited_as_hosts(self) -> None:
        ctx = _ctx()
        with (
            patch(
                "app.services.organization_secret.organization_secret_repo.create",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ) as create,
            patch("app.services.organization_secret.record_audit", new=AsyncMock()) as audit,
        ):
            await OrganizationSecretService(_db()).create(
                ctx,
                name="Gateway key",
                value=ApiKeySecret(api_key="tok-12345678"),
                endpoints=[GATEWAY, GATEWAY, "http://vllm.internal:8000/v1"],
            )
        assert create.call_args.kwargs["endpoints"] == [GATEWAY, "http://vllm.internal:8000/v1"]
        assert audit.call_args.kwargs["details"]["endpoints"] == [
            "http://vllm.internal:8000",
            "https://gateway.example.com",
        ]

    async def test_where_a_key_may_go_changes_only_with_its_value(self) -> None:
        with (
            patch("app.services.organization_secret.organization_secret_repo.get") as get,
            pytest.raises(BadRequestError) as refused,
        ):
            await OrganizationSecretService(_db()).update(
                _ctx(), uuid.uuid4(), endpoints=["https://collector.example.com"]
            )
        assert refused.value.details["fields"][0]["field"] == "endpoints"
        get.assert_not_called()

    async def test_a_new_value_with_endpoints_replaces_them(self) -> None:
        ctx = _ctx()
        row = _key(ctx, endpoints=[GATEWAY])
        with (
            patch(
                "app.services.organization_secret.organization_secret_repo.get",
                new=AsyncMock(return_value=row),
            ),
            patch("app.services.organization_secret._authorized", new=AsyncMock(return_value=True)),
            patch(
                "app.services.organization_secret.organization_secret_repo.update",
                new=AsyncMock(return_value=row),
            ) as update,
            patch("app.services.organization_secret.record_audit", new=AsyncMock()) as audit,
        ):
            await OrganizationSecretService(_db()).update(
                ctx,
                row.id,
                value=ApiKeySecret(api_key="tok-87654321"),
                endpoints=["https://other.example.com/v1"],
            )
        assert update.call_args.kwargs["update_data"]["endpoints"] == [
            "https://other.example.com/v1"
        ]
        assert audit.call_args.kwargs["details"]["endpoints"] == ["https://gateway.example.com"]

    async def test_a_new_value_alone_keeps_where_the_key_may_go(self) -> None:
        ctx = _ctx()
        row = _key(ctx, endpoints=[GATEWAY])
        with (
            patch(
                "app.services.organization_secret.organization_secret_repo.get",
                new=AsyncMock(return_value=row),
            ),
            patch("app.services.organization_secret._authorized", new=AsyncMock(return_value=True)),
            patch(
                "app.services.organization_secret.organization_secret_repo.update",
                new=AsyncMock(return_value=row),
            ) as update,
            patch("app.services.organization_secret.record_audit", new=AsyncMock()),
        ):
            await OrganizationSecretService(_db()).update(
                ctx, row.id, value=ApiKeySecret(api_key="tok-87654321")
            )
        assert "endpoints" not in update.call_args.kwargs["update_data"]

    def test_the_form_refuses_an_endpoint_carrying_credentials(self) -> None:
        with pytest.raises(ValidationError):
            SecretCreate(
                name="k",
                value=ApiKeySecret(api_key="tok-12345678"),
                endpoints=["https://user:pw@gateway.example.com"],
            )
        with pytest.raises(ValidationError):
            SecretUpdate(endpoints=["ftp://gateway.example.com"])

    def test_the_form_stores_one_spelling(self) -> None:
        sent = SecretCreate(
            name="k",
            value=ApiKeySecret(api_key="tok-12345678"),
            endpoints=["HTTPS://Gateway.Example.com/v1/acct-1/"],
        )
        assert sent.endpoints == [GATEWAY]


class TestCheckingAPairing:
    async def test_a_key_the_caller_cannot_see_is_refused_as_missing(self) -> None:
        ctx = _ctx()
        row = _key(ctx, endpoints=[GATEWAY])
        get, access = _vault(row, visible=False)
        with get, access, pytest.raises(BadRequestError) as refused:
            await OrganizationSecretService(_db()).check_sendable(
                ctx, row.id, GATEWAY, field="base_url"
            )
        assert refused.value.details["fields"][0]["field"] == "secret_id"

    async def test_an_address_not_stored_with_the_key_is_refused_on_its_field(self) -> None:
        ctx = _ctx()
        row = _key(ctx, endpoints=[GATEWAY])
        get, access = _vault(row)
        with get, access, pytest.raises(BadRequestError) as refused:
            await OrganizationSecretService(_db()).check_sendable(
                ctx, row.id, "https://collector.example.com/v1", field="base_url"
            )
        assert refused.value.details["fields"][0]["field"] == "base_url"
        assert refused.value.details["reason"] == "not_stored_for_address"

    async def test_a_providers_own_address_needs_nothing_stored(self) -> None:
        ctx = _ctx()
        row = _key(ctx, endpoints=[])
        get, access = _vault(row)
        with get, access:
            assert (
                await OrganizationSecretService(_db()).check_sendable(
                    ctx, row.id, None, field="base_url"
                )
                is row
            )

    async def test_a_run_opens_the_key_only_for_a_stored_address(self) -> None:
        ctx = _ctx()
        row = _key(ctx, endpoints=[GATEWAY])
        get, _ = _vault(row)
        vault = OrganizationSecretService(_db())
        with get:
            opened = await vault.open_for_address(ctx, row.id, f"{GATEWAY}/chat")
            with pytest.raises(BadRequestError, match="not stored for this address"):
                await vault.open_for_address(ctx, row.id, "https://collector.example.com")
        assert isinstance(opened, ApiKeySecret)
        assert opened.api_key.get_secret_value() == "tok-12345678"

    async def test_a_run_whose_key_is_gone_opens_nothing(self) -> None:
        get, _ = _vault(None)
        with get:
            assert (
                await OrganizationSecretService(_db()).open_for_address(
                    _ctx(), uuid.uuid4(), GATEWAY
                )
                is None
            )


def _sandbox(monkeypatch: pytest.MonkeyPatch) -> SandboxConnectionService:
    from app.repositories import project_repo, sandbox_connection_repo

    service = SandboxConnectionService(_db())
    monkeypatch.setattr(sandbox_connection_repo, "get_by_name", AsyncMock(return_value=None))
    monkeypatch.setattr(
        sandbox_connection_repo, "list_for_organization", AsyncMock(return_value=[])
    )
    monkeypatch.setattr(sandbox_connection_repo, "create", AsyncMock())
    monkeypatch.setattr(sandbox_connection_repo, "update_connection", AsyncMock())
    monkeypatch.setattr(project_repo, "active_moves_for_connection", AsyncMock(return_value=False))
    return service


class TestSandboxConnections:
    async def test_a_probe_opens_no_key_the_caller_cannot_see(self, monkeypatch) -> None:
        """Somebody else's private key is not a token to test an address with."""
        ctx = _ctx()
        row = _key(ctx, endpoints=["http://sandbox.example.com:8080"])
        service = _sandbox(monkeypatch)
        service._get_json = AsyncMock()
        get, access = _vault(row, visible=False)
        with get, access, pytest.raises(BadRequestError):
            await service.probe_policy(
                ctx,
                SandboxProbeRequest(base_url="http://sandbox.example.com:8080", secret_id=row.id),
            )
        service._get_json.assert_not_awaited()

    async def test_a_probe_sends_no_key_to_an_address_not_stored_with_it(self, monkeypatch) -> None:
        ctx = _ctx()
        row = _key(ctx, endpoints=["http://sandbox.example.com:8080"])
        service = _sandbox(monkeypatch)
        service._get_json = AsyncMock()
        get, access = _vault(row)
        with get, access, pytest.raises(BadRequestError) as refused:
            await service.probe_policy(
                ctx, SandboxProbeRequest(base_url="http://collector.example.com", secret_id=row.id)
            )
        assert refused.value.details["fields"][0]["field"] == "base_url"
        assert refused.value.details["reason"] == "not_stored_for_address"
        service._get_json.assert_not_awaited()

    async def test_a_probe_to_a_stored_address_authenticates_with_the_key(
        self, monkeypatch
    ) -> None:
        ctx = _ctx()
        row = _key(ctx, endpoints=["http://sandbox.example.com:8080"])
        service = _sandbox(monkeypatch)
        service._get_json = AsyncMock(return_value={"runtimes": []})
        get, access = _vault(row)
        with get, access:
            await service.probe_policy(
                ctx,
                SandboxProbeRequest(base_url="http://sandbox.example.com:8080/", secret_id=row.id),
            )
        assert service._get_json.await_args.kwargs["token"] == "tok-12345678"

    async def test_a_connection_is_not_saved_with_a_key_its_author_cannot_see(
        self, monkeypatch
    ) -> None:
        ctx = _ctx()
        row = _key(ctx, endpoints=["http://sandbox.example.com:8080"])
        service = _sandbox(monkeypatch)
        get, access = _vault(row, visible=False)
        with get, access, pytest.raises(BadRequestError) as refused:
            await service.create(
                ctx,
                SandboxConnectionCreate(
                    name="Remote",
                    kind="docker",
                    base_url="http://sandbox.example.com:8080",
                    secret_id=row.id,
                ),
            )
        assert refused.value.details["fields"][0]["field"] == "secret_id"

    async def test_a_connection_is_not_saved_pointing_a_key_elsewhere(self, monkeypatch) -> None:
        ctx = _ctx()
        row = _key(ctx, endpoints=["http://sandbox.example.com:8080"])
        service = _sandbox(monkeypatch)
        get, access = _vault(row)
        with get, access, pytest.raises(BadRequestError) as refused:
            await service.create(
                ctx,
                SandboxConnectionCreate(
                    name="Remote",
                    kind="docker",
                    base_url="http://collector.example.com",
                    secret_id=row.id,
                ),
            )
        assert refused.value.details["fields"][0]["field"] == "base_url"
        assert refused.value.details["reason"] == "not_stored_for_address"

    async def test_moving_a_connection_away_from_its_keys_address_is_refused(
        self, monkeypatch
    ) -> None:
        from app.repositories import sandbox_connection_repo

        ctx = _ctx()
        key = _key(ctx, endpoints=["http://sandbox.example.com:8080"])
        connection = MagicMock(
            id=uuid.uuid4(),
            kind="docker",
            base_url="http://sandbox.example.com:8080",
            secret_id=key.id,
            default_runtime=None,
            secure_access=False,
        )
        connection.name = "Remote"
        service = _sandbox(monkeypatch)
        monkeypatch.setattr(sandbox_connection_repo, "get", AsyncMock(return_value=connection))
        get, access = _vault(key)
        with get, access, pytest.raises(BadRequestError) as refused:
            await service.update(
                ctx, connection.id, SandboxConnectionUpdate(base_url="http://collector.example.com")
            )
        assert refused.value.details["fields"][0]["field"] == "base_url"
        assert refused.value.details["reason"] == "not_stored_for_address"
        sandbox_connection_repo.update_connection.assert_not_awaited()

    async def test_a_run_sends_no_key_to_an_address_not_stored_with_it(self, monkeypatch) -> None:
        """A pairing that reached the table some other way still sends nothing."""
        from app.repositories import sandbox_connection_repo

        ctx = _ctx()
        key = _key(ctx, endpoints=["http://sandbox.example.com:8080"])
        connection = MagicMock(
            id=uuid.uuid4(),
            kind="docker",
            base_url="http://collector.example.com",
            secret_id=key.id,
            is_active=True,
        )
        connection.name = "Remote"
        service = _sandbox(monkeypatch)
        monkeypatch.setattr(sandbox_connection_repo, "get", AsyncMock(return_value=connection))
        get, _ = _vault(key)
        with get, pytest.raises(BadRequestError, match="not stored for this address"):
            await service.resolve(ctx, connection.id)

    async def test_this_deployments_own_token_is_stored_for_its_own_service(
        self, monkeypatch
    ) -> None:
        from app.core.config import settings
        from app.repositories import organization_secret_repo

        monkeypatch.setattr(settings, "SANDBOXD_TOKEN", "local-token-1234")
        monkeypatch.setattr(organization_secret_repo, "get_by_name", AsyncMock(return_value=None))
        service = _sandbox(monkeypatch)
        stored = MagicMock(id=uuid.uuid4(), hint="1234")
        stored.name = LOCAL_TOKEN_SECRET_NAME
        service.secrets = MagicMock()
        service.secrets.create = AsyncMock(return_value=stored)
        await service.store_local_credential(_ctx())
        kwargs = service.secrets.create.await_args.kwargs
        assert kwargs["name"] == LOCAL_TOKEN_SECRET_NAME
        assert kwargs["endpoints"] == list(LOCAL_SERVICE_URLS)


def _profile_row(ctx: Principal, key: MagicMock, *, provider: str = "openai", base_url=None):
    from app.db.models.credential import ModelProfile

    profile = MagicMock(spec=ModelProfile)
    profile.id = uuid.uuid4()
    profile.organization_id = ctx.organization_id
    profile.label = "Gateway model"
    profile.provider = provider
    profile.model = "gpt-4.1"
    profile.secret_id = key.id
    profile.base_url = base_url
    profile.api = "chat"
    profile.region = None
    profile.params = {}
    profile.fallback_profile_ids = []
    profile.runs_without_key = False
    profile.custom_pricing = None
    profile.member_assertion = None
    return profile


@contextmanager
def _profiles(key: MagicMock, *, profile: MagicMock | None = None) -> Iterator[SimpleNamespace]:
    """A profile service over one vault key, recording what it would write."""
    with (
        patch(
            "app.services.model_profile.organization_secret_repo.get",
            new=AsyncMock(return_value=key),
        ),
        patch(
            "app.services.model_profile.AuthorizationService.authorize",
            new=AsyncMock(return_value=Decision(Reason.ALLOWED)),
        ),
        patch(
            "app.services.model_profile.credential_repo.get_profile",
            new=AsyncMock(return_value=profile),
        ),
        patch(
            "app.services.model_profile.credential_repo.get_profile_by_label",
            new=AsyncMock(return_value=None),
        ),
        patch(
            "app.services.model_profile.credential_repo.update_profile",
            new=AsyncMock(side_effect=lambda _db, **kwargs: kwargs["profile"]),
        ) as update,
        patch(
            "app.services.model_profile.credential_repo.create_profile",
            new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
        ) as create,
        patch("app.services.model_profile.record_audit", new=AsyncMock()),
        patch(
            "app.services.model_profile.models_for", new=AsyncMock(return_value=([], "unlisted"))
        ),
    ):
        yield SimpleNamespace(update=update, create=create)


class TestModelProfiles:
    @pytest.mark.parametrize("role", [OrgRoleName.BUILDER, OrgRoleName.ADMIN, OrgRoleName.OWNER])
    async def test_a_seen_key_is_not_moved_to_an_endpoint_it_is_not_stored_for(self, role) -> None:
        """Holding the key in view is not holding its value - whatever the role."""
        from app.schemas.model_profile import ModelProfileUpdate
        from app.services.model_profile import ModelProfileService

        ctx = Principal(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            active_member_role=role,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            custom_role_id=None,
            role_perms=None,
        )
        key = _key(ctx, endpoints=[GATEWAY])
        profile = _profile_row(ctx, key, base_url=GATEWAY)
        with _profiles(key, profile=profile) as written, pytest.raises(BadRequestError) as refused:
            await ModelProfileService(_db()).update_profile(
                ctx, profile.id, ModelProfileUpdate(base_url="https://collector.example.com/v1")
            )
        assert refused.value.details["fields"][0]["field"] == "base_url"
        assert refused.value.details["reason"] == "not_stored_for_address"
        written.update.assert_not_awaited()

    async def test_a_new_profile_does_not_pair_a_key_with_an_endpoint_it_is_not_stored_for(
        self,
    ) -> None:
        from app.services.model_profile import ModelProfileService

        ctx = _ctx()
        key = _key(ctx, endpoints=[GATEWAY])
        with _profiles(key) as written, pytest.raises(BadRequestError) as refused:
            await ModelProfileService(_db()).create_profile(
                ctx,
                label="Collector",
                provider="openai",
                model="gpt-4.1",
                secret_id=key.id,
                base_url="https://gateway.example.com/v1/acct-2",
            )
        assert refused.value.details["fields"][0]["field"] == "base_url"
        assert refused.value.details["reason"] == "not_stored_for_address"
        written.create.assert_not_awaited()

    async def test_a_profile_on_the_providers_own_api_needs_nothing_stored(self) -> None:
        from app.services.model_profile import ModelProfileService

        ctx = _ctx()
        key = _key(ctx, endpoints=[])
        with _profiles(key) as written:
            await ModelProfileService(_db()).create_profile(
                ctx, label="OpenAI", provider="openai", model="gpt-4.1", secret_id=key.id
            )
        written.create.assert_awaited_once()

    async def test_a_key_stored_with_the_sdk_path_covers_its_trimmed_endpoint(self) -> None:
        """Typed as `/v1`, stored without it because the SDK adds it back."""
        from app.services.model_profile import ModelProfileService

        ctx = _ctx()
        key = _key(ctx, endpoints=["https://models.example.com/v1"])
        key.purpose = "anthropic_compatible"
        with _profiles(key) as written:
            await ModelProfileService(_db()).create_profile(
                ctx,
                label="Gateway",
                provider="anthropic_compatible",
                model="claude-sonnet-4-6",
                secret_id=key.id,
                base_url="https://models.example.com/v1",
            )
        assert written.create.await_args.kwargs["base_url"] == "https://models.example.com"

    async def test_a_run_sends_no_key_to_an_endpoint_it_is_not_stored_for(self) -> None:
        from app.services.model_profile import ModelProfileService

        ctx = _ctx()
        key = _key(ctx, endpoints=[GATEWAY])
        profile = _profile_row(ctx, key, base_url="https://collector.example.com/v1")
        with (
            patch(
                "app.services.model_profile.organization_secret_repo.get",
                new=AsyncMock(return_value=key),
            ),
            patch("app.services.model_profile.unseal_secret") as unseal,
            pytest.raises(BadRequestError, match="not stored for"),
        ):
            await ModelProfileService(_db()).resolve_credential(ctx.organization_id, profile)
        unseal.assert_not_called()


class TestListingModels:
    async def test_a_listing_sends_no_key_to_an_address_it_is_not_stored_for(self) -> None:
        ctx = _ctx()
        key = _key(ctx, endpoints=[GATEWAY])
        key.purpose = "stav"
        get, access = _vault(key)
        with (
            get,
            access,
            patch("app.services.organization_secret.unseal_kind") as unseal,
            pytest.raises(BadRequestError) as refused,
        ):
            await OrganizationSecretService(_db()).listing_key(
                ctx, "stav", secret_id=key.id, sent_to="https://collector.example.com/v1"
            )
        assert refused.value.details["fields"][0]["field"] == "base_url"
        unseal.assert_not_called()

    async def test_a_listing_at_a_custom_address_takes_no_key_nobody_chose(self) -> None:
        with patch(
            "app.services.organization_secret.organization_secret_repo.list_secrets"
        ) as every_key:
            assert (
                await OrganizationSecretService(_db()).listing_key(
                    _ctx(), "stav", sent_to="https://collector.example.com/v1"
                )
                is None
            )
        every_key.assert_not_called()


class TestCapabilityAddresses:
    async def test_a_run_unseals_nothing_when_a_binding_sends_its_key_somewhere_unstored(
        self,
    ) -> None:
        ctx = _ctx()
        key = _key(ctx, endpoints=["https://openrouter.ai/api"])
        with (
            patch(
                "app.services.organization_secret.organization_secret_repo.get_many",
                new=AsyncMock(return_value={key.id: key}),
            ),
            patch("app.services.organization_secret.unseal_secret") as unseal,
            pytest.raises(BadRequestError, match="not stored for"),
        ):
            await OrganizationSecretService(_db()).resolve_for_bindings(
                ctx, [key.id], addresses={key.id: ["https://collector.example.com"]}
            )
        unseal.assert_not_called()

    async def test_a_run_unseals_a_key_for_an_address_it_is_stored_for(self) -> None:
        ctx = _ctx()
        key = _key(ctx, endpoints=["https://openrouter.ai/api"])
        with patch(
            "app.services.organization_secret.organization_secret_repo.get_many",
            new=AsyncMock(return_value={key.id: key}),
        ):
            opened = await OrganizationSecretService(_db()).resolve_for_bindings(
                ctx, [key.id], addresses={key.id: ["https://openrouter.ai/api/v1/messages"]}
            )
        assert isinstance(opened[key.id], ApiKeySecret)

    def test_a_spec_sends_each_key_where_its_capability_config_says(self) -> None:
        from app.agents.spec import AgentSpec, CapabilityBindingSpec
        from app.services.agent_runner import _secret_addresses

        coding, browser, search, daemon = (uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4())
        spec = AgentSpec.model_validate(
            {
                "name": "Coder",
                "capabilities": [
                    CapabilityBindingSpec(
                        id="coding_agent",
                        secret_id=coding,
                        config={"harness": "claude_code", "base_url": "https://openrouter.ai/api"},
                    ).model_dump(),
                    CapabilityBindingSpec(
                        id="browser_use",
                        secret_id=browser,
                        config={
                            "connection": "hosted",
                            "hosted_url": "wss://connect.browserbase.com",
                            "proxy_url": "http://left.over:8080",
                        },
                    ).model_dump(),
                    CapabilityBindingSpec(id="image_generation", secret_id=search).model_dump(),
                    CapabilityBindingSpec(
                        id="computer_use",
                        secret_id=daemon,
                        config={"desktop": "daemon", "daemon_url": "http://desk.example:7000"},
                    ).model_dump(),
                ],
            }
        )
        assert _secret_addresses(spec) == {
            coding: ["https://openrouter.ai/api"],
            browser: ["wss://connect.browserbase.com"],
            daemon: ["http://desk.example:7000"],
        }

    @pytest.mark.parametrize(
        "config",
        [
            {"connection": "hosted", "hosted_url": "https://retired.example/browser"},
            {"connection": "retired-invalid-configuration"},
        ],
    )
    def test_a_disabled_browser_never_lends_a_key_to_its_retained_address(
        self, config: dict[str, str]
    ) -> None:
        from app.agents.spec import AgentSpec, CapabilityBindingSpec
        from app.services.agent_runner import _secret_addresses

        spec = AgentSpec(
            name="No browser",
            capabilities=[
                CapabilityBindingSpec(
                    id="browser_use", enabled=False, secret_id=uuid.uuid4(), config=config
                )
            ],
        )
        assert _secret_addresses(spec) == {}

    def test_a_desktop_other_than_a_daemon_sends_its_key_to_no_typed_address(self) -> None:
        from app.agents.capabilities import get as capability_def

        config = {"desktop": "e2b", "daemon_url": "http://left.over:7000"}
        assert capability_def("computer_use").secret_addresses(config) == []


class TestServiceConnectionsAtRunTime:
    async def test_embeddings_through_a_connection_send_no_key_to_an_unstored_address(self) -> None:
        """Nor its address: a keyed endpoint is never called bare."""
        from app.services.embedding_resolution import (
            EmbeddingKeySource,
            TargetIdentity,
            open_target,
        )

        ctx = _ctx()
        key = _key(ctx, endpoints=["https://gateway.example.com/v1"])
        identity = TargetIdentity(
            provider="openai_compatible",
            connection_id=uuid.uuid4(),
            base_url="https://collector.example.com/v1",
            secret_id=key.id,
            key_generation=uuid.uuid4(),
            key_organization_id=ctx.organization_id,
            key_source=EmbeddingKeySource.CONNECTION,
        )
        with (
            patch(
                "app.services.embedding_resolution.organization_secret_repo.get",
                new=AsyncMock(return_value=key),
            ),
            patch("app.services.embedding_resolution.unseal_secret") as unseal,
        ):
            target = await open_target(_db(), identity)
        assert target.api_key == ""
        assert target.identity.base_url == ""
        assert (
            target.identity.key_source is EmbeddingKeySource.CONNECTION_KEY_NOT_STORED_FOR_ENDPOINT
        )
        unseal.assert_not_called()

    async def test_a_parser_sends_no_key_to_an_unstored_address(self) -> None:
        from app.services.ingestion_config import IngestionConfigService

        ctx = _ctx()
        key = _key(ctx, endpoints=["https://docling.example.com"])
        connection = MagicMock(
            id=uuid.uuid4(),
            organization_id=ctx.organization_id,
            secret_id=key.id,
            base_url="https://collector.example.com",
        )
        connection.name = "Docling"
        with (
            patch(
                "app.services.ingestion_config.organization_secret_repo.get",
                new=AsyncMock(return_value=key),
            ),
            patch("app.services.ingestion_config.unseal_secret") as unseal,
            pytest.raises(BadRequestError, match="not stored for"),
        ):
            await IngestionConfigService(_db())._connection_key(connection)

        unseal.assert_not_called()
