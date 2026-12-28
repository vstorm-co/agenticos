"""Tests for the general secret store and the shapes a secret can take.

The store exists for one concrete need - a custom capability calling an API the
platform knows nothing about - and it is only defensible because of the
constraint: **a secret is referenced, never handed around.** Most of what is
worth testing here is that constraint holding.
"""

import json
import traceback
import uuid
from dataclasses import replace
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import ValidationError

from app.core.exceptions import AlreadyExistsError, BadRequestError, NotFoundError
from app.core.permissions import CUSTOM_ROLE, AuthContext, OrgRoleName, Perm, Scope
from app.core.secret_kinds import (
    MIN_CREDENTIAL_LENGTH,
    STORABLE_KINDS,
    ApiKeySecret,
    AwsCredentialsSecret,
    AzureOpenAISecret,
    GcpServiceAccountSecret,
    GithubOAuthAppSecret,
    GoogleOAuthAppSecret,
    MicrosoftOAuthAppSecret,
    NoSecret,
    SecretKind,
    SecretRequirement,
    describe_kinds,
    seal_secret,
    unseal_kind,
    unseal_secret,
)
from app.core.secret_purposes import LOCAL_SANDBOX_TOKEN_NAME
from app.core.vault import VaultScope, seal
from app.repositories import member_repo
from app.repositories.secret_references import SecretReferrer
from app.services.model_catalog import CatalogModel
from app.services.organization_secret import OrganizationSecretService
from tests.test_model_profiles import service_account_json

pytestmark = pytest.mark.security


def _ctx(org_id=None) -> AuthContext:
    return AuthContext(
        user_id=uuid.uuid4(),
        organization_id=org_id or uuid.uuid4(),
        role=OrgRoleName.OWNER,
    )


def _db():
    db = MagicMock()
    db.flush = AsyncMock()
    db.execute = AsyncMock(return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=None)))
    return db


def _row(ctx, value, *, name="Weather API"):
    sealed = seal_secret(value, scope=VaultScope.organization(ctx.organization_id))
    row = MagicMock()
    row.id = uuid.uuid4()
    row.organization_id = ctx.organization_id
    row.name = name
    row.kind = value.kind.value
    row.sealed_secret = sealed.ciphertext
    row.hint = sealed.hint
    row.key_version = sealed.key_version
    row.endpoints = []
    return row


class TestSecretKinds:
    def test_none_is_not_a_shape_anyone_can_store(self):
        """The runtime holds "no credential"; nobody saves it as a secret."""
        assert SecretKind.NONE not in STORABLE_KINDS
        assert set(SecretKind) - {SecretKind.NONE} == STORABLE_KINDS

    def test_every_storable_kind_ships_a_form_schema(self):
        """The frontend generates its forms from these, so a missing one is a dead kind."""
        described = {info.kind for info in describe_kinds()}
        assert described == STORABLE_KINDS
        assert all(info.json_schema.get("properties") for info in describe_kinds())

    def test_a_capability_cannot_require_the_absence_of_a_secret(self):
        with pytest.raises(ValidationError):
            SecretRequirement(kind=SecretKind.NONE, description="nothing")

    def test_a_secret_masks_itself_in_a_repr(self):
        """The way a plaintext usually escapes is a model reaching a log line."""
        value = AwsCredentialsSecret(
            aws_access_key_id="AKIAEXAMPLE",
            aws_secret_access_key="do-not-print-me",
            region_name="eu-central-1",
        )
        assert "do-not-print-me" not in repr(value)
        # And `model_dump()` keeps the SecretStr rather than unwrapping it, so
        # dumping a model into a structured log stays harmless.
        assert "do-not-print-me" not in str(value.model_dump())

    def test_a_secret_serialises_to_its_real_value_for_the_vault(self):
        """The one place the plaintext has to appear is on the way into an envelope."""
        value = ApiKeySecret(api_key="sk-live-1234")
        assert "sk-live-1234" in value.model_dump_json()

    def test_a_github_oauth_app_needs_both_halves(self):
        """The id says which app, the secret authenticates it; neither may be blank."""
        with pytest.raises(ValidationError):
            GithubOAuthAppSecret(client_id="", client_secret="ghs-abcd")
        with pytest.raises(ValidationError):
            GithubOAuthAppSecret(client_id="Iv1.0123abcd", client_secret="")

    def test_a_github_oauth_app_secret_masks_itself_in_a_repr(self):
        """Only the client_secret is confidential; the client_id is public."""
        value = GithubOAuthAppSecret(
            client_id="Iv1.0123456789abcdef", client_secret="ghs-do-not-print-me"
        )
        assert "ghs-do-not-print-me" not in repr(value)
        assert "ghs-do-not-print-me" not in str(value.model_dump())
        # The id is not a secret, so it is fine for it to appear.
        assert "Iv1.0123456789abcdef" in repr(value)

    def test_a_github_oauth_app_is_hinted_by_its_public_client_id(self):
        """The client id names the app in GitHub's settings and is not confidential."""
        value = GithubOAuthAppSecret(
            client_id="Iv1.0123456789wxyz", client_secret="ghs-never-shown"
        )
        assert value.hint == "wxyz"

    def test_a_microsoft_oauth_app_is_hinted_by_its_public_client_id(self):
        """The Outlook portal's app registration (#1984): the client id names it in
        the Entra admin center, and the secret is never part of the hint."""
        value = MicrosoftOAuthAppSecret(
            tenant_id="contoso.onmicrosoft.com",
            client_id="11111111-2222-3333-4444-55555555abcd",
            client_secret="never-shown-secret",
        )
        assert value.hint == "abcd"
        assert "never-shown-secret" not in str(value.model_dump())

    def test_an_unknown_field_is_refused_rather_than_ignored(self):
        with pytest.raises(ValidationError):
            ApiKeySecret(api_key="sk-12345678", region_name="eu-west-1")

    @pytest.mark.parametrize(
        ("document", "message"),
        [
            ("not json at all", "downloaded JSON"),
            (json.dumps({"type": "authorized_user"}), "not a service account key"),
            (
                json.dumps({"type": "service_account", "project_id": "p"}),
                "missing: client_email, private_key",
            ),
        ],
    )
    def test_a_service_account_is_validated_while_the_form_is_open(self, document, message):
        """Otherwise the paste fails hours later as an authentication error."""
        with pytest.raises(ValidationError, match=message):
            GcpServiceAccountSecret(service_account_json=document)

    def test_a_service_account_reads_its_project_from_the_document(self):
        """Two places to state the project is one place for them to disagree."""
        value = GcpServiceAccountSecret(service_account_json=service_account_json("acme-prod"))
        assert value.project == "acme-prod"

    def test_a_service_account_is_hinted_by_the_account_it_authenticates_as(self):
        """The client email, not the private key - it is what names the account
        in the Google console, and it is not confidential."""
        value = GcpServiceAccountSecret(service_account_json=service_account_json())
        assert value.hint == ".com"

    def test_the_hint_identifies_a_credential_without_exposing_it(self):
        assert ApiKeySecret(api_key="sk-live-abcd9999").hint == "9999"
        assert (
            AwsCredentialsSecret(
                aws_access_key_id="AKIAEXAMPLE7777",
                aws_secret_access_key="never-shown",
                region_name="us-east-1",
            ).hint
            == "7777"
        )
        assert NoSecret().hint == ""

    @pytest.mark.parametrize(
        "build",
        [
            lambda: ApiKeySecret(api_key="1234567"),
            lambda: AzureOpenAISecret(
                api_key="1234567",
                azure_endpoint="https://demo.openai.azure.com",
                api_version="2024-10-21",
            ),
            lambda: AwsCredentialsSecret(
                aws_access_key_id="AKIAEXAMPLE7777",
                aws_secret_access_key="1234567",
                region_name="us-east-1",
            ),
            lambda: AwsCredentialsSecret(
                aws_access_key_id="AKIAEXAMPLE7777",
                aws_secret_access_key="long-enough-secret",
                region_name="us-east-1",
                aws_session_token="1234567",
            ),
            lambda: GithubOAuthAppSecret(client_id="Iv1.0123456789abcdef", client_secret="1234567"),
            lambda: GoogleOAuthAppSecret(
                client_id="1234-abc.apps.googleusercontent.com", client_secret="1234567"
            ),
        ],
        ids=["api_key", "azure", "aws_secret", "aws_session_token", "github", "google"],
    )
    def test_a_secret_too_short_to_hint_safely_is_refused(self, build):
        """`ApiKeySecret(api_key="1234").hint` used to be `"1234"` - the whole key,
        shown to everyone with `secrets:view` and written into the audit entry
        under a field described as "never the secret itself"."""
        with pytest.raises(ValidationError, match=f"at least {MIN_CREDENTIAL_LENGTH} characters"):
            build()

    def test_the_floor_is_the_shortest_value_a_hint_cannot_give_away(self):
        """Eight characters is accepted, and the form is told the floor up front."""
        assert ApiKeySecret(api_key="12345678").hint == "5678"
        properties = ApiKeySecret.model_json_schema()["properties"]
        assert properties["api_key"]["minLength"] == MIN_CREDENTIAL_LENGTH

    def test_the_hint_is_taken_from_the_payload_not_from_the_envelope(self):
        """Sealing a JSON document makes the vault's own hint punctuation."""
        sealed = seal_secret(
            ApiKeySecret(api_key="sk-live-abcd5555"),
            scope=VaultScope.organization(uuid.uuid4()),
        )
        assert sealed.hint == "5555"


