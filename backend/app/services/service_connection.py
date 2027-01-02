"""Register, edit and look up service connections.

Who may do what follows who owns the row. An organization's rows are its
operators' - `connections:manage`, the permission the vault and the MCP
connections carry. The deployment's own rows (no organization) are the app
administrator's: every organization may *name* one, and an app-scoped collection
may name nothing else, but only the person running the deployment may say where
the deployment's Ollama or OCR server is.

What a row is for is checked when it is written, not when it is used. An
`embedding` connection names a provider from the embedding catalog that is reached
through a connection - `ollama`, whose catalog says which models it serves and at
what width, or `openai_compatible`, which serves any; an `ocr` one names the one
parser that sends pages out; a `document_parser` one names `docling`, `openai_vision`
(with the model it serves) or `markdown_http`; a `speech` one names the speech-to-text
catalog entry reached through a connection (`openai_compatible`), and may say which
`response_format` its server is asked for. Refused here, on the field, rather than
discovered when a collection's first document fails to index or a recording fails to
transcribe.

A connection may carry a key, and the rule is the one a collection's key follows:
only an organization's, from that organization's vault, that the caller may view,
and of the purpose the endpoint's API style takes. A deployment-owned row has no
vault, so it is keyless, and clearing a key from a keyed row is refused: the endpoint
would otherwise be called bare by every collection naming it.
"""

import logging
from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.exceptions import (
    AlreadyExistsError,
    AuthorizationError,
    BadRequestError,
    NotFoundError,
)
from app.core.field_errors import refused_field
from app.core.permissions import Perm
from app.core.secret_kinds import (
    NOT_STORED_FOR_ADDRESS,
    NOT_STORED_FOR_ADDRESS_REASON,
    ApiKeySecret,
    SecretKind,
    may_send,
    unseal_secret,
)
from app.core.vault import VaultScope
from app.db.models.knowledge_base import KnowledgeBase
from app.db.models.organization_secret import OrganizationSecret
from app.db.models.service_connection import ServiceConnection, ServiceConnectionKind
from app.db.updates import writable
from app.repositories import (
    knowledge_base_repo,
    organization_repo,
    organization_secret_repo,
    service_connection_repo,
)
from app.schemas.service_connection import (
    ServiceConnectionCreate,
    ServiceConnectionTest,
    ServiceConnectionTestResult,
    ServiceConnectionUpdate,
)
from app.services import speech_to_text
from app.services.authz import Action, AuthorizationService, PrincipalService, SecretTarget
from app.services.authz.types import Principal
from app.services.embedding_probe_token import ProbeBinding, ProbePurpose, read_probe_token
from app.services.embedding_resolution import identify_connection, public_address
from app.services.rag import docling, embedding_providers, markdown_http, vision
from app.services.rag.docling import DoclingTarget
from app.services.rag.parser_errors import ParserEndpoint

logger = logging.getLogger(__name__)

OCR_PROVIDER = "liteparse"
"""The one parser that sends pages to an OCR server, and so the one `ocr` provider."""


async def _authorized(
    db: AsyncSession,
    ctx: Principal,
    secret: OrganizationSecret,
    perm: Perm = Perm.SECRETS_VIEW,
    **_: object,
) -> bool:
    decision = await AuthorizationService(db).authorize(
        ctx,
        Action.SECRETS_VIEW,
        SecretTarget(secret_id=secret.id, row=secret),
    )
    return decision.allowed


DOCLING_PROVIDER = "docling"
VISION_PROVIDER = "openai_vision"
MARKDOWN_PROVIDER = "markdown_http"
DOCUMENT_PARSER_PROVIDERS = (DOCLING_PROVIDER, VISION_PROVIDER, MARKDOWN_PROVIDER)
"""What a `document_parser` connection may name: Docling Serve, a vision model behind
an OpenAI-compatible API, or a server answering the Markdown contract."""

