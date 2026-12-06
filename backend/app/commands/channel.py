"""Channel management CLI commands.

Commands:
    channel-list-bots         - List all registered channel bots
    channel-add-bot           - Register a new channel bot
    channel-webhook-register  - Register a bot's webhook URL with its platform
    channel-webhook-delete    - Remove webhook for a bot (switches to polling)
    channel-test-message      - Send a test message through a bot
    channel-whatsapp-health   - Check Meta messaging health without sending
    channel-forget-customer   - Erase a WhatsApp customer and what is kept of them
    channel-public-line       - Show what a WhatsApp line reaches; switch it on or off

Every command acts through the bot's own platform, read from its row. They used
to name Telegram, which is what a channels CLI written when there was one
channel looks like - and it meant a Mattermost operator had no way to read the
webhook address, and got a Telegram API failure from a test message.

**Every command acts for one organization**, named by `--org` or, on a
deployment that has exactly one, that one. A channel bot is org-scoped and so is
every management call on it; these commands built the service with no
organization at all, which raised `RuntimeError` from the first property that
read it - and three of the five caught it in a bare `except Exception` and
printed "Bot not found" about a bot that existed (#1350). None of them worked,
and the docs name them as the only route on a deployment with no browser
pointed at it.
"""

import asyncio
import sys
from contextlib import asynccontextmanager
from dataclasses import asdict
from typing import Any, Literal, TextIO
from uuid import UUID

import click
from pydantic import ValidationError

from app.commands import command, error, info, success
from app.core.exceptions import AppException, NotFoundError
from app.db.session import get_db_context
from app.repositories import organization_repo
from app.schemas.channel_bot import (
    AccessPolicy,
    ChannelBotCreate,
    ChannelBotUpdate,
    PublicLineRead,
)
from app.services.channel_bot import ChannelBotService, unseal_webhook_secret
from app.services.channels import INBOUND_PATHS, get_adapter, inbound_webhook_url
from app.services.channels.base import OutgoingMessage
from app.services.channels.whatsapp_erasure import CustomerErasure


@asynccontextmanager
async def _channel_service(org_id: str | None):
    """Open a DB session and yield a ChannelBotService scoped to one tenant.

    The scoping is the whole point: `ChannelBotService(db)` with no organization
    may only serve inbound dispatch, and every call these commands make is a
    management call, so an unscoped instance raised on the first one.
    """
    async with get_db_context() as db:
        yield ChannelBotService(db, organization_id=await _resolve_org(db, org_id))


async def _resolve_org(db, org_id: str | None) -> UUID:
    """Which organization this command acts for.

    `--org` when given. Otherwise the deployment's only organization, because a
    self-hosted install with one tenant should not have to name it in every
    command - and a deployment with several is asked rather than guessed at,
    since picking one would act on somebody's bots by accident.
    """
    if org_id is not None:
        try:
            return UUID(org_id)
        except ValueError as exc:
            error(f"Not an organization id: {org_id}")
            raise SystemExit(1) from exc

    orgs = await organization_repo.list_all(db)
    if len(orgs) == 1:
        return orgs[0].id
    if not orgs:
        error("This deployment has no organizations - run `make platform-bootstrap` first.")
        raise SystemExit(1)
    error(f"This deployment has {len(orgs)} organizations. Name one with --org:")
    for org in orgs:
        info(f"  {org.id}  {org.name}")
    raise SystemExit(1)


def _org_option(fn):
    """`--org`, on every command here, described the same way once."""
    return click.option(
        "--org",
        "org_id",
        default=None,
        help="Organization id. Defaults to the only one, if there is only one.",
    )(fn)


def _coerce_bot_id(bot_id: str) -> Any:
    """The option as the id the service takes.

    Raises:
        NotFoundError: If it is not a UUID. Deliberately the same refusal a
            missing bot produces, because to an operator who mistyped the option
            they are the same mistake - and a `ValueError` here reached the top
            of three commands as a traceback, which reads as a broken tool
            rather than as a typo.
    """
    try:
        return UUID(bot_id)
    except ValueError as exc:
        raise NotFoundError(message="Bot not found", details={"bot_id": bot_id}) from exc


