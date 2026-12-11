"""Connecting a chat account to the person behind it.

A run started from a channel belongs to somebody: the budget it spends, what it
may read and the audit entry it writes are all theirs. A message arrives carrying
a platform user id and nothing else, and only a browser session can say who that
is - so the bot mints a request, answers with a URL, and the person who opens it
confirms while already signed in.

The direction matters, and it is the second one tried. A code minted in the
dashboard and typed at the bot asks somebody to copy a string between two
applications, and on Mattermost the command carrying it never arrived at all -
Mattermost parses a leading `/` itself and answers "command with a trigger of
'/link' not found". Clicking a link needs neither.

Before either existed, `/link` could not succeed on any platform: nothing ever
wrote `channel_identities.link_code`, so every identity kept `user_id = NULL` and
every channel refused every message with "Link your account first" (#10).
"""

import secrets
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import urlparse
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.config import settings
from app.core.exceptions import AuthorizationError, NotFoundError
from app.core.oauth import required_authentication_contexts
from app.core.permissions import AuthContext, Perm
from app.db.models.channel_identity import ChannelIdentity
from app.db.models.channel_link_request import ChannelLinkRequest
from app.db.models.user import User
from app.repositories import (
    agent_exposure_repo,
    channel_bot_repo,
    channel_identity_repo,
    channel_link_request_repo,
    channel_session_repo,
    member_repo,
    message_rating_repo,
    oidc_username_repo,
    user_repo,
    whatsapp_customer_repo,
)
from app.schemas.channel_bot import LinkedAgent, LinkedPlace
from app.services.access import AGENT, resolve_access
from app.services.authz import PrincipalService
from app.services.channels.base import IncomingMessage
from app.services.channels.discord_roles import PLATFORM as DISCORD_PLATFORM
from app.services.channels.discord_roles import DiscordRoleSync
from app.services.channels.identity_scope import (
    IdentityScope,
    identity_scope,
    unlink_holds_everywhere,
)
from app.services.channels.webhooks import CODE_CONFIRMED_PLATFORMS
from app.services.impersonation import refuse_binding_while_impersonating
from app.services.mfa import deployment_requires_mfa

REQUEST_TTL = timedelta(minutes=15)
"""How long a link URL lives.

It is a bearer credential: whoever opens it claims that chat account. Fifteen
minutes is long enough to switch to a browser and sign in if you were signed out,
and short enough that a URL left in a chat history is not a way in.
"""

CODE_TTL = timedelta(minutes=5)
"""How long a code issued by a browser confirmation can be sent back from the chat."""

LINK_CONFIRMED = "Your chat account is connected. Send your question."
AWAITING_CODE = "Send the code shown on the link page to finish connecting your account."

_CODE_LENGTH = 6


def mcp_servers_link(catalog_key: str | None = None) -> str:
    """The absolute MCP servers page URL, for a reader who is not in the app.

    A channel reply reaches somebody in Slack or Telegram, with no session to
    navigate from, so a link it quotes has to be absolute - built here beside the
    other channel URLs rather than in the runner, which does not own the console's
    routes. `?connect=<key>` opens the connect flow for a service nobody has
    connected yet; the bare page is where an account already held is put right,
    because `?connect=` always mints a new connection. In the console the page is
    named in words instead, because the reader is already in it.
    """
    servers = f"{settings.FRONTEND_URL.rstrip('/')}/mcp-servers"
    return f"{servers}?connect={catalog_key}" if catalog_key else servers


def _host_of(api_base_url: str | None) -> str | None:
    """The hostname a self-hosted bot lives on, or `None`.

    The hostname alone, never the configured URL. That value is an operator's:
    it may carry a port, a path, or - on a deployment behind a proxy - basic
    credentials, and none of that is something a profile page needs to render.
    `None` for anything that does not parse as a URL with a host, because a
    half-typed address rendered under an account name reads as the address.
    """
    if not api_base_url:
        return None
    return urlparse(api_base_url).hostname