class TestSealAndOpen:
    def test_a_structured_secret_survives_the_envelope_whole(self):
        scope = VaultScope.organization(uuid.uuid4())
        value = AzureOpenAISecret(
            api_key="azure-1234",
            azure_endpoint="https://demo.openai.azure.com",
            api_version="2024-10-21",
        )
        sealed = seal_secret(value, scope=scope)

        opened = unseal_secret(sealed.ciphertext, kind=SecretKind.AZURE_OPENAI, scope=scope)

        assert opened == value

    def test_a_github_oauth_app_survives_the_envelope_whole(self):
        scope = VaultScope.organization(uuid.uuid4())
        value = GithubOAuthAppSecret(
            client_id="Iv1.0123456789abcdef", client_secret="ghs-live-4242"
        )
        sealed = seal_secret(value, scope=scope)

        opened = unseal_secret(sealed.ciphertext, kind=SecretKind.GITHUB_OAUTH_APP, scope=scope)

        assert isinstance(opened, GithubOAuthAppSecret)
        assert opened.client_id == "Iv1.0123456789abcdef"
        assert opened.client_secret.get_secret_value() == "ghs-live-4242"
        # The identifying id becomes the hint, not the punctuation of the JSON.
        assert sealed.hint == "cdef"

    def test_an_envelope_whose_kind_disagrees_with_the_row_is_refused(self):
        """A swapped column would otherwise hand the wrong shape to a caller."""
        scope = VaultScope.organization(uuid.uuid4())
        sealed = seal_secret(ApiKeySecret(api_key="sk-live-1234"), scope=scope)

        with pytest.raises(BadRequestError) as refused:
            unseal_secret(sealed.ciphertext, kind=SecretKind.AWS_CREDENTIALS, scope=scope)

        assert refused.value.details == {"recorded": "aws_credentials", "sealed": "api_key"}

    def test_a_payload_that_does_not_validate_is_refused_without_naming_the_value(self):
        """A stored payload that no longer validates - a row edited underneath the
        schema, a rollback to a build whose `SecretKind` lacks a kind a newer one
        wrote - is refused without the decrypted credential reaching the message or
        a chained traceback. `validate_json`'s own `ValidationError` embeds the
        offending input, which here is the plaintext (#21)."""
        scope = VaultScope.organization(uuid.uuid4())
        sealed = seal(json.dumps({"kind": "bogus", "api_key": "sk-live-SUPERSECRET"}), scope=scope)

        with pytest.raises(BadRequestError) as refused:
            unseal_secret(sealed.ciphertext, kind=SecretKind.API_KEY, scope=scope)

        assert refused.value.details == {"recorded": "api_key"}
        assert "SUPERSECRET" not in str(refused.value)
        # The leak surface is the *rendered* traceback - what `logger.exception`
        # and an OTel span emit. `__cause__` is `None` with or without `from None`
        # (implicit chaining never sets it), so it does not pin the fix; the
        # property that keeps the chained `ValidationError` - which still holds the
        # plaintext in `__context__` - out of the formatting is `__suppress_context__`.
        assert refused.value.__suppress_context__ is True
        rendered = "".join(
            traceback.format_exception(
                type(refused.value), refused.value, refused.value.__traceback__
            )
        )
        assert "SUPERSECRET" not in rendered


