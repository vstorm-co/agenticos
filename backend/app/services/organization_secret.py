"""Organization secrets - storage, rotation, and the one place they are opened.

Everything above this deals in secret ids; everything below deals in ciphertext.
There is deliberately no method that returns a plaintext to a caller who could
keep one. Narrow runtime readers unseal, and each hands what it opened straight to the thing
that had to have it: :meth:`OrganizationSecretService.resolve_for_bindings`, called
by the runner; :meth:`OrganizationSecretService.listing_key`, which returns a
bearer token for one outbound catalog request;
:meth:`OrganizationSecretService.transcription_key`, which returns the key a
transcription request names; :meth:`OrganizationSecretService.voice_call_key`,
which opens the key a voice call was held with only to hang that call up (#54);
:meth:`OrganizationSecretService.connector_credential`, which opens a
sync source's credential for one connection test and hands it to the connector;
:meth:`OrganizationSecretService.oauth_app`, which hands
an OAuth client's secret to the provider's own token endpoint inside the connect
flow and to nowhere else; and
:meth:`OrganizationSecretService.dropbox_app_for_authorization`, which hands a
Dropbox app's key and secret to the flow that authorizes it again.
`smtp_email_service` opens one permitted SMTP account straight into its transport,
never returning credentials to an API caller.
`integration_token` exchanges an approved service-account credential directly at
its provider token endpoint and returns only the short-lived access token.
`native_runtime_key` exports a selected key only to a native template whose initiating
member independently has vault visibility; it is never an HTTP secret reader.
`event_source_credentials` opens only an organization-wide ingress credential
for the live webhook verifier, never for an API response.
`retire_dropbox_grant` opens a replaced or unsaved Dropbox grant from a worker job
only to revoke it at Dropbox.
"""

import hashlib
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from secrets import compare_digest
from typing import TYPE_CHECKING, Literal, cast, get_args
from uuid import UUID, uuid4

from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import secret_purposes
from app.core.audit import record_audit
from app.core.exceptions import (
    AlreadyExistsError,
    AuthorizationError,
    BadRequestError,
    NotFoundError,
)
from app.core.field_errors import refused_field
from app.core.permissions import AuthContext, Perm
from app.core.secret_kinds import (
    NOT_STORED_FOR_ADDRESS,
    NOT_STORED_FOR_ADDRESS_REASON,
    ApiKeySecret,
    AwsCredentialsSecret,
    DropboxAppSecret,
    GithubOAuthAppSecret,
    GoogleOAuthAppSecret,
    McpOAuthClientSecret,
    MicrosoftOAuthAppSecret,
    SecretKind,
    SecretValue,
    SlackOAuthAppSecret,
    SmtpAccountSecret,
    StorableSecret,
    WebhookCredentialsSecret,
    describe_kind,
    endpoint_origin,
    may_send,
    normalized_mcp_server,
    seal_secret,
    unseal_kind,
    unseal_secret,
)
from app.core.secret_purposes import CUSTOM, LOCAL_SANDBOX_TOKEN_NAME
from app.core.vault import VaultScope
from app.db.locks import LockScope, hold_subject
from app.db.models.knowledge_base import KBScope
from app.db.models.organization_secret import OrganizationSecret
from app.db.models.resource_grant import Visibility
from app.repositories import (
    agent_repo,
    credential_repo,
    knowledge_base_repo,
    mcp_connection_repo,
    member_repo,
    organization_secret_repo,
    resource_grant_repo,
    secret_references_repo,
)
from app.repositories import workflow as workflow_repo
from app.repositories.secret_references import SecretReferrer
from app.schemas.resource_grant import as_visibility
from app.schemas.secret import SecretSummary, SecretUsage, SecretUserKind
from app.services.access import (
    AGENT,
    COLLECTION,
    MCP_CONNECTION,
    SECRET,
    WORKFLOW,
    OwnedResource,
    accessible_ids,
    resolve_access,
    visible_resource_ids,
)
from app.services.background_jobs import enqueue
from app.services.dropbox_oauth import DropboxOAuth, PreviousAuthorization, revoke_authorization
from app.services.notifications import NotificationService
from app.services.sharing import Deferred, ShareChange, register_sharing_guard
from app.worker.jobs import RETIRE_DROPBOX_GRANT, DropboxGrantRetired, RetireDropboxGrant

if TYPE_CHECKING:
    from app.agents.pi_keys import NativeKeyProvider, NativeRuntimeKey
    from app.services.email.service import EmailService
    from app.services.integrations.app_auth import ApplicationGrant
    from app.services.model_catalog import CatalogModel

# The credentials a connect flow spends: separate kinds even where the fields are
# identical, because a kind names what a credential is for.
OAuthAppSecret = (
    GithubOAuthAppSecret | GoogleOAuthAppSecret | MicrosoftOAuthAppSecret | SlackOAuthAppSecret
)


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SecretUpdateOutcome:
    """A saved secret, and what the request knows of the authorization a rotation replaced.

    `previous_authorization` is set only when a Dropbox credential's refresh token
    changed: `REVOKING` when a job will ask Dropbox to revoke the earlier one once
    the change commits, `KEPT` when another credential holds it.
    """

    secret: OrganizationSecret
    previous_authorization: PreviousAuthorization | None = None


