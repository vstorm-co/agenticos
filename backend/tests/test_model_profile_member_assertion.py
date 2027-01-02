"""Setting a profile to tell its gateway which member each request is for.

The signing key is lent exactly as a provider key is: it has to be this
organization's member assertion key, one the caller can see, stored for the
endpoint the requests go to - and a profile whose key is gone refuses its runs
rather than sending them unsigned.
"""

import uuid
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import SecretStr

from app.agents.member_assertion import MEMBER_ASSERTION_PURPOSE, MemberAssertionSigner
from app.core.exceptions import BadRequestError
from app.core.secret_kinds import (
    NOT_STORED_FOR_ADDRESS_REASON,
    MemberAssertionKeySecret,
)
from app.schemas.model_profile import MemberAssertion, ModelProfileRead, ModelProfileUpdate
from app.services.authz import Action
from app.services.model_profile import ModelProfileService
from tests.test_model_profiles import _ctx, _db, _profile, _vault_secret

pytestmark = [pytest.mark.anyio, pytest.mark.security]

GATEWAY = "https://gateway.example/v1"
SIGNING_KEY = "s" * 40
MODULE = "app.services.model_profile"


def _signing_key(ctx, *, endpoints=(GATEWAY,), purpose=MEMBER_ASSERTION_PURPOSE) -> MagicMock:
    return _vault_secret(
        ctx,
        purpose=purpose,
        value=MemberAssertionKeySecret(signing_key=SIGNING_KEY),
        endpoints=endpoints,
    )


def _assertion(secret_id: uuid.UUID, **overrides: Any) -> MemberAssertion:
    return MemberAssertion(secret_id=secret_id, **overrides)


async def _create(
    ctx, assertion: MemberAssertion, *, provider="openai_compatible", key=None, params=None
):
    provider_key = _vault_secret(ctx, purpose=provider, endpoints=[GATEWAY])
    secrets = {provider_key.id: provider_key, **({key.id: key} if key is not None else {})}
    with (
        patch(
            f"{MODULE}.organization_secret_repo.get",
            new=AsyncMock(side_effect=lambda _db, secret_id, **_: secrets.get(secret_id)),
        ),
        patch(
            f"{MODULE}.AuthorizationService.authorize",
            new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
        ) as access,
        patch(f"{MODULE}._checked_endpoint", new=AsyncMock(side_effect=lambda _spec, url: url)),
        patch(f"{MODULE}.ModelProfileService._listed_model", new=AsyncMock(return_value=None)),
        patch(
            f"{MODULE}.credential_repo.create_profile",
            new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
        ) as create,
        patch(f"{MODULE}.record_audit", new=AsyncMock()),
        patch("app.services.system_agents.SystemAgentService.adopt_model", new=AsyncMock()),
    ):
        await ModelProfileService(_db()).create_profile(
            ctx,
            label="Gateway",
            provider=provider,
            model="team-model",
            secret_id=provider_key.id,
            base_url=GATEWAY,
            params=params,
            member_assertion=assertion,
        )
    return create, access


async def test_an_assertion_signed_with_a_key_stored_for_the_gateway_is_kept() -> None:
    ctx = _ctx()
    key = _signing_key(ctx)
    create, access = await _create(ctx, _assertion(key.id, when_no_member="agent_owner"), key=key)

    assert create.await_args.kwargs["member_assertion"] == {
        "secret_id": str(key.id),
        "header": "X-AgenticOS-Member-Assertion",
        "issuer": "agenticos",
        "subject": "user_id",
        "audience": None,
        "include_email": False,
        "lifetime_seconds": 120,
        "when_no_member": "agent_owner",
    }
    # The caller has to be able to see the key they lend the profile.
    assert any(
        call.args[1] is Action.SECRETS_VIEW and call.args[2].row is key
        for call in access.await_args_list
    )


