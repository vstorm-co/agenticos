"""Managing where an organization's sandboxes run, and reaching those places.

Two jobs that belong together because both need the vault: the operator-facing
half creates and edits connections, and the run-facing half resolves the one an
agent should use and unseals its credential.

The credential never leaves this module as anything but an argument to a client.
It is a service token - whoever holds it can open a session, and a session runs
commands on the host holding the Docker socket - so it must not reach a response,
a log line or a browser. `tests/api/test_no_secret_escapes.py` is the standing
check on that; the shape here is what keeps it true: read the sealed row, unseal
at the moment of use, hand the plaintext to the client and nothing else.
"""

import logging
import time
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import anyio
from pydantic import SecretStr
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.config import settings
from app.core.exceptions import (
    AlreadyExistsError,
    AppException,
    BadRequestError,
    ConcurrentChangeError,
    NotFoundError,
)
from app.core.field_errors import field_details, refused_field
from app.core.permissions import AuthContext
from app.core.secret_kinds import ApiKeySecret
from app.core.secret_purposes import LOCAL_SANDBOX_TOKEN_NAME as LOCAL_TOKEN_SECRET_NAME
from app.db.models.sandbox_connection import SandboxConnection
from app.db.updates import writable
from app.repositories import (
    agent_repo,
    agent_workspace_repo,
    member_repo,
    organization_secret_repo,
    project_repo,
    sandbox_connection_repo,
    sandbox_operation_repo,
)
from app.repositories import conversation as conversation_repo
from app.repositories import pending_sandbox_destroy as pending_destroy_repo
from app.schemas.project import ProjectExecutionStatus
from app.schemas.sandbox_connection import (
    SandboxConnectionCreate,
    SandboxConnectionRead,
    SandboxConnectionUpdate,
    SandboxEventList,
    SandboxFilesystemReadiness,
    SandboxLocalCredentialRead,
    SandboxLocalServiceRead,
    SandboxOperationList,
    SandboxOperationRead,
    SandboxPolicyRead,
    SandboxProbeRequest,
    SandboxRuntimeOption,
    SandboxSessionList,
    SandboxSessionRead,
    SandboxSessionUsage,
)
from app.services.authz import PrincipalService
from app.services.notifications import NotificationService
from app.services.organization_secret import OrganizationSecretService
from app.services.sandbox_runtimes import CATALOG

logger = logging.getLogger(__name__)

CONNECTION_KINDS = ("docker", "daytona", "e2b", "opensandbox", "boxd")

LOCAL_SERVICE_URLS = ("http://sandboxd:8080", "http://localhost:8080")
"""Where this project's own compose file puts a sandbox service.

Two addresses, and they are the same service seen from two places: `sandboxd` is
the compose service name an API container reaches it by, and `localhost:8080` is
what a developer running the API on their host sees. Tried in that order, because
inside the stack the first answers and the second does not exist.

Not configuration. The address a connection uses is a row, deliberately - what
this is for is filling in a form, and a wrong guess costs an operator one edit
rather than a broken deployment.
"""

LOCAL_CONNECTION_NAME = "This deployment's sandbox"
"""What the connection set up on its own is called (#2070)."""

# The Builder asks `can_provide` each time it lists capabilities. A no is kept
# briefly, because it may be a sandbox service still starting.
_PROVIDES_SECONDS = 60.0
_REFUSES_SECONDS = 10.0
_PROBE_SECONDS = 2.0
_provides: dict[UUID, tuple[float, bool]] = {}


@dataclass(frozen=True)
class ResolvedConnection:
    """A connection with its credential unsealed, ready to open a sandbox with."""

    row: SandboxConnection
    token: str

    @property
    def kind(self) -> str:
        return self.row.kind

    def __repr__(self) -> str:
        # The token is the whole reason this dataclass exists; a default repr
        # would put it in every log line that touches one.
        return f"<ResolvedConnection(id={self.row.id}, kind={self.row.kind})>"