class OrganizationSecretService:
    """Manage the secrets an organization's capabilities may reference."""

    def __init__(
        self, db: AsyncSession, *, dropbox_oauth: Callable[[], DropboxOAuth] = DropboxOAuth
    ) -> None:
        self.db = db
        self._dropbox_oauth = dropbox_oauth

    @staticmethod
    def _check_purpose(purpose: str, kind: SecretKind) -> None:
        """Refuse a purpose this deployment does not offer, or the wrong shape.

        The shape check is the one that matters: a purpose says which service
        the key is for, and every service knows what a credential for it looks
        like. Storing an AWS pair as an OpenAI key produces a vault entry that
        reads correctly and fails at the first run. `custom` is the one that
        takes any shape: it names no service, so it has no shape to insist on -
        and it is how a credential for something the catalog does not know, an
        HTTP API's for one, is stored at all.
        """
        entry = secret_purposes.get(purpose)
        if entry is None:
            raise BadRequestError(
                message=f"Unknown purpose: {purpose}", details={"purpose": purpose}
            )
        if entry.id != CUSTOM and entry.kind is not kind:
            raise BadRequestError(
                message=(f"{entry.label} needs a {entry.kind.value} credential, not {kind.value}"),
                details={"purpose": purpose, "expected_kind": entry.kind.value},
            )

    async def _reachable(
        self, ctx: AuthContext, uses: Sequence[SecretUsage]
    ) -> set[tuple[str, UUID]]:
        """The users of keys this caller may see by name, as `(kind, id)`.

        Seeing a key is not seeing what holds it: a workflow, a knowledge base or an
        agent is named only to someone its own access rules reach, and an
        environment, routine or sync source only to someone who reaches the agent or
        knowledge base it belongs to. Kinds with no access of their own per row are
        named to whoever holds the permission their own listing asks for.
        """
        named = [use for use in uses if use.id is not None]

        def ids(kinds: set[str], *, parent: bool = False) -> list[UUID]:
            found = {use.parent_id if parent else use.id for use in named if use.kind in kinds}
            return [value for value in found if value is not None]

        organization_id = ctx.organization_id
        agents = await agent_repo.get_many(
            self.db,
            ids({"agent"}) + ids({"agent_environment", "routine"}, parent=True),
            organization_id=organization_id,
        )
        workflows = await workflow_repo.get_by_ids(
            self.db, ids({"workflow"}), organization_id=organization_id
        )
        bases = await knowledge_base_repo.get_by_ids(
            self.db, ids({"knowledge_base"}) + ids({"sync_source"}, parent=True)
        )
        connections = await mcp_connection_repo.get_org_scoped_by_ids(
            self.db, connection_ids=ids({"mcp_connection"}), organization_id=organization_id
        )
        seen_agents = await accessible_ids(
            self.db, ctx, agents.values(), Perm.AGENTS_CONFIGURATION, resource_type=AGENT
        )
        seen_workflows = await accessible_ids(
            self.db, ctx, workflows, Perm.WORKFLOWS_VIEW, resource_type=WORKFLOW
        )
        seen_bases = await accessible_ids(
            self.db,
            ctx,
            [base for base in bases.values() if base.scope == KBScope.ORG.value],
            Perm.COLLECTIONS_VIEW,
            resource_type=COLLECTION,
        )
        seen_connections = await accessible_ids(
            self.db, ctx, connections.values(), Perm.MCP_MANAGE, resource_type=MCP_CONNECTION
        )
        by_row: dict[str, tuple[set[UUID], bool]] = {
            "agent": (seen_agents, False),
            "agent_environment": (seen_agents, True),
            "routine": (seen_agents, True),
            "workflow": (seen_workflows, False),
            "knowledge_base": (seen_bases, False),
            "sync_source": (seen_bases, True),
            "mcp_connection": (seen_connections, False),
        }
        reachable: set[tuple[str, UUID]] = set()
        for use in named:
            assert use.id is not None
            if use.kind in by_row:
                seen, parent = by_row[use.kind]
                if (use.parent_id if parent else use.id) in seen:
                    reachable.add((use.kind, use.id))
            elif ctx.has(_LISTED_BY[use.kind]):
                reachable.add((use.kind, use.id))
        return reachable

    async def list_secrets(
        self, ctx: AuthContext, *, purposes: list[str] | None = None
    ) -> list[SecretSummary]:
        """The secrets this caller may see, with who put each one there and what
        it is holding up.

        Visibility is resolved here rather than left to the route, because "a
        member sees their own keys and the organization's" is a property of the
        vault and not of one endpoint. `purposes` narrows it further - the
        Tavily keys for a web-search slot, the OpenRouter ones for a model
        picker.

        Both are answered here rather than left to the caller because both are
        the difference between a list of names and a list somebody can act on:
        a key nothing binds is one nobody can account for, and a key whose owner
        has left is one nobody will rotate.

        Three extra queries for the page, not three per row: the emails, the
        grant counts and the agent usage each resolve in one grouped lookup,
        however many secrets the organization has.
        """
        # `None` is the role already reaching every key; anything else is the
        # extra ids a grant opened up. One call answers both, so the scope is
        # never read twice and the two answers cannot disagree.
        shared = await visible_resource_ids(
            self.db, ctx, resource_type=SECRET, perm=Perm.SECRETS_VIEW
        )
        secrets = await organization_secret_repo.list_secrets(
            self.db,
            organization_id=ctx.organization_id,
            user_id=ctx.subject_id,
            see_all=shared is None,
            shared_ids=[] if shared is None else shared,
            purposes=purposes,
        )
        people = await member_repo.get_identities_for_users(
            self.db,
            organization_id=ctx.organization_id,
            # Both columns, one lookup: a personal key's owner and whoever
            # stored it are usually the same person and occasionally are not.
            user_ids=[
                user_id
                for secret in secrets
                for user_id in (secret.created_by_user_id, secret.owner_user_id)
                if user_id
            ],
        )
        # How far each key reaches, in one grouped query rather than one per
        # row. A listing that only says "private" cannot distinguish a key
        # nobody else has from one five people were handed.
        shared_counts = await resource_grant_repo.count_for_resources(
            self.db,
            organization_id=ctx.organization_id,
            resource_type=SECRET.key,
            resource_ids=[secret.id for secret in secrets],
        )
        # Which agents bind each key, in one grouped query rather than one per
        # row: a thirty-secret vault loaded its page in thirty-one queries (#953).
        usage = await organization_secret_repo.agents_using_for_secrets(
            self.db,
            organization_id=ctx.organization_id,
            secret_ids=[secret.id for secret in secrets],
        )
        other_users = await organization_secret_repo.other_users_of_secrets(
            self.db,
            organization_id=ctx.organization_id,
            secret_ids=[secret.id for secret in secrets],
        )
        referred = await secret_references_repo.referrers(
            self.db,
            organization_id=ctx.organization_id,
            secret_ids=[secret.id for secret in secrets],
        )
        candidates = {
            secret.id: _candidates(
                usage.get(secret.id, []),
                other_users.get(secret.id, []),
                referred.get(secret.id, []),
            )
            for secret in secrets
        }
        reachable = await self._reachable(
            ctx, [use for uses in candidates.values() for use in uses]
        )
        editable = await accessible_ids(
            self.db, ctx, secrets, Perm.SECRETS_EDIT, resource_type=SECRET
        )
        protected = (
            set()
            if ctx.has(Perm.BUDGETS_MANAGE)
            else await credential_repo.custom_priced_secret_ids(
                self.db, organization_id=ctx.organization_id, secret_ids=editable
            )
        )
        rows: list[SecretSummary] = []
        for secret in secrets:
            owner = people.get(secret.owner_user_id) if secret.owner_user_id else None
            author = people.get(secret.created_by_user_id) if secret.created_by_user_id else None
            owner = owner or member_repo.MemberIdentity(email=None, avatar_url=None)
            author = author or member_repo.MemberIdentity(email=None, avatar_url=None)
            used = _used_by(candidates[secret.id], reachable)
            rows.append(
                SecretSummary(
                    id=secret.id,
                    can_edit=secret.id in editable and secret.name != LOCAL_SANDBOX_TOKEN_NAME,
                    can_rotate=secret.id in editable
                    and secret.id not in protected
                    and secret.name != LOCAL_SANDBOX_TOKEN_NAME,
                    name=secret.name,
                    description=secret.description,
                    kind=SecretKind(secret.kind),
                    hint=secret.hint,
                    endpoints=secret.endpoints,
                    purpose=secret.purpose,
                    visibility=as_visibility(secret.visibility),
                    owner_user_id=secret.owner_user_id,
                    owner_email=owner.email,
                    created_by_user_id=secret.created_by_user_id,
                    created_by_email=author.email,
                    created_by_avatar_url=author.avatar_url,
                    shared_with=shared_counts.get(secret.id, 0),
                    used_by=used,
                    created_at=secret.created_at,
                    updated_at=secret.updated_at,
                )
            )
        return rows

    async def create(
        self,
        ctx: AuthContext,
        *,
        name: str,
        value: StorableSecret,
        description: str | None = None,
        purpose: str = CUSTOM,
        visibility: Visibility = Visibility.ORG,
        _deployment_managed: bool = False,
        endpoints: list[str] | None = None,
    ) -> OrganizationSecret:
        """Seal and store a secret.

        `purpose` is what the key is for - a provider, a service, or `custom`.
        It is what lets the model picker offer the providers this organization
        can actually reach, and what lets a capability ask for the right key
        rather than for "an API key".

        `visibility` decides who else sees it. A private key belongs to the
        person who added it; an organization one is the team's. Both are
        legitimate: a shared OpenAI account and somebody's own trial key are
        different things, and forcing either into the other's shape is what the
        single-visibility vault did.

        `endpoints` are the base URLs a member may later point the key at - a
        gateway, a self-hosted server. They are taken here, from whoever types
        the value, because pairing the key with an address afterwards would let
        somebody who cannot read it have it sent where they can.

        Raises:
            AlreadyExistsError: If the name is taken. The name plus four
                characters is the whole of what anyone can see of a stored
                secret, so two sharing one is a pair nobody can tell apart -
                including the person about to point an agent at the wrong one.
            BadRequestError: If the purpose is not one this deployment offers,
                or wants a different shape of credential than was given.
        """
        if isinstance(value, McpOAuthClientSecret) and visibility is Visibility.ORG:
            await self._refuse_duplicate_mcp_client(ctx.organization_id, value.server_url)
        if name == LOCAL_SANDBOX_TOKEN_NAME and not _deployment_managed:
            raise BadRequestError(
                message="This Vault name is reserved for the deployment's automatic sandbox credential"
            )
        self._check_purpose(purpose, value.kind)
        await self._refuse_duplicate_name(ctx, name)
        sealed = seal_secret(value, scope=VaultScope.organization(ctx.organization_id))
        stored_endpoints = _distinct(endpoints)
        secret = await organization_secret_repo.create(
            self.db,
            organization_id=ctx.organization_id,
            name=name,
            description=description,
            kind=value.kind.value,
            purpose=purpose,
            visibility=visibility.value,
            # A private key needs an owner or nobody can reach it - the
            # database refuses that combination, and this is where it is made
            # impossible rather than caught.
            owner_user_id=ctx.user_id if visibility is Visibility.PRIVATE else None,
            sealed_secret=sealed.ciphertext,
            hint=sealed.hint,
            key_version=sealed.key_version,
            created_by_user_id=ctx.user_id,
            endpoints=stored_endpoints,
            **(
                {"mcp_oauth_server": value.server_url}
                if isinstance(value, McpOAuthClientSecret)
                else {}
            ),
        )
        notifications = NotificationService(self.db)
        # Before the audit entry, never after it: `record_audit` holds the
        # chain lock to the end of the transaction, and the notification
        # below reaches for a `users` row that `admin_delete` takes first
        # and the chain second (#1763).
        audience = await notifications.hold_security_audience(ctx.organization_id)
        entry = await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="secret.created",
            target_type="secret",
            target_id=str(secret.id),
            # The value never reaches the audit log; the hint is what identifies it.
            details={
                "name": name,
                "kind": value.kind.value,
                "hint": sealed.hint,
                "endpoints": _origins(stored_endpoints),
            },
        )
        await notifications.security_event(entry, recipients=audience)
        return secret

    async def update(
        self,
        ctx: AuthContext,
        secret_id: UUID,
        *,
        name: str | None = None,
        description: str | None = None,
        value: StorableSecret | None = None,
        _deployment_managed: bool = False,
        endpoints: list[str] | None = None,
    ) -> OrganizationSecret:
        """Rename, re-describe or rotate a secret; see :meth:`update_reporting`."""
        outcome = await self.update_reporting(
            ctx,
            secret_id,
            name=name,
            description=description,
            value=value,
            _deployment_managed=_deployment_managed,
            endpoints=endpoints,
        )
        return outcome.secret

    async def update_reporting(
        self,
        ctx: AuthContext,
        secret_id: UUID,
        *,
        name: str | None = None,
        description: str | None = None,
        value: StorableSecret | None = None,
        _deployment_managed: bool = False,
        endpoints: list[str] | None = None,
    ) -> SecretUpdateOutcome:
        """Rename, re-describe or rotate a secret, and report a revoked authorization.

        A rotation may not change the kind: agents were published against a
        capability that requires one shape, and swapping an API key for an AWS
        key pair under a stable id would break them at run time with nothing
        pointing back at this edit. Changing shape means a new secret.

        `endpoints` change only with a new value, for the reason `create` takes
        them from whoever types it. A rotation that omits them keeps the old ones.

        Raises:
            NotFoundError: If no such secret exists in this organization.
            BadRequestError: If a rotation would change the secret's kind, or
                endpoints arrive without a value.
            AuthorizationError: If a rotation would change the credential of a
                custom-priced model without budget permission.
            AlreadyExistsError: If the new name is taken.

        Rotating a Dropbox credential to a different refresh token asks Dropbox to
        revoke the earlier one, but only once this change commits: :meth:`_retire_dropbox`
        queues a job in this transaction and makes no call, so a rollback leaves the
        earlier authorization alone and the outcome never blocks the rotation.
        """
        if endpoints is not None and value is None:
            raise refused_field(
                "endpoints", "Enter the key's value again to change where it may be sent"
            )
        secret = await self._get(ctx, secret_id, perm=Perm.SECRETS_EDIT)
        if not _deployment_managed and (
            (
                secret.name == LOCAL_SANDBOX_TOKEN_NAME
                and (name not in (None, secret.name) or value is not None)
            )
            or (name == LOCAL_SANDBOX_TOKEN_NAME and secret.name != LOCAL_SANDBOX_TOKEN_NAME)
        ):
            raise BadRequestError(
                message="The automatic deployment sandbox credential is managed by the deployment; create a separate Vault credential for another host"
            )
        previous_authorization: PreviousAuthorization | None = None
        update_data: dict[str, object] = {}

        if name is not None and name != secret.name:
            await self._refuse_duplicate_name(ctx, name)
            update_data["name"] = name
        if description is not None:
            update_data["description"] = description
        if value is not None:
            self._refuse_kind_change(secret, value)
            if not ctx.has(Perm.BUDGETS_MANAGE):
                # A pricing approval on this key and a credential replacement
                # must observe each other's committed state.
                await hold_subject(self.db, LockScope.MODEL_PRICING_PER_SECRET, secret_id)
                if await credential_repo.custom_priced_secret_ids(
                    self.db, organization_id=ctx.organization_id, secret_ids=[secret_id]
                ):
                    raise AuthorizationError(
                        message="Rotating a key used by a custom-priced model requires budgets:manage",
                        details={"permission": Perm.BUDGETS_MANAGE.value},
                    )
            if isinstance(value, McpOAuthClientSecret):
                if secret.visibility == Visibility.ORG.value:
                    await self._refuse_duplicate_mcp_client(
                        ctx.organization_id, value.server_url, excluding=secret.id
                    )
                update_data["mcp_oauth_server"] = value.server_url
            sealed = seal_secret(value, scope=VaultScope.organization(ctx.organization_id))
            update_data["authorization_generation"] = uuid4()
            update_data["sealed_secret"] = sealed.ciphertext
            update_data["hint"] = sealed.hint
            update_data["key_version"] = sealed.key_version
            if endpoints is not None:
                update_data["endpoints"] = _distinct(endpoints)

        if not update_data:
            return SecretUpdateOutcome(secret)

        if isinstance(value, DropboxAppSecret):
            # Locked, and re-read past the session's cache, before the earlier grant is
            # read: two re-authorizations of one credential would otherwise both start
            # from the same earlier grant, and the loser's new grant would stay live at
            # Dropbox with nothing stored to revoke it by.
            await organization_secret_repo.get_for_rotation(
                self.db, secret_id, organization_id=ctx.organization_id
            )
            previous_authorization = await self._retire_dropbox(ctx, secret, value)
        secret = await organization_secret_repo.update(
            self.db, secret=secret, update_data=update_data
        )
        notifications = NotificationService(self.db)
        # Before the audit entry, never after it: `record_audit` holds the
        # chain lock to the end of the transaction, and the notification
        # below reaches for a `users` row that `admin_delete` takes first
        # and the chain second (#1763).
        audience = await notifications.hold_security_audience(ctx.organization_id)
        entry = await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="secret.rotated" if value is not None else "secret.updated",
            target_type="secret",
            target_id=str(secret.id),
            details={
                "name": secret.name,
                "kind": secret.kind,
                "hint": secret.hint,
                **({"endpoints": _origins(secret.endpoints)} if value is not None else {}),
                **(
                    {"previous_authorization": previous_authorization.value}
                    if previous_authorization is not None
                    else {}
                ),
            },
        )
        await notifications.security_event(entry, recipients=audience)
        return SecretUpdateOutcome(secret, previous_authorization)

    async def delete(self, ctx: AuthContext, secret_id: UUID) -> None:
        """Delete a secret.

        Agents referencing it are not repointed and not blocked from being
        deleted out from under - they fail loudly at their next run, the same
        way a model profile whose key was deleted does. Silently substituting
        another secret is the alternative, and it is worse.
        """
        secret = await self._get(ctx, secret_id, perm=Perm.SECRETS_EDIT)
        previous_authorization = (
            await self._retire_dropbox(ctx, secret, None)
            if secret.kind == SecretKind.DROPBOX_APP.value
            else None
        )
        await organization_secret_repo.delete(
            self.db, secret_id, organization_id=ctx.organization_id
        )
        notifications = NotificationService(self.db)
        # Before the audit entry, never after it: `record_audit` holds the
        # chain lock to the end of the transaction, and the notification
        # below reaches for a `users` row that `admin_delete` takes first
        # and the chain second (#1763).
        audience = await notifications.hold_security_audience(ctx.organization_id)
        entry = await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="secret.deleted",
            target_type="secret",
            target_id=str(secret_id),
            details={
                "name": secret.name,
                "kind": secret.kind,
                **(
                    {"previous_authorization": previous_authorization.value}
                    if previous_authorization is not None
                    else {}
                ),
            },
        )
        await notifications.security_event(entry, recipients=audience)

    async def resolve_for_bindings(
        self,
        ctx: AuthContext,
        secret_ids: list[UUID],
        *,
        addresses: dict[UUID, list[str]] | None = None,
    ) -> dict[UUID, StorableSecret]:
        """Unseal the secrets a run's bindings reference.

        One of the two readers of a plaintext in this service, and the only one
        that hands over a whole credential. Ids that no longer resolve are simply
        absent from the result; the capability registry turns a missing *required*
        secret into a refusal, and it is the one place that knows which bindings
        actually needed one.

        `addresses` are where a binding's configuration sends each key, as typed
        by whoever edited it. A key goes to them only when stored for them.

        Raises:
            BadRequestError: If a key would be sent to an address it is not
                stored for; nothing is unsealed.
        """
        rows = await organization_secret_repo.get_many(
            self.db, secret_ids, organization_id=ctx.organization_id
        )
        for secret_id, urls in (addresses or {}).items():
            row = rows.get(secret_id)
            if row is not None and any(not may_send(row.endpoints, url) for url in urls):
                raise BadRequestError(
                    message=(
                        f"The key '{row.name}' is not stored for an address this agent's "
                        f"configuration sends it to. {NOT_STORED_FOR_ADDRESS}"
                    ),
                    details={"secret_id": secret_id},
                )
        scope = VaultScope.organization(ctx.organization_id)
        return {
            secret_id: unseal_secret(
                row.sealed_secret,
                kind=SecretKind(row.kind),
                scope=scope,
                key_version=row.key_version,
            )
            for secret_id, row in rows.items()
        }

    async def check_sendable(
        self, ctx: AuthContext, secret_id: UUID, url: str | None, *, field: str
    ) -> OrganizationSecret:
        """A key the caller may see, stored for the address a member typed beside it.

        For a form that pairs a key with an address. Seeing a key is what lets a
        member lend it to the address; the address being one stored with the key
        is what keeps a member from lending it somewhere they can read it. `None`
        is a provider's own fixed address, which any key for it may reach.

        Raises:
            BadRequestError: Naming `secret_id` if the key is not this
                organization's or not the caller's to see (read alike), or naming
                `field` if the address is not under one stored with the key.
        """
        secret = await organization_secret_repo.get(
            self.db, secret_id, organization_id=ctx.organization_id
        )
        if secret is None or not await resolve_access(
            self.db, ctx, secret, Perm.SECRETS_VIEW, resource_type=SECRET
        ):
            raise refused_field("secret_id", "That key is not in this organization's vault")
        if url is not None and not may_send(secret.endpoints, url):
            raise refused_field(field, NOT_STORED_FOR_ADDRESS, reason=NOT_STORED_FOR_ADDRESS_REASON)
        return secret

    async def open_for_address(
        self, ctx: AuthContext, secret_id: UUID, url: str
    ) -> StorableSecret | None:
        """Unseal a key for a request to an address a member chose, at run time.

        No access check, as for `resolve_for_bindings`: a run spends what its
        configuration names. The address is checked instead, so a pairing that
        reached the database some other way than the forms still sends nothing.
        `None` when the key is gone.

        Raises:
            BadRequestError: If the address is not under one stored with the key.
        """
        secret = await organization_secret_repo.get(
            self.db, secret_id, organization_id=ctx.organization_id
        )
        if secret is None:
            return None
        if not may_send(secret.endpoints, url):
            raise BadRequestError(
                message=f"The key '{secret.name}' is not stored for this address. {NOT_STORED_FOR_ADDRESS}",
                details={"secret_id": secret.id},
            )
        return unseal_secret(
            secret.sealed_secret,
            kind=SecretKind(secret.kind),
            scope=VaultScope.organization(ctx.organization_id),
            key_version=secret.key_version,
        )

    async def chatgpt_models(self, ctx: AuthContext, secret_id: UUID) -> list[CatalogModel]:
        """List only the selected visible official ChatGPT account's models."""
        from app.services.chatgpt_plan import account_models

        return await account_models(self.db, ctx, secret_id)

    async def bedrock_models(
        self, ctx: AuthContext, secret_id: UUID, *, refresh: bool = False
    ) -> list[CatalogModel]:
        """List Bedrock catalog availability for an AWS key pair, without invoking a model.

        `listing_key` opens API keys only; an AWS key pair is a different kind,
        so Bedrock has its own reader with the same vault and visibility checks.
        """
        from app.services.bedrock_models import list_bedrock_models

        secret = await organization_secret_repo.get(
            self.db, secret_id, organization_id=ctx.organization_id
        )
        if secret is None or not await resolve_access(
            self.db, ctx, secret, Perm.SECRETS_VIEW, resource_type=SECRET
        ):
            raise BadRequestError(message="That key is not in this organization's vault")
        if secret.purpose != "bedrock" or secret.kind != SecretKind.AWS_CREDENTIALS.value:
            raise BadRequestError(message="Choose AWS credentials for this provider")
        value = unseal_kind(
            secret.sealed_secret,
            model=AwsCredentialsSecret,
            scope=VaultScope.organization(ctx.organization_id),
            key_version=secret.key_version,
        )
        return await list_bedrock_models(
            value, organization_id=ctx.organization_id, refresh=refresh
        )

    async def listing_key(
        self,
        ctx: AuthContext,
        provider: str,
        *,
        secret_id: UUID | None = None,
        sent_to: str | None = None,
    ) -> str | None:
        """Open a visible selected key, or an organization key for a fixed provider URL.

        A listing sent to a custom address, `sent_to`, gets only a selected key
        stored for it, never an unselected one: nobody chose to lend that key there.

        Raises:
            BadRequestError: If the selected key is not the caller's to see, not an
                API key for this provider, or not stored for `sent_to`.
        """
        if secret_id is not None:
            secret = await organization_secret_repo.get(
                self.db, secret_id, organization_id=ctx.organization_id
            )
            if secret is None or not await resolve_access(
                self.db, ctx, secret, Perm.SECRETS_VIEW, resource_type=SECRET
            ):
                raise BadRequestError(message="That key is not in this organization's vault")
            if secret.purpose != provider or secret.kind != SecretKind.API_KEY.value:
                raise BadRequestError(message="Choose an API key for this provider")
            if sent_to is not None and not may_send(secret.endpoints, sent_to):
                raise refused_field(
                    "base_url", NOT_STORED_FOR_ADDRESS, reason=NOT_STORED_FOR_ADDRESS_REASON
                )
            value = unseal_kind(
                secret.sealed_secret,
                model=ApiKeySecret,
                scope=VaultScope.organization(ctx.organization_id),
                key_version=secret.key_version,
            )
            return value.api_key.get_secret_value()
        if sent_to is not None:
            return None
        secrets = await organization_secret_repo.list_secrets(
            self.db, organization_id=ctx.organization_id, purposes=[provider]
        )
        for secret in secrets:
            value = unseal_secret(
                secret.sealed_secret,
                kind=SecretKind(secret.kind),
                scope=VaultScope.organization(ctx.organization_id),
                key_version=secret.key_version,
            )
            if isinstance(value, ApiKeySecret):
                return value.api_key.get_secret_value()
        return None

    async def usable_transcription_key(
        self, organization_id: UUID, secret_id: UUID, *, provider: str, shared: bool
    ) -> OrganizationSecret | None:
        """The named key, if a recording on `provider` may be sent with it - never opened.

        Usable means it is still in this organization's vault, it is an API key,
        and its purpose is the provider - a key is never sent to a service it
        was not issued by. A `shared` key, one the platform spends for everybody
        (an organization's default, a bot's), must also still be
        organization-visible: a key made private after it was chosen stops
        paying for other people's recordings rather than going on doing so.

        Existence only, so a readiness check can ask without a plaintext
        leaving the vault.
        """
        row = await organization_secret_repo.get(
            self.db, secret_id, organization_id=organization_id
        )
        if row is None or row.kind != SecretKind.API_KEY.value or row.purpose != provider:
            return None
        if shared and row.visibility != Visibility.ORG.value:
            return None
        return row

    async def transcription_key(
        self, organization_id: UUID, secret_id: UUID, *, provider: str, shared: bool
    ) -> str | None:
        """The bearer token a transcription request is sent with, for the key it names.

        The key is the one the speech-to-text settings named next to the pair
        (`speech_to_text_settings`); nothing here chooses one. The plaintext
        goes to the provider with the recording and nowhere else.

        Takes an organization id rather than an `AuthContext`, because a channel
        bot transcribes before there is a sender to build one for.

        Returns:
            The key, or `None` when it is not usable
            (:meth:`usable_transcription_key`) - gone, of another kind or
            purpose, or no longer organization-visible where it has to be.
        """
        row = await self.usable_transcription_key(
            organization_id, secret_id, provider=provider, shared=shared
        )
        if row is None:
            return None
        value = unseal_secret(
            row.sealed_secret,
            kind=SecretKind.API_KEY,
            scope=VaultScope.organization(organization_id),
            key_version=row.key_version,
        )
        # `usable_transcription_key` only answers with API keys, and
        # `unseal_secret` refuses an envelope whose kind is not the one named,
        # so this is one - the cast says so.
        return cast(ApiKeySecret, value).api_key.get_secret_value()

    async def usable_smtp_account(
        self, ctx: AuthContext, secret_id: UUID
    ) -> OrganizationSecret | None:
        """An SMTP account this principal can use, within the current organization."""
        row = await organization_secret_repo.get(
            self.db, secret_id, organization_id=ctx.organization_id
        )
        if row is None or row.kind != SecretKind.SMTP_ACCOUNT.value:
            return None
        if not await resolve_access(self.db, ctx, row, Perm.SECRETS_VIEW, resource_type=SECRET):
            return None
        return row

    async def smtp_email_service(self, ctx: AuthContext, secret_id: UUID) -> EmailService | None:
        """Hand a permitted account directly to its SMTP transport; no plaintext leaves it.

        Returns None after deletion, a kind mismatch or revoked access. The host is
        sealed with the password, so a workflow editor cannot redirect credentials.
        """
        from app.services.email.providers.smtp import SMTPProvider
        from app.services.email.service import EmailService

        row = await self.usable_smtp_account(ctx, secret_id)
        if row is None:
            return None
        account = unseal_kind(
            row.sealed_secret,
            model=SmtpAccountSecret,
            scope=VaultScope.organization(ctx.organization_id),
            key_version=row.key_version,
        )
        return EmailService(
            SMTPProvider(
                host=account.host,
                port=account.port,
                username=account.username,
                password=account.password.get_secret_value(),
                use_tls=True,
                tls_mode=account.tls_mode,
            ),
            from_email=str(account.from_email),
            from_name=account.from_name or None,
        )

    async def voice_call_key(self, organization_id: UUID, secret_id: UUID) -> StorableSecret | None:
        """The key a voice call is held with, to hang it up (#54).

        A narrow reader: the plaintext goes to the provider's hang-up endpoint
        and nowhere else. Takes an organization id because the reaper has no
        caller to build a context for. `None` when the key is gone.
        """
        row = await organization_secret_repo.get(
            self.db, secret_id, organization_id=organization_id
        )
        if row is None:
            return None
        return unseal_secret(
            row.sealed_secret,
            kind=SecretKind(row.kind),
            scope=VaultScope.organization(organization_id),
            key_version=row.key_version,
        )

    async def _refuse_duplicate_mcp_client(
        self, organization_id: UUID, server_url: str, *, excluding: UUID | None = None
    ) -> None:
        await hold_subject(self.db, LockScope.MCP_OAUTH_CLIENTS_PER_ORG, organization_id)
        row = await organization_secret_repo.mcp_oauth_client(
            self.db, organization_id=organization_id, server_url=server_url
        )
        if row is not None and row.id != excluding:
            raise AlreadyExistsError(
                message="This organization already has an OAuth client for this MCP server. Rotate its Vault secret instead.",
                details={},
            )

    async def mcp_oauth_client_identity(
        self, ctx: AuthContext, server_url: str
    ) -> tuple[McpOAuthClientSecret, UUID, UUID] | None:
        """Spend an org-visible client only in the matching server's OAuth flow."""
        try:
            identity = normalized_mcp_server(server_url)
        except ValueError:
            return None
        row = await organization_secret_repo.mcp_oauth_client(
            self.db, organization_id=ctx.organization_id, server_url=identity
        )
        if row is None:
            return None
        value = unseal_secret(
            row.sealed_secret,
            kind=SecretKind.MCP_OAUTH_CLIENT,
            scope=VaultScope.organization(ctx.organization_id),
            key_version=row.key_version,
        )
        assert isinstance(value, McpOAuthClientSecret)
        return value, row.id, row.authorization_generation

    async def oauth_app(self, ctx: AuthContext, *, kind: SecretKind) -> OAuthAppSecret:
        value, _, _ = await self.oauth_app_identity(ctx, kind=kind)
        return value

    async def oauth_app_identity(
        self, ctx: AuthContext, *, kind: SecretKind
    ) -> tuple[OAuthAppSecret, UUID, UUID]:
        """Unseal the organization's OAuth client credentials for a token exchange.

        The third plaintext reader here, and deliberately the narrowest: it opens one
        kind of secret and the only field that leaves is the public `client_id`. The
        `client_secret` is a `SecretStr` that escapes only when the connect flow
        passes it straight to the provider's token endpoint - it is never returned to
        a client, logged, or written to the audit trail.

        One method over every such kind, because the rule is the same for each and
        it is the rule that matters: `github_oauth_app` connects a repository
        account, `google_oauth_app` and `microsoft_oauth_app` a mailbox, and each
        organization registers its own client for any of them. A deployment-wide client read from the environment would be a
        second mechanism for a credential at rest, which this repository does not
        have.

        Not gated on `secrets:view`, for the same reason `resolve_for_bindings` is
        not: this is the runtime spending a credential the organization stored, not a
        member reading the vault. The caller's `mcp:manage` on the connect route is
        what authorizes reaching it.

        Only an *org-visible* credential qualifies, and only an unambiguous one: a
        member's private client must never be spent for the whole organization's
        connection behind their back, and with two org-visible ones stored, silently
        taking whichever name sorts first would key the connection to a credential
        nobody chose.

        Raises:
            NotFoundError: If the organization has stored no org-visible secret of
                this kind. A 4xx the connect UI shows as "add the credentials
                first", never a 500 - a missing prerequisite is the operator's to
                fix, not a bug.
            BadRequestError: If more than one org-visible one is stored - the fix
                (keep exactly one) is named, with the candidate names so the
                operator knows which rows collide.
        """
        rows = await organization_secret_repo.list_org_visible_by_kind(
            self.db, organization_id=ctx.organization_id, kind=kind.value
        )
        label = describe_kind(kind)
        if not rows:
            raise NotFoundError(
                message=f"Add an org-visible {label} secret in Vault, then connect.",
                details={"kind": kind.value},
            )
        if len(rows) > 1:
            raise BadRequestError(
                message=(
                    f"More than one org-visible {label} secret is stored; keep "
                    "exactly one so the connection is keyed to a credential "
                    "somebody chose."
                ),
                details={"kind": kind.value, "names": [row.name for row in rows]},
            )
        row = rows[0]
        value = unseal_secret(
            row.sealed_secret,
            kind=kind,
            scope=VaultScope.organization(ctx.organization_id),
            key_version=row.key_version,
        )
        # `unseal_secret` refuses anything whose sealed kind is not the one asked
        # for, so this is the concrete type - the cast narrows it without a branch
        # that could never run.
        return cast(OAuthAppSecret, value), row.id, row.authorization_generation

    async def app_secret(self, organization_id: UUID, *, kind: SecretKind) -> SecretValue:
        """The organization's single org-visible secret of one kind, by id alone.

        The same read as :meth:`oauth_app` with no caller, for the one path that
        has none: a GitHub App delivery arrives at a shared URL with no session,
        and the organization is already established - it is the one holding the
        grant the installation id selected (#1072). Taking an `AuthContext` here
        would mean fabricating one for a request nobody made, which is worse than
        naming the organization.

        Raises:
            NotFoundError: No org-visible secret of this kind. On the delivery
                path the caller turns that into "nothing to fire", because a
                deployment that has not stored an App is not one this delivery
                belongs to.
            BadRequestError: More than one, with the names that collide.
        """
        rows = await organization_secret_repo.list_org_visible_by_kind(
            self.db, organization_id=organization_id, kind=kind.value
        )
        label = describe_kind(kind)
        if not rows:
            raise NotFoundError(
                message=f"No org-visible {label} secret is stored.",
                details={"kind": kind.value},
            )
        if len(rows) > 1:
            raise BadRequestError(
                message=(
                    f"More than one org-visible {label} secret is stored; keep "
                    "exactly one so it is unambiguous which one is in use."
                ),
                details={"kind": kind.value, "names": [row.name for row in rows]},
            )
        row = rows[0]
        return unseal_secret(
            row.sealed_secret,
            kind=kind,
            scope=VaultScope.organization(organization_id),
            key_version=row.key_version,
        )

    async def integration_token(
        self,
        *,
        organization_id: UUID,
        secret_id: UUID,
        provider: str,
        subject: str | None,
        scopes: list[str],
    ) -> SecretStr:
        """Renew a grant without silently retaining revoked application permissions."""
        grant = await self.integration_grant(
            organization_id=organization_id,
            secret_id=secret_id,
            provider=provider,
            subject=subject,
            scopes=scopes,
        )
        if provider == "microsoft" and not set(scopes) <= grant.granted_scopes:
            raise AuthorizationError(
                message="Microsoft application permissions changed; reconnect this account after checking administrator consent"
            )
        return grant.access_token

    async def integration_grant(
        self,
        *,
        organization_id: UUID,
        secret_id: UUID,
        provider: str,
        subject: str | None,
        scopes: list[str],
    ) -> ApplicationGrant:
        """Hand a previously authorized native account's credential directly to its token transport.

        This narrow plaintext reader returns the token and provider permission metadata.
        The account service checks the source generation and narrows permissions.
        """
        from app.core.secret_kinds import EntraAppSecret, GcpServiceAccountSecret
        from app.services.integrations import ApplicationGrant, google_token, microsoft_token

        row = await organization_secret_repo.get(
            self.db, secret_id, organization_id=organization_id
        )
        expected = SecretKind.GCP_SERVICE_ACCOUNT if provider == "google" else SecretKind.ENTRA_APP
        if row is None or row.kind != expected.value:
            raise NotFoundError(message="The integration credential is no longer available")
        value = unseal_secret(
            row.sealed_secret,
            kind=expected,
            scope=VaultScope.organization(organization_id),
            key_version=row.key_version,
        )
        if provider == "google" and isinstance(value, GcpServiceAccountSecret):
            token = await google_token(value, subject=subject, scopes=scopes)
            return ApplicationGrant(access_token=token, granted_scopes=frozenset(scopes))
        if provider == "microsoft" and isinstance(value, EntraAppSecret):
            return await microsoft_token(value)
        raise NotFoundError(message="The integration credential belongs to another provider")

    async def native_runtime_key(
        self, *, organization_id: UUID, user_id: UUID, secret_id: UUID, provider: NativeKeyProvider
    ) -> NativeRuntimeKey:
        """Open one visible API key for this member's explicitly consented native runtime.

        This is a credential export boundary: agent run access alone is insufficient.
        The current member must independently have vault visibility for this exact row.
        """
        from app.agents.pi_keys import NativeRuntimeKey

        membership = await member_repo.get(
            self.db, organization_id=organization_id, user_id=user_id
        )
        if membership is None:
            raise NotFoundError(message="Secret not found")
        ctx = AuthContext(user_id=user_id, organization_id=organization_id, role=membership.role)
        row = await self.get_usable(ctx, secret_id, kind=SecretKind.API_KEY)
        # Gemini keys are stored under the Google model-provider purpose.
        if row.purpose not in {"google" if provider == "gemini" else provider, CUSTOM}:
            raise BadRequestError(message="Choose a vault key for this provider")
        value = unseal_kind(
            row.sealed_secret,
            model=ApiKeySecret,
            scope=VaultScope.organization(organization_id),
            key_version=row.key_version,
        )
        return NativeRuntimeKey.model_validate(
            {
                "provider": provider,
                "api_key": value.api_key,
                "revision": hashlib.sha256(row.sealed_secret.encode()).hexdigest(),
            }
        )

    async def event_source_credentials(
        self, organization_id: UUID, secret_id: UUID, *, lock: bool = False
    ) -> ApiKeySecret | WebhookCredentialsSecret:
        """Open only an organization-wide ingress credential for webhook verification.

        The source's durable binding is authority; personal and team credentials
        cannot silently become webhook infrastructure. Re-read each delivery so
        Vault rotation and visibility revocation apply immediately.
        """
        row = await organization_secret_repo.event_source_secret(
            self.db, secret_id, organization_id=organization_id, lock=lock
        )
        if (
            row is None
            or row.organization_id != organization_id
            or row.visibility != Visibility.ORG.value
            or row.owner_user_id is not None
            or row.kind not in (SecretKind.API_KEY.value, SecretKind.WEBHOOK_CREDENTIALS.value)
        ):
            raise NotFoundError(message="Organization webhook secret not found")
        value = unseal_secret(
            row.sealed_secret,
            kind=SecretKind(row.kind),
            scope=VaultScope.organization(organization_id),
            key_version=row.key_version,
        )
        if not isinstance(value, ApiKeySecret | WebhookCredentialsSecret):
            raise BadRequestError(message="The webhook credential has an unsupported kind")
        return value

    async def get_usable(
        self,
        ctx: AuthContext,
        secret_id: UUID,
        *,
        kind: SecretKind,
        perm: Perm = Perm.SECRETS_VIEW,
    ) -> OrganizationSecret:
        """A secret of `kind` the caller may bind with the requested authority.

        Raises:
            NotFoundError: If the caller lacks the requested authority, or it is another kind - the
                two read alike, as everywhere secrets are referenced.
        """
        secret = await self._get(ctx, secret_id, perm=perm)
        if secret.kind != kind.value:
            raise NotFoundError(message="Secret not found", details={"secret_id": str(secret_id)})
        return secret

    async def get_metadata(self, ctx: AuthContext, secret_id: UUID) -> OrganizationSecret:
        """Read an authorized secret reference without opening its Vault value.

        Consumers must project public metadata explicitly; the returned row also
        carries the envelope used by this service's internal credential paths.
        """
        return await self._get(ctx, secret_id)

    async def connector_credential(
        self, ctx: AuthContext, secret_id: UUID, *, kind: SecretKind
    ) -> StorableSecret:
        """Open a sync source's credential for one connection test.

        The caller must be able to view it and it must be `kind`; either refusal
        reads as "not found". The value goes to the connector and nowhere else.

        Raises:
            NotFoundError: If the caller may not see it, or it is another kind.
        """
        row = await self.get_usable(ctx, secret_id, kind=kind)
        return unseal_secret(
            row.sealed_secret,
            kind=kind,
            scope=VaultScope.organization(ctx.organization_id),
            key_version=row.key_version,
        )

    async def dropbox_app_for_authorization(
        self, ctx: AuthContext, secret_id: UUID
    ) -> DropboxAppSecret:
        """Open a Dropbox credential the caller may edit, to authorize it again.

        The fourth plaintext reader, and as narrow as the others: it hands the
        app key and secret to the authorization flow, which spends them at
        Dropbox's token endpoint and nowhere else. Per-secret `secrets:edit`, the
        check a rotation makes, so a grant is honoured.

        Raises:
            NotFoundError: If the caller may not edit it, or it does not exist.
            BadRequestError: If it is another kind of secret.
        """
        secret = await self._get(ctx, secret_id, perm=Perm.SECRETS_EDIT)
        if secret.kind != SecretKind.DROPBOX_APP.value:
            raise BadRequestError(
                message=f"{secret.name} is not a Dropbox app credential.",
                details={"secret_id": str(secret_id), "kind": secret.kind},
            )
        return unseal_kind(
            secret.sealed_secret,
            model=DropboxAppSecret,
            scope=VaultScope.organization(ctx.organization_id),
            key_version=secret.key_version,
        )

    async def refuse_taken_name(self, ctx: AuthContext, name: str) -> None:
        """Refuse a name that is in use, as :meth:`create` would.

        For a flow that stores a secret only after a redirect, so a taken name is
        known before the person has consented to anything.

        Raises:
            AlreadyExistsError: If the name is taken.
        """
        await self._refuse_duplicate_name(ctx, name)

    async def _get(
        self, ctx: AuthContext, secret_id: UUID, *, perm: Perm = Perm.SECRETS_VIEW
    ) -> OrganizationSecret:
        """One secret the caller may reach, or reported as missing.

        A refusal reads as "not found" so a member cannot probe which keys exist
        by watching 403s turn into 404s - the same rule agents and skills follow.
        """
        secret = await organization_secret_repo.get(
            self.db, secret_id, organization_id=ctx.organization_id
        )
        if secret is None:
            raise NotFoundError(message="Secret not found", details={"secret_id": str(secret_id)})
        allowed = await resolve_access(self.db, ctx, secret, perm, resource_type=SECRET)
        if not allowed:
            raise NotFoundError(message="Secret not found", details={"secret_id": str(secret_id)})
        return secret

    @staticmethod
    def _holds_token(other: OrganizationSecret, token: str, scope: VaultScope) -> bool:
        """Whether another Dropbox credential holds `token`; one that cannot be opened counts.

        Treated as sharing so the earlier authorization is kept rather than revoked
        under a credential this cannot read.
        """
        try:
            opened = unseal_kind(
                other.sealed_secret,
                model=DropboxAppSecret,
                scope=scope,
                key_version=other.key_version,
            )
        except BadRequestError:
            logger.warning("Dropbox credential %s cannot be opened to compare tokens", other.id)
            return True
        return compare_digest(token.encode(), opened.refresh_token.get_secret_value().encode())

    async def _retire_dropbox(
        self, ctx: AuthContext, secret: OrganizationSecret, replacement: DropboxAppSecret | None
    ) -> PreviousAuthorization | None:
        """Queue the revocation of the authorization `secret` holds, as it is replaced or deleted.

        Makes no call to Dropbox: revoking before the change commits would leave a
        credential that then rolls back dead at Dropbox. The job is queued in this
        request's transaction, so it exists only if the change does.

        `None` when nothing was asked: the refresh token is unchanged. `KEPT` when
        another credential holds the token. Otherwise `REVOKING`. A value that cannot
        be opened is queued anyway: the job fails, and the admins are told.
        """
        # Before the repository write, which mutates this very row.
        sealed, key_version = secret.sealed_secret, secret.key_version
        scope = VaultScope.organization(ctx.organization_id)
        try:
            previous = unseal_kind(
                sealed, model=DropboxAppSecret, scope=scope, key_version=key_version
            )
        except BadRequestError:
            logger.warning(
                "The earlier Dropbox authorization of secret %s cannot be opened", secret.id
            )
        else:
            old_token = previous.refresh_token.get_secret_value()
            if replacement is not None and compare_digest(
                old_token.encode(), replacement.refresh_token.get_secret_value().encode()
            ):
                return None
            holders = await organization_secret_repo.list_by_kind(
                self.db, organization_id=ctx.organization_id, kind=SecretKind.DROPBOX_APP.value
            )
            if any(
                self._holds_token(other, old_token, scope)
                for other in holders
                if other.id != secret.id
            ):
                return PreviousAuthorization.KEPT
        await self.queue_dropbox_retirement(
            organization_id=ctx.organization_id,
            sealed=sealed,
            key_version=key_version,
            reason="replaced" if replacement is not None else "deleted",
            name=secret.name,
            secret_id=secret.id,
        )
        return PreviousAuthorization.REVOKING

    async def queue_dropbox_retirement(
        self,
        *,
        organization_id: UUID,
        sealed: str,
        key_version: int,
        reason: Literal["replaced", "deleted", "unclaimed"],
        name: str,
        secret_id: UUID | None = None,
        member_id: UUID | None = None,
        run_after: datetime | None = None,
    ) -> None:
        """Queue the revocation of a Dropbox grant in the caller's transaction.

        `sealed` is a whole `DropboxAppSecret` sealed under the organization's scope, as
        the vault row held it. Deliberately no dedupe key: two grants must never share a job.
        """
        await enqueue(
            self.db,
            RETIRE_DROPBOX_GRANT,
            RetireDropboxGrant(
                organization_id=organization_id,
                sealed=sealed,
                key_version=key_version,
                reason=reason,
                name=name,
                secret_id=secret_id,
                member_id=member_id,
            ),
            organization_id=organization_id,
            run_after=run_after,
        )

    async def retire_dropbox_grant(self, job: RetireDropboxGrant) -> DropboxGrantRetired:
        """Revoke a retired grant at Dropbox unless a credential of its organization holds it now.

        Reads only the job's organization. Raises when Dropbox does not confirm, so
        the worker retries; the last failure reaches :meth:`report_unretired_dropbox_grant`.

        Raises:
            BadRequestError: The grant cannot be opened under the organization's vault scope.
            ExternalServiceError: Dropbox did not confirm the revocation.
        """
        scope = VaultScope.organization(job.organization_id)
        value = unseal_kind(
            job.sealed, model=DropboxAppSecret, scope=scope, key_version=job.key_version
        )
        if job.member_id is not None:
            # Held through the revoke below (at most its 15 second bound), which
            # delays only this member's Save. It orders a Save against this check;
            # that no Save follows rests on the hold having expired a grace ago.
            await hold_subject(self.db, LockScope.DROPBOX_HOLD_PER_MEMBER, job.member_id)
        token = value.refresh_token.get_secret_value()
        holders = await organization_secret_repo.list_by_kind(
            self.db, organization_id=job.organization_id, kind=SecretKind.DROPBOX_APP.value
        )
        if any(self._holds_token(row, token, scope) for row in holders):
            return DropboxGrantRetired(status="kept")
        oauth = self._dropbox_oauth()
        try:
            await revoke_authorization(oauth, value)
        finally:
            await oauth.aclose()
        logger.info(
            "Retired a Dropbox grant (%s) of organization %s", job.reason, job.organization_id
        )
        return DropboxGrantRetired(status="revoked")

    async def report_unretired_dropbox_grant(self, job: RetireDropboxGrant) -> None:
        """Tell the organization's admins a retired grant is still alive at Dropbox.

        Runs when the retirement ended for good. It runs at least once, so an admin may
        get the notice twice.
        """
        notifications = NotificationService(self.db)
        audience = await notifications.hold_security_audience(job.organization_id)
        entry = await record_audit(
            self.db,
            actor_user_id=None,
            organization_id=job.organization_id,
            action="secret.dropbox_revocation_failed",
            target_type="secret",
            target_id=str(job.secret_id) if job.secret_id is not None else None,
            details={"name": job.name, "reason": job.reason},
        )
        await notifications.security_event(entry, recipients=audience)

    async def _refuse_duplicate_name(self, ctx: AuthContext, name: str) -> None:
        existing = await organization_secret_repo.get_by_name(
            self.db, name, organization_id=ctx.organization_id
        )
        if existing is not None:
            raise AlreadyExistsError(
                message=(
                    f"A secret named '{name}' already exists. The name and the last four "
                    "characters are all anyone can see of a secret, so give this one a name "
                    "that tells them apart - or rotate the existing one if you are replacing it."
                ),
                details={"name": name},
            )

    @staticmethod
    def _refuse_kind_change(secret: OrganizationSecret, value: StorableSecret) -> None:
        if secret.kind != value.kind.value:
            raise BadRequestError(
                message=(
                    f"Secret '{secret.name}' holds a {secret.kind}, and a rotation cannot "
                    "change that - agents were published against the shape it has. Create a "
                    "new secret instead."
                ),
                details={"secret_id": str(secret.id), "kind": secret.kind},
            )


