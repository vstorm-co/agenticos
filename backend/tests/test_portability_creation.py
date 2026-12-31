"""Imports call the normal creation boundaries with private, inactive settings."""

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import JsonValue

from app.core.exceptions import BadRequestError
from app.schemas.resource_bundle import BundleContentLayer, BundleResource, BundleResourceKind
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.portability.contracts import (
    binding_omissions,
    definition_model,
    references_for,
)
from app.services.portability.facade import PortabilityService
from app.services.portability.mapping import rebind_definition
from app.services.skills import SkillUpload

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize(
    "kind,method,payload",
    [
        ("agent", "AgentRegistryService.create", {"name": "Agent"}),
        ("context", "ContextService.create", {"name": "Policy", "content": "  Exact context\n"}),
        (
            "skill",
            "SkillService.create",
            {
                "name": "policy",
                "description": "Policy",
                "content": "Exact skill",
                "files": [{"name": "readme.txt", "description": "Guide", "content": " Exact\n"}],
            },
        ),
        (
            "model_profile",
            "ModelProfileService.create_profile",
            {
                "label": "Model",
                "provider": "openai",
                "model": "gpt-4.1",
                "secret_id": str(uuid4()),
                "params": {"temperature": 0.2},
            },
        ),
        (
            "mcp_connection",
            "McpConnectionService.create_for_org",
            {
                "name": "notion",
                "url": "https://example.org/mcp",
                "allowed_tools": ["read"],
                "include_instructions": True,
                "trust_read_only_hints": True,
                "mcp_apps": True,
                "mcp_app_domains": ["https://viewer.diagrams.net"],
            },
        ),
    ],
)
async def test_create_is_private_and_does_not_publish_run_or_export_credentials(
    mock_db_session: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    method: str,
    payload: dict[str, JsonValue],
) -> None:
    identity = uuid4()
    ctx = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    create = AsyncMock(return_value=SimpleNamespace(id=identity))
    monkeypatch.setattr(f"app.services.portability.facade.{method}", create)
    update = AsyncMock()
    monkeypatch.setattr(
        "app.services.portability.facade.McpConnectionService.update_for_org", update
    )
    assert (
        await PortabilityService(mock_db_session)._create(ctx, BundleResourceKind(kind), payload)
        == identity
    )
    assert create.await_args is not None
    assert create.await_args.args[0] == ctx
    if kind == "agent":
        assert create.await_args.kwargs["choose_model"] is False
        assert "visibility" not in create.await_args.kwargs
    elif kind == "context":
        assert create.await_args.kwargs["content"] == "  Exact context\n"
    elif kind == "mcp_connection":
        data = create.await_args.args[1]
        assert data.is_enabled is False
        assert data.visibility.value == "private"
        assert data.auth_token is None
        assert data.allowed_tools == ["read"]
        assert data.group_ids == [] and data.user_ids == []
        assert update.await_args is not None
        assert update.await_args.kwargs["data"].include_instructions is True
        assert update.await_args.kwargs["data"].trust_read_only_hints is True
        assert update.await_args.kwargs["data"].mcp_apps is True
        assert update.await_args.kwargs["data"].mcp_app_domains == ["https://viewer.diagrams.net"]
    elif kind == "model_profile":
        assert create.await_args.kwargs["params"] == {"temperature": 0.2}
        assert "api_key" not in create.await_args.kwargs
    elif kind == "skill":
        assert create.await_args.kwargs["initial_files"] == [
            SkillUpload("readme.txt", b" Exact\n", "Guide")
        ]


@pytest.mark.parametrize("kind,payload", [("agent", {"name": ""}), ("secret", {})])
async def test_invalid_or_unsupported_creations_are_explicit_refusals(
    mock_db_session: AsyncMock, kind: str, payload: dict[str, JsonValue]
) -> None:
    with pytest.raises(BadRequestError):
        await PortabilityService(mock_db_session)._create(
            Principal(
                user_id=uuid4(),
                organization_id=uuid4(),
                active_member_role="owner",
                account_is_app_admin=False,
                execution=Execution.REQUEST,
                credential=Credential.SESSION,
                impersonator_id=None,
                key_scopes=None,
                deployment_admin_granted=False,
            ),
            BundleResourceKind(kind),
            payload,
        )


