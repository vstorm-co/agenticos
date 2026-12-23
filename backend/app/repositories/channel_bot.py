"""ChannelBot repository (PostgreSQL async)."""

from collections.abc import Collection, Sequence
from uuid import UUID

from sqlalchemy import ColumnElement, func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.channel_bot import ChannelBot
from app.services.channels.base import DEFAULT_ACCESS_POLICY


async def get_for_inbound(db: AsyncSession, bot_id: UUID) -> ChannelBot | None:
    """Get a bot by ID without an organization filter.

    Deliberately unscoped: an inbound webhook or poll carries no organization
    context - the bot row *is* where the org comes from. Management code must
    use :func:`get_for_org` instead so a bot cannot be read across tenants.
    """
    return await db.get(ChannelBot, bot_id)


async def get_active_whatsapp_by_numbers(
    db: AsyncSession, *, organization_id: UUID, pairs: Sequence[tuple[str, str]]
) -> list[ChannelBot]:
    """The active WhatsApp bots in this organization that own any of the `(account id, phone-number id)` pairs.

    The verified callback bot supplies the organization for the entire batch.
    """
    if not pairs:
        return []
    result = await db.execute(
        select(ChannelBot).where(
            ChannelBot.organization_id == organization_id,
            ChannelBot.platform == "whatsapp",
            ChannelBot.is_active.is_(True),
            tuple_(ChannelBot.whatsapp_account_id, ChannelBot.whatsapp_phone_number_id).in_(
                list(pairs)
            ),
        )
    )
    return list(result.scalars().all())


async def get_by_ids(db: AsyncSession, bot_ids: set[UUID]) -> dict[UUID, ChannelBot]:
    """The bots behind a batch of participation claims, keyed by id.

    Deliberately unscoped for the same reason :func:`get_for_inbound` is: the
    caller holds session rows, and the bot row is where each one's organization
    comes from. A bot deleted since the claim was recorded is simply absent, and
    the claim it anchored goes unconfirmed.
    """
    if not bot_ids:
        return {}
    result = await db.execute(select(ChannelBot).where(ChannelBot.id.in_(bot_ids)))
    return {bot.id: bot for bot in result.scalars().all()}


async def get_for_org(
    db: AsyncSession,
    bot_id: UUID,
    *,
    organization_id: UUID,
    for_update: bool = False,
    fresh: bool = False,
) -> ChannelBot | None:
    """Get a bot by ID within one organization.

    `for_update` locks the row and re-reads its columns. A writer about to seal
    a credential at the row's recorded key version must hold the row from the
    read, or a rotation committing in between leaves its envelope tagged with a
    version it was not sealed under.
    """
    stmt = (
        select(ChannelBot)
        .where(
            ChannelBot.id == bot_id,
            ChannelBot.organization_id == organization_id,
        )
        .execution_options(populate_existing=fresh)
    )
    if for_update:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    result = await db.execute(stmt)
    return result.scalar_one_or_none()


async def get_by_platform(
    db: AsyncSession,
    platform: str,
    *,
    organization_id: UUID,
    skip: int = 0,
    limit: int = 50,
) -> list[ChannelBot]:
    """Get an organization's bots for a given platform with pagination."""
    result = await db.execute(
        select(ChannelBot)
        .where(
            ChannelBot.platform == platform,
            ChannelBot.organization_id == organization_id,
        )
        .order_by(ChannelBot.created_at.desc())
        .offset(skip)
        .limit(limit)
    )
    return list(result.scalars().all())


def _polling(*platforms: str) -> list[ColumnElement[bool]]:
    return [
        ChannelBot.platform.in_(platforms),
        ChannelBot.is_active.is_(True),
        ChannelBot.webhook_mode.is_(False),
    ]


async def get_active_polling_bot_ids(db: AsyncSession, *platforms: str) -> list[UUID]:
    """The ids of every active polling bot on these platforms, across every organization.

    Deliberately unscoped, like `get_active_polling_bots`: the keeper serves the
    whole deployment. What it claims leases from. Ids, not rows: every API worker
    asked for the full rows - sealed tokens included - every ten seconds, which
    was most of production's statements on an idle day.
    """
    result = await db.execute(select(ChannelBot.id).where(*_polling(*platforms)))
    return list(result.scalars().all())


async def any_active(db: AsyncSession, platform: str) -> bool:
    """Whether any organization has an active bot on this platform, however it is reached.

    Deliberately unscoped: a serving process asks once, to decide whether to load the
    platform's SDK before it takes requests.
    """
    found = await db.execute(
        select(ChannelBot.id)
        .where(ChannelBot.platform == platform, ChannelBot.is_active.is_(True))
        .limit(1)
    )
    return found.scalar_one_or_none() is not None


