"""Resolve a product's approved account before spending its credential."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import ClassVar, Literal, Self
from urllib.parse import quote
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    PrivateAttr,
    SecretStr,
    model_validator,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthorizationError, BadRequestError, NotFoundError
from app.core.odoo_credential import OdooCredential
from app.core.secret_kinds import ApiKeySecret
from app.db.models.mcp_connection import McpConnection
from app.repositories import mcp_connection_repo, member_repo
from app.services.authz.types import Principal
from app.services.integrations import client
from app.services.integrations.catalog import PRODUCTS, Operation, Product, application_scopes


class IntegrationAccountRequired(BadRequestError):
    """A product needs a connected account or an explicit choice among held accounts."""

    code = "INTEGRATION_ACCOUNT_REQUIRED"


class IntegrationTokenUnavailable(AuthorizationError):
    """The account has no usable token: its grant was revoked, or renewing it failed.

    The two cannot be told apart here - a renewal that failed is logged where it
    failed - so a caller that must not read an outage as an answer catches this
    rather than every refusal. Answered as any other refusal is.
    """


class AccountToken(ApiKeySecret):
    """An ephemeral bearer token minted from an authorized connected account.

    This type is never a storable secret kind. Connectors accept it instead of
    arbitrary API keys, so a vault key cannot be spent against another service.
    """

    connection_id: UUID
    provider: Literal["google", "microsoft", "slack", "odoo"]
    _renew: Callable[[], Awaitable[SecretStr]] | None = PrivateAttr(default=None)
    _sync_renew: Callable[[], SecretStr] | None = PrivateAttr(default=None)

    def bind_renewal(self, renew: Callable[[], Awaitable[SecretStr]]) -> None:
        """Attach job-local authority checks; callbacks never enter stored config."""
        loop = asyncio.get_running_loop()
        self._renew = renew

        async def current() -> SecretStr:
            return await renew()

        def from_thread() -> SecretStr:
            future = asyncio.run_coroutine_threadsafe(current(), loop)
            try:
                return future.result(timeout=60)
            except BaseException:
                future.cancel()
                raise

        self._sync_renew = from_thread

    async def current_token(self) -> SecretStr:
        return await self._renew() if self._renew else self.api_key

    def token_from_thread(self) -> SecretStr:
        return self._sync_renew() if self._sync_renew else self.api_key


class OdooAccountToken(AccountToken):
    provider: Literal["odoo"] = "odoo"
    credential: OdooCredential


class AccountSelection(BaseModel):
    """A personal account is selected by name at run time, never by its author's id."""

    model_config = ConfigDict(extra="forbid")

    account: Literal["personal", "organization"] = Field(
        default="personal",
        title="Account owner",
        description="Use each person's own account or an organization account.",
    )
    account_name: str = Field(
        default="",
        max_length=320,
        title="Account name",
        description="The connected account's name or label. Leave empty to make the current person's accounts available and ask which one to use when needed.",
    )
    connection_id: UUID | None = Field(
        default=None,
        title="Organization account",
        description="The organization account to use when account owner is organization.",
        json_schema_extra={"x-resource": "connected_account"},
    )
    connection_ids: list[UUID] = Field(
        default_factory=list,
        max_length=20,
        title="Organization accounts",
        description="The organization accounts this capability may use. With several accounts, the agent asks which one to use when the request is ambiguous.",
        json_schema_extra={"x-resource": "connected_account"},
    )
    channels: list[str] = Field(
        default_factory=list,
        max_length=20,
        title="Conversations",
        description="Conversation IDs to read in Slack or Teams change feeds. Teams channels use channel/team-id/channel-id. Leave empty for Teams app-only reads of all chats for the configured subject.",
    )
    disabled_tools: list[str] = Field(
        default_factory=list,
        title="Disabled tools",
        description="Stable tool IDs this capability must not offer.",
        json_schema_extra={"x-advanced": True},
    )
    _product_id: ClassVar[str | None] = None

    @model_validator(mode="after")
    def _known_tools(self) -> Self:
        if (
            len(set(self.connection_ids) | ({self.connection_id} if self.connection_id else set()))
            > 20
        ):
            raise ValueError("Choose at most 20 organization accounts")
        if self._product_id is not None:
            allowed = {
                f"{self._product_id}_{op.id}" for op in PRODUCTS[self._product_id].operations
            }
            if not set(self.disabled_tools) <= allowed:
                raise ValueError("Disabled tools must belong to this product")
        return self