KEY_PURPOSES: dict[str, str] = {
    "openai_compatible": "openai_compatible",
    DOCLING_PROVIDER: "docling",
    VISION_PROVIDER: "openai_compatible",
    MARKDOWN_PROVIDER: "document_parser",
}
"""The vault purpose of the key a connection carries, by provider. A provider with no
entry takes no key."""

_PURPOSE_LABELS: dict[str, str] = {
    "openai_compatible": "an OpenAI-compatible endpoint",
    "docling": "a Docling Serve",
    VISION_PROVIDER: "an OpenAI-compatible vision model",
    MARKDOWN_PROVIDER: "a document parser",
}


class ServiceConnectionService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def list_visible(self, ctx: Principal) -> list[ServiceConnection]:
        """The organization's own services and the deployment's, in that order."""
        return await service_connection_repo.list_visible(
            self.db, organization_id=ctx.organization_id
        )

    async def get_visible(
        self,
        ctx: Principal,
        service_id: UUID,
        *,
        for_update: bool = False,
        for_no_key_update: bool = False,
    ) -> ServiceConnection:
        row = await service_connection_repo.get_visible(
            self.db,
            service_id,
            organization_id=ctx.organization_id,
            for_update=for_update,
            for_no_key_update=for_no_key_update,
        )
        if row is None:
            raise NotFoundError(
                message="Service connection not found", details={"service_id": service_id}
            )
        return row

    async def create(self, ctx: Principal, data: ServiceConnectionCreate) -> ServiceConnection:
        """Register a service.

        Raises:
            AuthorizationError: If a deployment-wide row is asked for by somebody
                who is not the deployment's administrator, or a price is set without
                budgets:manage.
            BadRequestError: If the provider does not fit the kind, or the key is
                not one this connection may carry - named on the field, because that
                is the control that was wrong.
            AlreadyExistsError: If the owner already has a row of that kind by
                that name.
        """
        owner = self._owner_for(ctx, deployment_wide=data.deployment_wide)
        _check_provider_fits(kind=data.kind, provider=data.provider)
        _check_model_fits(provider=data.provider, model=data.model)
        _check_response_format_fits(kind=data.kind, response_format=data.response_format)
        if data.price_per_million_tokens is not None:
            _require_price_authority(ctx)
            _check_price_fits(
                kind=data.kind, keyed=data.secret_id is not None and owner is not None
            )
        if data.secret_id is not None:
            await self._check_key(
                ctx, data.secret_id, owner=owner, provider=data.provider, base_url=data.base_url
            )
        await self._refuse_duplicate_name(owner, kind=data.kind, name=data.name)
        row = await service_connection_repo.create(
            self.db,
            organization_id=owner,
            kind=data.kind,
            provider=data.provider,
            name=data.name,
            base_url=data.base_url,
            created_by_user_id=ctx.subject_id,
            secret_id=data.secret_id,
            requires_key=data.secret_id is not None,
            price_per_million_tokens=data.price_per_million_tokens,
            model=data.model,
            response_format=data.response_format,
        )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=owner,
            action="service_connection.created",
            target_type="service_connection",
            target_id=str(row.id),
            details={
                "name": row.name,
                "kind": row.kind,
                "provider": row.provider,
                "has_key": row.requires_key,
                "priced": row.price_per_million_tokens is not None,
            },
        )
        return row

    async def update(
        self, ctx: Principal, service_id: UUID, data: ServiceConnectionUpdate
    ) -> ServiceConnection:
        """Edit a connection.

        Moving a `speech` connection to another address unnames it from every
        organization's speech-to-text default (`forget_speech_server`): the
        audio of every dictation and voice note would otherwise follow it to a
        host nobody holding `org:settings` chose.

        The row is held `FOR NO KEY UPDATE`: no edit changes its id. That excludes
        another edit, a settings PATCH holding the server it names, the purge of
        the owning organization and the row's deletion, all of which take the row
        themselves, but not the `FOR KEY SHARE` a transcription's usage row holds
        on its server until the transcription commits - another organization's,
        on the deployment's server. Under `FOR UPDATE` an administrator correcting
        a server's response format, or turning it off, waited for every turn still
        on it. Moving an embedding connection does wait for those references, by
        taking the row `FOR UPDATE` once it knows it moves: its proof is bound to
        every collection using the connection, and one being attached holds the
        row `FOR KEY SHARE` until it commits.

        Raises:
            BadRequestError: If the new key is not one this connection may carry,
                or the edit would clear the key of a keyed connection.
            AlreadyExistsError: If the new name is taken.
            AuthorizationError: If the price is changed or reset, or a priced
                connection is moved, without budgets:manage.
        """
        # A concurrent tariff edit must settle before authorizing an endpoint move.
        row = await self._editable(ctx, service_id, for_no_key_update=True)
        changes = writable(data, over=ServiceConnection, exclude={"probe_token", "unverified"})
        if "model" in changes:
            _check_model_fits(provider=row.provider, model=changes["model"])
        if "response_format" in changes:
            _check_response_format_fits(kind=row.kind, response_format=changes["response_format"])
        if "price_per_million_tokens" in changes:
            _require_price_authority(ctx)
            if data.price_per_million_tokens is not None:
                has_vault_key = row.organization_id is not None and (
                    row.secret_id is not None or data.secret_id is not None
                )
                _check_price_fits(kind=row.kind, keyed=has_vault_key)
        else:
            authorize_priced_connection_move(
                ctx, row, base_url=data.base_url, secret_id=data.secret_id
            )
        if "secret_id" in changes:
            new_key = changes["secret_id"]
            if new_key is None:
                if row.requires_key:
                    raise refused_field(
                        "secret_id",
                        "A keyed connection cannot be set back to no key: every collection "
                        "naming it would call the endpoint bare. Delete it and register "
                        "a keyless one instead.",
                    )
                del changes["secret_id"]
            elif new_key == row.secret_id:
                del changes["secret_id"]
            else:
                await self._check_key(
                    ctx,
                    new_key,
                    owner=row.organization_id,
                    provider=row.provider,
                    base_url=changes.get("base_url", row.base_url),
                )
        if (
            row.secret_id is not None
            and row.organization_id is not None
            and "secret_id" not in changes
            and changes.get("base_url", row.base_url) != row.base_url
        ):
            # The retained key would be sent to the new host: lending it, as
            # choosing it is, takes the right to view it, and the host must be stored with it.
            await self._lendable_key(
                ctx, row.secret_id, owner=row.organization_id, base_url=changes["base_url"]
            )
        if "name" in changes and changes["name"] != row.name:
            await self._refuse_duplicate_name(
                row.organization_id, kind=row.kind, name=changes["name"]
            )
        if not changes:
            return row
        fields = sorted(changes)
        previous = _address_and_key(row.base_url, row.secret_id)
        new_base_url = changes.get("base_url", row.base_url)
        new_secret_id = changes.get("secret_id", row.secret_id)
        moves = row.kind == ServiceConnectionKind.EMBEDDING.value and (
            new_base_url != row.base_url or new_secret_id != row.secret_id
        )
        if moves:
            # A collection being attached is counted once it commits, not missed.
            await self.get_visible(ctx, row.id, for_update=True)
        affected = (
            await knowledge_base_repo.list_by_endpoint(self.db, row.id, provider=row.provider)
            if moves
            else []
        )
        if moves and not data.unverified:
            await self._require_tested(
                ctx,
                row,
                token=data.probe_token,
                base_url=new_base_url,
                secret_id=new_secret_id,
                keyed=row.requires_key or "secret_id" in changes,
                affected=affected,
            )
        if "secret_id" in changes:
            changes["requires_key"] = True
        # Whoever may edit a connection is not whoever chose where an organization's
        # recordings go: moving a transcription server unnames it, and the
        # organization's settings choose it again.
        unnames = row.kind == ServiceConnectionKind.SPEECH.value and new_base_url != row.base_url
        updated = await service_connection_repo.update(self.db, row=row, update_data=changes)
        if unnames:
            for organization_id in await organization_repo.forget_speech_server(self.db, row.id):
                await record_audit(
                    self.db,
                    actor_user_id=ctx.subject_id,
                    organization_id=organization_id,
                    action="organization.speech_server_unnamed",
                    target_type="service_connection",
                    target_id=str(service_id),
                    details={"reason": "address_changed"},
                )
        details: dict[str, object]
        if moves and data.unverified:
            action = "service_connection.updated_unverified"
            details = {
                "previous": previous,
                "new": _address_and_key(new_base_url, new_secret_id),
                "knowledge_bases": [str(kb.id) for kb in affected],
                "fields": fields,
            }
        else:
            action = "service_connection.updated"
            details = {"fields": fields}
            if moves:
                details["verified"] = True
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=row.organization_id,
            action=action,
            target_type="service_connection",
            target_id=str(service_id),
            details=details,
        )
        return updated

    async def _viewable_key(
        self, ctx: Principal, secret_id: UUID, *, owner: UUID
    ) -> OrganizationSecret:
        """The vault row, if the caller may view it; otherwise "not in the vault".

        A missing row and one out of reach answer alike, so a refusal cannot
        enumerate another member's private secrets.
        """
        row = await organization_secret_repo.get(self.db, secret_id, organization_id=owner)
        if row is None or not await _authorized(self.db, ctx, row):
            raise BadRequestError(
                message="That key is not in this organization's vault",
                details={"secret_id": str(secret_id)},
            )
        return row

    async def _lendable_key(
        self, ctx: Principal, secret_id: UUID, *, owner: UUID, base_url: str
    ) -> OrganizationSecret:
        """A kept key the caller may view, stored for the address it would now reach.

        Raises:
            BadRequestError: As `_viewable_key`, or on `base_url` for an address the
                key is not stored for.
        """
        key = await self._viewable_key(ctx, secret_id, owner=owner)
        _refuse_unstored(key, base_url)
        return key

    async def _require_tested(
        self,
        ctx: Principal,
        row: ServiceConnection,
        *,
        token: str | None,
        base_url: str,
        secret_id: UUID | None,
        keyed: bool,
        affected: Sequence[KnowledgeBase],
    ) -> None:
        """Refuse a move of an embedding connection that no passing test vouches for.

        The proof is bound to the address, the key (by id and by its current
        value's generation) and every knowledge base using the connection right now,
        so one attached since the test, or a key rotated since, voids it.

        Raises:
            BadRequestError: On `probe_token`.
        """
        claims = read_probe_token(token, ctx=ctx, purpose=ProbePurpose.CONNECTION_CHANGE)
        identity = await identify_connection(
            self.db,
            row,
            provider=row.provider,
            base_url=base_url,
            secret_id=secret_id,
            requires_key=keyed,
        )
        claims.require_match(
            ProbeBinding.of(
                ProbePurpose.CONNECTION_CHANGE,
                identity,
                model=None,
                dim=None,
                knowledge_bases=affected,
            )
        )

    async def _check_key(
        self,
        ctx: Principal,
        secret_id: UUID,
        *,
        owner: UUID | None,
        provider: str,
        base_url: str,
    ) -> None:
        """Refuse a key this connection may not carry.

        The sibling of `KnowledgeBaseService._check_embedding_secret`, gate for gate.
        Binding a key is lending it: every collection naming the connection sends it
        to the endpoint. So the caller has to be able to reach the key themselves -
        the picker only offers what they can see, but the API takes an id and an id
        is guessable. A key they cannot view is phrased as one the vault does not
        hold, so a refusal cannot enumerate another member's private secrets.

        Seeing a key is not reading it, so the connection's address must be one
        stored with the key's value.

        Raises:
            BadRequestError: On `secret_id`, for a deployment-owned connection, an
                API style that takes no key, a key outside the caller's reach, or a
                key of another purpose; on `base_url`, for an address the key is not
                stored for.
        """
        if owner is None:
            raise refused_field(
                "secret_id",
                "A deployment-wide connection cannot carry a key: the vault belongs to an "
                "organization. Register the connection inside an organization to give it one.",
            )
        purpose = KEY_PURPOSES.get(provider)
        if purpose is None:
            raise refused_field("secret_id", f"A {provider} connection takes no key.")
        row = await self._viewable_key(ctx, secret_id, owner=owner)
        if row.purpose != purpose:
            raise refused_field(
                "secret_id",
                f"That key is for {row.purpose}, and a {provider} connection sends its key to "
                f"{_PURPOSE_LABELS[provider]}. Create a key with the {purpose} purpose.",
                purpose=row.purpose,
            )
        _refuse_unstored(row, base_url)

    async def test(
        self, ctx: Principal, data: ServiceConnectionTest
    ) -> ServiceConnectionTestResult:
        """Ask a document parser whether it is one, accepts the key and serves the model, storing nothing.

        The key is named by id: a vault key of the organization the caller may view, or
        the one a connection of theirs already holds. A stored key sent to an address
        other than the stored one is being lent to that host, so choosing it takes the
        right to view it, as it does on an edit.

        Raises:
            BadRequestError: On `kind` or `provider` when this is not a document parser,
                on `model` when a vision connection names none, on `service_id` for a row
                that is not one of that provider, and on `secret_id` for a key the caller
                may not use.
            AuthorizationError: If `service_id` is a deployment-wide row and the caller
                is not the deployment's administrator.
        """
        if data.kind != ServiceConnectionKind.DOCUMENT_PARSER.value:
            raise refused_field("kind", "Only a document parser connection can be tested here.")
        _check_provider_fits(kind=data.kind, provider=data.provider)
        _check_model_fits(provider=data.provider, model=data.model)
        base_url = data.base_url.rstrip("/")
        api_key: str | None = None
        if data.secret_id is not None:
            owner = ctx.organization_id
            await self._check_key(
                ctx, data.secret_id, owner=owner, provider=data.provider, base_url=base_url
            )
            api_key = await self._unseal_key(ctx, data.secret_id, owner=owner)
        elif data.service_id is not None:
            row = await self._editable(ctx, data.service_id)
            if (
                row.kind != ServiceConnectionKind.DOCUMENT_PARSER.value
                or row.provider != data.provider
            ):
                raise refused_field(
                    "service_id", f"That connection is not {_PURPOSE_LABELS[data.provider]}."
                )
            if row.requires_key and row.secret_id is None:
                raise refused_field(
                    "service_id",
                    "This connection's key is no longer in the vault. Choose another key before testing.",
                )
            if row.secret_id is not None and row.organization_id is not None:
                if base_url != row.base_url.rstrip("/"):
                    await self._lendable_key(
                        ctx, row.secret_id, owner=row.organization_id, base_url=base_url
                    )
                api_key = await self._unseal_key(
                    ctx,
                    row.secret_id,
                    owner=row.organization_id,
                    field="service_id",
                    sent_to=base_url,
                )
        if data.provider == DOCLING_PROVIDER:
            probed = await docling.probe(
                DoclingTarget(connection_id=data.service_id, base_url=base_url, api_key=api_key)
            )
            return ServiceConnectionTestResult(outcome=probed.outcome, version=probed.version)
        endpoint = ParserEndpoint(
            connection_id=data.service_id, base_url=base_url, api_key=api_key, model=data.model
        )
        if data.provider == VISION_PROVIDER:
            seen = await vision.probe(endpoint)
            return ServiceConnectionTestResult(outcome=seen.outcome, version=seen.version)
        answered = await markdown_http.probe(endpoint)
        return ServiceConnectionTestResult(outcome=answered.outcome, version=answered.version)

    async def _unseal_key(
        self,
        ctx: Principal,
        secret_id: UUID,
        *,
        owner: UUID | None,
        field: str = "secret_id",
        sent_to: str | None = None,
    ) -> str:
        """The value of an API key in an organization's vault, for one outbound call.

        Raises:
            BadRequestError: If the key is gone, cannot be unsealed or is not an API key.
                What went wrong inside the vault goes to the log, not the message. On
                `base_url` when `sent_to` is an address the key is not stored for.
        """
        assert owner is not None  # `_check_key` refuses a deployment-owned row first
        row = await organization_secret_repo.get(self.db, secret_id, organization_id=owner)
        if row is None:
            raise refused_field(field, "That key is not in this organization's vault.")
        if sent_to is not None:
            _refuse_unstored(row, sent_to)
        try:
            secret = unseal_secret(
                row.sealed_secret,
                kind=SecretKind(row.kind),
                scope=VaultScope.organization(owner),
                key_version=row.key_version,
            )
        except Exception as exc:
            logger.warning("parser_test_key_unusable", extra={"error_type": type(exc).__name__})
            raise refused_field(
                field, "That key could not be unsealed. Store it again, or choose another."
            ) from exc
        if not isinstance(secret, ApiKeySecret):
            raise refused_field(field, "That vault entry does not hold an API key.")
        return secret.api_key.get_secret_value()

    async def delete(self, ctx: Principal, service_id: UUID) -> None:
        """Remove a service.

        A collection naming it keeps its row: `knowledge_bases.embedding_endpoint_id`
        is `SET NULL` on delete, and the resolver then says the service is gone,
        which is the truth and a state somebody can fix.

        A `speech` connection is unnamed from each organization that chose it
        before it goes, as a move unnames it, so each one's audit log records
        `organization.speech_server_unnamed` rather than the reference silently
        clearing. The row is locked `FOR UPDATE` first, in the order a move takes
        its locks: unlike an edit, a deletion removes the key every reference
        holds, so it waits for those references.
        """
        row = await self._editable(ctx, service_id, for_update=True)
        unnamed = (
            await organization_repo.forget_speech_server(self.db, row.id)
            if row.kind == ServiceConnectionKind.SPEECH.value
            else []
        )
        await service_connection_repo.delete(self.db, row=row)
        for organization_id in unnamed:
            await record_audit(
                self.db,
                actor_user_id=ctx.subject_id,
                organization_id=organization_id,
                action="organization.speech_server_unnamed",
                target_type="service_connection",
                target_id=str(service_id),
                details={"reason": "deleted"},
            )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=row.organization_id,
            action="service_connection.deleted",
            target_type="service_connection",
            target_id=str(service_id),
            details={"name": row.name, "kind": row.kind},
        )

    async def _editable(
        self,
        ctx: Principal,
        service_id: UUID,
        *,
        for_update: bool = False,
        for_no_key_update: bool = False,
    ) -> ServiceConnection:
        """A row this caller may change: the organization's own, or the
        deployment's for its administrator. A visible row is not an editable one."""
        row = await self.get_visible(
            ctx, service_id, for_update=for_update, for_no_key_update=for_no_key_update
        )
        if row.organization_id is None and not PrincipalService.app_admin_bypass_for(ctx):
            raise AuthorizationError(
                message="Only the deployment's administrator can change a deployment-wide service",
                details={"service_id": service_id},
            )
        return row

    @staticmethod
    def _owner_for(ctx: Principal, *, deployment_wide: bool) -> UUID | None:
        if not deployment_wide:
            return ctx.organization_id
        if not PrincipalService.app_admin_bypass_for(ctx):
            raise AuthorizationError(
                message="Only the deployment's administrator can register a deployment-wide service"
            )
        return None

    async def _refuse_duplicate_name(self, owner: UUID | None, *, kind: str, name: str) -> None:
        existing = await service_connection_repo.get_by_name(
            self.db, organization_id=owner, kind=kind, name=name
        )
        if existing is not None:
            raise AlreadyExistsError(
                message="A service of that kind by that name already exists",
                details={"name": name, "kind": kind},
            )