class ChannelLinkService:
    """Mint a claim on a chat account, and let a signed-in person confirm it."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def request(self, incoming: IncomingMessage) -> str:
        """Mint a request for this sender and return the URL to send them.

        Any request this chat account already has is dropped first, so a URL that
        scrolled out of view stops working rather than lingering.

        `delete_for_identity` then `create` is check-then-act across sessions:
        two near-simultaneous first messages from the same account both delete
        (neither sees the other's uncommitted row) and both insert the same
        `(platform, platform_user_id)`, and the loser hits
        `channel_link_requests_identity_key`. The insert runs inside a savepoint
        so the conflict rolls back that one statement rather than poisoning the
        session, and the request the winner committed is re-read and returned -
        the unlinked-first-message path does not catch this, so left to
        propagate it would answer a bot with a 500 and the sender with silence.
        """
        scope: IdentityScope = {}
        if incoming.platform == "matrix":
            bot = await channel_bot_repo.get_for_inbound(self.db, UUID(incoming.bot_id))
            if bot is None or bot.platform != "matrix":
                raise NotFoundError(
                    message="The Matrix bot is unavailable", details={"bot_id": incoming.bot_id}
                )
            scope = identity_scope(bot)
            if incoming.raw.get("server_url") != scope.get("server_url"):
                raise AuthorizationError(
                    message="The Matrix message does not belong to this homeserver"
                )
        await channel_link_request_repo.delete_for_identity(
            self.db,
            platform=incoming.platform,
            platform_user_id=incoming.platform_user_id,
            **scope,
        )
        try:
            async with self.db.begin_nested():
                request = await channel_link_request_repo.create(
                    self.db,
                    token=secrets.token_urlsafe(32),
                    platform=incoming.platform,
                    platform_user_id=incoming.platform_user_id,
                    platform_username=incoming.platform_username,
                    platform_display_name=incoming.platform_display_name,
                    expires_at=datetime.now(UTC) + REQUEST_TTL,
                    **scope,
                )
        except IntegrityError:
            request = await channel_link_request_repo.get_for_identity(
                self.db,
                platform=incoming.platform,
                platform_user_id=incoming.platform_user_id,
                **scope,
            )
            if request is None:
                raise
        return f"{settings.FRONTEND_URL.rstrip('/')}/link/{request.token}"

    async def pending(self, token: str, user_id: UUID) -> ChannelLinkRequest | None:
        """The request behind a URL, for the page to say which account it is.

        A confirmation page that shows only "connect your account" asks somebody
        to trust a URL. Naming the chat account is what makes the answer theirs
        to give.

        A request somebody else already confirmed reads as gone: it is waiting
        for their code, and neither its page nor its code are anyone else's.
        """
        request = await channel_link_request_repo.get_valid(
            self.db, token=token, now=datetime.now(UTC)
        )
        if request is not None and (
            request.confirmed_user_id not in (None, user_id)
            or (request.platform == "matrix" and not request.server_url)
        ):
            return None
        return request

    async def confirm(self, token: str, user_id: UUID) -> ChannelLinkRequest | None:
        """Attach the chat account behind `token` to `user_id`.

        Returns the request that was spent, or None when there is nothing for
        this person to confirm: the token is unknown or expired (the two answer
        the same way, because the difference is not something the person
        clicking can act on differently), somebody else already confirmed it, or
        another person won the claim at the same moment. When the same person
        won it, in another tab, this call gets that request and its code.

        For a `CODE_CONFIRMED_PLATFORMS` request nothing is linked here: the
        request records who confirmed and a fresh code, and is returned unspent.
        The link completes when the chat sends that code (`complete_with_code`).
        Confirming again as the same person - a second tab, a retried POST -
        returns the request unchanged, with the same code and expiry.

        Raises:
            AuthorizationError: When the request runs under an impersonation. The
                link would bind the administrator's own chat account to the
                target's (#1438); refused, not audited.
        """
        refuse_binding_while_impersonating("Linking a chat account")
        request = await self.pending(token, user_id)
        if request is None:
            return None

        if request.platform in CODE_CONFIRMED_PLATFORMS:
            if request.confirmed_user_id == user_id:
                return request
            claimed = await channel_link_request_repo.claim_for_code(
                self.db,
                request_id=request.id,
                user_id=user_id,
                code=f"{secrets.randbelow(10**_CODE_LENGTH):0{_CODE_LENGTH}d}",
                expires_at=datetime.now(UTC) + CODE_TTL,
            )
            if claimed:
                await self.db.refresh(request)
                return request
            # Lost to another confirmer. Read the row again: the winner's commit is
            # not in this session's copy, and the chat side may have deleted the
            # request meanwhile. The same person's other tab won it: its code is theirs too.
            self.db.expire(request)
            current = await channel_link_request_repo.get_valid(
                self.db, token=token, now=datetime.now(UTC)
            )
            if current is None or current.confirmed_user_id != user_id:
                return None
            return current

        # Claim the single-use request before relinking. Two authenticated users
        # confirming the same token both read it as valid, so consuming it first
        # lets only the one whose DELETE claims the row proceed - the loser stops
        # here rather than overwriting the winner's link (#1132).
        if not await channel_link_request_repo.delete_by_id(self.db, request.id):
            return None

        await self._link_request(request, user_id)
        return request

    async def complete_with_code(
        self, incoming: IncomingMessage
    ) -> Literal["linked", "awaiting", "none"]:
        """Finish a two-way link when the chat sends back the code its page showed.

        Only platforms with two-way confirmation look up a request here.
        A request can wait for a code after browser confirmation and before expiry.
        It is keyed on this chat account, so the same digits from another chat
        cannot complete it.

        `"linked"` - the text was the code. `"awaiting"` - something else, and
        the request stays. A wrong six-digit text cancels the request and answers
        `"none"`: a guess costs a fresh browser confirmation, so six digits are
        not a space to search. `"none"` - nothing was waiting.
        """
        if incoming.platform not in CODE_CONFIRMED_PLATFORMS:
            return "none"
        request = await channel_link_request_repo.get_for_identity(
            self.db, platform=incoming.platform, platform_user_id=incoming.platform_user_id
        )
        if (
            request is None
            or request.confirmed_user_id is None
            or request.confirm_code is None
            or request.expires_at <= datetime.now(UTC)
        ):
            return "none"

        text = incoming.text.strip()
        # Bytes, not str: `compare_digest` raises on a non-ASCII str.
        if secrets.compare_digest(text.encode(), request.confirm_code.encode()):
            if not await channel_link_request_repo.delete_by_id(self.db, request.id):
                return "none"
            await self._link_request(request, request.confirmed_user_id)
            return "linked"
        if len(text) == _CODE_LENGTH and text.isascii() and text.isdigit():
            await channel_link_request_repo.delete_for_identity(
                self.db, platform=request.platform, platform_user_id=request.platform_user_id
            )
            return "none"
        return "awaiting"

    async def _link_request(self, request: ChannelLinkRequest, user_id: UUID) -> None:
        """Attach the request's chat account to `user_id`, once it is spent."""
        # get_or_create, not get-then-create: a concurrent inbound message could
        # otherwise collide on the identity's unique key and 500 the confirm (#1113).
        # The upsert leaves an existing user_id alone, so the link is the update below.
        scope: IdentityScope = (
            {"server_url": request.server_url} if request.platform == "matrix" else {}
        )
        identity = await channel_identity_repo.get_or_create(
            self.db,
            platform=request.platform,
            platform_user_id=request.platform_user_id,
            platform_username=request.platform_username,
            platform_display_name=request.platform_display_name,
            user_id=user_id,
            **scope,
        )
        if (
            identity.user_id != user_id
            or identity.vouch_declined
            or identity.vouched_username is not None
        ):
            previous = identity.user_id
            # Linked by the person themselves: a vouch may follow them again, and
            # the link no longer rests on a username.
            await channel_identity_repo.update(
                self.db,
                db_identity=identity,
                update_data={
                    "user_id": user_id,
                    "vouch_declined": False,
                    "vouch_declined_everywhere": False,
                },
            )
            if identity.platform == DISCORD_PLATFORM and previous not in (None, user_id):
                # Re-linked to somebody else: the account no longer says who
                # the previous person is, so its roles stop placing them.
                await DiscordRoleSync(self.db).release(previous)
            if previous is not None:
                # Done by whoever confirmed the link; the account it left is the target.
                await record_audit(
                    self.db,
                    actor_user_id=user_id,
                    action="channel.account_unlinked",
                    target_type="user",
                    target_id=str(previous),
                    details={
                        "platform": identity.platform,
                        "channel_identity_id": str(identity.id),
                    },
                )

        if unlink_holds_everywhere(identity):
            # Confirmation on the trusted homeserver restores consent even
            # when the global decline was recorded under a previous URL.
            await channel_identity_repo.clear_global_declines(self.db, identity=identity)

        await message_rating_repo.adopt_channel_ratings(
            self.db, identity_id=identity.id, user_id=user_id
        )
        await self._drop_number(identity)
        await self._record(user_id, identity, action="channel.account_linked")

    async def _drop_number(self, identity: ChannelIdentity) -> None:
        """A number is kept only for people with no account: drop it once the account is linked."""
        if identity.platform != "whatsapp":
            return
        organization, _, bsuid = identity.platform_user_id.partition(":")
        await whatsapp_customer_repo.clear_phone(
            self.db, organization_id=UUID(organization), bsuid=bsuid
        )

    async def link_vouched(self, identity: ChannelIdentity, email: str) -> bool:
        """Link a chat account to the member its platform's directory names, if one signed in so.

        Only to an account that signs in through this deployment's own identity
        provider - the directory that vouched for the address is then the one
        that admitted that account. A password account with the same address
        proves nothing about who holds the chat account, and is left to the link
        flow (#1985). Whether the member may then use the bot is the router's
        membership check, as for any link.
        """
        user = await user_repo.get_by_email(self.db, email)
        if user is None or not await self._vouchable(user):
            return False
        return await self._link(identity, user, username=None)

    async def link_vouched_username(self, identity: ChannelIdentity, username: str) -> bool:
        """Link a chat account to the one member `username` names (#3736).

        The same refusals as `link_vouched`. A name that two accounts presented,
        or that its holder stopped using, names nobody (`OidcUsername`). The link
        records the name, so that a second account presenting it undoes the link.
        """
        holder = await oidc_username_repo.holder(self.db, username=username)
        if holder is None:
            return False
        issuer, separator, subject = (holder.oauth_id or "").partition("#")
        if (
            not issuer
            or not separator
            or not subject
            or issuer != settings.OIDC_ISSUER.rstrip("/")
            or not await self._vouchable(holder)
        ):
            return False
        # Read again under a lock only now that a link follows: a contest
        # between the two reads leaves the name to nobody, and the vouch stops.
        locked = await oidc_username_repo.holder(self.db, username=username, lock=True)
        if locked is None or locked.id != holder.id:
            return False
        return await self._link(identity, holder, username=username)

    async def vouching_allowed(self) -> bool:
        """Whether a platform may vouch for anybody on this deployment.

        Not where every sign-in needs a second factor - the deployment's MFA
        policy, or the `acr` its OIDC sign-in must carry. The manual link is
        confirmed from a session that passed it; the platform that vouched never
        showed it to AgenticOS.
        """
        return not required_authentication_contexts("oidc") and not (
            await deployment_requires_mfa(self.db)
        )

    async def _vouchable(self, user: User) -> bool:
        """Whether a vouch may link to `user`: an active OIDC account with no second factor to prove.

        An account with a second factor of its own is left to the link flow, as
        is everybody where `vouching_allowed` says no.
        """
        if not user.is_active or user.oauth_provider != "oidc" or user.totp_secret is not None:
            return False
        return await self.vouching_allowed()

    async def _link(self, identity: ChannelIdentity, user: User, *, username: str | None) -> bool:
        if not await channel_identity_repo.link_vouched(
            self.db, identity=identity, user_id=user.id, vouched_username=username
        ):
            return False
        await message_rating_repo.adopt_channel_ratings(
            self.db, identity_id=identity.id, user_id=user.id
        )
        await self._drop_number(identity)
        await self._record(user.id, identity, action="channel.account_linked")
        return True

    async def _record(self, user_id: UUID, identity: ChannelIdentity, *, action: str) -> None:
        """Put a chat account joining or leaving `user_id` on that account's trail."""
        await record_audit(
            self.db,
            actor_user_id=user_id,
            action=action,
            target_type="channel_identity",
            target_id=str(identity.id),
            details={"platform": identity.platform},
        )

    async def linked(self, user_id: UUID) -> list[ChannelIdentity]:
        """The chat accounts this person has connected."""
        return await channel_identity_repo.list_for_user(self.db, user_id=user_id)

    async def places(
        self, user_id: UUID, identities: list[ChannelIdentity]
    ) -> dict[UUID, list[LinkedPlace]]:
        """Where each of these accounts has been used, keyed by identity.

        "Mattermost" is all a `ChannelIdentity` can say about itself - it is
        keyed on the platform and the account, never on a bot - and on a
        deployment with two Mattermost servers that does not say which company's
        chat somebody just connected. The sessions hanging off the identity are
        the only record of where it has actually been used, so this reads them
        and names the bot, the host and what answers there.

        Narrowed twice, and both matter. A bot in an organization this person is
        not a member of is skipped outright - a chat account is not scoped to a
        tenant, so an account used in two companies must not tell either about
        the other. And within an organization the agents are filtered through
        `resolve_access`, because an agent somebody may not read is one they
        should not learn the name of from their own profile page.

        Takes the identities rather than re-reading them: the caller has just
        listed them to render the rows, and two queries for one answer is how
        a page comes to show a row the panel beside it does not have.
        """
        by_identity = await channel_session_repo.bots_by_identity(
            self.db, identity_ids=[identity.id for identity in identities]
        )
        contexts: dict[UUID, AuthContext | None] = {}
        places: dict[UUID, list[LinkedPlace]] = {}
        for identity_id, bots in by_identity.items():
            for bot in bots:
                if bot.organization_id not in contexts:
                    contexts[bot.organization_id] = await self._as_member(
                        user_id, bot.organization_id
                    )
                ctx = contexts[bot.organization_id]
                if ctx is None:
                    continue
                places.setdefault(identity_id, []).append(
                    LinkedPlace(
                        bot_id=bot.id,
                        bot_name=bot.name,
                        host=_host_of(bot.api_base_url),
                        agents=await self._visible_agents(ctx, bot.id),
                    )
                )
        return places

    async def _as_member(self, user_id: UUID, organization_id: UUID) -> AuthContext | None:
        """This person's context inside one organization, or `None` if they are
        not in it.

        Built here rather than taken from the request because this endpoint is
        under `/me`: it answers about a person, and a person's chat account
        reaches whichever organizations they belong to - not the one whose
        header happened to be on the request.
        """
        membership = await member_repo.get(
            self.db, organization_id=organization_id, user_id=user_id
        )
        if membership is None:
            return None
        user = await user_repo.get_by_id(self.db, user_id)
        return PrincipalService._context(
            user_id=user_id,
            organization_id=organization_id,
            role=membership.role,
            app_admin=user.is_app_admin if user is not None else False,
        )

    async def _visible_agents(self, ctx: AuthContext, bot_id: UUID) -> list[LinkedAgent]:
        """What answers on this bot, as far as this reader is concerned."""
        exposed = await agent_exposure_repo.list_active_for_bot(self.db, channel_bot_id=bot_id)
        visible: list[LinkedAgent] = []
        for _, agent in exposed:
            if await resolve_access(self.db, ctx, agent, Perm.AGENTS_VIEW, resource_type=AGENT):
                visible.append(
                    LinkedAgent(
                        id=agent.id,
                        name=agent.name,
                        slug=agent.slug,
                        has_avatar=agent.has_avatar,
                    )
                )
        return visible

    async def unlink(self, user_id: UUID, identity_id: UUID, *, audit_changes: bool = True) -> bool:
        """Disconnect one chat account, if it is this person's.

        Returns whether anything was disconnected. The row survives with
        `user_id` cleared rather than being deleted: it carries the chat
        account's own id, and deleting it would lose the sessions and
        conversations that hang off it while the person keeps talking to the bot
        from the same account.

        Scoped by owner rather than by id alone - an identity belongs to whoever
        claimed it, and an endpoint that unlinks by id is one that unlinks
        somebody else's.
        """
        for identity in await self.linked(user_id):
            if identity.id == identity_id:
                # Declined too, or a platform that vouches for the account
                # would link it again at its next message (#3736).
                await channel_identity_repo.unlink_declining(
                    self.db, identity=identity, everywhere=unlink_holds_everywhere(identity)
                )
                if identity.platform == DISCORD_PLATFORM:
                    # The account no longer says who this is, so a role it holds
                    # no longer places them anywhere (#2569).
                    await DiscordRoleSync(self.db, audit_changes=audit_changes).release(user_id)
                if audit_changes:
                    await self._record(user_id, identity, action="channel.account_unlinked")
                return True
        return False