class IntegrationService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def accounts(
        self,
        product: Product,
        selection: AccountSelection,
        *,
        organization_id: UUID,
        person_id: UUID | None,
    ) -> list[McpConnection]:
        """Resolve only configured organization accounts or the current member's own accounts."""
        from app.services.mcp_connection import account_source_organization

        if selection.account == "organization":
            identifiers = list(
                dict.fromkeys(
                    ([selection.connection_id] if selection.connection_id else [])
                    + selection.connection_ids
                )
            )
            if not identifiers:
                raise NotFoundError(message="Organization integration account not found")
            rows: list[McpConnection] = []
            for identifier in identifiers:
                row = await mcp_connection_repo.get_account(self.db, identifier)
                if row is None or row.scope != "org" or row.organization_id != organization_id:
                    raise NotFoundError(message="Organization integration account not found")
                rows.append(row)
        else:
            if person_id is None:
                raise AuthorizationError(
                    message="This run has no person whose integration account it may use"
                )
            if (
                await member_repo.get_active(
                    self.db, organization_id=organization_id, user_id=person_id
                )
                is None
            ):
                raise AuthorizationError(
                    message="Integration access requires current organization membership"
                )
            held = await mcp_connection_repo.list_accounts(
                self.db, provider=product.provider, user_id=person_id
            )
            rows = [row for row in held if account_source_organization(row) == organization_id]
            if selection.account_name:
                rows = self._named_accounts(rows, selection.account_name)
        for row in rows:
            if row.catalog_key != product.provider or not row.is_enabled:
                raise AuthorizationError(
                    message="This account is disabled or belongs to another integration"
                )
        return rows

    @staticmethod
    def _named_accounts(rows: list[McpConnection], name: str) -> list[McpConnection]:
        exact = [row for row in rows if row.name == name]
        return exact or [row for row in rows if name in {row.label, row.account_email}]

    async def account(
        self,
        product: Product,
        selection: AccountSelection,
        *,
        organization_id: UUID,
        person_id: UUID | None,
        account_name: str | None = None,
    ) -> McpConnection:
        candidates = await self.accounts(
            product, selection, organization_id=organization_id, person_id=person_id
        )
        if account_name:
            candidates = self._named_accounts(candidates, account_name)
        if len(candidates) != 1:
            raise IntegrationAccountRequired(
                message="Connect one integration account or select an unambiguous account name"
            )
        return candidates[0]

    async def available_accounts(
        self,
        product: Product,
        selection: AccountSelection,
        *,
        organization_id: UUID,
        person_id: UUID | None,
        agent_run_id: UUID | None = None,
    ) -> list[McpConnection]:
        """Return account metadata only after rechecking the binding author's authority."""
        rows = await self.accounts(
            product, selection, organization_id=organization_id, person_id=person_id
        )
        from app.services.integrations.authority import require_reviewed_accounts

        await require_reviewed_accounts(
            self.db, rows, organization_id=organization_id, agent_run_id=agent_run_id
        )
        if selection.account == "organization":
            from app.services.integrations.authority import authorize, run_author

            author = await run_author(
                self.db,
                organization_id=organization_id,
                person_id=person_id,
                agent_run_id=agent_run_id,
                workflow_run_id=None,
            )
            for row in rows:
                await authorize(self.db, row, author)
        return rows

    async def binding_accounts(
        self, product: Product, selection: AccountSelection, ctx: Principal
    ) -> list[McpConnection]:
        """Validate every account admitted by a published binding or routine review."""
        if selection.account == "organization":
            identifiers = list(
                dict.fromkeys(
                    ([selection.connection_id] if selection.connection_id else [])
                    + selection.connection_ids
                )
            )
            selections = [
                selection.model_copy(update={"connection_id": identifier, "connection_ids": []})
                for identifier in identifiers or [None]
            ]
        else:
            rows = await self.accounts(
                product, selection, organization_id=ctx.organization_id, person_id=ctx.user_id
            )
            if not rows:
                raise IntegrationAccountRequired(
                    message="Connect an integration account before binding it"
                )
            selections = [selection.model_copy(update={"account_name": row.name}) for row in rows]
        return [await self.binding_account(product, selected, ctx) for selected in selections]

    async def binding_account(
        self, product: Product, selection: AccountSelection, ctx: Principal
    ) -> McpConnection:
        from app.services.integrations.authority import authorize
        from app.services.mcp_connection import McpConnectionService

        account = await self.account(
            product, selection, organization_id=ctx.organization_id, person_id=ctx.user_id
        )
        if selection.account == "organization":
            await authorize(self.db, account, ctx)
        if await McpConnectionService(self.db).account_needs_reconnect(
            account, organization_id=ctx.organization_id
        ):
            raise AuthorizationError(message="Reconnect this integration account before binding it")
        return account

    @staticmethod
    def check_operation_scopes(
        account: McpConnection, product: Product, operation: Operation
    ) -> None:
        from app.services.mcp_connection import McpConnectionService

        allowed_scopes = (
            application_scopes(product.id, operation)
            if account.auth_type == "application" and product.provider == "microsoft"
            else operation.scopes
        )
        if not set(allowed_scopes).intersection(account.granted_scopes or ()):
            raise AuthorizationError(
                message="Reconnect this account with the permissions this operation requires"
            )

        if (
            account.auth_type in {"application", "oauth", "bearer"}
            and operation.side_effecting
            and not McpConnectionService.integration_writes_enabled(account)
        ):
            raise AuthorizationError(message="Writes were not enabled when connecting this account")

    async def validate_feed_selection(
        self, account: McpConnection, channels: tuple[str, ...], *, organization_id: UUID
    ) -> None:
        """Confirm selected Slack histories after the caller authorizes the account."""
        if account.catalog_key != "slack" or not channels:
            return
        from app.services.integrations.slack_oauth import validate_conversations
        from app.services.mcp_connection import McpConnectionService

        token = await McpConnectionService(self.db).integration_access_token(
            account, organization_id=organization_id
        )
        if token is None:
            raise AuthorizationError(message="Reconnect the selected Slack account")
        await validate_conversations(token, channels)

    async def source_token(
        self,
        *,
        organization_id: UUID,
        connection_id: UUID,
        provider: Literal["google", "microsoft", "slack", "odoo"],
        person_id: UUID | None = None,
    ) -> AccountToken:
        """Mint a knowledge-sync token for an organization connected account.

        `person_id` is the source's creator (F-971): when set, their right to the
        account is re-checked the same way saving asked. Rows created before the
        creator was stored omit it and keep the scope-only path until rebound.
        """
        from app.services.authz import PrincipalService
        from app.services.integrations.authority import authorize
        from app.services.mcp_connection import McpConnectionService

        product = PRODUCTS[
            {
                "google": "google_drive",
                "microsoft": "microsoft_files",
                "slack": "slack",
                "odoo": "odoo_contacts",
            }[provider]
        ]
        row = await self.account(
            product,
            AccountSelection(account="organization", connection_id=connection_id),
            organization_id=organization_id,
            person_id=None,
        )
        if person_id is not None:
            principal = await PrincipalService(self.db).for_deferred_member(
                organization_id=organization_id, user_id=person_id
            )
            ctx = principal
            if ctx is None:
                raise AuthorizationError(
                    message="The knowledge source's creator is no longer authorized in this organization"
                )
            await authorize(self.db, row, ctx)
        if not can_read_feed(row, product.id):
            raise AuthorizationError(
                message="Reconnect this account with the knowledge product's read permissions"
            )
        if provider == "odoo":
            credential = McpConnectionService(self.db).integration_odoo_credential(
                row, organization_id=organization_id
            )
            return OdooAccountToken(
                api_key=credential.api_key, credential=credential, connection_id=connection_id
            )
        token = await McpConnectionService(self.db).integration_access_token(
            row, organization_id=organization_id
        )
        if token is None:
            raise AuthorizationError(
                message="Reconnect the organization account used by this knowledge source"
            )
        return AccountToken(api_key=token, connection_id=connection_id, provider=provider)

    async def run(
        self,
        product_id: str,
        operation_id: str,
        selection: AccountSelection,
        *,
        organization_id: UUID,
        person_id: UUID | None,
        parameters: dict[str, str],
        query: dict[str, str],
        body: dict[str, JsonValue] | None,
        agent_run_id: UUID | None = None,
        workflow_run_id: UUID | None = None,
        account_name: str | None = None,
    ) -> dict[str, JsonValue]:
        from app.services.mcp_connection import McpConnectionService

        product = PRODUCTS[product_id]
        if f"{product_id}_{operation_id}" in selection.disabled_tools:
            raise AuthorizationError(message="This integration tool is disabled")
        operation = next((op for op in product.operations if op.id == operation_id), None)
        if operation is None:
            raise BadRequestError(message="Unknown integration operation")
        account = await self.account(
            product,
            selection,
            organization_id=organization_id,
            person_id=person_id,
            account_name=account_name,
        )
        from app.services.integrations.authority import require_reviewed_accounts

        await require_reviewed_accounts(
            self.db, [account], organization_id=organization_id, agent_run_id=agent_run_id
        )
        if selection.account == "organization":
            from app.services.integrations.authority import authorize, run_author

            author = await run_author(
                self.db,
                organization_id=organization_id,
                person_id=person_id,
                agent_run_id=agent_run_id,
                workflow_run_id=workflow_run_id,
            )
            await authorize(self.db, account, author)
        self.check_operation_scopes(account, product, operation)
        if product.provider == "odoo":
            from app.services.integrations.odoo import execute

            credential = McpConnectionService(self.db).integration_odoo_credential(
                account, organization_id=organization_id
            )
            return await execute(
                credential, operation, parameters=parameters, query=query, body=body
            )
        if product.provider == "imap":
            from app.services.integrations.imap import execute_mail

            credential = McpConnectionService(self.db).integration_mail_credential(
                account, organization_id=organization_id
            )
            return await execute_mail(credential, operation.id, parameters=parameters, query=query)
        token = await McpConnectionService(self.db).integration_access_token(
            account, organization_id=organization_id
        )
        if token is None:
            raise IntegrationTokenUnavailable(
                message="This integration account needs to be connected again"
            )
        if (
            account.auth_type == "application"
            and product.provider == "microsoft"
            and "/me/" in operation.url
        ):
            if not account.account_email:
                raise AuthorizationError(message="This application account has no target mailbox")
            operation = replace(
                operation,
                url=operation.url.replace(
                    "/me/", "/users/" + quote(account.account_email, safe="") + "/"
                ),
            )
        if product_id == "slack" and operation_id == "my_mentions":
            identity = await client.execute(
                Operation(
                    "identity", "Read Slack identity", "GET", "https://slack.com/api/auth.test", ()
                ),
                token,
                parameters={},
                query={},
                body=None,
            )
            user_id = identity.get("user_id")
            if not isinstance(user_id, str) or not user_id:
                raise BadRequestError(message="Slack did not identify the connected user")
            if not set(query) <= set(operation.query):
                raise BadRequestError(
                    message="Use only the parameters declared by this integration tool"
                )
            operation = replace(operation, query=(*operation.query, "query"))
            query = {**query, "query": f"<@{user_id}>"}
        return await client.execute(operation, token, parameters=parameters, query=query, body=body)