async def get_active_polling_bots(
    db: AsyncSession, *platforms: str, ids: Collection[UUID] | None = None
) -> list[ChannelBot]:
    """Get all active polling bots on these platforms, across every organization.

    Deliberately unscoped: the poller is a background worker serving the whole
    deployment, not a request made by a member of one organization. Each bot it
    returns still carries its own `organization_id`. Several platforms in one
    query (#2227). `ids` narrows it to the bots a pass has just claimed.
    """
    statement = select(ChannelBot).where(*_polling(*platforms))
    if ids is not None:
        statement = statement.where(ChannelBot.id.in_(ids))
    result = await db.execute(statement)
    return list(result.scalars().all())


async def create(
    db: AsyncSession,
    *,
    organization_id: UUID,
    platform: str,
    name: str,
    token_encrypted: str,
    secret_key_version: int,
    webhook_mode: bool = False,
    webhook_url: str | None = None,
    api_base_url: str | None = None,
    webhook_secret_encrypted: str | None = None,
    access_policy: dict | None = None,
    slack_signing_secret_encrypted: str | None = None,
    slack_app_token_encrypted: str | None = None,
    transcribe_voice_notes: bool = True,
    command_token_encrypted: str | None = None,
    teams_app_id: str | None = None,
    teams_tenant_id: str | None = None,
    whatsapp_phone_number_id: str | None = None,
    whatsapp_account_id: str | None = None,
    whatsapp_verify_token_encrypted: str | None = None,
    feishu_region: str | None = None,
    feishu_app_id: str | None = None,
    feishu_tenant_key: str | None = None,
    speech_to_text_provider: str | None = None,
    speech_to_text_model: str | None = None,
    speech_to_text_secret_id: UUID | None = None,
    ack_reaction: str | None = None,
    stream_answers: bool = True,
    step_display: str = "timeline",
    rate_answers: bool = True,
) -> ChannelBot:
    """Create a new channel bot owned by an organization."""
    bot = ChannelBot(
        organization_id=organization_id,
        platform=platform,
        name=name,
        transcribe_voice_notes=transcribe_voice_notes,
        speech_to_text_provider=speech_to_text_provider,
        speech_to_text_model=speech_to_text_model,
        speech_to_text_secret_id=speech_to_text_secret_id,
        ack_reaction=ack_reaction,
        stream_answers=stream_answers,
        step_display=step_display,
        rate_answers=rate_answers,
        token_encrypted=token_encrypted,
        secret_key_version=secret_key_version,
        webhook_mode=webhook_mode,
        webhook_url=webhook_url,
        api_base_url=api_base_url,
        webhook_secret_encrypted=webhook_secret_encrypted,
        teams_app_id=teams_app_id,
        teams_tenant_id=teams_tenant_id,
        whatsapp_phone_number_id=whatsapp_phone_number_id,
        whatsapp_account_id=whatsapp_account_id,
        whatsapp_verify_token_encrypted=whatsapp_verify_token_encrypted,
        feishu_region=feishu_region,
        feishu_app_id=feishu_app_id,
        feishu_tenant_key=feishu_tenant_key,
        access_policy=access_policy or dict(DEFAULT_ACCESS_POLICY),
        slack_signing_secret_encrypted=slack_signing_secret_encrypted,
        slack_app_token_encrypted=slack_app_token_encrypted,
        command_token_encrypted=command_token_encrypted,
    )
    db.add(bot)
    await db.flush()
    await db.refresh(bot)
    return bot


async def update(
    db: AsyncSession,
    *,
    db_bot: ChannelBot,
    update_data: dict,
) -> ChannelBot:
    """Update a channel bot."""
    for field, value in update_data.items():
        setattr(db_bot, field, value)
    db.add(db_bot)
    await db.flush()
    await db.refresh(db_bot)
    return db_bot


async def delete(db: AsyncSession, bot_id: UUID, *, organization_id: UUID) -> bool:
    """Delete one organization's bot. Returns True if deleted, False if not found."""
    bot = await get_for_org(db, bot_id, organization_id=organization_id)
    if not bot:
        return False
    await db.delete(bot)
    await db.flush()
    return True


async def count(db: AsyncSession, *, organization_id: UUID) -> int:
    """Count an organization's channel bots."""
    result = await db.scalar(
        select(func.count())
        .select_from(ChannelBot)
        .where(ChannelBot.organization_id == organization_id)
    )
    return result or 0


async def list_for_org(
    db: AsyncSession,
    *,
    organization_id: UUID,
    skip: int = 0,
    limit: int = 50,
) -> list[ChannelBot]:
    """List an organization's channel bots with pagination."""
    result = await db.execute(
        select(ChannelBot)
        .where(ChannelBot.organization_id == organization_id)
        .order_by(ChannelBot.created_at.desc())
        .offset(skip)
        .limit(limit)
    )
    return list(result.scalars().all())
