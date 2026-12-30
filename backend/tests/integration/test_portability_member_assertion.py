"""A copied model profile keeps telling its gateway which member each request is for.

The signing key never travels: the bundle carries a vault reference, the
importer maps it to a key of the destination's own, and creation checks that
key as it checks the provider key.
"""

from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.member_assertion import MEMBER_ASSERTION_PURPOSE
from app.agents.spec import AgentSpec
from app.core.exceptions import AppException, BadRequestError, NotFoundError
from app.core.permissions import AuthContext
from app.core.secret_kinds import (
    NOT_STORED_FOR_ADDRESS_REASON,
    ApiKeySecret,
    MemberAssertionKeySecret,
)
from app.repositories import credential_repo
from app.schemas.model_profile import MemberAssertion
from app.schemas.resource_bundle import BundleImportChoice, BundleImportCreate, BundleResourceKind
from app.services import model_profile
from app.services.agent_registry import AgentRegistryService
from app.services.model_profile import ModelProfileService
from app.services.organization_secret import OrganizationSecretService
from app.services.portability import PortabilityService
from tests.integration.test_authoring import _owner

pytestmark = [pytest.mark.anyio, pytest.mark.security]

GATEWAY = "https://gateway.example/v1"
SIGNING_VALUE = "member-assertion-signing-key-never-exported"