@command("channel-list-bots", help="List all registered channel bots")
@click.option("--platform", "-p", default=None, help="Filter by platform (e.g. telegram)")
@_org_option
def channel_list_bots(platform: str | None, org_id: str | None) -> None:
    """List all channel bots stored in the database."""

    async def _run() -> None:
        async with _channel_service(org_id) as svc:
            bots = await svc.list_by_platform(platform)

        if not bots:
            info("No channel bots registered.")
            return

        info(f"{'ID':<38}  {'Platform':<12}  {'Name':<30}  {'Active'}")
        info("-" * 90)
        for bot in bots:
            active_flag = "yes" if bot.is_active else "no"
            info(f"{bot.id!s:<38}  {bot.platform:<12}  {bot.name:<30}  {active_flag}")

    asyncio.run(_run())


def _read_bot_token(token: str | None, token_file: TextIO | None) -> str:
    """Keep credentials out of shell history without removing the existing flag."""
    if token is not None and token_file is not None:
        raise click.UsageError("Use either --token or --token-file, not both.")
    if token_file is not None:
        try:
            contents = token_file.read(503)
        except OSError, UnicodeError:
            raise click.ClickException("Cannot read the bot token file as UTF-8 text.") from None
        if len(contents) > 502:
            raise click.ClickException("The bot token file exceeds 502 characters.")
        value = contents.strip()
    elif token is not None:
        value = token.strip()
    else:
        value = click.prompt("Bot token", hide_input=True, type=str).strip()
    if not 10 <= len(value) <= 500 or any(char in value for char in "\n\r\x00"):
        raise click.UsageError("The bot token must be a single line of 10 to 500 characters.")
    return value


@command("channel-add-bot", help="Register a new channel bot")
@click.option(
    "--platform",
    required=True,
    type=click.Choice(
        [
            "telegram",
            "slack",
            "mattermost",
            "teams",
            "discord",
            "matrix",
            "google_chat",
            "sms",
            "email",
            "imessage",
            "whatsapp",
        ]
    ),
    help="Platform name",
)
@click.option("--name", "-n", required=True, help="Bot display name")
@click.option("--token", "-t", default=None, help="Bot token. Omit to enter it at a hidden prompt.")
@click.option(
    "--token-file",
    type=click.File("r", encoding="utf-8"),
    default=None,
    help="Read the bot token from a protected UTF-8 file, or - for stdin. Mutually exclusive with --token.",
)
@click.option(
    "--discord-guild",
    "discord_guild_ids",
    multiple=True,
    help="An explicitly approved Discord server ID. Repeat for several; empty permits DMs only.",
)
@click.option(
    "--mode",
    default="open",
    type=click.Choice(["open", "whitelist", "jwt_linked", "group_only"]),
    help="Access policy mode. jwt_linked answers only chat accounts linked to a member.",
)
@click.option(
    "--api-base-url",
    default=None,
    help=(
        "The bot's own Mattermost, Matrix homeserver or BlueBubbles server URL. "
        "Required for self-hosted channels."
    ),
)
@click.option(
    "--webhook-secret",
    default=None,
    help=(
        "The token the platform generated for its outgoing webhook. Mattermost "
        "shows it when the integration is created; Telegram needs none here. "
        "WhatsApp: the Meta app secret."
    ),
)
@click.option(
    "--teams-app-id",
    default=None,
    help="The Azure Bot's Microsoft App ID. Teams only; --token is its client secret.",
)
@click.option(
    "--teams-tenant-id",
    default=None,
    help="The Entra tenant the single-tenant Azure Bot is registered in. Teams only.",
)
@click.option(
    "--whatsapp-phone-number-id",
    default=None,
    help="The WhatsApp Business phone number's id. WhatsApp only; --token is its access token.",
)
@click.option(
    "--whatsapp-account-id",
    default=None,
    help="The WhatsApp Business Account id the number belongs to. WhatsApp only.",
)
@click.option(
    "--whatsapp-verify-token",
    default=None,
    help="The token Meta's webhook handshake presents; you choose it. WhatsApp only.",
)
@_org_option
def channel_add_bot(
    platform: str,
    name: str,
    token: str | None,
    token_file: TextIO | None,
    discord_guild_ids: tuple[str, ...],
    mode: Literal["open", "whitelist", "jwt_linked", "group_only"],
    org_id: str | None,
    api_base_url: str | None,
    webhook_secret: str | None,
    teams_app_id: str | None,
    teams_tenant_id: str | None,
    whatsapp_phone_number_id: str | None,
    whatsapp_account_id: str | None,
    whatsapp_verify_token: str | None,
) -> None:
    """Encrypt the bot token and register the bot in the database.

    The only way to register a bot on a deployment with no browser pointed at
    it, which is what a Mattermost server behind a VPN usually is.
    """

    resolved_token = _read_bot_token(token, token_file)

    async def _run() -> None:
        try:
            data = ChannelBotCreate(
                platform=platform,
                name=name,
                token=resolved_token,
                access_policy=AccessPolicy(mode=mode, discord_guild_ids=list(discord_guild_ids)),
                api_base_url=api_base_url,
                webhook_secret=webhook_secret,
                # A pasted secret is only ever for an inbound webhook, so saying so
                # here saves an operator a second command to switch the mode on.
                webhook_mode=webhook_secret is not None,
                teams_app_id=teams_app_id,
                teams_tenant_id=teams_tenant_id,
                whatsapp_phone_number_id=whatsapp_phone_number_id,
                whatsapp_account_id=whatsapp_account_id,
                whatsapp_verify_token=whatsapp_verify_token,
            )
        except ValidationError:
            # Pydantic model errors can carry the full credential-bearing input.
            raise click.UsageError(
                "Invalid channel configuration; check the required fields for the selected platform."
            ) from None
        async with _channel_service(org_id) as svc:
            bot = await svc.create(data, actor_user_id=None)

        success(f"Bot registered successfully! ID: {bot.id}")
        info(f"  Platform : {platform}")
        info(f"  Name     : {name}")
        info(f"  Mode     : {mode}")
        if api_base_url:
            info(f"  Server   : {api_base_url}")
        if webhook_secret or platform in ("teams", "google_chat", "whatsapp"):
            info(f"  Webhook  : {inbound_webhook_url(platform, bot.id)}")

    asyncio.run(_run())