@pytest.mark.parametrize("asserted", [True, False])
async def test_an_imported_model_is_created_with_the_assertion_its_definition_carries(
    mock_db_session: AsyncMock, monkeypatch: pytest.MonkeyPatch, asserted: bool
) -> None:
    signing_key = uuid4()
    create = AsyncMock(return_value=SimpleNamespace(id=uuid4()))
    monkeypatch.setattr(
        "app.services.portability.facade.ModelProfileService.create_profile", create
    )
    payload: dict[str, JsonValue] = {
        "label": "Gateway",
        "provider": "openai_compatible",
        "model": "team-model",
        "base_url": "https://gateway.example/v1",
    }
    if asserted:
        payload["member_assertion"] = {
            "secret_id": str(signing_key),
            "header": "X-Team-Member",
            "include_email": True,
        }
    await PortabilityService(mock_db_session)._create(
        Principal(
            user_id=uuid4(),
            organization_id=uuid4(),
            active_member_role="owner",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        ),
        BundleResourceKind.MODEL_PROFILE,
        payload,
    )
    assert create.await_args is not None
    assertion = create.await_args.kwargs["member_assertion"]
    if asserted:
        assert assertion.secret_id == signing_key
        assert assertion.header == "X-Team-Member"
        assert assertion.include_email is True
    else:
        assert assertion is None


async def test_an_imported_assertion_without_include_email_does_not_send_the_email(
    mock_db_session: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A bundle written before the option existed carries no `include_email`:
    # it must come in as the default, off, not as whatever the import assumes.
    create = AsyncMock(return_value=SimpleNamespace(id=uuid4()))
    monkeypatch.setattr(
        "app.services.portability.facade.ModelProfileService.create_profile", create
    )
    payload: dict[str, JsonValue] = {
        "label": "Gateway",
        "provider": "openai_compatible",
        "model": "team-model",
        "base_url": "https://gateway.example/v1",
        "member_assertion": {"secret_id": str(uuid4()), "header": "X-Team-Member"},
    }
    await PortabilityService(mock_db_session)._create(
        Principal(
            user_id=uuid4(),
            organization_id=uuid4(),
            active_member_role="owner",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        ),
        BundleResourceKind.MODEL_PROFILE,
        payload,
    )
    assert create.await_args is not None
    assert create.await_args.kwargs["member_assertion"].include_email is False


def _asserted_model(assertion: dict[str, JsonValue]) -> BundleResource:
    """A gateway profile's bundle entry, as an export writes it before its references."""
    return BundleResource(
        key=f"model_profile/{uuid4()}",
        kind=BundleResourceKind.MODEL_PROFILE,
        name="Gateway",
        included=frozenset({BundleContentLayer.DEFINITION}),
        definition={
            "label": "Gateway",
            "provider": "openai_compatible",
            "model": "team-model",
            "base_url": "https://gateway.example/v1",
            "member_assertion": assertion,
        },
    )


def test_a_member_assertion_with_an_unknown_setting_is_refused_rather_than_dropped() -> None:
    """A setting from a newer or forged bundle is refused, never silently ignored."""
    resource = _asserted_model({"secret_id": str(uuid4()), "signing_key": "x"})
    with pytest.raises(BadRequestError) as refused:
        definition_model(resource)
    assert refused.value.details == {
        "fields": [
            {
                "field": "bundle.member_assertion.signing_key",
                "message": "Extra inputs are not permitted",
            }
        ]
    }


def test_skipping_the_signing_key_leaves_a_definition_the_import_refuses() -> None:
    """Skipping the key must not disarm the assertion: the copy would name no member."""
    resource = _asserted_model({"secret_id": str(uuid4()), "header": "X-Team-Member"})
    references = tuple(ref for ref, _ in references_for(definition_model(resource)))
    resource = resource.model_copy(update={"references": references})
    (signing,) = references
    assert signing.path == ("member_assertion", "secret_id")

    rebound = rebind_definition(resource, {signing.target: None}, omit=binding_omissions(resource))

    assert rebound.definition["member_assertion"] == {"header": "X-Team-Member"}
    with pytest.raises(BadRequestError) as refused:
        definition_model(resource.model_copy(update={"definition": rebound.definition}))
    assert refused.value.details == {
        "fields": [{"field": "bundle.member_assertion.secret_id", "message": "Field required"}]
    }