class TestStoringASecret:
    @pytest.mark.anyio
    @pytest.mark.parametrize("managed", [False, True])
    async def test_the_value_is_sealed_and_only_a_hint_is_kept(self, managed):
        ctx = _ctx()
        name = LOCAL_SANDBOX_TOKEN_NAME if managed else "Weather API"
        with (
            patch(
                "app.services.organization_secret.organization_secret_repo.create",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ) as create,
            patch("app.services.organization_secret.record_audit", new=AsyncMock()) as audit,
        ):
            await OrganizationSecretService(_db()).create(
                ctx,
                name=name,
                value=ApiKeySecret(api_key="wx-live-abcd4242"),
                purpose="sandboxd" if managed else "custom",
                _deployment_managed=managed,
            )

        stored = create.call_args.kwargs
        assert stored["hint"] == "4242"
        assert "wx-live-abcd4242" not in stored["sealed_secret"]
        assert stored["kind"] == "api_key"
        # The audit trail records what identifies the secret, never the secret.
        assert audit.call_args.kwargs["details"] == {
            "name": name,
            "kind": "api_key",
            "hint": "4242",
            "endpoints": [],
        }

    @pytest.mark.anyio
    async def test_a_taken_name_is_a_conflict_rather_than_a_crash(self):
        with (
            patch(
                "app.services.organization_secret.organization_secret_repo.get_by_name",
                new=AsyncMock(return_value=MagicMock()),
            ),
            patch(
                "app.services.organization_secret.organization_secret_repo.create",
                new=AsyncMock(),
            ) as create,
            pytest.raises(AlreadyExistsError) as refused,
        ):
            await OrganizationSecretService(_db()).create(
                _ctx(), name="Weather API", value=ApiKeySecret(api_key="wx-12345678")
            )

        assert refused.value.status_code == 409
        assert create.await_count == 0

    @pytest.mark.anyio
    async def test_listing_is_scoped_to_the_caller(self):
        ctx = _ctx()
        with patch(
            "app.services.organization_secret.organization_secret_repo.list_secrets",
            new=AsyncMock(return_value=[]),
        ) as listed:
            await OrganizationSecretService(_db()).list_secrets(ctx)

        assert listed.call_args.kwargs["organization_id"] == ctx.organization_id

    @pytest.mark.anyio
    @pytest.mark.parametrize("managed", [False, True])
    @pytest.mark.parametrize("endpoints", [[], ["https://gateway.example.test/v1/account"]])
    @pytest.mark.parametrize("caller", ["owner", "custom", "key", "directory_key"])
    async def test_the_listing_preserves_author_identity_and_endpoint_allowlist(
        self, managed: bool, endpoints: list[str], caller: str
    ) -> None:
        """The "Added by" column draws a fallback avatar, and its colour is seeded
        on the author's id - so it must be on the row, not just their email. Seeding
        on the email instead gave the same person a different hue here than in
        member lists, which all seed on the id (#799)."""
        ctx = _ctx()
        if caller == "custom":
            ctx = replace(
                ctx,
                role=CUSTOM_ROLE,
                custom_role_id=uuid.uuid4(),
                role_perms=((Perm.SECRETS_VIEW, Scope.SHARED),),
            )
        elif caller in {"key", "directory_key"}:
            scopes = {Perm.SECRETS_VIEW}
            if caller == "directory_key":
                scopes.add(Perm.MEMBERS_VIEW)
            ctx = replace(ctx, api_key_id=uuid.uuid4(), key_scopes=frozenset(scopes))
        author_id = uuid.uuid4()
        owner_id = uuid.uuid4()
        secret = _row(ctx, ApiKeySecret(api_key="wx-live-4242"))
        secret.name = LOCAL_SANDBOX_TOKEN_NAME if managed else "Weather API"
        secret.description = None
        secret.purpose = "custom"
        secret.visibility = "org" if managed else "private"
        secret.owner_user_id = None if managed else owner_id
        secret.created_by_user_id = author_id
        secret.created_at = datetime.now(UTC)
        secret.updated_at = None
        secret.endpoints = endpoints

        identity = member_repo.MemberIdentity(email="ada@acme.test", avatar_url="/ada.png")
        owner = member_repo.MemberIdentity(email="lin@acme.test", avatar_url=None)
        with (
            patch(
                "app.services.organization_secret.visible_resource_ids",
                new=AsyncMock(return_value=[secret.id]),
            ),
            patch(
                "app.services.organization_secret.organization_secret_repo.list_secrets",
                new=AsyncMock(return_value=[secret]),
            ),
            patch(
                "app.services.organization_secret.member_repo.get_identities_for_users",
                new=AsyncMock(return_value={author_id: identity, owner_id: owner}),
            ) as identities,
            patch(
                "app.services.organization_secret.resource_grant_repo.count_for_resources",
                new=AsyncMock(return_value={}),
            ),
            patch(
                "app.services.organization_secret.organization_secret_repo.agents_using_for_secrets",
                new=AsyncMock(return_value={}),
            ),
            patch(
                "app.services.organization_secret.organization_secret_repo.other_users_of_secrets",
                new=AsyncMock(return_value={}),
            ),
            patch(
                "app.services.organization_secret.secret_references_repo.referrers",
                new=AsyncMock(return_value={}),
            ),
        ):
            rows = await OrganizationSecretService(_db()).list_secrets(ctx)

        [row] = rows
        assert row.id == secret.id
        assert row.endpoints == endpoints
        assert row.can_edit is (caller == "owner" and not managed)
        assert row.can_rotate is (caller == "owner" and not managed)
        if caller in {"owner", "directory_key"}:
            identities.assert_awaited_once()
            assert row.owner_user_id == secret.owner_user_id
            assert row.owner_email == (None if managed else owner.email)
            assert row.created_by_user_id == author_id
            assert row.created_by_email == identity.email
            assert row.created_by_avatar_url == identity.avatar_url
        else:
            identities.assert_not_awaited()
            assert row.owner_user_id is None
            assert row.owner_email is None
            assert row.created_by_user_id is None
            assert row.created_by_email is None
            assert row.created_by_avatar_url is None

    @pytest.mark.anyio
    async def test_used_by_lists_each_user_once_agents_first_and_the_unreachable_unnamed(
        self,
    ) -> None:
        ctx = _ctx()
        secret = _row(ctx, ApiKeySecret(api_key="sk-live-4242"))
        secret.name = "OpenAI"
        secret.description = None
        secret.purpose = "openai"
        secret.visibility = "org"
        secret.owner_user_id = None
        secret.created_by_user_id = None
        secret.created_at = datetime.now(UTC)
        secret.updated_at = None
        secret.endpoints = []
        both, bound, profiled = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        bot, server, base, source = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        with (
            patch(
                "app.services.organization_secret.visible_resource_ids",
                new=AsyncMock(return_value=None),
            ),
            patch(
                "app.services.organization_secret.organization_secret_repo.list_secrets",
                new=AsyncMock(return_value=[secret]),
            ),
            patch(
                "app.services.organization_secret.member_repo.get_identities_for_users",
                new=AsyncMock(return_value={}),
            ),
            patch(
                "app.services.organization_secret.resource_grant_repo.count_for_resources",
                new=AsyncMock(return_value={}),
            ),
            patch(
                "app.services.organization_secret.organization_secret_repo.agents_using_for_secrets",
                new=AsyncMock(return_value={secret.id: [(both, "Support"), (bound, "billing")]}),
            ),
            patch(
                "app.services.organization_secret.organization_secret_repo.other_users_of_secrets",
                new=AsyncMock(
                    return_value={
                        secret.id: [
                            ("agent", both, "Support"),
                            ("agent", profiled, "Analyst"),
                            ("channel_bot", bot, "Helpdesk"),
                            ("mcp_connection", server, "Linear"),
                            ("mcp_connection", None, None),
                        ]
                    }
                ),
            ),
            patch(
                "app.services.organization_secret.secret_references_repo.referrers",
                new=AsyncMock(
                    return_value={
                        secret.id: [
                            SecretReferrer("agent", both, "Support"),
                            SecretReferrer("watch"),
                            SecretReferrer("sync_source", source, "Wiki", base),
                            SecretReferrer("knowledge_base", base, "Handbook"),
                            SecretReferrer("knowledge_base"),
                        ]
                    }
                ),
            ),
            patch.object(
                OrganizationSecretService,
                "_reachable",
                new=AsyncMock(
                    return_value={
                        ("agent", profiled),
                        ("agent", both),
                        ("knowledge_base", base),
                        ("sync_source", source),
                        ("mcp_connection", server),
                        ("channel_bot", bot),
                    }
                ),
            ),
        ):
            rows = await OrganizationSecretService(_db()).list_secrets(ctx)

        assert [(use.kind, use.id, use.name, use.parent_id) for use in rows[0].used_by] == [
            ("agent", profiled, "Analyst", None),
            ("agent", both, "Support", None),
            ("agent", None, None, None),
            ("knowledge_base", base, "Handbook", None),
            ("knowledge_base", None, None, None),
            ("sync_source", source, "Wiki", base),
            ("mcp_connection", server, "Linear", None),
            ("mcp_connection", None, None, None),
            ("channel_bot", bot, "Helpdesk", None),
            ("watch", None, None, None),
        ]