def _address_and_key(base_url: str, secret_id: UUID | None) -> dict[str, str | None]:
    """A connection's address and key as an audit entry keeps them: no query, no value."""
    return {
        "base_url": public_address(base_url),
        "secret_id": None if secret_id is None else str(secret_id),
    }


def authorize_priced_connection_move(
    ctx: Principal, row: ServiceConnection, *, base_url: str | None, secret_id: UUID | None
) -> None:
    """Spending at the saved rate on a new endpoint also requires budget authority."""
    if row.price_per_million_tokens is not None and (
        base_url not in (None, row.base_url) or secret_id not in (None, row.secret_id)
    ):
        _require_price_authority(ctx)


def _require_price_authority(ctx: Principal) -> None:
    if not PrincipalService.holds(ctx, Perm.BUDGETS_MANAGE):
        raise AuthorizationError(
            message="Changing the price or endpoint of a priced connection requires budgets:manage",
            details={"permission": Perm.BUDGETS_MANAGE.value},
        )


def _check_price_fits(*, kind: str, keyed: bool) -> None:
    if kind != ServiceConnectionKind.EMBEDDING.value or not keyed:
        raise refused_field(
            "price_per_million_tokens",
            "Only an embedding connection with an organization's vault key can carry a price.",
        )


def _check_provider_fits(*, kind: str, provider: str) -> None:
    if kind == ServiceConnectionKind.EMBEDDING.value:
        entry = embedding_providers.get(provider)
        if entry is None or not entry.via_connection:
            reached = ", ".join(
                e.provider for e in embedding_providers.providers() if e.via_connection
            )
            raise refused_field(
                "provider",
                f"An embedding connection is a provider from the catalog that is reached through "
                f"one; choose one of: {reached}. A vendor with its own address is chosen on "
                "the collection, with the key that pays.",
            )
    elif kind == ServiceConnectionKind.OCR.value:
        if provider != OCR_PROVIDER:
            raise refused_field(
                "provider",
                f"An OCR server is reached by {OCR_PROVIDER}; that is the only provider.",
            )
    elif kind == ServiceConnectionKind.SPEECH.value:
        if not speech_to_text.via_connection(provider):
            reached = ", ".join(
                entry.provider for entry in speech_to_text.providers() if entry.via_connection
            )
            raise refused_field(
                "provider",
                f"A transcription server is reached by one of: {reached}. A vendor with its "
                "own address is chosen in the speech-to-text settings, with the key that pays.",
            )
    elif provider not in DOCUMENT_PARSER_PROVIDERS:
        raise refused_field(
            "provider",
            "A document parser is reached by one of: " + ", ".join(DOCUMENT_PARSER_PROVIDERS) + ".",
        )


def _check_model_fits(*, provider: str, model: str | None) -> None:
    """A vision connection names the model it asks; no other connection names one."""
    if provider == VISION_PROVIDER and not model:
        raise refused_field("model", "Name the model the vision server serves, as it names it.")
    if provider != VISION_PROVIDER and model is not None:
        raise refused_field("model", "Only a vision model connection names a model.")


def _check_response_format_fits(*, kind: str, response_format: str | None) -> None:
    """Only a transcription server is asked for a response format."""
    if response_format is not None and kind != ServiceConnectionKind.SPEECH.value:
        raise refused_field(
            "response_format", "Only a transcription server connection takes a response format."
        )


def _refuse_unstored(key: OrganizationSecret, base_url: str) -> None:
    """Refuse an address the key is not stored for, on the form's `base_url`."""
    if not may_send(key.endpoints, base_url):
        raise refused_field(
            "base_url", NOT_STORED_FOR_ADDRESS, reason=NOT_STORED_FOR_ADDRESS_REASON
        )