class SecretSharingGuard:
    """Keep the organization-wide MCP client unique when a private secret is shared."""

    async def before_visibility(
        self, db: AsyncSession, ctx: AuthContext, resource: OwnedResource, visibility: Visibility
    ) -> None:
        assert isinstance(resource, OrganizationSecret)
        if visibility is Visibility.ORG and resource.kind == SecretKind.MCP_OAUTH_CLIENT.value:
            assert resource.mcp_oauth_server is not None
            await OrganizationSecretService(db)._refuse_duplicate_mcp_client(
                ctx.organization_id, resource.mcp_oauth_server, excluding=resource.id
            )

    async def before_share(
        self, db: AsyncSession, ctx: AuthContext, resource: OwnedResource, change: ShareChange
    ) -> Deferred | None:
        return None

    async def adopt(self, db: AsyncSession, ctx: AuthContext, resource: OwnedResource) -> None:
        resource.owner_user_id = ctx.user_id


register_sharing_guard(SECRET, SecretSharingGuard())


def _distinct(endpoints: list[str] | None) -> list[str]:
    return list(dict.fromkeys(endpoints or []))


def _origins(endpoints: list[str]) -> list[str]:
    """Where a key may go, as hosts: an audit entry names servers, not tenant paths."""
    return sorted({endpoint_origin(endpoint) for endpoint in endpoints})