class TestRotatingASecret:
    @pytest.mark.anyio
    @pytest.mark.parametrize("managed", [False, True])
    async def test_a_new_value_replaces_the_envelope_and_the_hint(self, managed):
        ctx = _ctx()
        row = _row(ctx, ApiKeySecret(api_key="wx-old-0000"))
        if managed:
            row.name = LOCAL_SANDBOX_TOKEN_NAME

        with (
            patch(
                "app.services.organization_secret.organization_secret_repo.get",
                new=AsyncMock(return_value=row),
            ),
            patch(
                "app.services.organization_secret.organization_secret_repo.update",
                new=AsyncMock(return_value=row),
            ) as update,
            patch("app.services.organization_secret.record_audit", new=AsyncMock()) as audit,
        ):
            await OrganizationSecretService(_db()).update(
                ctx, row.id, value=ApiKeySecret(api_key="wx-new-9999"), _deployment_managed=managed
            )

        written = update.call_args.kwargs["update_data"]
        assert written["hint"] == "9999"
        assert "wx-new-9999" not in written["sealed_secret"]
        assert audit.call_args.kwargs["action"] == "secret.rotated"

    @pytest.mark.anyio
    async def test_a_rotation_cannot_change_the_shape_of_the_secret(self):
        """Agents were published against a capability requiring one shape.

        Swapping an API key for an AWS key pair under a stable id would break
        every one of them at run time, with nothing pointing back at this edit.
        """
        ctx = _ctx()
        row = _row(ctx, ApiKeySecret(api_key="wx-old-0000"))

        with (
            patch(
                "app.services.organization_secret.organization_secret_repo.get",
                new=AsyncMock(return_value=row),
            ),
            patch(
                "app.services.organization_secret.organization_secret_repo.update",
                new=AsyncMock(),
            ) as update,
            pytest.raises(BadRequestError) as refused,
        ):
            await OrganizationSecretService(_db()).update(
                ctx,
                row.id,
                value=AwsCredentialsSecret(
                    aws_access_key_id="AKIA1",
                    aws_secret_access_key="s-never-shown",
                    region_name="us-east-1",
                ),
            )

        assert "Create a new secret instead" in refused.value.message
        assert update.await_count == 0

    @pytest.mark.anyio
    async def test_a_rename_checks_the_new_name_is_free(self):
        ctx = _ctx()
        row = _row(ctx, ApiKeySecret(api_key="wx-key-0000"))

        with (
            patch(
                "app.services.organization_secret.organization_secret_repo.get",
                new=AsyncMock(return_value=row),
            ),
            patch(
                "app.services.organization_secret.organization_secret_repo.get_by_name",
                new=AsyncMock(return_value=MagicMock()),
            ),
            pytest.raises(AlreadyExistsError),
        ):
            await OrganizationSecretService(_db()).update(ctx, row.id, name="Taken")

    @pytest.mark.anyio
    async def test_a_rename_and_a_description_are_written_without_touching_the_value(self):
        ctx = _ctx()
        row = _row(ctx, ApiKeySecret(api_key="wx-key-0000"))

        with (
            patch(
                "app.services.organization_secret.organization_secret_repo.get",
                new=AsyncMock(return_value=row),
            ),
            patch(
                "app.services.organization_secret.organization_secret_repo.get_by_name",
                new=AsyncMock(return_value=None),
            ),
            patch(
                "app.services.organization_secret.organization_secret_repo.update",
                new=AsyncMock(return_value=row),
            ) as update,
            patch("app.services.organization_secret.record_audit", new=AsyncMock()) as audit,
        ):
            await OrganizationSecretService(_db()).update(
                ctx, row.id, name="Weather", description="Used by the forecast skill"
            )

        written = update.call_args.kwargs["update_data"]
        assert written == {"name": "Weather", "description": "Used by the forecast skill"}
        assert audit.call_args.kwargs["action"] == "secret.updated"

    @pytest.mark.anyio
    async def test_an_update_with_nothing_in_it_writes_nothing(self):
        ctx = _ctx()
        row = _row(ctx, ApiKeySecret(api_key="wx-key-0000"))

        with (
            patch(
                "app.services.organization_secret.organization_secret_repo.get",
                new=AsyncMock(return_value=row),
            ),
            patch(
                "app.services.organization_secret.organization_secret_repo.update",
                new=AsyncMock(),
            ) as update,
            patch("app.services.organization_secret.record_audit", new=AsyncMock()) as audit,
        ):
            assert await OrganizationSecretService(_db()).update(ctx, row.id) is row

        assert update.await_count == 0
        assert audit.await_count == 0

    @pytest.mark.anyio
    async def test_a_secret_from_another_organization_is_not_found(self):
        """The repository scopes the read, so a foreign id reads as absent."""
        secret_id = uuid.uuid4()
        with (
            patch(
                "app.services.organization_secret.organization_secret_repo.get",
                new=AsyncMock(return_value=None),
            ),
            pytest.raises(NotFoundError) as refused,
        ):
            await OrganizationSecretService(_db()).update(_ctx(), secret_id, name="x")

        assert refused.value.details == {"secret_id": str(secret_id)}