@command("channel-webhook-register", help="Register a bot's webhook URL with its platform")
@click.option("--bot-id", required=True, help="Bot UUID")
@_org_option
def channel_webhook_register(bot_id: str, org_id: str | None) -> None:
    """Register the webhook URL for a bot with the platform it belongs to.

    Telegram is the only platform with an API for this. Slack and Mattermost
    have the URL pasted into their own settings, so their adapters log it -
    which is why this command hardcoding `telegram` meant a Mattermost operator
    had nowhere to read the address from.
    """

    async def _run() -> None:
        async with _channel_service(org_id) as svc:
            try:
                bot = await svc.get(_coerce_bot_id(bot_id))
            except NotFoundError:
                error(f"Bot not found: {bot_id}")
                return
            token = svc.get_decrypted_token(bot)

        if bot.platform not in INBOUND_PATHS:
            error(f"A {bot.platform} bot has no webhook to register.")
            return
        adapter = get_adapter(bot.platform)
        webhook_url = inbound_webhook_url(bot.platform, bot.id)

        info(f"Registering webhook: {webhook_url}")
        ok = await adapter.register_webhook(
            token, url=webhook_url, secret=unseal_webhook_secret(bot)
        )
        if ok:
            success("Webhook registered successfully.")
        else:
            error("Failed to register webhook. Check logs for details.")

    asyncio.run(_run())


@command("channel-webhook-delete", help="Remove webhook for a bot (switch to polling)")
@click.option("--bot-id", required=True, help="Bot UUID")
@_org_option
def channel_webhook_delete(bot_id: str, org_id: str | None) -> None:
    """Remove the webhook for a bot from the platform it belongs to."""

    async def _run() -> None:
        async with _channel_service(org_id) as svc:
            try:
                bot = await svc.get(_coerce_bot_id(bot_id))
            except NotFoundError:
                error(f"Bot not found: {bot_id}")
                return
            token = svc.get_decrypted_token(bot)

        adapter = get_adapter(bot.platform)
        ok = await adapter.delete_webhook(token)
        if ok:
            success("Webhook removed. Bot is now in polling mode.")
        else:
            error("Failed to remove webhook. Check logs for details.")

    asyncio.run(_run())


