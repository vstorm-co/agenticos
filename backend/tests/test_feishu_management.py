"""Feishu and Lark readiness and operator commands, without a running API."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest
from click.testing import CliRunner

from app.commands import channel
from app.core.config import settings
from app.core.exceptions import AuthorizationError
from app.db.models.agent_run import RunSurface
from app.db.models.channel_identity import ChannelIdentity
from app.repositories import agent_exposure_repo, channel_bot_repo, channel_identity_repo
from app.services.authz.types import Credential, Execution, Principal
from app.services.channel_bot import ChannelBotService
from app.services.channels import _adapters
from app.services.channels.feishu_auth import user_key
from app.services.channels.mentions import ChannelAgentRouter
from app.services.channels.router import ChannelMessageRouter
from tests.test_feishu import BOT_ID, ORG, _bot, _incoming, message_event

pytestmark = pytest.mark.anyio


@pytest.mark.security
@pytest.mark.parametrize(
    "chat_type,mode,require_link,allowed",
    [
        ("group", "open", False, True),
        ("group", "open", True, False),
        ("group", "jwt_linked", False, False),
        ("p2p", "open", False, False),
    ],
)
async def test_unlinked_feishu_sender_uses_only_an_admitted_group_binding(
    chat_type: str, mode: str, require_link: bool, allowed: bool
) -> None:
    incoming = _incoming(message_event(chat_type=chat_type))
    assert incoming is not None
    bot = _bot(access_policy={"mode": mode, "require_link": require_link})
    router = ChannelMessageRouter()
    creator, identity = uuid4(), uuid4()
    binding = MagicMock(organization_id=ORG, created_by_user_id=creator, usage_reporting=None)
    agent = MagicMock(id=uuid4(), slug="support")
    with (
        patch.object(agent_exposure_repo, "list_active_for_bot", return_value=[(binding, agent)]),
        patch(
            "app.services.authz.principals.member_repo.get_active",
            return_value=MagicMock(role="builder"),
        ),
        patch("app.services.authz.principals.user_repo.get_by_id", return_value=None),
        patch("app.services.channels.mentions.AgentRunnerService") as runner,
    ):
        execute = AsyncMock(return_value=("reply", MagicMock()))
        runner.return_value.execute = execute
        turn = ChannelAgentRouter(MagicMock()).answer_default(
            incoming.text,
            platform=incoming.platform,
            organization_id=ORG,
            bot_id=bot.id,
            user_id=None,
            channel_identity_id=identity,
            admit_unlinked=router._admits_unlinked(incoming, bot),
            as_agent=router._answers_as_agent(incoming, bot),
        )
        if not allowed:
            with pytest.raises(AuthorizationError):
                await turn
            execute.assert_not_awaited()
            return
        await turn
    execute.assert_awaited_once()
    call = execute.await_args
    assert call is not None
    ctx = call.args[0]
    assert ctx.user_id == creator and ctx.active_member_role == "builder"
    assert ctx.channel_identity_id == identity and ctx.subject_is_publisher_fallback
    assert call.kwargs["surface"] == RunSurface.FEISHU
    assert call.kwargs["acts_for_sender"] is False
    assert call.kwargs["parks_questions"] is False


@pytest.mark.security
@pytest.mark.parametrize("region", ["cn", "intl"])
@pytest.mark.parametrize(
    "case", ["match", "organization", "edition", "app", "tenant", "inactive", "malformed", "server"]
)
async def test_diagnostics_require_this_apps_active_identity(region: str, case: str) -> None:
    bot = _bot(feishu_region=region)
    ctx = Principal(
        user_id=uuid4(),
        organization_id=ORG,
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    other = "intl" if region == "cn" else "cn"
    key = user_key(
        organization_id=uuid4() if case == "organization" else ORG,
        region=other if case == "edition" else region,
        app_id="cli_cn_app2" if case == "app" else bot.feishu_app_id,
        tenant_key="t_cn2" if case == "tenant" else bot.feishu_tenant_key,
        open_id="ou_alice",
    )
    assert key is not None
    identities = [
        ChannelIdentity(platform="telegram", platform_user_id=key, is_active=True),
        ChannelIdentity(
            platform="feishu",
            platform_user_id=key + ":extra" if case == "malformed" else key,
            server_url="https://example.org" if case == "server" else "",
            is_active=case != "inactive",
        ),
    ]
    db = MagicMock()
    with (
        patch.object(channel_bot_repo, "get_for_org", return_value=bot),
        patch.object(agent_exposure_repo, "bound_to_bot", return_value=None),
        patch.object(channel_identity_repo, "list_for_user", return_value=identities) as accounts,
    ):
        checks = await ChannelBotService(db, ORG).diagnostics(bot.id, ctx)
    accounts.assert_awaited_once_with(db, user_id=ctx.user_id)
    identity = next(check for check in checks.checks if check.code == "identity")
    assert identity.status == ("ok" if case == "match" else "warning")


@pytest.mark.parametrize(
    "webhook,register,https",
    [
        (False, False, True),
        (False, True, True),
        (True, False, True),
        (True, True, True),
        (True, True, False),
    ],
)
def test_webhook_commands_explain_manual_setup_without_opening_credentials(
    monkeypatch: pytest.MonkeyPatch, webhook: bool, register: bool, https: bool
) -> None:
    bot = _bot(webhook_mode=webhook)
    service = MagicMock(spec=ChannelBotService, get=AsyncMock(return_value=bot))

    @asynccontextmanager
    async def scoped(org_id: str | None) -> AsyncGenerator[ChannelBotService]:
        assert org_id == str(ORG)
        yield service

    monkeypatch.setattr(channel, "_channel_service", scoped)
    monkeypatch.delitem(_adapters, "feishu", raising=False)
    monkeypatch.setattr(
        settings, "PUBLIC_BASE_URL", "https://example.org/" if https else "http://localhost"
    )
    command = channel.channel_webhook_register if register else channel.channel_webhook_delete
    result = CliRunner().invoke(command, ["--bot-id", BOT_ID, "--org", str(ORG)])
    service.get.assert_awaited_once_with(UUID(BOT_ID))
    service.get_decrypted_token.assert_not_called()
    assert "feishu" not in _adapters
    assert "Feishu / Lark" in result.output
    if webhook and register and https:
        assert result.exit_code == 0
        assert f"https://example.org/api/v1/feishu/{BOT_ID}/events" in result.output
        assert "im.message.receive_v1" in result.output and "card.action.trigger" in result.output
    else:
        assert result.exit_code == 1
        reason = "HTTPS" if not https else "developer console" if webhook else "WebSocket"
        assert reason in result.output
        assert "/events" not in result.output
    assert "successfully" not in result.output