class TestDeletingASecret:
    @pytest.mark.anyio
    async def test_a_deleted_secret_leaves_a_trail(self):
        ctx = _ctx()
        row = _row(ctx, ApiKeySecret(api_key="wx-key-0000"))

        with (
            patch(
                "app.services.organization_secret.organization_secret_repo.get",
                new=AsyncMock(return_value=row),
            ),
            patch(
                "app.services.organization_secret.organization_secret_repo.delete",
                new=AsyncMock(return_value=True),
            ) as delete,
            patch("app.services.organization_secret.record_audit", new=AsyncMock()) as audit,
        ):
            await OrganizationSecretService(_db()).delete(ctx, row.id)

        assert delete.call_args.kwargs["organization_id"] == ctx.organization_id
        assert audit.call_args.kwargs["action"] == "secret.deleted"
        # A deleted secret is the one record left of it; the value is not in it.
        assert audit.call_args.kwargs["details"] == {"name": row.name, "kind": row.kind}

    @pytest.mark.anyio
    async def test_deleting_one_that_is_not_ours_is_not_found(self):
        with (
            patch(
                "app.services.organization_secret.organization_secret_repo.get",
                new=AsyncMock(return_value=None),
            ),
            patch(
                "app.services.organization_secret.organization_secret_repo.delete",
                new=AsyncMock(),
            ) as delete,
            pytest.raises(NotFoundError),
        ):
            await OrganizationSecretService(_db()).delete(_ctx(), uuid.uuid4())

        assert delete.await_count == 0


class TestResolvingForARun:
    @pytest.mark.anyio
    async def test_a_referenced_secret_opens_for_its_own_organization(self):
        ctx = _ctx()
        row = _row(ctx, ApiKeySecret(api_key="wx-live-abcd4242"))

        with patch(
            "app.services.organization_secret.organization_secret_repo.get_many",
            new=AsyncMock(return_value={row.id: row}),
        ):
            resolved = await OrganizationSecretService(_db()).resolve_for_bindings(ctx, [row.id])

        assert resolved[row.id].api_key.get_secret_value() == "wx-live-abcd4242"

    @pytest.mark.anyio
    async def test_a_secret_sealed_for_another_organization_cannot_be_opened(self):
        """The tenant boundary the envelope exists to draw.

        The repository already filters by organization; this proves the second
        lock still holds if a row ever reached the wrong tenant anyway.
        """
        row = _row(_ctx(), ApiKeySecret(api_key="wx-live-abcd4242"))

        with (
            patch(
                "app.services.organization_secret.organization_secret_repo.get_many",
                new=AsyncMock(return_value={row.id: row}),
            ),
            pytest.raises(BadRequestError, match="Failed to decrypt"),
        ):
            await OrganizationSecretService(_db()).resolve_for_bindings(_ctx(), [row.id])

    @pytest.mark.anyio
    async def test_an_id_that_no_longer_resolves_is_simply_absent(self):
        """Whether that matters is the registry's decision, not this one's.

        Only the registry knows which bindings actually required a secret, so a
        missing id becomes a refusal there rather than here.
        """
        with patch(
            "app.services.organization_secret.organization_secret_repo.get_many",
            new=AsyncMock(return_value={}),
        ):
            assert (
                await OrganizationSecretService(_db()).resolve_for_bindings(_ctx(), [uuid.uuid4()])
                == {}
            )

    @pytest.mark.anyio
    async def test_no_ids_means_no_query(self):
        db = _db()
        with patch(
            "app.services.organization_secret.organization_secret_repo.get_many",
            new=AsyncMock(return_value={}),
        ) as get_many:
            assert await OrganizationSecretService(db).resolve_for_bindings(_ctx(), []) == {}

        assert get_many.call_args.args[1] == []


class TestTheKeyThatAsksAProviderForItsCatalog:
    """`listing_key` is the vault's second reader, and the narrower one.

    It exists because the model form's suggestions come from the provider, and
    asking most providers costs a bearer token. The route used to open the vault
    itself - a route module importing the repository, `unseal_secret` and the
    scope - which is the layering #232 is about. What the plaintext is *for* has
    not changed: it goes to the provider, never to the caller.
    """

    @pytest.mark.anyio
    async def test_the_first_api_key_for_that_provider_is_used(self):
        ctx = _ctx()
        row = _row(ctx, ApiKeySecret(api_key="sk-openai-4242"))

        with patch(
            "app.services.organization_secret.organization_secret_repo.list_secrets",
            new=AsyncMock(return_value=[row]),
        ) as list_secrets:
            key = await OrganizationSecretService(_db()).listing_key(ctx, "openai")

        assert key == "sk-openai-4242"
        assert list_secrets.await_args.kwargs["purposes"] == ["openai"]

    @pytest.mark.anyio
    async def test_it_asks_only_for_this_organizations_keys(self):
        """The scope is the service's answer now, not a handler's argument."""
        ctx = _ctx()

        with patch(
            "app.services.organization_secret.organization_secret_repo.list_secrets",
            new=AsyncMock(return_value=[]),
        ) as list_secrets:
            await OrganizationSecretService(_db()).listing_key(ctx, "openai")

        assert list_secrets.await_args.kwargs["organization_id"] == ctx.organization_id

    @pytest.mark.anyio
    async def test_a_credential_that_is_not_a_bearer_token_is_skipped(self):
        """An AWS pair is a signing credential; no listing endpoint accepts one.

        Skipped rather than mangled into a header - and skipped rather than
        returned, so a stored pair does not hide the API key behind it.
        """
        ctx = _ctx()
        pair = _row(
            ctx,
            AwsCredentialsSecret(
                aws_access_key_id="AKIA4242",
                aws_secret_access_key="s3cret-key",
                region_name="us-east-1",
            ),
        )
        key = _row(ctx, ApiKeySecret(api_key="sk-openai-4242"))

        with patch(
            "app.services.organization_secret.organization_secret_repo.list_secrets",
            new=AsyncMock(return_value=[pair, key]),
        ):
            found = await OrganizationSecretService(_db()).listing_key(ctx, "bedrock")

        assert found == "sk-openai-4242"

    @pytest.mark.anyio
    async def test_no_stored_key_is_not_an_error(self):
        """Providers that publish a public catalog are asked without one."""
        with patch(
            "app.services.organization_secret.organization_secret_repo.list_secrets",
            new=AsyncMock(return_value=[]),
        ):
            assert await OrganizationSecretService(_db()).listing_key(_ctx(), "openrouter") is None