async def test_a_profile_asserts_nobody_unless_asked() -> None:
    ctx = _ctx()
    with (
        patch(f"{MODULE}._checked_endpoint", new=AsyncMock(side_effect=lambda _spec, url: url)),
        patch(f"{MODULE}.ModelProfileService._check_key", new=AsyncMock()),
        patch(f"{MODULE}.ModelProfileService._listed_model", new=AsyncMock(return_value=None)),
        patch(
            f"{MODULE}.credential_repo.create_profile",
            new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
        ) as create,
        patch(f"{MODULE}.record_audit", new=AsyncMock()),
        patch("app.services.system_agents.SystemAgentService.adopt_model", new=AsyncMock()),
    ):
        await ModelProfileService(_db()).create_profile(
            ctx,
            label="Gateway",
            provider="openai_compatible",
            model="team-model",
            secret_id=uuid.uuid4(),
            base_url=GATEWAY,
        )
    assert create.await_args.kwargs["member_assertion"] is None


async def test_a_vendors_public_api_is_never_told_who_the_members_are() -> None:
    ctx = _ctx()
    key = _signing_key(ctx, endpoints=(GATEWAY,))
    with pytest.raises(BadRequestError) as refused:
        await _create(ctx, _assertion(key.id), provider="openai", key=key)
    assert refused.value.details["fields"][0]["field"] == "member_assertion"


@pytest.mark.parametrize("why", ["missing", "hidden"])
async def test_a_key_the_caller_cannot_see_is_refused_like_one_that_does_not_exist(
    why: str,
) -> None:
    ctx = _ctx()
    key = _signing_key(ctx)
    provider_key = _vault_secret(ctx, purpose="openai_compatible", endpoints=[GATEWAY])

    async def visible(_principal, _action, target) -> SimpleNamespace:
        return SimpleNamespace(allowed=target.row is provider_key)

    with (
        patch(
            f"{MODULE}.organization_secret_repo.get",
            new=AsyncMock(
                side_effect=lambda _db, secret_id, **_: {
                    provider_key.id: provider_key,
                    **({key.id: key} if why == "hidden" else {}),
                }.get(secret_id)
            ),
        ),
        patch(f"{MODULE}.AuthorizationService.authorize", new=AsyncMock(side_effect=visible)),
        patch(f"{MODULE}._checked_endpoint", new=AsyncMock(side_effect=lambda _spec, url: url)),
        pytest.raises(BadRequestError, match="not in this organization's vault"),
    ):
        await ModelProfileService(_db()).create_profile(
            ctx,
            label="Gateway",
            provider="openai_compatible",
            model="team-model",
            secret_id=provider_key.id,
            base_url=GATEWAY,
            member_assertion=_assertion(key.id),
        )


async def test_a_key_kept_for_something_else_does_not_sign() -> None:
    """The gateway's own API key is not a signing key, even of the right length."""
    ctx = _ctx()
    key = _signing_key(ctx, purpose="openai_compatible")
    with pytest.raises(BadRequestError, match="not for model gateway member assertions"):
        await _create(ctx, _assertion(key.id), key=key)


async def test_a_key_not_stored_for_the_gateway_is_not_sent_to_it() -> None:
    """Whoever can only see the key must not have assertions sent to a server of theirs."""
    ctx = _ctx()
    key = _signing_key(ctx, endpoints=("https://elsewhere.example/v1",))
    with pytest.raises(BadRequestError) as refused:
        await _create(ctx, _assertion(key.id), key=key)
    assert refused.value.details["fields"][0]["field"] == "member_assertion"
    assert refused.value.details["reason"] == NOT_STORED_FOR_ADDRESS_REASON


@pytest.mark.parametrize("spelled", ["x-api-key", "X-API-KEY"])
async def test_a_header_the_profiles_own_headers_send_is_refused(spelled: str) -> None:
    """The assertion would replace a proxy's own key there, and the requests lose it."""
    ctx = _ctx()
    key = _signing_key(ctx)
    params = {"extra_headers": {spelled: "sk-proxy-key"}}
    with pytest.raises(BadRequestError, match="already send") as refused:
        await _create(ctx, _assertion(key.id, header="X-Api-Key"), key=key, params=params)
    assert refused.value.details["fields"][0]["field"] == "member_assertion"
    assert "sk-proxy-key" not in repr(refused.value.details)

    create, _ = await _create(ctx, _assertion(key.id), key=key, params=params)
    assert create.await_args.kwargs["params"] == params