@command("channel-test-message", help="Send a test message through a bot")
@click.option("--bot-id", required=True, help="Bot UUID")
@click.option(
    "--chat-id",
    required=True,
    help="Where to send it: a Telegram chat id, or a Mattermost channel id",
)
@click.option("--text", default="Hello from your bot!", help="Message text")
@_org_option
def channel_test_message(bot_id: str, chat_id: str, text: str, org_id: str | None) -> None:
    """Send a test message to a chat via a registered bot.

    The cheapest proof that a bot's credentials and address are right, which is
    why it sends through the bot's own platform rather than through Telegram
    whatever the bot is: a Mattermost bot answered "Failed to send message" here
    for a Telegram API call it was never going to make.
    """

    async def _run() -> None:
        async with _channel_service(org_id) as svc:
            try:
                bot = await svc.get(_coerce_bot_id(bot_id))
            except NotFoundError:
                error(f"Bot not found: {bot_id}")
                return
            token = svc.get_decrypted_token(bot)

        adapter = get_adapter(bot.platform)
        # A self-hosted platform's address travels with the message: the adapter
        # is a singleton and the server is per bot.
        msg = OutgoingMessage(platform_chat_id=chat_id, text=text, api_base_url=bot.api_base_url)
        info(f"Sending test message via bot {bot.name}...")

        try:
            await adapter.send_message(token, msg)
            if bot.platform == "whatsapp":
                success("Meta accepted the submission. Check WhatsApp for delivery.")
            else:
                success("Message sent successfully.")
        except Exception as exc:
            error(f"Failed to send message: {exc}")

    asyncio.run(_run())


@command("channel-whatsapp-health", help="Check Meta messaging health without sending")
@click.option("--bot-id", required=True, help="WhatsApp bot UUID")
@_org_option
def channel_whatsapp_health(bot_id: str, org_id: str | None) -> None:
    """Read the Graph health report without sending to a customer."""

    async def _run() -> None:
        async with _channel_service(org_id) as service:
            report = await service.whatsapp_messaging_health(_coerce_bot_id(bot_id))
        info(f"Messaging on this number: {report.can_send_message}")
        for entity in report.entities:
            codes = ", ".join(str(failure.error_code) for failure in entity.errors)
            result = f"{entity.entity_type}: {entity.can_send_message}"
            info(f"{result} (Meta codes {codes})" if codes else result)

    try:
        asyncio.run(_run())
    except AppException as exc:
        code = exc.details.get("code") if exc.details else None
        error(f"{exc.message} (Meta code {code})" if isinstance(code, int) else exc.message)
        raise SystemExit(1) from None


def _read_hidden(label: str) -> str:
    """A value that must not reach argv or the shell history: a hidden prompt, or stdin when piped."""
    raw = click.prompt(label, hide_input=True) if _stdin_is_terminal() else sys.stdin.readline()
    return raw.strip()


def _stdin_is_terminal() -> bool:
    return sys.stdin.isatty()


@command(
    "channel-forget-customer",
    help="Erase a WhatsApp customer, named by business-scoped id or phone, and what is kept of them",
)
@click.option(
    "--bot-id", required=True, help="Bot UUID. A phone search covers the customers of this bot only"
)
@click.option(
    "--by",
    "by",
    required=True,
    type=click.Choice(["bsuid", "phone"]),
    help="What the value read from the prompt or stdin is. It is never an option.",
)
@click.option("--yes", is_flag=True, help="Erase without asking for confirmation")
@_org_option
def channel_forget_customer(bot_id: str, by: str, yes: bool, org_id: str | None) -> None:
    """Erase a customer from every store of the organization's WhatsApp bots.

    The id or number is read from a hidden prompt, or from standard input when it is
    piped, so it is never on the command line. A customer found by phone is listed,
    masked, before anything is erased. A customer who linked a member account is
    refused.
    """
    value = _read_hidden("Phone number" if by == "phone" else "Business-scoped ID")
    if not value:
        error("Nothing was entered.")
        raise SystemExit(1)

    erased: list[CustomerErasure] = []

    async def _run() -> None:
        async with _channel_service(org_id) as svc:
            try:
                uuid = _coerce_bot_id(bot_id)
                bot = await svc.get(uuid)
            except NotFoundError:
                error(f"Bot not found: {bot_id}")
                raise SystemExit(1) from None
            if bot.platform != "whatsapp":
                error(f"Bot {bot_id} is not a WhatsApp bot.")
                raise SystemExit(1)
            if by == "phone":
                found = (await svc.find_whatsapp_customers(uuid, value)).items
                if not found:
                    info("No customer on this bot has that number.")
                    return
                for match in found:
                    last = match.last_message_at.isoformat() if match.last_message_at else "-"
                    masked = f"•••• {(match.phone or '')[-4:]}"
                    info(
                        f"  {masked}  {match.profile_name or '-'} (profile name unverified)"
                        f"  last message {last}"
                    )
                linked = [match for match in found if match.linked]
                if linked:
                    error(
                        f"{len(linked)} match(es) are linked to a member account. "
                        "Unlink the account, or delete it, to erase them. Nothing was erased."
                    )
                    raise SystemExit(1)
                targets = [match.bsuid for match in found]
            else:
                targets = [value]
            if not yes and not click.confirm(
                f"Erase {len(targets)} customer(s) and everything kept about them?"
            ):
                info("Nothing was erased.")
                return
            for bsuid in targets:
                try:
                    counts = await svc.forget_whatsapp_bsuid(
                        uuid, bsuid=bsuid, named_by=by, actor_user_id=None, via="cli"
                    )
                except AppException as exc:
                    error(exc.message)
                    raise SystemExit(1) from None
                erased.append(counts)

    async def _report() -> None:
        await _run()
        # Only now: the session committed when `_run` left it, so nothing printed here was rolled back.
        for counts in erased:
            success("Erased: " + ", ".join(f"{k}={v}" for k, v in asdict(counts).items()))

    asyncio.run(_report())