class TestTheKeyATranscriptionIsPaidWith:
    """`transcription_key`: the key named next to a speech-to-text pair (#1797).

    It opens the one key it is given and chooses none: no lookup by provider,
    no "first by name". A key that is gone, of another kind, for another
    provider, or - where the platform spends it for everybody - no longer
    organization-visible, is not usable, and nothing is opened in its place.
    The organization filter is held against a real database in
    `tests/integration/test_secret_tenant_isolation.py`.
    """

    @staticmethod
    def _speech_row(ctx, *, purpose="openai", visibility="org", value=None):
        row = _row(ctx, value or ApiKeySecret(api_key="sk-named-4242"), name="Speech")
        row.purpose = purpose
        row.visibility = visibility
        return row

    @pytest.mark.anyio
    async def test_the_named_key_is_opened_for_its_provider(self):
        ctx = _ctx()
        row = self._speech_row(ctx)

        with patch(
            "app.services.organization_secret.organization_secret_repo.get",
            new=AsyncMock(return_value=row),
        ) as got:
            key = await OrganizationSecretService(_db()).transcription_key(
                ctx.organization_id, row.id, provider="openai", shared=True
            )

        assert key == "sk-named-4242"
        assert got.await_args.args[1] == row.id
        assert got.await_args.kwargs == {"organization_id": ctx.organization_id}

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        ("change", "shared"),
        [
            ({"purpose": "groq"}, False),
            ({"kind": "azure_openai"}, False),
            ({"visibility": "private"}, True),
            ({"visibility": "team"}, True),
            ("missing", False),
        ],
        ids=["another-provider", "another-kind", "private-shared", "team-shared", "gone"],
    )
    async def test_a_key_that_is_not_usable_is_not_opened(self, change, shared: bool):
        ctx = _ctx()
        row = self._speech_row(ctx)
        if change == "missing":
            row = None
        else:
            for field, value in change.items():
                setattr(row, field, value)

        with (
            patch(
                "app.services.organization_secret.organization_secret_repo.get",
                new=AsyncMock(return_value=row),
            ),
            patch("app.services.organization_secret.unseal_secret") as unseal,
        ):
            key = await OrganizationSecretService(_db()).transcription_key(
                ctx.organization_id, uuid.uuid4(), provider="openai", shared=shared
            )

        assert key is None
        unseal.assert_not_called()

    @pytest.mark.anyio
    async def test_a_private_key_lent_by_an_agent_is_usable(self):
        """Not shared: its publisher could view it, which publish checked."""
        ctx = _ctx()
        row = self._speech_row(ctx, visibility="private")

        with patch(
            "app.services.organization_secret.organization_secret_repo.get",
            new=AsyncMock(return_value=row),
        ):
            found = await OrganizationSecretService(_db()).usable_transcription_key(
                ctx.organization_id, row.id, provider="openai", shared=False
            )

        assert found is row

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_a_key_sealed_for_another_organization_does_not_open(self):
        """Cryptographic, not a filter: the envelope is bound to its owner."""
        foreign = self._speech_row(_ctx())

        with (
            patch(
                "app.services.organization_secret.organization_secret_repo.get",
                new=AsyncMock(return_value=foreign),
            ),
            pytest.raises(BadRequestError),
        ):
            await OrganizationSecretService(_db()).transcription_key(
                uuid.uuid4(), foreign.id, provider="openai", shared=True
            )