async def _update(ctx, profile, changes: dict[str, Any], key: MagicMock | None):
    provider_key = _vault_secret(
        ctx,
        purpose=profile.provider,
        endpoints=[url for url in (profile.base_url, changes.get("base_url")) if url],
    )
    provider_key.id = profile.secret_id
    secrets = {provider_key.id: provider_key, **({key.id: key} if key is not None else {})}
    with (
        patch(f"{MODULE}.credential_repo.get_profile", new=AsyncMock(return_value=profile)),
        patch(f"{MODULE}.credential_repo.get_profile_by_label", new=AsyncMock(return_value=None)),
        patch(
            f"{MODULE}.organization_secret_repo.get",
            new=AsyncMock(side_effect=lambda _db, secret_id, **_: secrets.get(secret_id)),
        ),
        patch(
            f"{MODULE}.AuthorizationService.authorize",
            new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
        ),
        patch(f"{MODULE}._checked_endpoint", new=AsyncMock(side_effect=lambda _spec, url: url)),
        patch(
            f"{MODULE}.credential_repo.update_profile",
            new=AsyncMock(side_effect=lambda _db, **kwargs: kwargs["profile"]),
        ) as update,
        patch(f"{MODULE}.record_audit", new=AsyncMock()) as audit,
    ):
        await ModelProfileService(_db()).update_profile(
            ctx, profile.id, ModelProfileUpdate.model_validate(changes)
        )
    return update, audit


async def test_an_edit_turns_assertions_on_and_off_and_audits_only_the_field() -> None:
    ctx = _ctx()
    key = _signing_key(ctx)
    profile = _profile(ctx, provider="openai_compatible", base_url=GATEWAY, api="chat")

    update, audit = await _update(
        ctx, profile, {"member_assertion": {"secret_id": str(key.id)}}, key
    )
    stored = update.await_args.kwargs["update_data"]["member_assertion"]
    assert stored["secret_id"] == str(key.id)
    assert audit.await_args.kwargs["details"] == {"fields": ["member_assertion"]}
    assert SIGNING_KEY not in repr(audit.await_args)

    profile.member_assertion = stored
    update, _ = await _update(ctx, profile, {"member_assertion": None}, None)
    assert update.await_args.kwargs["update_data"] == {"member_assertion": None}


async def test_a_new_endpoint_is_checked_against_the_stored_signing_key() -> None:
    ctx = _ctx()
    key = _signing_key(ctx)
    profile = _profile(ctx, provider="openai_compatible", base_url=GATEWAY, api="chat")
    profile.member_assertion = _assertion(key.id).model_dump(mode="json")

    with pytest.raises(BadRequestError) as refused:
        await _update(ctx, profile, {"base_url": "https://elsewhere.example/v1"}, key)
    assert refused.value.details["reason"] == NOT_STORED_FOR_ADDRESS_REASON

    key.endpoints.append("https://elsewhere.example/v1")
    update, _ = await _update(ctx, profile, {"base_url": "https://elsewhere.example/v1"}, key)
    assert update.await_args.kwargs["update_data"]["base_url"] == "https://elsewhere.example/v1"


async def test_an_edit_cannot_give_the_assertion_a_header_the_profile_already_sends() -> None:
    ctx = _ctx()
    key = _signing_key(ctx)
    profile = _profile(ctx, provider="openai_compatible", base_url=GATEWAY, api="chat")
    profile.params = {"extra_headers": {"x-api-key": "sk-proxy-key"}}

    with pytest.raises(BadRequestError, match="already send"):
        await _update(
            ctx,
            profile,
            {"member_assertion": {"secret_id": str(key.id), "header": "X-Api-Key"}},
            key,
        )
    profile.member_assertion = _assertion(key.id).model_dump(mode="json")
    with pytest.raises(BadRequestError, match="already send"):
        await _update(
            ctx,
            profile,
            {"params": {"extra_headers": {"X-AgenticOS-Member-Assertion": "static"}}},
            key,
        )

    update, _ = await _update(ctx, profile, {"params": {"extra_headers": {"x-trace": "kept"}}}, key)
    assert update.await_args.kwargs["update_data"] == {
        "params": {"extra_headers": {"x-trace": "kept"}}
    }


