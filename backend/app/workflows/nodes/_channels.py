"""What the channel steps share: one of the organization's bots, reached as itself.

Each platform has its own steps - `slack.message.send`, `mattermost.messages.read`,
`telegram.members.list` - built from one operation each and registered once per
platform that supports it. A step names a bot of its own platform and acts
through the adapter the platform's inbound traffic already goes through, with
the bot's own token from the vault. So a message a workflow sends arrives as
that bot, and what a step can read is exactly what the bot may read there.

A bot speaks for the whole organization, so using one takes `channels:manage`:
the graph's author must hold it to publish, and the run's principal on every
run, read afresh - a member who loses it stops the step with
`CHANNEL_NOT_USABLE`, as does a bot that was deleted or switched off.
"""

import logging
from collections.abc import Awaitable, Callable
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, create_model
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities.channel_tools._directory import ChannelDirectoryUnsupported
from app.core.permissions import AuthContext, Perm
from app.db.models.channel_bot import ChannelBot
from app.db.session import get_worker_db_context
from app.repositories import channel_bot as channel_bot_repo
from app.services.authz import PrincipalService
from app.services.channel_bot import unseal_bot_token
from app.services.channels import get_adapter
from app.services.channels.base import ChannelAdapter
from app.services.channels.teams import teams_adapter
from app.services.channels.whatsapp import whatsapp_adapter
from app.services.workflow_execution import context
from app.workflows.contracts.results import Failed, NodeResult, WorkflowError

logger = logging.getLogger(__name__)

type Platform = Literal["slack", "mattermost", "telegram", "teams", "whatsapp"]

PLATFORM_NAMES: dict[Platform, str] = {
    "slack": "Slack",
    "mattermost": "Mattermost",
    "telegram": "Telegram",
    "teams": "Teams",
    "whatsapp": "WhatsApp",
}

# The platforms a workflow can listen and answer on; a Teams bot's turns are not
# workflow input. Teams has write steps of its own (`teams.message.send`/`.update`).
WORKFLOW_PLATFORMS: tuple[Platform, ...] = ("slack", "mattermost", "telegram")


class ChannelBotConfig(BaseModel):
    """Which bot the step acts as."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    bot_id: UUID = Field(
        title="Bot",
        description="Which of the organization's channel bots this step acts as",
        json_schema_extra={"x-resource": "channel_bot"},
    )


def for_platform[Config: ChannelBotConfig](
    config: type[Config], platform: Platform
) -> type[Config]:
    """`config` for one platform's step: its bot field names the platform, so the
    editor offers only that platform's bots."""
    name = PLATFORM_NAMES[platform]
    return create_model(
        f"{name}{config.__name__.removeprefix('Channel')}",
        __base__=config,
        __doc__=config.__doc__,
        bot_id=(
            UUID,
            Field(
                title=f"{name} bot",
                description=f"Which of the organization's {name} bots this step acts as",
                json_schema_extra={"x-resource": "channel_bot", "x-platform": platform},
            ),
        ),
    )


def failed(code: str, message: str, **details: Any) -> Failed:
    return Failed(error=WorkflowError(code=code, message=message, details=details))


async def _usable_bot(
    db: AsyncSession, auth: AuthContext, bot_id: UUID, platform: Platform | None
) -> ChannelBot | None:
    """The bot, if `auth` may act as it and it is on and on `platform` - any, for `None`."""
    if not PrincipalService.holds(auth, Perm.CHANNELS_MANAGE):
        return None
    bot = await channel_bot_repo.get_for_org(db, bot_id, organization_id=auth.organization_id)
    usable = bot is not None and bot.is_active and (platform is None or bot.platform == platform)
    return bot if usable else None


type ResourceCheck = Callable[
    [AsyncSession, AuthContext, BaseModel], Awaitable[list[tuple[str, str]]]
]


def check_bot_on(platform: Platform) -> ResourceCheck:
    """The publish check for one platform's steps."""

    async def check_bot(
        db: AsyncSession, ctx: AuthContext, config: BaseModel
    ) -> list[tuple[str, str]]:
        """Refuse a bot of another platform, one the author may not act as, or one gone or off."""
        if not isinstance(config, ChannelBotConfig) or await _usable_bot(
            db, ctx, config.bot_id, platform
        ):
            return []
        return [
            (
                "bot_id",
                f"This is not an active {PLATFORM_NAMES[platform]} bot you can act as - "
                "using one needs channels:manage",
            )
        ]

    return check_bot


async def check_listening_bot(
    db: AsyncSession, ctx: AuthContext, config: BaseModel
) -> list[tuple[str, str]]:
    """The publish check for the Channel message trigger: a Slack, Mattermost or
    Telegram bot the author may act as - what it hears is the organization's, so
    listening to it takes `channels:manage` as speaking as it does. A Teams bot is
    refused: a workflow can post as one, but not listen to it."""
    if not isinstance(config, ChannelBotConfig):
        return []
    bot = await _usable_bot(db, ctx, config.bot_id, None)
    if bot is None:
        return [
            (
                "bot_id",
                "This is not an active channel bot you can act as - using one needs "
                "channels:manage",
            )
        ]
    if bot.platform not in WORKFLOW_PLATFORMS:
        return [
            (
                "bot_id",
                f"A workflow cannot listen to a {PLATFORM_NAMES.get(bot.platform, bot.platform)} bot - choose a Slack, Mattermost "
                "or Telegram bot",
            )
        ]
    return []


type BotCall = Callable[[ChannelAdapter, str, str | None], Awaitable[NodeResult]]
"""The step's own call: the platform's adapter, the bot's token, its server address."""

type NodeHandler = Callable[[BaseModel | None, BaseModel | None], Awaitable[NodeResult]]


async def with_bot(config: ChannelBotConfig, platform: Platform, call: BotCall) -> NodeResult:
    """Run `call` as the step's bot, or say why it cannot.

    The bot is re-read on every run against the run's principal, and must still
    be a bot of the step's platform. A platform that refuses what a bot asks at
    run time fails with `CHANNEL_UNSUPPORTED` rather than an empty answer.
    """
    current = context.current()
    async with get_worker_db_context() as db:
        bot = await _usable_bot(db, current.auth, config.bot_id, platform)
    if bot is None:
        return failed(
            "CHANNEL_NOT_USABLE",
            f"The {PLATFORM_NAMES[platform]} bot this step acts as is gone, switched off, "
            "or no longer yours to use",
        )
    # Workers can reach a send without having handled any inbound traffic.
    if bot.platform == "teams":
        adapter = teams_adapter()
    elif bot.platform == "whatsapp":
        adapter = whatsapp_adapter()
    else:
        try:
            adapter = get_adapter(bot.platform)
        except KeyError:
            from app.services.channels.handback import ensure_channel_adapters

            ensure_channel_adapters()
            adapter = get_adapter(bot.platform)
    try:
        return await call(adapter, unseal_bot_token(bot), bot.api_base_url)
    except ChannelDirectoryUnsupported as exc:
        return failed("CHANNEL_UNSUPPORTED", str(exc), platform=bot.platform)
    except Exception:
        # A platform's error can quote the request, and the request carries the token.
        logger.exception("workflow_channel_step_failed", extra={"platform": bot.platform})
        return Failed(
            error=WorkflowError(
                code="CHANNEL_CALL_FAILED",
                message=f"{bot.platform.capitalize()} did not answer",
                details={"platform": bot.platform},
                retryable=True,
            )
        )