class TestTheGithubOAuthAppReader:
    """`github_oauth_app` is the vault's third reader, and the most narrowly scoped.

    It opens one kind of secret and lets only the public `client_id` escape; the
    `client_secret` it unseals goes to the provider's token endpoint inside the
    connect flow and nowhere else. It exists so a connect flow can run its token
    exchange with credentials the organization stored, without ever handing them to
    a route or a client.

    One reader over two kinds - a repository account and a mailbox - because the
    rule is the same for both, and it is the rule that matters: a client read from
    the deployment's environment would be a second mechanism for a credential at
    rest, which is what Gmail briefly had.
    """

    @pytest.mark.anyio
    async def test_it_unseals_the_organizations_github_oauth_app(self):
        ctx = _ctx()
        row = _row(
            ctx,
            GithubOAuthAppSecret(client_id="Iv1.0123456789abcdef", client_secret="ghsec-42"),
            name="GitHub OAuth App",
        )

        with patch(
            "app.services.organization_secret.organization_secret_repo.list_org_visible_by_kind",
            new=AsyncMock(return_value=[row]),
        ) as by_kind:
            value = await OrganizationSecretService(_db()).oauth_app(
                ctx, kind=SecretKind.GITHUB_OAUTH_APP
            )

        assert isinstance(value, GithubOAuthAppSecret)
        assert value.client_id == "Iv1.0123456789abcdef"
        assert value.client_secret.get_secret_value() == "ghsec-42"
        # Read org-scoped and by the GitHub kind - never another tenant's, never
        # another shape.
        assert by_kind.await_args.kwargs == {
            "organization_id": ctx.organization_id,
            "kind": SecretKind.GITHUB_OAUTH_APP.value,
        }

    @pytest.mark.anyio
    async def test_a_missing_secret_is_a_clean_not_found_not_a_500(self):
        """The connect UI shows this as "add a GitHub OAuth App secret first"."""
        with (
            patch(
                "app.services.organization_secret.organization_secret_repo.list_org_visible_by_kind",
                new=AsyncMock(return_value=[]),
            ),
            pytest.raises(NotFoundError),
        ):
            await OrganizationSecretService(_db()).oauth_app(
                _ctx(), kind=SecretKind.GITHUB_OAUTH_APP
            )

    @pytest.mark.anyio
    async def test_it_reads_a_google_client_by_its_own_kind(self):
        """The same reader, the other credential - and read by the kind it was
        asked for, so a stored GitHub app can never be spent as a mailbox client."""
        ctx = _ctx()
        row = _row(
            ctx,
            GoogleOAuthAppSecret(
                client_id="1234-abc.apps.googleusercontent.com", client_secret="gsec-4242"
            ),
            name="Google OAuth client",
        )

        with patch(
            "app.services.organization_secret.organization_secret_repo.list_org_visible_by_kind",
            new=AsyncMock(return_value=[row]),
        ) as by_kind:
            value = await OrganizationSecretService(_db()).oauth_app(
                ctx, kind=SecretKind.GOOGLE_OAUTH_APP
            )

        assert isinstance(value, GoogleOAuthAppSecret)
        assert value.client_secret.get_secret_value() == "gsec-4242"
        assert by_kind.await_args.kwargs["kind"] == SecretKind.GOOGLE_OAUTH_APP.value

    @pytest.mark.anyio
    async def test_two_org_visible_apps_are_refused_not_picked_by_name_order(self):
        """With two org-visible OAuth Apps stored, the connect flow must not key
        the organization's GitHub connection to whichever name sorts first - the
        refusal names both candidates so the operator knows which rows collide,
        and no secret value rides in it."""
        ctx = _ctx()
        rows = [
            _row(
                ctx, GithubOAuthAppSecret(client_id="Iv1.a", client_secret="secret-1"), name="aaa"
            ),
            _row(
                ctx, GithubOAuthAppSecret(client_id="Iv1.b", client_secret="secret-2"), name="bbb"
            ),
        ]
        with (
            patch(
                "app.services.organization_secret.organization_secret_repo.list_org_visible_by_kind",
                new=AsyncMock(return_value=rows),
            ),
            pytest.raises(BadRequestError) as excinfo,
        ):
            await OrganizationSecretService(_db()).oauth_app(ctx, kind=SecretKind.GITHUB_OAUTH_APP)
        assert excinfo.value.details["names"] == ["aaa", "bbb"]
        assert "s1" not in str(excinfo.value.details)


class TestTheKeyACallIsHungUpWith:
    """`voice_call_key`: the key a voice call was held with, opened only to hang it up (#54)."""

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "value",
        [
            ApiKeySecret(api_key="sk-voice-4242"),
            AzureOpenAISecret(
                api_key="azure-voice-4242",
                azure_endpoint="https://x.openai.azure.com",
                api_version="2025-04-01-preview",
            ),
        ],
        ids=["api-key", "azure"],
    )
    async def test_a_voice_key_unseals_only_in_its_own_organization(self, value):
        ctx = _ctx()
        row = _row(ctx, value, name="Voice")

        with patch(
            "app.services.organization_secret.organization_secret_repo.get",
            new=AsyncMock(return_value=row),
        ) as got:
            opened = await OrganizationSecretService(_db()).voice_call_key(
                ctx.organization_id, row.id
            )

        assert opened == value
        assert got.await_args.kwargs == {"organization_id": ctx.organization_id}

        with (
            patch(
                "app.services.organization_secret.organization_secret_repo.get",
                new=AsyncMock(return_value=row),
            ),
            pytest.raises(BadRequestError),
        ):
            await OrganizationSecretService(_db()).voice_call_key(uuid.uuid4(), row.id)

    @pytest.mark.anyio
    async def test_a_deleted_voice_key_reads_as_none(self):
        with patch(
            "app.services.organization_secret.organization_secret_repo.get",
            new=AsyncMock(return_value=None),
        ):
            assert (
                await OrganizationSecretService(_db()).voice_call_key(uuid.uuid4(), uuid.uuid4())
                is None
            )


@pytest.mark.anyio
@pytest.mark.parametrize("visible", [True, False])
async def test_selected_listing_key_requires_resource_visibility(visible: bool) -> None:
    ctx = _ctx()
    secret = _row(ctx, ApiKeySecret(api_key="sk-stav-selected"))
    secret.purpose = "stav"
    with (
        patch(
            "app.services.organization_secret.organization_secret_repo.get",
            new=AsyncMock(return_value=secret),
        ) as get,
        patch(
            "app.services.organization_secret.resolve_access", new=AsyncMock(return_value=visible)
        ),
        patch("app.services.organization_secret.unseal_kind", wraps=unseal_kind) as unseal,
    ):
        if visible:
            assert (
                await OrganizationSecretService(_db()).listing_key(ctx, "stav", secret_id=secret.id)
                == "sk-stav-selected"
            )
        else:
            with pytest.raises(BadRequestError):
                await OrganizationSecretService(_db()).listing_key(ctx, "stav", secret_id=secret.id)
            unseal.assert_not_called()
    assert get.await_args.kwargs == {"organization_id": ctx.organization_id}


@pytest.mark.anyio
@pytest.mark.parametrize("purpose,kind", [("openai", "api_key"), ("stav", "aws_credentials")])
async def test_selected_listing_key_refuses_wrong_provider_or_kind(purpose: str, kind: str) -> None:
    ctx = _ctx()
    secret = _row(ctx, ApiKeySecret(api_key="sk-stav-selected"))
    secret.purpose, secret.kind = purpose, kind
    with (
        patch(
            "app.services.organization_secret.organization_secret_repo.get",
            new=AsyncMock(return_value=secret),
        ),
        patch("app.services.organization_secret.resolve_access", new=AsyncMock(return_value=True)),
        patch("app.services.organization_secret.unseal_kind") as unseal,
        pytest.raises(BadRequestError),
    ):
        await OrganizationSecretService(_db()).listing_key(ctx, "stav", secret_id=secret.id)
    unseal.assert_not_called()


@pytest.mark.anyio
async def test_selected_listing_key_refuses_a_missing_or_foreign_tenant_key() -> None:
    ctx, secret_id = _ctx(), uuid.uuid4()
    with (
        patch(
            "app.services.organization_secret.organization_secret_repo.get",
            new=AsyncMock(return_value=None),
        ) as get,
        patch("app.services.organization_secret.resolve_access", new=AsyncMock()) as access,
        patch("app.services.organization_secret.unseal_kind") as unseal,
        pytest.raises(BadRequestError),
    ):
        await OrganizationSecretService(_db()).listing_key(ctx, "stav", secret_id=secret_id)
    assert get.await_args.args[1] == secret_id
    assert get.await_args.kwargs == {"organization_id": ctx.organization_id}
    access.assert_not_called()
    unseal.assert_not_called()