def can_read_feed(
    account: McpConnection, portal_key: str, channels: tuple[str, ...] | None = None
) -> bool:
    product_id = {"google": "gmail", "microsoft": "outlook_mail", "imap": "imap_mail"}.get(
        portal_key, portal_key
    )
    product = PRODUCTS.get(product_id)
    if product is None or product.provider != account.catalog_key:
        return False
    scopes = set(account.granted_scopes or ())
    if product_id == "slack":
        return bool(scopes & {"channels:history", "groups:history", "im:history", "mpim:history"})
    if product_id == "teams":
        chat = (
            {"Chat.Read.All", "Chat.ReadWrite.All"}
            if account.auth_type == "application"
            else {"Chat.Read", "Chat.ReadWrite"}
        )
        if channels is None:
            return bool(scopes & (chat | {"ChannelMessage.Read.All"}))
        need_channels = any(channel.startswith("channel/") for channel in channels)
        need_chats = not channels or any(not channel.startswith("channel/") for channel in channels)
        return (not need_channels or "ChannelMessage.Read.All" in scopes) and (
            not need_chats or bool(scopes & chat)
        )
    operation = next(op for op in product.operations if not op.side_effecting)
    required_scopes = (
        application_scopes(product_id, operation)
        if account.auth_type == "application" and product.provider == "microsoft"
        else operation.scopes
    )
    return bool(scopes.intersection(required_scopes))