def _print_public_line(read: PublicLineRead) -> None:
    """The warning a line shows before it answers people with no account, as plain lines."""
    state = "answering people with no account" if read.answers_unlinked else "not answering them"
    info(f"Line is {state}.")
    if read.agent_name is None:
        info("Serves no agent yet.")
    else:
        info(f"Serves: {read.agent_name} (version {read.agent_version})")
    if not read.can_turn_on:
        info("No spending limit: give the agent a monthly budget or the organization a cap.")
    if read.agent_monthly_usd is not None:
        info(f"Agent monthly budget: {read.agent_monthly_usd}")
    if read.organization_monthly_usd is not None:
        info(f"Organization monthly cap: {read.organization_monthly_usd}")
    info(f"Per-customer rate: {read.rate_limit_rpm} messages a minute")
    info(f"Approvals expire after {read.approval_expiry_hours} hours")
    info(
        f"Files: {'accepted, up to ' + str(read.file_max_mb) + ' MB' if read.accept_customer_files else 'not accepted'}"
    )
    voice = {
        "off": "off",
        "refused_no_org_cap": "refused until the organization has a monthly spending cap",
        "on": f"transcribed, up to {read.recording_max_mb} MB",
    }[read.voice]
    info(f"Voice notes: {voice}")
    info("Customers can reach:")
    for reach in read.reaches:
        names = f" - {', '.join(reach.names)}" if reach.names else ""
        notes = [f"{grant.name}: {', '.join(grant.operations)}" for grant in reach.grants]
        if reach.may_create:
            notes.append("may create tables")
        if reach.detail == "outside_ledger":
            notes.append("not counted in the spending limit")
        note = f" ({'; '.join(notes)})" if notes else ""
        info(f"  {reach.kind}{names}{note}")
    info("Customers can never reach: " + ", ".join(read.refused))


@command("channel-public-line", help="Show what a WhatsApp line reaches; switch it on or off")
@click.option("--bot-id", required=True, help="Bot UUID")
@click.option(
    "--on/--off",
    "switch",
    default=None,
    help="Answer people with no account (--on), or ask them to link (--off). Omit to only show.",
)
@_org_option
def channel_public_line(bot_id: str, switch: bool | None, org_id: str | None) -> None:
    """Print the public-line warning, then switch the line when asked.

    The switch goes through the same service call as the console, so it refuses
    exactly the same way: a line cannot be opened without a spending limit.
    """

    async def _run() -> None:
        async with _channel_service(org_id) as svc:
            try:
                uid = _coerce_bot_id(bot_id)
                _print_public_line(await svc.public_line(uid))
                if switch is None:
                    return
                bot = await svc.get(uid)
                policy = AccessPolicy.model_validate(
                    {**bot.access_policy, "answer_unlinked_direct": switch}
                )
                await svc.update(uid, ChannelBotUpdate(access_policy=policy), actor_user_id=None)
            except NotFoundError:
                error(f"Bot not found: {bot_id}")
                raise SystemExit(1) from None
            except AppException as exc:
                error(exc.message)
                raise SystemExit(1) from None
        success(f"The line {'answers' if switch else 'no longer answers'} people with no account.")

    asyncio.run(_run())