_USER_ORDER: tuple[SecretUserKind, ...] = get_args(SecretUserKind.__value__)

_LISTED_BY: dict[SecretUserKind, Perm] = {
    "channel_bot": Perm.CHANNELS_MANAGE,
    "service_connection": Perm.CONNECTIONS_VIEW,
    "sandbox_connection": Perm.CONNECTIONS_VIEW,
    "model_profile": Perm.AGENTS_VIEW,
    "external_agent": Perm.AGENTS_VIEW,
    "organization": Perm.ORG_SETTINGS,
}
"""The permission each kind's own listing asks for, where it has no access per row."""


def _candidates(
    bound: list[tuple[UUID, str]],
    others: list[organization_secret_repo.SecretUser],
    referred: list[SecretReferrer],
) -> list[SecretUsage]:
    return [
        *(SecretUsage(kind="agent", id=agent_id, name=name) for agent_id, name in bound),
        *(SecretUsage(kind=kind, id=user_id, name=name) for kind, user_id, name in others),
        *(
            SecretUsage(kind=use.kind, id=use.id, name=use.name, parent_id=use.parent_id)
            for use in referred
        ),
    ]


def _used_by(uses: list[SecretUsage], reachable: set[tuple[str, UUID]]) -> list[SecretUsage]:
    """Agents first, then each other kind in a fixed order; by name, the unnamed last.

    One entry per thing, however many ways it refers to the key. What the caller
    may not see by name - and what sits in a member's own space - is its kind
    alone, once per kind.
    """
    found: dict[tuple[str, UUID | None], SecretUsage] = {}
    for usage in uses:
        if usage.id is None or (usage.kind, usage.id) not in reachable:
            usage = SecretUsage(kind=usage.kind)
        found.setdefault((usage.kind, usage.id), usage)
    return sorted(
        found.values(),
        key=lambda usage: (
            _USER_ORDER.index(usage.kind),
            usage.name is None,
            (usage.name or "").casefold(),
        ),
    )