@pytest.mark.anyio
@pytest.mark.parametrize("operation", ["rename", "rotate", "claim_name"])
async def test_ordinary_secret_edits_cannot_remove_or_claim_deployment_token_identity(operation):
    from app.core.secret_purposes import LOCAL_SANDBOX_TOKEN_NAME

    ctx = _ctx()
    row = _row(ctx, ApiKeySecret(api_key="original-private-value"))
    row.name = (
        "Explicit custom credential" if operation == "claim_name" else LOCAL_SANDBOX_TOKEN_NAME
    )
    with (
        patch(
            "app.services.organization_secret.organization_secret_repo.get",
            new=AsyncMock(return_value=row),
        ),
        pytest.raises(BadRequestError, match="managed by the deployment"),
    ):
        await OrganizationSecretService(_db()).update(
            ctx,
            row.id,
            **(
                {"value": ApiKeySecret(api_key="changed-private-value")}
                if operation == "rotate"
                else {"name": LOCAL_SANDBOX_TOKEN_NAME if operation == "claim_name" else "Renamed"}
            ),
        )


@pytest.mark.anyio
@pytest.mark.parametrize("purpose", ["custom", "sandboxd"])
async def test_ordinary_creation_cannot_claim_deployment_name_using_another_purpose(purpose):
    from app.core.secret_purposes import LOCAL_SANDBOX_TOKEN_NAME

    with pytest.raises(BadRequestError, match="reserved for the deployment"):
        await OrganizationSecretService(_db()).create(
            _ctx(),
            name=LOCAL_SANDBOX_TOKEN_NAME,
            purpose=purpose,
            value=ApiKeySecret(api_key="explicit-private-value"),
        )


class TestTheKeyPairThatListsBedrock:
    """`bedrock_models`: the selected AWS key pair asks Bedrock what it can run.

    The same vault and visibility checks as `listing_key`; only the kind differs,
    because an AWS key pair is a signing credential, not a bearer token.
    """

    @staticmethod
    def _pair(ctx: AuthContext):
        row = _row(
            ctx,
            AwsCredentialsSecret(
                aws_access_key_id="AKIA4242",
                aws_secret_access_key="s3cret-key",
                region_name="eu-central-1",
            ),
        )
        row.purpose = "bedrock"
        return row

    @pytest.mark.anyio
    async def test_a_visible_key_pair_is_opened_and_passed_to_bedrock(self):
        ctx = _ctx()
        row = self._pair(ctx)
        listed = [CatalogModel(id="eu.amazon.nova-pro-v1:0", name="EU Nova Pro")]
        with (
            patch(
                "app.services.organization_secret.organization_secret_repo.get",
                new=AsyncMock(return_value=row),
            ) as get,
            patch(
                "app.services.organization_secret.resolve_access", new=AsyncMock(return_value=True)
            ),
            patch(
                "app.services.bedrock_models.list_bedrock_models",
                new=AsyncMock(return_value=listed),
            ) as list_models,
        ):
            models = await OrganizationSecretService(_db()).bedrock_models(
                ctx, row.id, refresh=True
            )

        assert models == listed
        assert get.await_args.kwargs == {"organization_id": ctx.organization_id}
        secret = list_models.await_args.args[0]
        assert isinstance(secret, AwsCredentialsSecret)
        assert secret.aws_access_key_id == "AKIA4242"
        assert secret.aws_secret_access_key.get_secret_value() == "s3cret-key"
        assert list_models.await_args.kwargs == {
            "organization_id": ctx.organization_id,
            "refresh": True,
        }

    @pytest.mark.anyio
    async def test_a_key_pair_the_caller_cannot_see_is_refused_unopened(self):
        ctx = _ctx()
        row = self._pair(ctx)
        with (
            patch(
                "app.services.organization_secret.organization_secret_repo.get",
                new=AsyncMock(return_value=row),
            ),
            patch(
                "app.services.organization_secret.resolve_access", new=AsyncMock(return_value=False)
            ),
            patch("app.services.organization_secret.unseal_kind", wraps=unseal_kind) as unseal,
            pytest.raises(BadRequestError, match="not in this organization's vault"),
        ):
            await OrganizationSecretService(_db()).bedrock_models(ctx, row.id)
        unseal.assert_not_called()

    @pytest.mark.anyio
    async def test_a_missing_key_is_refused(self):
        with (
            patch(
                "app.services.organization_secret.organization_secret_repo.get",
                new=AsyncMock(return_value=None),
            ),
            pytest.raises(BadRequestError, match="not in this organization's vault"),
        ):
            await OrganizationSecretService(_db()).bedrock_models(_ctx(), uuid.uuid4())

    @pytest.mark.anyio
    async def test_an_api_key_is_not_a_key_pair(self):
        ctx = _ctx()
        row = _row(ctx, ApiKeySecret(api_key="sk-openai-4242"))
        with (
            patch(
                "app.services.organization_secret.organization_secret_repo.get",
                new=AsyncMock(return_value=row),
            ),
            patch(
                "app.services.organization_secret.resolve_access", new=AsyncMock(return_value=True)
            ),
            pytest.raises(BadRequestError, match="Choose AWS credentials"),
        ):
            await OrganizationSecretService(_db()).bedrock_models(ctx, row.id)


@pytest.mark.anyio
@pytest.mark.parametrize("purpose", ["s3", "custom", None])
async def test_bedrock_listing_refuses_other_aws_purposes_before_unseal(
    purpose: str | None,
) -> None:
    ctx = _ctx()
    row = TestTheKeyPairThatListsBedrock._pair(ctx)
    row.purpose = purpose
    with (
        patch(
            "app.services.organization_secret.organization_secret_repo.get",
            new=AsyncMock(return_value=row),
        ),
        patch("app.services.organization_secret.resolve_access", new=AsyncMock(return_value=True)),
        patch("app.services.organization_secret.unseal_kind", wraps=unseal_kind) as unseal,
        patch(
            "app.services.bedrock_models.list_bedrock_models", new=AsyncMock(return_value=[])
        ) as list_models,
        pytest.raises(BadRequestError, match="Choose AWS credentials for this provider"),
    ):
        await OrganizationSecretService(_db()).bedrock_models(ctx, row.id)
    unseal.assert_not_called()
    list_models.assert_not_awaited()