def to_read(row: SandboxConnection) -> SandboxConnectionRead:
    """What a client is told about a connection.

    Never the credential, and never a hint of it: `secret_id` is a reference the
    Builder can render as a name by asking the vault, which applies its own
    permission check on the way.
    """
    return SandboxConnectionRead(
        id=row.id,
        name=row.name,
        kind=row.kind,
        base_url=row.base_url,
        secret_id=row.secret_id,
        default_runtime=row.default_runtime,
        secure_access=row.secure_access,
        is_default=row.is_default,
        is_active=row.is_active,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class SandboxConnectionService:
    """Create, edit and resolve the places sandboxes run."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.secrets = OrganizationSecretService(db)

    async def list_connections(self, ctx: AuthContext) -> list[SandboxConnectionRead]:
        # The page that lists them is where somebody looks for one, so it is also
        # where the deployment's own sandbox is set up when it can be (#2070).
        await self.ensure_local_connection(ctx.organization_id)
        rows = await sandbox_connection_repo.list_for_organization(
            self.db, organization_id=ctx.organization_id
        )
        return [to_read(row) for row in rows]

    async def get(
        self, ctx: AuthContext, connection_id: UUID, *, for_update: bool = False
    ) -> SandboxConnection:
        row = await sandbox_connection_repo.get(
            self.db, connection_id, organization_id=ctx.organization_id, for_update=for_update
        )
        if row is None:
            raise NotFoundError(
                message="Sandbox connection not found",
                details={"connection_id": str(connection_id)},
            )
        return row

    async def create(
        self, ctx: AuthContext, data: SandboxConnectionCreate
    ) -> SandboxConnectionRead:
        """Register a place sandboxes run.

        Raises:
            AlreadyExistsError: If the organization already has one by that name.
            BadRequestError: If the connection could not be reached with what it
                was given. A connection that cannot answer is one every agent
                bound to it fails on, and the person who can fix it is the one
                filling in this form.
        """
        await self._refuse_duplicate_name(ctx, data.name)
        _provides.pop(ctx.organization_id, None)
        self._check_shape(
            kind=data.kind,
            base_url=data.base_url,
            default_runtime=data.default_runtime,
            secure_access=data.secure_access,
        )
        if data.secret_id is not None:
            await self.secrets.check_sendable(ctx, data.secret_id, data.base_url, field="base_url")

        await self._validate_credential_host(
            ctx, data.kind, data.base_url, data.secret_id, require_remote_key=True
        )
        first = not await sandbox_connection_repo.list_for_organization(
            self.db, organization_id=ctx.organization_id
        )
        row = await sandbox_connection_repo.create(
            self.db,
            organization_id=ctx.organization_id,
            name=data.name,
            kind=data.kind,
            base_url=data.base_url,
            secret_id=data.secret_id,
            default_runtime=data.default_runtime,
            secure_access=data.secure_access,
            # The first connection an organization registers is its default,
            # because the alternative is a form that succeeds and an agent that
            # then cannot find a workspace.
            is_default=data.is_default or first,
        )
        if row.is_default:
            await sandbox_connection_repo.clear_default(
                self.db, organization_id=ctx.organization_id, except_id=row.id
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
            action="sandbox_connection.created",
            target_type="sandbox_connection",
            target_id=str(row.id),
            details={"name": row.name, "kind": row.kind},
        )
        await notifications.security_event(entry, recipients=audience)
        return to_read(row)

    async def update(
        self, ctx: AuthContext, connection_id: UUID, data: SandboxConnectionUpdate
    ) -> SandboxConnectionRead:
        row = await self.get(ctx, connection_id, for_update=True)
        if await project_repo.active_moves_for_connection(
            self.db, connection_id=connection_id, organization_id=ctx.organization_id
        ):
            raise BadRequestError(
                message="This sandbox is involved in a project transfer. Wait for it to finish.",
                details={"connection_id": str(connection_id)},
            )
        changes = writable(data, over=SandboxConnection)
        kind = changes.get("kind", row.kind)
        if kind != row.kind and "boxd" in {kind, row.kind}:
            await self._refuse_switching_with_sandboxes(row)

        if "name" in changes and changes["name"] != row.name:
            await self._refuse_duplicate_name(ctx, changes["name"])
        self._check_shape(
            kind=changes.get("kind", row.kind),
            base_url=changes.get("base_url", row.base_url),
            default_runtime=changes.get("default_runtime", row.default_runtime),
            secure_access=changes.get("secure_access", row.secure_access),
        )
        secret_id = changes.get("secret_id", row.secret_id)
        if secret_id is not None and ("secret_id" in changes or "base_url" in changes):
            await self.secrets.check_sendable(
                ctx, secret_id, changes.get("base_url", row.base_url), field="base_url"
            )

        await self._validate_credential_host(
            ctx,
            changes.get("kind", row.kind),
            changes.get("base_url", row.base_url),
            changes.get("secret_id", row.secret_id),
        )
        promoting = changes.get("is_default") is True
        row = await sandbox_connection_repo.update_connection(
            self.db, connection=row, update_data=changes
        )
        _provides.pop(ctx.organization_id, None)
        if promoting:
            await sandbox_connection_repo.clear_default(
                self.db, organization_id=ctx.organization_id, except_id=row.id
            )
        return to_read(row)

    async def delete(
        self, ctx: AuthContext, connection_id: UUID, *, forget_pending_destroys: bool = False
    ) -> None:
        """Remove a connection.

        The workspaces keyed to it are left alone: their rows record what an
        agent did and where, and deleting a host is not a statement about that
        history. A published agent naming it starts failing with a message that
        says the connection is gone, which is the truth.

        Refused while a project is pinned to it. A project's files live in its
        container on this host, and a pin cleared to "the organization's
        default" would open an empty workspace elsewhere and strand them.

        Refused too while sandboxes on it are still to be destroyed, unless
        `forget_pending_destroys` says somebody removed them on the provider by
        hand (#2250). A credential deleted or revoked leaves those tombstones
        nothing to retry with, and before this nothing could ever clear them, so
        the connection could never be deleted. How many were forgotten goes in
        the audit entry.
        """
        row = await self.get(ctx, connection_id, for_update=True)
        if await project_repo.active_moves_for_connection(
            self.db, connection_id=connection_id, organization_id=ctx.organization_id
        ):
            raise BadRequestError(
                message="This sandbox is involved in a project transfer. Wait for it to finish.",
                details={"connection_id": str(connection_id)},
            )
        projects = await project_repo.names_on_connection(
            self.db, organization_id=ctx.organization_id, connection_id=row.id
        )
        if projects:
            raise BadRequestError(
                message=(
                    "Projects keep their files on this connection. Delete those "
                    "projects first, or keep the connection."
                ),
                details={"projects": projects},
            )
        forgotten = 0
        if forget_pending_destroys:
            forgotten = await pending_destroy_repo.remove_on_connection(
                self.db, connection_id=row.id
            )
        pending = await pending_destroy_repo.count_on_connection(self.db, connection_id=row.id)
        if pending:
            raise self._sandboxes_pending(pending)
        try:
            async with self.db.begin_nested():
                await sandbox_connection_repo.delete(self.db, connection=row)
            _provides.pop(ctx.organization_id, None)
        except IntegrityError:
            # A conversation deleted meanwhile wrote a tombstone the count above
            # could not see; the foreign key refuses to take it with the
            # connection, as it is the only record of that sandbox.
            count = await pending_destroy_repo.count_on_connection(self.db, connection_id=row.id)
            raise self._sandboxes_pending(count) from None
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
            action="sandbox_connection.deleted",
            target_type="sandbox_connection",
            target_id=str(connection_id),
            details={"name": row.name, "forgotten_pending_destroys": forgotten},
        )
        await notifications.security_event(entry, recipients=audience)

    async def _refuse_switching_with_sandboxes(self, row: SandboxConnection) -> None:
        """Refuse moving a connection to or from boxd once it has opened sandboxes.

        A workspace records the connection and the provider's own id for its
        sandbox, not which provider that was. A boxd workspace attaches by the
        machine id it recorded and keeps that id after a loss, so an id from
        another provider would fail on every turn, and a purge would send one
        provider's id to the other and leave the sandbox standing. A new
        connection starts clean.
        """
        workspaces = await agent_workspace_repo.count_on_connection(self.db, connection_id=row.id)
        pending = await pending_destroy_repo.count_on_connection(self.db, connection_id=row.id)
        if workspaces or pending:
            raise refused_field(
                "kind",
                "This connection already has sandboxes. Add a new connection for the "
                "other kind instead.",
                workspaces=workspaces,
                pending_destroys=pending,
            )

    @staticmethod
    def _sandboxes_pending(pending: int) -> BadRequestError:
        # The tombstones are the only record of sandboxes still standing on the
        # provider - a Daytona one billed until somebody deletes it (#2209).
        return BadRequestError(
            message=(
                f"{pending} sandboxes on this connection are still waiting to be "
                "removed from the provider. Switch the connection off and keep it "
                "until they are gone, or delete them on the provider and confirm "
                "that you did."
            ),
            details={"pending_destroys": pending},
        )

    @staticmethod
    def runtime_catalog() -> list[SandboxRuntimeOption]:
        """What this deployment ships, from `app/core/catalog/sandbox_runtimes.json`.

        The same file the compose files' `SANDBOXD_RUNTIMES` is generated from, so
        the form offers what a `sandboxd` started by this project was actually
        given. It used to read the library's `BUILTIN_RUNTIMES` instead, which
        offered fifteen aliases of which a host allowed three - and the reason it
        no longer does is that changing what this product ships should not be a
        release of a dependency.

        This is not the same question as `policy`. A service can be started with a
        narrower allowlist - or a wider one, by a deployment that generated its own -
        so what it *permits* is only knowable by asking it. What this answers is the
        earlier and cheaper question, so the form has a populated select before
        anybody has typed an address or picked a key.
        """
        return [
            SandboxRuntimeOption(
                alias=runtime.alias,
                description=runtime.description,
                # A ready-made image names `image`; a built one names the base its
                # build starts from. Both are worth showing - "python:3.12-slim"
                # tells somebody more about the runtime than its alias does.
                image=runtime.image or runtime.base_image,
                builds=runtime.image is None,
            )
            for runtime in CATALOG
        ]

    async def can_provide(self, organization_id: UUID) -> bool:
        """Whether a container workspace would publish in this organization.

        It would when the organization has a default sandbox connection, or when
        this deployment runs a sandbox service that the first publish sets one up
        on (`ensure_local_connection`). Nothing is set up here - a listing must
        not register a connection. The answer is kept per organization, a yes
        for a minute and a no for ten seconds, and forgotten when a connection
        is registered, edited or removed. A service that should answer and does
        not within two seconds is logged as a warning, and answered no.
        """
        now = time.monotonic()
        kept = _provides.get(organization_id)
        if kept is not None and now < kept[0]:
            return kept[1]
        answer = await self._provides(organization_id)
        _provides[organization_id] = (
            now + (_PROVIDES_SECONDS if answer else _REFUSES_SECONDS),
            answer,
        )
        return answer

    async def _provides(self, organization_id: UUID) -> bool:
        if await sandbox_connection_repo.get_default(self.db, organization_id=organization_id):
            return True
        if not settings.SANDBOXD_TOKEN:
            return False
        if await member_repo.first_owner_id(self.db, organization_id=organization_id) is None:
            return False
        answering = None
        with anyio.move_on_after(_PROBE_SECONDS):
            answering = await self._first_answering()
        if answering is None:
            logger.warning(
                "sandbox_service_not_answering", extra={"organization_id": str(organization_id)}
            )
            return False
        return True

    async def ensure_local_connection(self, organization_id: UUID) -> SandboxConnection | None:
        """The organization's default sandbox, set up on its own when this deployment runs one.

        A deployment whose compose stack started `sandboxd` beside the API, with
        the token `make sandbox-token` generated, has everything a connection
        needs - so nobody is asked to register it, find the token and paste it
        before an agent can keep files (#2070). Done as the organization's owner,
        whose vault the token goes into, and recorded like any connection.

        `None` - and nothing set up - when the organization has no default and
        this deployment has no sandbox service to offer, or setting one up fails:
        an agent that needs one is then refused with the sentence that says how
        to register one, as before.
        """
        existing = await sandbox_connection_repo.get_default(
            self.db, organization_id=organization_id
        )
        if existing is not None or not settings.SANDBOXD_TOKEN:
            return existing
        url = await self._first_answering()
        owner_id = await member_repo.first_owner_id(self.db, organization_id=organization_id)
        if url is None or owner_id is None:
            return None
        owner = PrincipalService(self.db).for_provisioning_owner(
            organization_id=organization_id, owner_id=owner_id
        )
        try:
            credential = await self.store_local_credential(owner)
            await self.create(
                owner,
                SandboxConnectionCreate(
                    name=LOCAL_CONNECTION_NAME,
                    kind="docker",
                    base_url=url,
                    secret_id=credential.secret_id,
                    is_default=True,
                ),
            )
        except AppException:
            # A second request setting it up at the same moment took the name; the
            # row it made is the one to use. Anything else is logged and answered
            # as "none", which refuses the agent with its usual sentence.
            logger.warning("Could not set up this deployment's sandbox", exc_info=True)
        return await sandbox_connection_repo.get_default(self.db, organization_id=organization_id)

    async def local_service(self, ctx: AuthContext) -> SandboxLocalServiceRead:
        """Whether a sandbox service is already running where this stack puts one.

        Asked rather than configured. There is no setting naming the address - it
        is a row, because a deployment can hold several hosts - so the only honest
        way to offer a prefill is to try the address this project's own compose
        file gives the service and report what answered.

        `/healthz` is what is probed, and it is unauthenticated on purpose: this
        answers "is something there", not "may you use it". Whether the credential
        works is a separate question with a separate answer, which is what
        `probe_policy` is for.
        """
        url = await self._first_answering()
        registered = None
        if url is not None:
            rows = await sandbox_connection_repo.list_for_organization(
                self.db, organization_id=ctx.organization_id
            )
            match = next((row for row in rows if (row.base_url or "").rstrip("/") == url), None)
            registered = None if match is None else match.id
        return SandboxLocalServiceRead(
            url=url,
            token_available=bool(settings.SANDBOXD_TOKEN),
            registered_connection_id=registered,
        )

    @staticmethod
    async def _first_answering() -> str | None:
        """The first of `LOCAL_SERVICE_URLS` that answers, or `None`.

        A short timeout and no retry. Nothing depends on this answer - a form
        prefills or it does not - and an operator waiting on a dialog should not
        pay for two attempts at an address that is simply not there.
        """
        import httpx

        async with httpx.AsyncClient(timeout=1.5) as client:
            for url in LOCAL_SERVICE_URLS:
                try:
                    response = await client.get(f"{url}/healthz")
                except Exception as exc:
                    # Expected on every address that is not there, which is most of
                    # them - debug rather than a warning, or a deployment running no
                    # sandbox service logs one every time somebody opens the form.
                    logger.debug("sandbox_probe_no_answer", extra={"url": url, "error": str(exc)})
                    continue
                if response.status_code == 200:
                    return url
        return None

    async def store_local_credential(self, ctx: AuthContext) -> SandboxLocalCredentialRead:
        """Put this deployment's own service token in the vault, and name it.

        The awkwardness this removes: the token is generated by `make
        sandbox-token` into `backend/.env`, handed to the service through
        `env_file`, and then an operator is asked to paste it into a form - a value
        they have to go and find, for a service this same deployment started. It is
        already here; this stores it where a connection can name it.

        An existing entry is *rotated* rather than reused. `.env` can have been
        regenerated since, and a reused entry holding the older token produces a
        connection that resolves and then 401s on every session - which is the
        failure this exists to avoid, arrived at from the other direction.

        Raises:
            BadRequestError: If this deployment's environment carries no token, in
                which case there is nothing to store and the operator does have to
                paste one.
        """
        token = settings.SANDBOXD_TOKEN
        if not token:
            raise BadRequestError(
                message=(
                    "This deployment carries no sandbox service token. Run "
                    "`make sandbox-token`, restart the stack, or paste the token "
                    "the service was started with."
                ),
                details={"setting": "SANDBOXD_TOKEN"},
            )
        value = ApiKeySecret(api_key=SecretStr(token))
        existing = await organization_secret_repo.get_by_name(
            self.db, organization_id=ctx.organization_id, name=LOCAL_TOKEN_SECRET_NAME
        )
        if existing is not None:
            secret = await self.secrets.update(
                ctx,
                existing.id,
                value=value,
                endpoints=list(LOCAL_SERVICE_URLS),
                _deployment_managed=True,
            )
        else:
            secret = await self.secrets.create(
                ctx,
                name=LOCAL_TOKEN_SECRET_NAME,
                value=value,
                purpose="sandboxd",
                _deployment_managed=True,
                description="Generated by `make sandbox-token` and read from this deployment's own environment.",
                endpoints=list(LOCAL_SERVICE_URLS),
            )
        return SandboxLocalCredentialRead(secret_id=secret.id, name=secret.name, hint=secret.hint)

    async def probe_policy(self, ctx: AuthContext, data: SandboxProbeRequest) -> SandboxPolicyRead:
        """What a service allows, asked before a connection exists to name it.

        The same read as `policy`, one step earlier. It is what makes `Default
        runtime` a list of aliases the service will actually accept rather than a
        free-text field where a typo is stored happily and refused at the first
        tool call - and it is the answer to "does this address and this key work",
        which is otherwise learned by saving and waiting for somebody's
        conversation to fail.

        Raises:
            BadRequestError: If the address does not answer, the credential is
                missing, is not an API key, or is refused.
        """
        self._check_shape(
            kind=data.kind,
            base_url=data.base_url,
            default_runtime=data.default_runtime,
            secure_access=data.secure_access,
        )
        token = await self._probe_token(ctx, data)
        if data.kind == "opensandbox":
            from pydantic_ai.workspaces import WorkspaceError

            from app.agents.capabilities.sandbox._opensandbox import OpenSandboxWorkspace

            assert data.default_runtime is not None
            workspace = OpenSandboxWorkspace(
                server_url=data.base_url,
                api_key=SecretStr(token),
                image=data.default_runtime,
                secure_access=data.secure_access,
            )
            try:
                await workspace.probe()
            except WorkspaceError as exc:
                raise refused_field("base_url", str(exc)) from None
            return SandboxPolicyRead(kind="opensandbox", default_runtime=data.default_runtime)
        payload = await self._get_json(
            base_url=data.base_url,
            token=token,
            path="/policy",
            field="base_url",
            not_found="No sandbox service answers at this address - check the address and the port",
            context={},
        )
        return SandboxPolicyRead.model_validate({**payload, "kind": "docker"})

    async def _probe_token(self, ctx: AuthContext, data: SandboxProbeRequest) -> str:
        """What to authenticate a probe with, which is not always a vault key.

        **This deployment's own token, for this deployment's own service, and for
        nothing else.** Adding the service `make dev` starts is the commonest path
        through this dialog and it names no key at all - `storeCredential` runs at
        submission - so there was no way to check the address or read its runtime
        allowlist before saving, and an outdated local service was registered with
        a default runtime its first tool call refuses.

        The address is compared against `LOCAL_SERVICE_URLS` rather than against
        whatever `local_service` last answered, because a probe must not be a way
        to make this process send `SANDBOXD_TOKEN` - root-equivalent on a sandbox
        host - to an address somebody typed. Two fixed addresses out of this
        project's own compose file are not that.

        Raises:
            BadRequestError: If there is no key and no token that may be used for
                this address, or if the key named is not an API key.
        """
        if data.secret_id is None:
            local = data.base_url.rstrip("/") in LOCAL_SERVICE_URLS
            if data.kind == "docker" and local and settings.SANDBOXD_TOKEN:
                return settings.SANDBOXD_TOKEN
            raise refused_field(
                "secret_id", "Pick the key this service was started with before testing it"
            )
        await self._validate_credential_host(ctx, data.kind, data.base_url, data.secret_id)
        await self.secrets.check_sendable(ctx, data.secret_id, data.base_url, field="base_url")
        secret = await self.secrets.open_for_address(ctx, data.secret_id, data.base_url)
        if not isinstance(secret, ApiKeySecret):
            raise BadRequestError(
                message="That credential is not an API key, so it cannot authenticate a service",
                details={"secret_id": str(data.secret_id)},
            )
        return secret.api_key.get_secret_value()

    async def _refuse_duplicate_name(self, ctx: AuthContext, name: str) -> None:
        existing = await sandbox_connection_repo.get_by_name(
            self.db, organization_id=ctx.organization_id, name=name
        )
        if existing is not None:
            raise AlreadyExistsError(
                message="A sandbox connection by that name already exists",
                details={"name": name},
            )

    @staticmethod
    def _check_shape(
        *,
        kind: str,
        base_url: str | None,
        default_runtime: str | None = None,
        secure_access: bool = False,
    ) -> None:
        """Refuse a connection whose shape cannot work, while a form is open.

        Both of these otherwise surface on an agent's first tool call, where the
        reader is a user in a conversation rather than the operator who filled
        this in.
        """
        if kind not in CONNECTION_KINDS:
            raise BadRequestError(
                message=f"Unknown sandbox kind: {kind}",
                details={"kind": kind, "expected": list(CONNECTION_KINDS)},
            )
        if kind in {"docker", "opensandbox"} and not base_url:
            raise refused_field(
                "base_url",
                "A container connection needs the address its sandbox service answers on",
            )

        if secure_access and kind != "opensandbox":
            raise refused_field(
                "secure_access", "Secure Access is supported only by OpenSandbox connections"
            )
        if kind == "opensandbox":
            if (
                not default_runtime
                or not default_runtime.strip()
                or any(character.isspace() for character in default_runtime)
                or "://" in default_runtime
            ):
                raise refused_field(
                    "default_runtime",
                    "An OpenSandbox connection needs a container image reference without spaces or a URL scheme",
                )
        elif default_runtime is not None and len(default_runtime) > 64:
            raise refused_field(
                "default_runtime",
                "This provider's runtime or template name is limited to 64 characters",
            )

    async def resolve(
        self,
        ctx: AuthContext,
        connection_id: UUID | None,
        *,
        ensure_default: bool = True,
    ) -> ResolvedConnection:
        """The connection an agent should use, with its credential unsealed.

        Args:
            connection_id: What the spec named, or `None` to take the
                organization's default.

        Raises:
            BadRequestError: If there is nothing to resolve to, the connection is
                switched off, or its credential is gone. All three are states a
                deployment can arrive at *after* an agent was published - a key
                rotated away, a host retired - so each says which, rather than
                failing as one generic error inside somebody's conversation.
        """
        row = await self._row_for(ctx, connection_id, ensure_default=ensure_default)
        if not row.is_active:
            raise BadRequestError(
                message=(
                    f"The sandbox connection '{row.name}' is switched off, so this "
                    "agent has nowhere to keep files."
                ),
                details={"connection_id": str(row.id)},
            )
        return await self._unsealed(ctx, row)

    async def assert_workspace_kind(
        self, *, organization_id: UUID, connection_id: UUID, expected_kind: str
    ) -> None:
        """Refuse a retained first open resolved before a concurrent provider change.

        The caller has inserted its workspace row: its foreign-key KEY SHARE lock
        now excludes the updater's FOR UPDATE lock until this transaction commits.
        A provider change that won before that insert must be detected using a scalar
        read, not an ORM refresh which would mutate the resolved provider in place.
        """
        kind = await sandbox_connection_repo.workspace_kind(
            self.db, connection_id, organization_id=organization_id
        )
        if kind != expected_kind:
            raise ConcurrentChangeError(
                message="The sandbox connection changed while this workspace was opening. Try again.",
                details={"connection_id": str(connection_id)},
            )

    async def resolve_for_teardown(
        self, ctx: AuthContext, connection_id: UUID
    ) -> ResolvedConnection:
        """A connection to destroy a sandbox on, whether or not it is switched off.

        Switching a connection off stops new work reaching it. It does not make
        the sandboxes already there stop existing - a Daytona one is still billed
        - so removing them must not be refused for the reason `resolve` refuses a
        run (#2209).

        Raises:
            BadRequestError: If the connection is gone, or its credential is gone
                or is not an API key.
        """
        return await self._unsealed(ctx, await self._named(ctx, connection_id))

    async def _validate_credential_host(
        self,
        ctx: AuthContext,
        kind: str,
        base_url: str | None,
        secret_id: UUID | None,
        *,
        require_remote_key: bool = False,
    ) -> None:
        """The automatic deployment credential may reach only its known local service."""
        if kind == "docker" and (base_url or "").rstrip("/") in LOCAL_SERVICE_URLS:
            return
        if secret_id is None:
            if require_remote_key and kind == "docker":
                raise refused_field("secret_id", "Select this remote host's Vault credential")
            return
        automatic = await organization_secret_repo.get_by_name(
            self.db, organization_id=ctx.organization_id, name=LOCAL_TOKEN_SECRET_NAME
        )
        if automatic is not None and automatic.id == secret_id:
            raise refused_field(
                "secret_id",
                "The deployment's automatic sandbox credential cannot be sent to a remote host. "
                "Create or select that host's separate Vault credential.",
            )

    async def _unsealed(self, ctx: AuthContext, row: SandboxConnection) -> ResolvedConnection:
        """The connection with its credential out of the vault."""
        if row.secret_id is None:
            raise BadRequestError(
                message=(
                    f"The sandbox connection '{row.name}' has no credential. Its key "
                    "was removed from the vault; re-attach one."
                ),
                details={"connection_id": str(row.id)},
            )

        await self._validate_credential_host(ctx, row.kind, row.base_url, row.secret_id)
        if row.base_url is None:
            secret = (await self.secrets.resolve_for_bindings(ctx, [row.secret_id])).get(
                row.secret_id
            )
        else:
            secret = await self.secrets.open_for_address(ctx, row.secret_id, row.base_url)
        if not isinstance(secret, ApiKeySecret):
            raise BadRequestError(
                message=(
                    f"The credential for '{row.name}' is not an API key, so it cannot "
                    "authenticate a sandbox service."
                ),
                details={"connection_id": str(row.id)},
            )
        return ResolvedConnection(row=row, token=secret.api_key.get_secret_value())

    async def _row_for(
        self,
        ctx: AuthContext,
        connection_id: UUID | None,
        *,
        ensure_default: bool = True,
    ) -> SandboxConnection:
        if connection_id is not None:
            return await self._named(ctx, connection_id)
        row = await sandbox_connection_repo.get_default(
            self.db, organization_id=ctx.organization_id
        )
        if row is None and ensure_default:
            row = await self.ensure_local_connection(ctx.organization_id)
        if row is None:
            raise BadRequestError(
                message=(
                    "This organization has no sandbox connection, so an agent cannot be "
                    "given a container-backed workspace. Register one, or use the "
                    "'state' workspace, which needs nothing."
                ),
                details={"connection_id": None},
            )
        return row

    async def _named(self, ctx: AuthContext, connection_id: UUID) -> SandboxConnection:
        row = await sandbox_connection_repo.get(
            self.db, connection_id, organization_id=ctx.organization_id
        )
        if row is None:
            raise BadRequestError(
                message=(
                    "The sandbox connection this agent names no longer exists. Pick "
                    "another in the Builder, or republish against the default."
                ),
                details={"connection_id": str(connection_id)},
            )
        return row

    async def policy(self, ctx: AuthContext, connection_id: UUID) -> SandboxPolicyRead:
        """What the service allows, read from the service itself.

        Proxied rather than stored. The runtime allowlist and the ceilings behind
        each alias are `sandboxd`'s own configuration, read from its environment
        where it starts - so a copy here would be a second answer that disagrees
        the first time somebody restarts it with a different limit. The Builder
        needs the live one anyway: an alias this returns is an alias the service
        will accept, which is the point of asking.

        Raises:
            BadRequestError: If the service cannot be reached or refuses the
                token. Distinguished from an empty allowlist on purpose - "no
                runtimes" and "wrong credential" are different problems and only
                one of them is fixed in this form.
        """
        resolved = await self.resolve(ctx, connection_id)
        if resolved.kind != "docker":
            # Daytona publishes no policy of its own; what it allows is an
            # account setting on their side.
            return SandboxPolicyRead(kind=resolved.kind)

        payload = await self._read(resolved, "/policy", connection_id)
        return SandboxPolicyRead.model_validate({**payload, "kind": resolved.kind})

    async def supports_project_filesystem(self, resolved: ResolvedConnection) -> bool:
        """Read the host's mount contract; legacy hosts explicitly lack it."""
        if resolved.kind != "docker":
            return False
        payload = await self._read(resolved, "/policy", resolved.row.id)
        policy = SandboxPolicyRead.model_validate({**payload, "kind": resolved.kind})
        return policy.filesystem_mounts and policy.filesystem_mount_path == "/project"

    async def project_filesystem_status(
        self, resolved: ResolvedConnection
    ) -> ProjectExecutionStatus:
        """Inspect mount configuration and optional verified gateway transport without provisioning.

        Published 0.3.0 hosts predate the diagnostic endpoint. Their existing
        public-root mount contract remains usable, explicitly unverified here.
        Responses contain no operator configuration or provider error details.
        """
        if resolved.kind != "docker":
            return "docker_required"
        payload = await self._read(resolved, "/policy", resolved.row.id)
        policy = SandboxPolicyRead.model_validate({**payload, "kind": resolved.kind})
        if not policy.filesystem_mounts or policy.filesystem_mount_path != "/project":
            return "mounts_disabled"
        if not policy.filesystem_readiness:
            return "transport_unchecked"
        readiness = SandboxFilesystemReadiness.model_validate(
            await self._read(resolved, "/filesystem-readiness", resolved.row.id)
        )
        return (
            "ready"
            if readiness.configured and readiness.gateway_transport_ready
            else "gateway_unavailable"
        )

    async def sessions(
        self, ctx: AuthContext, connection_id: UUID, *, usage: bool = False
    ) -> SandboxSessionList:
        """The sandboxes open on this connection, filtered to this organization.

        The filter is the whole reason this is not a straight proxy. One
        `sandboxd` serves every organization that registered a connection at its
        address, and `GET /sessions` answers with all of them - so forwarding the
        response would show one tenant another tenant's containers, their runtimes
        and their idle times. Sessions are matched on the `tenant` label this
        platform sets to the organization id when it opens one.

        Attribution comes from `agent_workspaces` rather than by decoding the
        session id. The id encodes the scope key, and parsing it back would make
        that format a schema - the first change to it would mislabel every row.
        The row already carries the agent and the conversation, so it is joined.

        The two host-wide counts are taken from the unfiltered list before the
        filter narrows it, so `limit` and `open_limit` gain the numerators
        `tenant_limit` already has - the answer to "why was I refused a session
        while under my own ceiling". Each divides against what its ceiling bounds:
        `open_limit` (`SANDBOXD_MAX_OPEN_SESSIONS`) caps every session that
        exists, resident or hibernated, so `host_open_count` is the whole list;
        `limit` (`SANDBOXD_MAX_SESSIONS`) caps only the resident ones, which the
        service marks `state == "running"` - a hibernated session frees its slot
        and is never resident, and a crashed session keeps its resident slot until
        it is reaped, so `state` rather than `alive` is what the resident ceiling
        actually bounds. No extra daemon call: the unfiltered list is already here.

        Args:
            usage: Also sample memory and CPU. Off by default because the service
                pays a daemon round trip per sandbox for it.

        Raises:
            BadRequestError: If the service cannot be reached or refuses the
                credential.
        """
        resolved = await self.resolve(ctx, connection_id)
        if resolved.kind != "docker":
            # Daytona holds no sessions of ours to enumerate; what runs there is
            # visible in their own dashboard, on the account being billed.
            return SandboxSessionList.model_validate({"kind": resolved.kind})

        payload = await self._read(
            resolved, f"/sessions?usage={'true' if usage else 'false'}", connection_id
        )
        tenant = str(ctx.organization_id)
        all_sessions = payload.get("sessions", [])
        mine = [session for session in all_sessions if session.get("tenant") == tenant]
        return SandboxSessionList.model_validate(
            {
                **payload,
                "kind": resolved.kind,
                "sessions": await self._attributed(ctx, mine),
                "host_open_count": len(all_sessions),
                "host_session_count": sum(
                    1 for session in all_sessions if session.get("state") == "running"
                ),
            }
        )

    async def operations(
        self,
        ctx: AuthContext,
        *,
        session_key: str | None = None,
        op: str | None = None,
        failed_only: bool = False,
        query: str | None = None,
        skip: int = 0,
        limit: int = 50,
    ) -> SandboxOperationList:
        """This organization's record of what agents did in their sandboxes.

        Read from our own table rather than the service's buffer, which is 200
        entries in that process's memory and gone on restart - so this answers a
        week later, after a `sandboxd` restart, which the buffer never could
        (#1061). The filters narrow the query; the total makes the pager honest.

        **A turn's operations appear when the turn commits.** They are written into
        the run's own session rather than a connection per tool call, so the log
        moves a turn at a time rather than a call at a time. The service's `events`
        endpoint is still the live tail of a session in flight; this is the record.

        No permission beyond membership: the rows carry paths and operations and
        never a file's contents or a command's output, which is the same line the
        service draws and the reason the log is an audit rather than a way to read
        somebody's work.
        """
        items, total = await sandbox_operation_repo.list_for_session(
            self.db,
            organization_id=ctx.organization_id,
            session_key=session_key,
            op=op,
            failed_only=failed_only,
            query=query,
            skip=skip,
            limit=limit,
        )
        # The agent's name, resolved here rather than joined: the read is one page
        # and an agent deleted since must still leave its operations readable, which
        # a join would either drop or complicate.
        names = await agent_repo.get_many(
            self.db,
            [row.agent_id for row in items if row.agent_id is not None],
            organization_id=ctx.organization_id,
        )
        return SandboxOperationList(
            items=[
                SandboxOperationRead(
                    id=row.id,
                    at=row.created_at,
                    op=row.op,
                    target=row.target,
                    ok=row.ok,
                    detail=row.detail,
                    duration_ms=row.duration_ms,
                    session_key=row.session_key,
                    agent_id=row.agent_id,
                    agent_name=(
                        None
                        if row.agent_id is None
                        else getattr(names.get(row.agent_id), "name", None)
                    ),
                    run_id=row.run_id,
                )
                for row in items
            ],
            total=total,
            operations=await sandbox_operation_repo.operations_seen(
                self.db, organization_id=ctx.organization_id
            ),
        )

    async def session_events(
        self, ctx: AuthContext, connection_id: UUID, session_id: str, *, after: int = 0
    ) -> SandboxEventList:
        """What has been done to one sandbox, newest entries last.

        The session's tenant is checked against the caller's organization before
        the log is fetched. A session id is guessable in principle - it is derived
        from ids somebody may hold - and this log names every path an agent read
        and every command it ran, which is a description of another tenant's work
        even though it deliberately carries no file contents or command output.

        `after` is the sequence number a watcher already has, so polling does not
        re-read the whole log.
        """
        resolved = await self.resolve(ctx, connection_id)
        if resolved.kind != "docker":
            return SandboxEventList()

        described = await self._read(resolved, f"/sessions/{session_id}", connection_id)
        if described.get("tenant") != str(ctx.organization_id):
            # "Not found", not "forbidden": a probeable id is how somebody maps
            # which sessions exist in the organizations they are not in.
            raise NotFoundError(
                message="Sandbox session not found",
                details={"session_id": session_id},
            )
        return SandboxEventList.model_validate(
            await self._read(
                resolved, f"/sessions/{session_id}/events?after={after}", connection_id
            )
        )

    async def session_usage(
        self, ctx: AuthContext, connection_id: UUID, session_id: str
    ) -> SandboxSessionUsage:
        """Resident memory and CPU for one sandbox.

        One session rather than the listing, because the service samples each
        sandbox individually: asking for all of them to find one costs a round
        trip per sandbox the organization has open. This is what a per-turn usage
        report can afford and a listing cannot.

        The tenant is checked, as it is for the activity log - what a sandbox is
        using is a fact about somebody's work.
        """
        resolved = await self.resolve(ctx, connection_id)
        if resolved.kind != "docker":
            return SandboxSessionUsage()

        described = await self._read(resolved, f"/sessions/{session_id}?usage=true", connection_id)
        if described.get("tenant") != str(ctx.organization_id):
            raise NotFoundError(
                message="Sandbox session not found", details={"session_id": session_id}
            )
        return SandboxSessionUsage.model_validate(described.get("usage") or {})

    async def _attributed(
        self, ctx: AuthContext, sessions: list[dict[str, Any]]
    ) -> list[SandboxSessionRead]:
        """Name the agent and conversation behind each session, where we know it.

        A `run`-scoped session has no row by design - it is deleted the moment
        the run ends - so an unmatched session is normal rather than missing, and
        it keeps its id and nothing else.

        This is also where the daemon's mapping becomes a row a client may see:
        the sessions it answers with carry a `tenant`, and building the model
        drops it rather than every caller having to remember to.
        """
        if not sessions:
            return []
        rows = await agent_workspace_repo.list_for_organization(
            self.db, organization_id=ctx.organization_id
        )
        by_session = {row.session_id: row for row in rows if row.session_id}
        # Whose thread each one is. One query for the page, the same one the
        # workspace listing asks, and for the same reason: the chat page lists its
        # owner's conversations, so a link offered to anybody else lands on an
        # empty sidebar dressed as the conversation - and this listing is
        # organization-wide, so that is most of it.
        threads = [row.conversation_id for row in by_session.values() if row.conversation_id]
        owners = (
            await conversation_repo.titles_for(
                self.db, threads, organization_id=ctx.organization_id
            )
            if threads
            else {}
        )
        attributed: list[SandboxSessionRead] = []
        for session in sessions:
            row = by_session.get(session.get("session_id"))
            named = (
                session
                if row is None
                else {
                    **session,
                    "agent_id": row.agent_id,
                    "conversation_id": row.conversation_id,
                    "conversation_is_callers": (
                        row.conversation_id is not None
                        and (owner := owners.get(row.conversation_id)) is not None
                        and owner.user_id is not None
                        and owner.user_id == ctx.user_id
                    ),
                    "scope": row.scope,
                }
            )
            attributed.append(SandboxSessionRead.model_validate(named))
        return attributed

    async def _read(
        self, resolved: ResolvedConnection, path: str, connection_id: UUID
    ) -> dict[str, Any]:
        """One authenticated GET against a connection's service.

        Shared by every read here so the three failures a browser has to be able
        to tell apart - unreachable, wrong credential, and anything else - are
        described the same way once rather than three times differently.

        `dict[str, Any]` on purpose, and the only one left in this module: this
        is `sandboxd`'s answer, not ours, and a model here would be a second
        declaration of its API that disagrees the first time it grows a field.
        Every caller validates it into the schema *this* service publishes, which
        is where the contract actually is (#562).
        """
        return await self._get_json(
            base_url=resolved.row.base_url,
            token=resolved.token,
            path=path,
            field=None,
            not_found="Sandbox session not found",
            context={"connection_id": str(connection_id)},
        )

    @staticmethod
    async def _get_json(
        *,
        base_url: str | None,
        token: str,
        path: str,
        field: str | None,
        not_found: str,
        context: dict[str, str],
    ) -> dict[str, Any]:
        """One authenticated GET against a sandbox service.

        Takes an address and a token rather than a connection, because the same
        three failures have to be described the same way for an address nobody has
        saved yet - a form testing one before it exists is exactly when a clear
        answer is worth most.

        Args:
            field: The input to blame, for the caller that has a form open -
                every one of these failures is something the address it was given
                explains. `None` for a read against a saved connection, where the
                reader is looking at a session rather than at a field.
            not_found: What a 404 means to this caller, which is the one failure
                the two do not share: a session that has ended, against a service
                with no such endpoint. Marking a form's address with the first
                would tell an operator their port is wrong about a session they
                never asked for.
            context: What else the refusal is about. The address is not withheld
                from it - the sentence carries it and `field_details` copies the
                sentence - because a `user:pass@` one is refused at the schema
                (`SandboxConnectionCreate`), which is what keeps agenticos#342
                shut here.
        """
        import httpx

        def refusal(message: str) -> dict[str, Any]:
            return context if field is None else field_details(field, message, **context)

        base = (base_url or "").rstrip("/")
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(f"{base}{path}", headers={"X-Sandbox-Token": token})
        except Exception as exc:
            unanswered = f"The sandbox service at {base} did not answer"
            raise BadRequestError(message=unanswered, details=refusal(unanswered)) from exc

        if response.status_code == 401:
            refused = "The sandbox service refused this connection's credential"
            raise BadRequestError(message=refused, details=refusal(refused))
        if response.status_code == 404:
            raise NotFoundError(message=not_found, details=refusal(not_found))
        if response.status_code != 200:
            answered = f"The sandbox service answered {response.status_code}"
            raise BadRequestError(message=answered, details=refusal(answered))
        # Inside a guard, because a 200 is not a promise of JSON. The commonest
        # way to reach this is an address pointing at the wrong port: plenty of
        # things answer 200 with HTML, and an uncaught `JSONDecodeError` would
        # hand the operator the one answer this function exists to avoid - a 500
        # in place of a sentence naming what to fix.
        try:
            payload: dict[str, Any] = response.json()
        except ValueError as exc:
            not_json = (
                f"The service at {base} answered, but not with JSON. Check the "
                "address and the port - this is what a web server rather than a "
                "sandbox service looks like."
            )
            raise BadRequestError(message=not_json, details=refusal(not_json)) from exc
        return payload