async def test_a_rename_does_not_look_the_signing_key_up_again() -> None:
    ctx = _ctx()
    profile = _profile(ctx, provider="openai_compatible", base_url=GATEWAY, api="chat")
    profile.member_assertion = _assertion(uuid.uuid4()).model_dump(mode="json")

    update, _ = await _update(ctx, profile, {"label": "Renamed"}, None)
    assert update.await_args.kwargs["update_data"] == {"label": "Renamed"}


async def _resolved(ctx, profile, secrets: dict[uuid.UUID, MagicMock]):
    with patch(
        f"{MODULE}.organization_secret_repo.get",
        new=AsyncMock(side_effect=lambda _db, secret_id, **_: secrets.get(secret_id)),
    ):
        return await ModelProfileService(_db()).resolve_credential(ctx.organization_id, profile)


async def test_a_run_signs_with_the_profiles_contract_and_the_opened_key() -> None:
    ctx = _ctx()
    key = _signing_key(ctx)
    provider_key = _vault_secret(ctx, purpose="openai_compatible", endpoints=[GATEWAY])
    profile = _profile(
        ctx, secret=provider_key, provider="openai_compatible", base_url=GATEWAY, api="chat"
    )
    profile.member_assertion = _assertion(
        key.id,
        header="X-Person",
        issuer="agents",
        audience="https://gateway.example",
        subject="oidc_subject",
        include_email=True,
        lifetime_seconds=60,
    ).model_dump(mode="json")

    credential = await _resolved(ctx, profile, {provider_key.id: provider_key, key.id: key})

    assert credential.member_assertion == MemberAssertionSigner(
        header="X-Person",
        issuer="agents",
        subject="oidc_subject",
        lifetime_seconds=60,
        when_no_member="omit",
        key=SecretStr(SIGNING_KEY),
        audience="https://gateway.example",
        include_email=True,
    )


def test_an_assertion_stored_before_audiences_existed_reads_with_none() -> None:
    """A stored row with no `audience` key reads as none: its tokens are unchanged."""
    stored = {
        "secret_id": str(uuid.uuid4()),
        "header": "X-AgenticOS-Member-Assertion",
        "issuer": "agenticos",
        "subject": "user_id",
        "lifetime_seconds": 120,
        "when_no_member": "omit",
    }
    assert MemberAssertion.model_validate(stored).audience is None


@pytest.mark.parametrize("change", ["deleted", "repurposed", "moved"])
async def test_a_profile_whose_signing_key_is_gone_refuses_rather_than_sends_unsigned(
    change: str,
) -> None:
    ctx = _ctx()
    key = _signing_key(
        ctx,
        purpose="custom" if change == "repurposed" else MEMBER_ASSERTION_PURPOSE,
        endpoints=("https://elsewhere.example/v1",) if change == "moved" else (GATEWAY,),
    )
    provider_key = _vault_secret(ctx, purpose="openai_compatible", endpoints=[GATEWAY])
    profile = _profile(
        ctx, secret=provider_key, provider="openai_compatible", base_url=GATEWAY, api="chat"
    )
    profile.member_assertion = _assertion(key.id).model_dump(mode="json")
    secrets = {provider_key.id: provider_key, **({} if change == "deleted" else {key.id: key})}

    with pytest.raises(BadRequestError, match="signs its member assertions") as refused:
        await _resolved(ctx, profile, secrets)
    assert refused.value.details == {"profile_id": str(profile.id)}


def test_the_profile_read_names_the_key_and_never_holds_it() -> None:
    ctx = _ctx()
    key_id = uuid.uuid4()
    profile = _profile(ctx, provider="openai_compatible", base_url=GATEWAY, api="chat")
    profile.member_assertion = _assertion(key_id).model_dump(mode="json")
    profile.context_length = None
    profile.created_at = profile.updated_at = None

    read = ModelProfileRead.model_validate(
        {
            **{
                field: getattr(profile, field)
                for field in ModelProfileRead.model_fields
                if field not in {"created_at", "updated_at"}
            },
            "created_at": "2026-12-26T00:00:00Z",
        }
    )
    body = read.model_dump_json()
    assert str(key_id) in body
    assert "signing_key" not in body