@pytest.fixture(autouse=True)
def offline_gateway(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(model_profile, "validate_endpoint_url", AsyncMock(return_value=GATEWAY))
    monkeypatch.setattr(ModelProfileService, "_listed_model", AsyncMock(return_value=None))


async def _keys(db: AsyncSession, ctx: AuthContext) -> tuple[UUID, UUID]:
    vault = OrganizationSecretService(db)
    provider = await vault.create(
        ctx,
        name="Gateway key",
        value=ApiKeySecret(api_key="gateway-provider-key"),
        purpose="openai_compatible",
        endpoints=[GATEWAY],
    )
    signing = await vault.create(
        ctx,
        name="Member assertions",
        value=MemberAssertionKeySecret(signing_key=SIGNING_VALUE),
        purpose=MEMBER_ASSERTION_PURPOSE,
        endpoints=[GATEWAY],
    )
    return provider.id, signing.id


async def _exported_agent(
    db: AsyncSession, ctx: AuthContext, assertion: dict[str, str | int | bool] | None
) -> tuple[BundleImportCreate, str, MemberAssertion | None]:
    """An agent on a gateway profile, exported with every copyable dependency."""
    provider, signing = await _keys(db, ctx)
    member_assertion = (
        None
        if assertion is None
        else MemberAssertion.model_validate({"secret_id": signing, **assertion})
    )
    profile = await ModelProfileService(db).create_profile(
        ctx,
        label="Gateway",
        provider="openai_compatible",
        model="team-model",
        secret_id=provider,
        base_url=GATEWAY,
        member_assertion=member_assertion,
    )
    agent = await AgentRegistryService(db).create(
        ctx, AgentSpec(name="Assistant", model_profile_id=profile.id), choose_model=False
    )
    preview = await PortabilityService(db).export_agent(ctx, agent.id)
    assert SIGNING_VALUE not in preview.bundle.model_dump_json()
    choices = {
        item.key: BundleImportChoice(action="create")
        for item in preview.bundle.resources
        if item.kind != BundleResourceKind.SECRET
    }
    request = BundleImportCreate(operation_id=uuid4(), bundle=preview.bundle, choices=choices)
    return request, f"model_profile/{profile.id}", member_assertion


def _map_keys(
    request: BundleImportCreate,
    source_signing: UUID | None,
    *,
    provider: UUID,
    signing: BundleImportChoice,
) -> None:
    for item in request.bundle.resources:
        if item.kind == BundleResourceKind.SECRET:
            request.choices[item.key] = (
                signing
                if item.source_id == source_signing
                else BundleImportChoice(action="reuse", destination_id=provider)
            )


async def test_a_copied_profile_signs_with_the_key_the_importer_mapped(db: AsyncSession) -> None:
    source, target = await _owner(db), await _owner(db)
    request, model_key, assertion = await _exported_agent(
        db,
        source,
        {
            "header": "X-Team-Member",
            "issuer": "agenticos-eu",
            "audience": "gateway.example",
            "subject": "user_id",
            "include_email": True,
            "lifetime_seconds": 60,
            "when_no_member": "agent_owner",
        },
    )
    assert assertion is not None
    target_provider, target_signing = await _keys(db, target)
    _map_keys(
        request,
        assertion.secret_id,
        provider=target_provider,
        signing=BundleImportChoice(action="reuse", destination_id=target_signing),
    )

    receipt = await PortabilityService(db).import_bundle(target, request)

    copy = await credential_repo.get_profile(
        db, receipt.created[model_key], organization_id=target.organization_id
    )
    assert copy is not None
    assert copy.secret_id == target_provider
    assert copy.member_assertion == {
        **assertion.model_dump(mode="json"),
        "secret_id": str(target_signing),
    }


async def test_skipping_the_signing_key_refuses_the_copy_rather_than_dropping_it(
    db: AsyncSession,
) -> None:
    source, target = await _owner(db), await _owner(db)
    request, _, assertion = await _exported_agent(db, source, {})
    assert assertion is not None
    target_provider, _ = await _keys(db, target)
    _map_keys(
        request,
        assertion.secret_id,
        provider=target_provider,
        signing=BundleImportChoice(action="skip"),
    )

    with pytest.raises(BadRequestError) as refused:
        await PortabilityService(db).import_bundle(target, request)

    assert "member_assertion" in str(refused.value.details)
    assert await ModelProfileService(db).list_profiles(target) == []


async def test_a_key_the_destination_holds_for_another_purpose_is_refused(
    db: AsyncSession,
) -> None:
    source, target = await _owner(db), await _owner(db)
    request, _, assertion = await _exported_agent(db, source, {})
    assert assertion is not None
    target_provider, _ = await _keys(db, target)
    _map_keys(
        request,
        assertion.secret_id,
        provider=target_provider,
        signing=BundleImportChoice(action="reuse", destination_id=target_provider),
    )

    with pytest.raises(BadRequestError, match="not for model gateway member assertions"):
        await PortabilityService(db).import_bundle(target, request)


def _says_nothing_of_the_key(refused: AppException) -> None:
    assert SIGNING_VALUE not in f"{refused.message} {refused.details}"


async def test_the_source_organizations_own_key_is_refused_at_the_destination(
    db: AsyncSession,
) -> None:
    """A bundle names the source's key; mapping it unchanged must not lend it to the copy."""
    source, target = await _owner(db), await _owner(db)
    request, _, assertion = await _exported_agent(db, source, {})
    assert assertion is not None
    target_provider, _ = await _keys(db, target)
    _map_keys(
        request,
        assertion.secret_id,
        provider=target_provider,
        signing=BundleImportChoice(action="reuse", destination_id=assertion.secret_id),
    )

    with pytest.raises(NotFoundError) as refused:
        await PortabilityService(db).import_bundle(target, request)

    _says_nothing_of_the_key(refused.value)
    assert await ModelProfileService(db).list_profiles(target) == []


async def test_a_signing_key_stored_for_another_endpoint_is_refused(db: AsyncSession) -> None:
    """Assertions would be signed with a key whose owner never let it reach this gateway."""
    source, target = await _owner(db), await _owner(db)
    request, _, assertion = await _exported_agent(db, source, {})
    assert assertion is not None
    target_provider, _ = await _keys(db, target)
    elsewhere = await OrganizationSecretService(db).create(
        target,
        name="Other gateway's assertions",
        value=MemberAssertionKeySecret(signing_key=SIGNING_VALUE),
        purpose=MEMBER_ASSERTION_PURPOSE,
        endpoints=["https://other-gateway.example/v1"],
    )
    _map_keys(
        request,
        assertion.secret_id,
        provider=target_provider,
        signing=BundleImportChoice(action="reuse", destination_id=elsewhere.id),
    )

    with pytest.raises(BadRequestError) as refused:
        await PortabilityService(db).import_bundle(target, request)

    assert refused.value.details is not None
    assert refused.value.details["reason"] == NOT_STORED_FOR_ADDRESS_REASON
    _says_nothing_of_the_key(refused.value)
    assert await ModelProfileService(db).list_profiles(target) == []


async def test_a_profile_without_an_assertion_is_copied_without_one(db: AsyncSession) -> None:
    source, target = await _owner(db), await _owner(db)
    request, model_key, _ = await _exported_agent(db, source, None)
    model = next(item for item in request.bundle.resources if item.key == model_key)
    assert model.definition is not None
    assert "member_assertion" not in model.definition
    target_provider, _ = await _keys(db, target)
    _map_keys(
        request,
        None,
        provider=target_provider,
        signing=BundleImportChoice(action="skip"),
    )

    receipt = await PortabilityService(db).import_bundle(target, request)

    copy = await credential_repo.get_profile(
        db, receipt.created[model_key], organization_id=target.organization_id
    )
    assert copy is not None
    assert copy.secret_id == target_provider
    assert copy.member_assertion is None
