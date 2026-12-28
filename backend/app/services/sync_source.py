# ruff: noqa: I001
"""Sync source service - org-scoped integration management."""

import asyncio
import hashlib
from dataclasses import dataclass
import json
import logging
from datetime import UTC, datetime
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.updates import writable
from app.core.audit import hold_housekeeping_then_audit, record_audit
from app.core.exceptions import (
    AuthorizationError,
    BadRequestError,
    ConcurrentChangeError,
    NotFoundError,
)
from app.core.field_errors import refused_field
from app.core.permissions import AuthContext, Perm
from app.db.base import Base
from app.db.locks import LockScope, hold_name
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.sync_log import SyncLog
from app.db.models.sync_source import SyncSource
from app.db.vector_tables import validate_collection_name
from app.services.access import SECRET, resolve_access
from app.services.background_jobs import enqueue
from app.services.collection_access import refuse_archived
from app.services.organization_secret import OrganizationSecretService
from app.services.rag.connectors import CONNECTOR_REGISTRY, BaseSyncConnector, ConnectionCheck
from app.repositories import background_job as background_job_repo
from app.repositories import knowledge_base_repo
from app.repositories.sync_log import SyncLogScope
from app.repositories import organization_secret_repo
from app.repositories import sync_log as sync_log_repo
from app.repositories import sync_source as sync_source_repo
from app.schemas.housekeeping import HousekeepingChange
from app.schemas.rag import RAGSyncLogList
from app.services.rag_sync import as_log_item, sync_run_live
from app.services.housekeeping import HousekeepingService
from app.services.authz import PrincipalService
from app.schemas.sync_source import (
    ConnectorInfo,
    ConnectorList,
    SyncSourceCheck,
    SyncSourceClone,
    SyncSourceCreate,
    SyncSourceList,
    SyncSourceRead,
    SyncSourceUpdate,
)
from app.worker.jobs import SYNC_SOURCE, Priority, SyncConnectorSource, sync_source_key

# `is_active` is how an operator pauses a source; a run refuses a paused one
# whoever asked for it, and the scheduler already never selects one.
PAUSED_SOURCE = "This source is paused; activate it to sync."
ARCHIVED_BASE = "This source's knowledge base is archived; restore it to sync."
logger = logging.getLogger(__name__)

# The credential field names the two shipped connectors used to hold in `config`.
# Kept as a list so a caller posting the old shape is told what to do instead of
# having the value silently dropped (#937).
_CHECK_SECONDS = 20

_RETIRED_CREDENTIAL_FIELDS = frozenset(
    {"service_account_json", "access_key_id", "secret_access_key"}
)


async def _refuse_a_credential_in_the_config(config: dict, connector_type: str) -> None:
    """A config carrying something that looks like a credential is refused.

    The credential is a vault secret the source references by id, and `config`
    holds only what a connector needs to *find* the documents. A caller posting
    the old field names is a caller who has not been updated, and quietly
    dropping them would store a source that cannot authenticate and say nothing
    about why (#937).

    The names come from the connectors rather than a list here, so a connector
    added later inherits the refusal instead of having to remember it.
    """
    cls = CONNECTOR_REGISTRY.get(connector_type)
    if cls is None:
        return
    known = set(cls.CONFIG_MODEL.model_fields)
    offending = sorted(name for name in _RETIRED_CREDENTIAL_FIELDS if name in config)
    unknown = sorted(name for name in offending if name not in known)
    if not unknown:
        return
    raise BadRequestError(
        message=(
            "A credential does not go in a source's configuration. Add it to the "
            "Vault and set `secret_id` instead."
        ),
        details={"connector_type": connector_type, "fields": unknown},
    )


async def _refuse_an_invalid_config(config: dict, connector_type: str) -> None:
    """Ask the connector whether it would accept this config, before it is stored.

    Every write path asks, so a value the connector refuses cannot be persisted
    by any of them. The alternative is a check that lives only on the sink -
    correct, but it answers in a background sync log rather than to the caller
    who sent the value, and only once somebody triggers a run.

    A field the connector named travels on as `details["fields"]`, rooted here
    because this is the layer that knows the shape of what was posted: the
    wizard sends its answers under `config`, so `folder_id` is `config.folder_id`
    to the form. Flattening it into the sentence is what left the wizard with
    four inputs and a line of prose saying one of them was wrong (#897).
    """
    connector_cls = CONNECTOR_REGISTRY.get(connector_type)
    if connector_cls is None:  # pragma: no cover - a stored row names a live connector
        return
    connector = connector_cls()
    try:
        async with asyncio.timeout(5):
            refusal = await connector.validate_config(config)
    except TimeoutError as exc:
        raise refused_field("config", "Connector address validation timed out. Try again.") from exc
    finally:
        await connector.aclose()
    if refusal is None:
        return
    sentence = f"Invalid connector config: {refusal.message}"
    if refusal.field is None:
        raise BadRequestError(message=sentence, details={"connector_type": connector_type})
    raise refused_field(f"config.{refusal.field}", sentence, connector_type=connector_type)


class SyncState(BaseModel):
    """What a source's content was at when its last clean run finished.

    `version` is the connector's `remote_version`; `fingerprint` is
    `sync_fingerprint` of what the run was configured with. Both have to match
    for a run to stop early, because the same commit read with a different
    include pattern, into another collection or under another mode is not the
    same sync (#987).
    """

    version: str
    fingerprint: str


def sync_fingerprint(config: dict, *, collection_name: str, sync_mode: str) -> str:
    """A digest of everything that decides what a run of this source reads and writes."""
    document = json.dumps(
        {"config": config, "collection_name": collection_name, "sync_mode": sync_mode},
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(document.encode()).hexdigest()


def _raw_config(source: SyncSource) -> dict:
    c = source.config
    if isinstance(c, dict):
        return c
    if c:
        return json.loads(c)
    return {}


@dataclass(frozen=True)
class PreparedSourceUpdate:
    """Network validation performed before taking the source's mutation locks."""

    source_id: UUID
    revision: datetime | None
    fingerprint: str
    data: SyncSourceUpdate
    secret_hint: str | None


class SyncSourceService:
    """Service for managing sync source configurations."""

    def __init__(self, db: AsyncSession):
        self.db = db

    def _to_read(self, s: SyncSource, *, secret_hint: str | None = None) -> SyncSourceRead:
        return SyncSourceRead(
            id=str(s.id),
            organization_id=str(s.organization_id),
            name=s.name,
            connector_type=s.connector_type,
            collection_name=s.collection_name,
            knowledge_base_id=str(s.knowledge_base_id) if s.knowledge_base_id else None,
            # Unmasked, because there is nothing here to mask: the credential is
            # `secret_id` and what it points at never leaves the vault (#937).
            config=_raw_config(s),
            secret_id=str(s.secret_id) if s.secret_id else None,
            secret_hint=secret_hint,
            organizational_unit=s.organizational_unit,
            sync_mode=s.sync_mode,
            schedule_minutes=s.schedule_minutes,
            is_active=s.is_active,
            paused_at=s.paused_at.isoformat() if s.paused_at else None,
            last_sync_at=s.last_sync_at.isoformat() if s.last_sync_at else None,
            last_sync_status=s.last_sync_status,
            last_error=s.last_error,
            credential_refused_at=(
                s.credential_refused_at.isoformat() if s.credential_refused_at else None
            ),
            created_at=s.created_at.isoformat() if s.created_at else None,
        )

    async def list_sources(
        self,
        # Optional, and only for the operator CLI: `rag-sources` and
        # `rag-source-sync --all` are deployment-wide by design. Every HTTP
        # caller passes `ctx.organization_id`.
        organization_id: UUID | None = None,
        is_active: bool | None = None,
    ) -> SyncSourceList:
        """List sync sources for an org."""
        sources = await sync_source_repo.get_all(
            self.db,
            organization_id=organization_id,
            is_active=is_active,
        )
        return self.as_list(sources)

    def as_list(self, sources: list[SyncSource]) -> SyncSourceList:
        """Sources a caller already resolved, as the API lists them."""
        return SyncSourceList(items=[self._to_read(s) for s in sources], total=len(sources))

    async def as_kb_list(self, sources: list[SyncSource], *, scope: SyncLogScope) -> SyncSourceList:
        """A base's sources with each one's newest run status (`last_run_status`).

        `last_sync_status` is written only when a run ends, so a source mid-run
        still reads as its previous result. The newest run within `scope` - the
        history the source's log listing shows - is read for the whole list in one
        query. A `running` log that is not live (`sync_run_live`, the backstop for
        a log nothing settled) is reported as no run, and a reader falls back to
        `last_sync_status`.
        """
        newest = await sync_log_repo.newest_by_source(
            self.db, scope=scope, sync_source_ids=[s.id for s in sources]
        )
        items = []
        for source in sources:
            item = self._to_read(source)
            run = newest.get(source.id)
            if run is not None and (
                run.status != "running" or sync_run_live(run.status, run.started_at)
            ):
                item.last_run_status = run.status
                item.last_run_error = run.error_message
            items.append(item)
        return SyncSourceList(items=items, total=len(items))

    async def get_source(self, source_id: str) -> SyncSource:
        """Get a sync source by ID.

        Raises:
            NotFoundError: If sync source does not exist.
        """
        source = await sync_source_repo.get_by_id(self.db, UUID(source_id))
        if not source:
            raise NotFoundError(
                message="Sync source not found",
                details={"source_id": source_id},
            )
        return source

    async def list_logs(
        self, source_id: UUID, *, scope: SyncLogScope, limit: int = 20, skip: int = 0
    ) -> RAGSyncLogList:
        """One source's history within its runs' immutable authorized base scope."""
        logs = await sync_log_repo.get_all(
            self.db, scope=scope, sync_source_id=source_id, limit=limit, skip=skip
        )
        items = [as_log_item(log) for log in logs]
        return RAGSyncLogList(
            items=items,
            total=await sync_log_repo.count_all(self.db, scope=scope, sync_source_id=source_id),
        )

    async def create_source(
        self,
        data: SyncSourceCreate,
        *,
        ctx: AuthContext,
        knowledge_base: KnowledgeBase | None = None,
    ) -> SyncSourceRead:
        """Create a new sync source.

        `collection_name` is optional - omit to create an org-level integration
        not yet linked to a knowledge base. When it is given, `knowledge_base` is
        the base the caller resolved it to and checked, and the source records it
        (:meth:`_target`). Whatever it names decides who can
        read what this source ingests, because access is decided at the
        collection and the credential's reach is the source's reach
        (`docs/file-processing.md#who-ends-up-able-to-read-what-a-source-ingested`).

        The name's *shape* is judged here rather than only at the routes,
        because a sync writes into whatever collection this row names and the
        store will interpolate it into DDL. A name no table can be called was
        accepted and then failed in a worker, attributed to the sync rather than
        to the configuration that caused it - which is the same class of failure
        #371 and #368 fixed on the route side, reaching the row through the CLI
        instead (#707).

        Whose collection it is remains the caller's question, because only the
        caller knows who is asking: the route resolves it with
        `CollectionAccessService.writable`, and `rag-source-add` resolves the
        organization it was given.

        Raises:
            BadRequestError: unknown connector, invalid config, a collection
                name that cannot safely become an identifier, or one named
                without its knowledge base or with another organization's.
            NotFoundError: The knowledge base was deleted meanwhile.
        """
        if data.collection_name is None and not PrincipalService.holds(
            ctx, Perm.CONNECTIONS_MANAGE
        ):
            raise AuthorizationError(
                message="Creating an unassigned connection template requires Manage connections"
            )
        if data.connector_type not in CONNECTOR_REGISTRY:
            raise BadRequestError(
                message=f"Unknown connector type: {data.connector_type}",
                details={"connector_type": data.connector_type},
            )

        if data.collection_name is not None:
            validate_collection_name(data.collection_name, metadata=Base.metadata)

        await _refuse_a_credential_in_the_config(data.config, data.connector_type)
        await _refuse_an_invalid_config(data.config, data.connector_type)
        hint = await self._checked_secret(data.secret_id, data.connector_type, ctx)
        await self._checked_account(data.config, data.connector_type, data.secret_id, ctx)

        knowledge_base_id = await self._target(data.collection_name, knowledge_base, ctx)

        source = await sync_source_repo.create(
            self.db,
            name=data.name,
            connector_type=data.connector_type,
            organization_id=ctx.organization_id,
            collection_name=data.collection_name,
            knowledge_base_id=knowledge_base_id,
            config=data.config,
            secret_id=data.secret_id,
            organizational_unit=data.organizational_unit,
            sync_mode=data.sync_mode,
            schedule_minutes=data.schedule_minutes,
            created_by_user_id=ctx.user_id,
        )
        await self._record(source, "created", ctx=ctx)
        return self._to_read(source, secret_hint=hint)

    async def check_connection(self, data: SyncSourceCheck, *, ctx: AuthContext) -> ConnectionCheck:
        """Test a connection the way a sync would reach it, storing nothing.

        The refusals are create's: an unknown connector, a credential in the
        config, a config the connector would refuse, and a credential the caller
        may not bind. What the connector then finds is the answer; it is not an
        error, so the wizard can list it.

        Raises:
            BadRequestError: as create, or the connector cannot test its source.
            NotFoundError: The credential is not one the caller may see.
        """
        connector_cls = CONNECTOR_REGISTRY.get(data.connector_type)
        if connector_cls is None:
            raise BadRequestError(
                message=f"Unknown connector type: {data.connector_type}",
                details={"connector_type": data.connector_type},
            )
        await _refuse_a_credential_in_the_config(data.config, data.connector_type)
        await _refuse_an_invalid_config(data.config, data.connector_type)
        await self._checked_secret(data.secret_id, data.connector_type, ctx)
        credential = await OrganizationSecretService(self.db).connector_credential(
            ctx, data.secret_id, kind=connector_cls.SECRET_KIND
        )
        connector = connector_cls()
        try:
            async with asyncio.timeout(_CHECK_SECONDS):
                result = await connector.check(data.config, credential)
        except TimeoutError:
            return ConnectionCheck(
                ok=False, findings=[f"The check did not finish within {_CHECK_SECONDS} seconds."]
            )
        finally:
            await connector.aclose()
        if result is None:
            raise BadRequestError(
                message=f"A {connector_cls.DISPLAY_NAME} connection cannot be tested here.",
                details={"connector_type": data.connector_type},
            )
        return result

    async def _target(
        self, collection_name: str | None, knowledge_base: KnowledgeBase | None, ctx: AuthContext
    ) -> UUID | None:
        """The base a source naming `collection_name` records: the one its caller resolved.

        Every caller pointing a source at a collection has already decided which
        base that is and that it may write it - a KB route from its path, a name
        route through `CollectionAccessService.source_target`, `rag-source-add`
        from the organization it was given - so the base travels with the name
        rather than being looked up by it again here (#2551). A name without its
        base, or with a base of another name, is a caller that skipped that
        decision.

        The base must also be the source's organization's, or the deployment's:
        a personal base carries the organization it was created in, and its
        owner reaches it from any organization they belong to. A source records
        the caller's organization, whose credential and budget it syncs with, so
        pointing it at a base of another one would write that organization's
        documents into this one's tenant - which `writable_kb` alone does not
        refuse.

        Held under the name's teardown lock, as a deletion takes it, and the base
        asked for again inside it - in SQL, holding the row as the source's
        foreign key will: the row the caller loaded is the session's cached copy,
        and a base deleted meanwhile is a miss rather than a failed insert.

        Raises:
            BadRequestError: A collection was named without its knowledge base,
                or with one of another organization.
            NotFoundError: The knowledge base was deleted meanwhile.
        """
        if collection_name is None:
            return None
        if knowledge_base is None or knowledge_base.collection_name != collection_name:
            raise BadRequestError(
                message="A sync source has to be pointed at a knowledge base, not only a name.",
                details={"collection": collection_name},
            )
        if (
            knowledge_base.scope != KBScope.APP.value
            and knowledge_base.organization_id != ctx.organization_id
        ):
            raise BadRequestError(
                message=(
                    "This knowledge base is not this organization's, so a sync source "
                    "of this organization cannot write into it."
                ),
                details={"kb_id": knowledge_base.id},
            )
        refuse_archived(knowledge_base)
        await hold_name(self.db, LockScope.COLLECTION_TEARDOWN, collection_name)
        if not await knowledge_base_repo.hold_key_share(self.db, knowledge_base.id):
            raise NotFoundError(
                message="Knowledge base not found", details={"kb_id": knowledge_base.id}
            )
        return knowledge_base.id

    async def _record(
        self,
        source: SyncSource,
        event: str,
        *,
        ctx: AuthContext,
        extra: dict[str, object] | None = None,
    ) -> None:
        """Leave a trail for the decision this row *is*.

        A sync source binds a credential to a collection, which is the platform's
        authorization decision for everything it ingests: access is decided at
        the collection and the credential's reach is the source's reach
        (`docs/file-processing.md#who-ends-up-able-to-read-what-a-source-ingested`).
        Nothing recorded it, so "who made this credential's reach searchable by
        this collection's readers" had no answer after the fact, and neither did
        "when did it start pointing at the org collection instead of my personal
        one" (#983).

        What lands in `details` is the decision and not the payload: the
        connector, the collection and its knowledge base, and the *id* of the
        secret. Never the config
        document - a place a credential has been posted before (#937) - and never
        the row.

        `ctx.user_id` rather than `ctx.subject_id`, which raises: `rag-source-add`
        and `rag-source-remove` are operator commands with nobody at a keyboard,
        and an entry naming no actor is a truer record of one than no entry at
        all. The action is what tells such an entry from the approval expiry
        sweep's, the other writer that names nobody.
        """
        await record_audit(
            self.db,
            actor_user_id=ctx.user_id,
            organization_id=source.organization_id,
            action=f"sync_source.{event}",
            target_type="sync_source",
            target_id=str(source.id),
            details={
                "name": source.name,
                "connector_type": source.connector_type,
                "collection_name": source.collection_name,
                "knowledge_base_id": (
                    str(source.knowledge_base_id) if source.knowledge_base_id else None
                ),
                "secret_id": str(source.secret_id) if source.secret_id else None,
                **(extra or {}),
            },
        )

    async def _checked_account(
        self,
        config: dict[str, object],
        connector_type: str,
        secret_id: UUID | None,
        ctx: AuthContext,
    ) -> None:
        connection = config.get("connection_id")
        if connection is None:
            return
        if secret_id is not None:
            raise refused_field(
                "config.connection_id", "Choose a connected account or a vault credential, not both"
            )
        provider = {
            "gdrive": "google",
            "sharepoint": "microsoft",
            "slack": "slack",
            "odoo": "odoo",
        }.get(connector_type)
        if provider is None:
            raise refused_field(
                "config.connection_id", "This source cannot use a connected account"
            )
        from app.services.integrations import (
            IntegrationService,
            AccountSelection,
            PRODUCTS,
            can_read_feed,
        )

        try:
            connection_id = UUID(str(connection))
        except ValueError, TypeError:
            raise refused_field(
                "config.connection_id", "Choose a valid organization connected account"
            ) from None
        product = PRODUCTS[
            {
                "google": "google_drive",
                "microsoft": "microsoft_files",
                "slack": "slack",
                "odoo": "odoo_contacts",
            }[provider]
        ]
        account = await IntegrationService(self.db).binding_account(
            product, AccountSelection(account="organization", connection_id=connection_id), ctx
        )
        if not can_read_feed(account, product.id):
            raise refused_field(
                "config.connection_id",
                "Reconnect the account with this knowledge product's read permissions",
            )

        if provider == "slack":
            from app.services.rag.connectors.slack import SlackKnowledgeConfig

            selected = SlackKnowledgeConfig.model_validate(config)
            await IntegrationService(self.db).validate_feed_selection(
                account, tuple(selected.channels), organization_id=ctx.organization_id
            )

    async def _checked_secret(
        self, secret_id: UUID | None, connector_type: str, ctx: AuthContext
    ) -> str | None:
        """The credential's hint, having checked it is one this caller may bind.

        Three questions, and neither of the first two can be left to the foreign
        key. `organization_secrets.id` is unique across the deployment, so a
        caller who guesses one binds another organization's credential and the
        database is satisfied.

        **And the organization is not the whole of it.** A secret can be
        *private to a member*, and a sync runs for everyone who can reach the
        collection - so binding one is lending it, exactly as binding a
        capability's key is. A Builder holding `connections:manage` but only
        shared-secret visibility could otherwise post the id of another member's
        private credential and have the worker unseal it. That is #918 in this
        table, and `AgentRegistryService._binding_problems` is the shape of the
        answer: `resolve_access(..., Perm.SECRETS_VIEW, resource_type=SECRET)`,
        with the refusal phrased as a miss so it cannot enumerate the vault.

        The kind is asked because a connector cannot use the wrong one: an S3
        source given a service account fails at sync time, in a worker, with the
        reason in a log rather than on the form that chose it.

        **A context with no subject is checked for the tenant only**, because
        there is nobody to evaluate: `resolve_access` refuses a subjectless
        context outright, and the one caller that has none is `rag-source-add`,
        run by whoever has a shell on the deployment. The vault's visibility
        model is about members of an organization, not about the operator hosting
        it.

        Answers the vault's four-character hint so a reader can tell which
        credential a source uses without being shown it.
        """
        if secret_id is None:
            return None
        row = await organization_secret_repo.get(
            self.db, secret_id, organization_id=ctx.organization_id
        )
        # Refused as one the vault does not hold rather than as one belonging to
        # somebody else: the refusal must not confirm that an id exists.
        missing = refused_field("secret_id", "No such credential in this organization's vault")
        if row is None:
            raise missing
        if ctx.user_id is not None and not await resolve_access(
            self.db, ctx, row, Perm.SECRETS_VIEW, resource_type=SECRET
        ):
            raise missing
        required = CONNECTOR_REGISTRY[connector_type].SECRET_KIND
        if row.kind != required.value:
            raise refused_field(
                "secret_id",
                f"A {CONNECTOR_REGISTRY[connector_type].DISPLAY_NAME} source needs a "
                f"{required.value} credential, and that one is {row.kind}",
            )
        return row.hint

    async def clone_source(
        self,
        source_id: str,
        data: SyncSourceClone,
        *,
        ctx: AuthContext,
        knowledge_base: KnowledgeBase,
    ) -> SyncSourceRead:
        """Clone an existing integration into a different knowledge base.

        `knowledge_base` is the base the caller resolved `data.collection_name`
        to and checked; the clone records it (:meth:`_target`).

        The clone *references the same vault secret* rather than copying a
        credential. That is the point of the id: one Drive credential feeding
        five collections is one secret, rotated once, and revoking it stops all
        five - where five encrypted copies had to be found first (#937).

        Which makes a clone the very decision #983 is about, and the one most
        easily missed: it points a credential somebody already scoped at a
        *different* collection, so its audience changes while nothing about the
        credential does. The entry says which row it was cloned from.
        """
        existing = await self.get_source(source_id)
        raw = _raw_config(existing)
        # A clone copies a config somebody else's row already holds, and rows
        # predating this check exist. Judged again rather than trusted.
        await _refuse_an_invalid_config(raw, existing.connector_type)
        # And the credential, which is lent to the new collection's readers: the
        # caller must be one who may bind it, as on create - a member's private
        # secret behind somebody else's source is not theirs to lend.
        await self._checked_secret(existing.secret_id, existing.connector_type, ctx)
        await self._checked_account(
            _raw_config(existing), existing.connector_type, existing.secret_id, ctx
        )

        knowledge_base_id = await self._target(data.collection_name, knowledge_base, ctx)

        source = await sync_source_repo.create(
            self.db,
            name=data.name or f"{existing.name} (copy)",
            connector_type=existing.connector_type,
            organization_id=ctx.organization_id,
            collection_name=data.collection_name,
            knowledge_base_id=knowledge_base_id,
            config=raw,
            secret_id=existing.secret_id,
            organizational_unit=existing.organizational_unit,
            sync_mode=existing.sync_mode,
            schedule_minutes=existing.schedule_minutes,
            created_by_user_id=ctx.user_id,
        )
        await self._record(source, "created", ctx=ctx, extra={"cloned_from": source_id})
        return self._to_read(source)

    async def _checked_update(
        self, existing: SyncSource, data: SyncSourceUpdate, ctx: AuthContext
    ) -> tuple[SyncSourceUpdate, str | None]:
        if (
            existing.collection_name is None
            or ("collection_name" in data.model_fields_set and data.collection_name is None)
        ) and not PrincipalService.holds(ctx, Perm.CONNECTIONS_MANAGE):
            raise AuthorizationError(
                message="Managing unassigned connection templates requires Manage connections"
            )
        updates = writable(data, over=SyncSource)
        hint: str | None = None
        if "secret_id" in updates:
            hint = await self._checked_secret(updates["secret_id"], existing.connector_type, ctx)

        if "secret_id" in updates and "config" not in updates:
            await self._checked_account(
                _raw_config(existing), existing.connector_type, updates["secret_id"], ctx
            )

        if "config" in updates and updates["config"] is not None:
            raw_existing = _raw_config(existing)
            # A key patched to null is removed: a form that clears an optional
            # field has no other way to say so, and the merge would keep the
            # old value.
            merged: dict = {
                key: value
                for key, value in {**raw_existing, **updates["config"]}.items()
                if value is not None
            }
            await _refuse_a_credential_in_the_config(merged, existing.connector_type)
            # The merged config, not the patch: a caller sends one field and the
            # connector judges the whole thing it will actually run with. Asked
            # here as well as on create because `create_source` was the only
            # route that asked, so a value refused at creation could be reached
            # by patching it in afterwards - and the sink check inside the
            # connector then answered an hour later in a sync log rather than to
            # the caller who sent it.
            await _refuse_an_invalid_config(merged, existing.connector_type)
            await self._checked_account(
                merged, existing.connector_type, updates.get("secret_id", existing.secret_id), ctx
            )
            updates["config"] = merged

        return data.model_copy(update=updates), hint

    async def prepare_update(
        self, source_id: str, data: SyncSourceUpdate, *, ctx: AuthContext
    ) -> PreparedSourceUpdate:
        """Validate without mutation locks; the eventual write checks this snapshot."""
        source = await self.get_source(source_id)
        if source.organization_id != ctx.organization_id:
            raise NotFoundError(message="Sync source not found", details={"source_id": source_id})
        revision = source.updated_at
        fingerprint = sync_fingerprint(
            _raw_config(source),
            collection_name=source.collection_name or "",
            sync_mode=source.sync_mode,
        )
        checked, hint = await self._checked_update(source, data, ctx)
        return PreparedSourceUpdate(source.id, revision, fingerprint, checked, hint)

    async def update_source(
        self,
        source_id: str,
        data: SyncSourceUpdate,
        *,
        ctx: AuthContext,
        prepared: PreparedSourceUpdate | None = None,
        knowledge_base: KnowledgeBase | None = None,
    ) -> SyncSourceRead:
        """Update an existing sync source.

        No `••••••` round-trip any more: the config holds no credential, so a
        patch has nothing to send back masked and nothing to skip on the way in
        (#937). Changing the credential means changing `secret_id`, which is
        checked the same way creation checks it.

        Raises:
            NotFoundError: If sync source does not exist.
            BadRequestError: The config carries a credential, the connector
                refuses it, or the credential named is not this organization's or
                not the kind the connector needs.
        """
        existing = await self.get_source(source_id)
        await self._refuse_archived_base(existing)
        if prepared is None:
            checked, hint = await self._checked_update(existing, data, ctx)
        else:
            fingerprint = sync_fingerprint(
                _raw_config(existing),
                collection_name=existing.collection_name or "",
                sync_mode=existing.sync_mode,
            )
            if (
                existing.id != prepared.source_id
                or existing.updated_at != prepared.revision
                or fingerprint != prepared.fingerprint
            ):
                raise ConcurrentChangeError(
                    message="This source changed during validation. Reload it and try again."
                )
            checked, hint = prepared.data, prepared.secret_hint
        updates = writable(checked, over=SyncSource)
        if "secret_id" in updates and updates["secret_id"] != existing.secret_id:
            # A refusal belongs to the credential it came from; the next sync
            # decides whether the new one is accepted.
            updates["credential_refused_at"] = None
        # F-971: whoever rebinds the account or credential is who later syncs act as.
        if "config" in updates or "secret_id" in updates:
            updates["created_by_user_id"] = ctx.user_id
            updates["legacy_account_binding"] = False
        if "collection_name" in updates:
            await self._repoint(existing, updates, knowledge_base, ctx)

        previous_collection = existing.collection_name
        previous_base = existing.knowledge_base_id
        previous_schedule = existing.schedule_minutes
        # Auto-pause writes sources under the housekeeping lock, so the row comes after it.
        await hold_housekeeping_then_audit(
            self.db,
            organizations=[ctx.organization_id],
            audit_organization_id=existing.organization_id,
        )
        source = await sync_source_repo.update(self.db, UUID(source_id), **updates)
        if source is None:
            raise NotFoundError(message="Sync source not found", details={"source_id": source_id})
        repointed = (
            {"previous_collection_name": previous_collection}
            if source.collection_name != previous_collection
            else {}
        )
        change = _housekeeping_change(updates, previous_schedule=previous_schedule)
        for base_id in {b for b in (previous_base, source.knowledge_base_id) if b is not None}:
            await HousekeepingService(self.db).reconsider(
                ctx.organization_id,
                resource_type="knowledge_base",
                resource_id=base_id,
                actor_user_id=ctx.subject_id,
                change=change,
            )
        # The field names, never their values: one of them is `config`, and a
        # patch is a place a credential has been posted before (#937, #412).
        switched = {"is_active": updates["is_active"]} if "is_active" in updates else {}
        await self._record(
            source,
            "updated",
            ctx=ctx,
            extra={"fields": sorted(updates), **switched, **repointed},
        )
        return self._to_read(source, secret_hint=hint)

    async def _repoint(
        self,
        existing: SyncSource,
        updates: dict[str, object],
        knowledge_base: KnowledgeBase | None,
        ctx: AuthContext,
    ) -> None:
        """Turn a patched `collection_name` into the base the source records, in `updates`.

        The name it already has, resent while it records a base, is no change:
        resolving it again would move the source to whichever base of the name
        the caller's organization resolves to first - a member's older personal
        base, say - away from the one it was added to (#2551). Otherwise the
        source records `knowledge_base` (:meth:`_target`), and a source that
        changes base forgets its last clean run: that run filled the other base,
        and stopping early on it would leave this one empty.
        """
        name = updates["collection_name"]
        if (
            name == existing.collection_name
            and existing.knowledge_base_id is not None
            and (knowledge_base is None or knowledge_base.id == existing.knowledge_base_id)
        ):
            del updates["collection_name"]
            return
        knowledge_base_id = await self._target(
            name if isinstance(name, str) else None, knowledge_base, ctx
        )
        updates["knowledge_base_id"] = knowledge_base_id
        if knowledge_base_id != existing.knowledge_base_id:
            updates.update(
                sync_state=None, last_sync_at=None, last_sync_status=None, last_error=None
            )

    async def delete_source(self, source_id: str, *, ctx: AuthContext) -> None:
        """Delete a sync source.

        Raises:
            NotFoundError: If sync source does not exist.
        """
        source = await self.get_source(source_id)
        base_id, name = source.knowledge_base_id, source.name
        await hold_housekeeping_then_audit(
            self.db,
            organizations=[ctx.organization_id],
            audit_organization_id=source.organization_id,
        )
        await sync_source_repo.delete(self.db, UUID(source_id))
        if base_id is not None:
            await HousekeepingService(self.db).reconsider(
                ctx.organization_id,
                resource_type="knowledge_base",
                resource_id=base_id,
                actor_user_id=ctx.user_id,
                change=HousekeepingChange(what="source_removed", before=name),
            )
        await self._record(source, "deleted", ctx=ctx)

    async def open_sync_log(self, source: SyncSource, *, collection_name: str) -> SyncLog:
        """The log of a run that is already going - a scheduled one - with nothing queued.

        Nobody asked for a scheduled run, so it names no requester; its outcome's
        notification falls back to the organization's admins.
        """
        return await sync_log_repo.create(
            self.db,
            source=source.connector_type,
            collection_name=collection_name,
            mode=source.sync_mode,
            sync_source_id=source.id,
            organization_id=source.organization_id,
            knowledge_base_id=source.knowledge_base_id,
            triggered_by_user_id=None,
            scheduled=True,
        )

    @staticmethod
    def refuse_paused(source: SyncSource) -> None:
        """Refuse a manual run of a source an operator has paused.

        For a route that has loaded and authorized the source and goes on to
        `trigger_sync`: pausing stops the schedule, and without this a trigger
        still ran the source. `_sync_source` checks again, because a source can
        be paused after the trigger.

        Raises:
            BadRequestError: If the source is not active.
        """
        if not source.is_active:
            raise BadRequestError(message=PAUSED_SOURCE, details={"source_id": str(source.id)})

    async def _refuse_archived_base(self, source: SyncSource) -> None:
        """Refuse changing or running a source whose base is archived; deleting it stays open."""
        if source.knowledge_base_id is None:
            return
        base = await knowledge_base_repo.get_by_id(self.db, source.knowledge_base_id)
        if base is not None:
            refuse_archived(base)

    async def trigger_sync(self, source_id: str, *, user_id: UUID | None = None) -> SyncLog:
        """Trigger a manual sync - persists a SyncLog and dispatches the task.

        `user_id` is who to notify about this sync's outcome (#1598) - every
        HTTP route passes its caller's; `_run_source_sync`'s own scheduler
        path calls this with none, because nobody personally asked for that
        run, and its notification falls back to the organization's admins.

        Raises:
            NotFoundError: If sync source does not exist.
            BadRequestError: If source has no assigned collection or knowledge base.
        """

        source = await self.get_source(source_id)
        self.refuse_paused(source)
        await self._refuse_archived_base(source)
        # A source naming a collection but no base is one whose base was deleted
        # or that could not be attributed to one (#2551): it has nowhere to write.
        if not source.collection_name or source.knowledge_base_id is None:
            raise BadRequestError(
                message="Cannot sync a source without an assigned knowledge base collection.",
                details={"source_id": source_id},
            )
        # The log and its job in one savepoint: the job reads this log by id on its
        # own session, and commits with it (#417). One sync of a source waits
        # behind another rather than racing it, and a second click while one is
        # still queued adds no second sync - nor a log that no job would finish.
        key = sync_source_key(source.id)
        savepoint = await self.db.begin_nested()
        sync_log = await sync_log_repo.create(
            self.db,
            source=source.connector_type,
            collection_name=source.collection_name,
            mode=source.sync_mode,
            sync_source_id=source.id,
            organization_id=source.organization_id,
            knowledge_base_id=source.knowledge_base_id,
            triggered_by_user_id=user_id,
        )
        payload = SyncConnectorSource(source_id=source.id, sync_log_id=sync_log.id)
        for _ in range(2):
            job_id = await enqueue(
                self.db,
                SYNC_SOURCE,
                payload,
                organization_id=source.organization_id,
                priority=Priority.INTERACTIVE,
                dedupe_key=key,
                concurrency_key=key,
            )
            if job_id is not None:
                await savepoint.commit()
                return sync_log
            existing = await self._queued_sync_log(key, payload)
            if existing is not None and existing.id == sync_log.id:
                await savepoint.commit()
                return sync_log
            if existing is not None:
                await savepoint.rollback()
                return existing
            # The queued copy was claimed between the insert and the look: nothing
            # is queued now, so this one queues behind it.
        raise AssertionError("a sync was dropped as queued twice with nothing queued")

    async def _queued_sync_log(self, key: str, payload: SyncConnectorSource) -> SyncLog | None:
        """The log of the sync already queued under `key`, which this caller's request joins.

        A scheduled sync is queued with no log - the job writes one when it starts
        - so it adopts this caller's instead, and the caller is answered with a
        log that will be finished and notified; so does one whose log was
        cancelled while it waited. `None` when the queued sync has been claimed
        in the meantime.
        """
        queued = await background_job_repo.latest_with_dedupe_key(self.db, key)
        if queued is None or queued.status != "queued":
            return None
        queued_log_id = SYNC_SOURCE.load(queued.payload).sync_log_id
        if queued_log_id is not None:
            joined = await sync_log_repo.get_by_id(self.db, queued_log_id)
            if joined is not None and joined.status == "running":
                return joined
            # Cancelled while queued: joining it would drop this request, so it
            # takes the queued job over as a scheduled sync's log-less one is.
        if await background_job_repo.replace_queued_payload(
            self.db, queued.id, SYNC_SOURCE.dump(payload)
        ):
            assert payload.sync_log_id is not None
            return await sync_log_repo.get_by_id(self.db, payload.sync_log_id)
        return None

    async def update_after_sync(
        self,
        source_id: str,
        status: str,
        error: str | None = None,
        *,
        expected_knowledge_base_id: UUID | None,
        sync_state: SyncState | None = None,
        credential_refused: bool | None = None,
    ) -> bool:
        """Settle only the target this run admitted; False means deleted or retargeted.

        `sync_state` is what a clean run read; omitted, the source keeps the one
        it had, so a failed run is retried in full rather than skipped as current.
        `credential_refused` records that the credential was refused (True) or
        accepted (False); omitted, the source keeps what it had.
        """
        updated = await sync_source_repo.update_sync_status(
            self.db,
            UUID(source_id),
            expected_knowledge_base_id=expected_knowledge_base_id,
            last_sync_at=datetime.now(UTC),
            last_sync_status=status,
            last_error=error,
            sync_state=None if sync_state is None else sync_state.model_dump(),
            credential_refused=credential_refused,
        )

        if updated is None:
            logger.info("sync_source_settlement_skipped", extra={"source_id": source_id})
        return updated is not None

    @staticmethod
    def list_connectors() -> ConnectorList:
        """List available connector types, their config schemas and their credential.

        `config_schema` is the JSON Schema of each connector's `CONFIG_MODEL`,
        the same shape a capability publishes, so the wizard draws it with
        `SchemaForm` unadapted (#1093).

        `secret_kind` is what the wizard needs to offer the organization's
        matching vault secrets and nothing else: a Drive source takes a service
        account, an S3 one an AWS key pair. It used to ask for the credential as
        a `secret: true` field in `config_schema`, which is the whole of what
        #937 removed.
        """
        items = [
            ConnectorInfo(
                type=connector_cls.CONNECTOR_TYPE,
                name=connector_cls.DISPLAY_NAME,
                config_schema=connector_cls.CONFIG_MODEL.model_json_schema(),
                secret_kind=connector_cls.SECRET_KIND.value,
                enabled=True,
                can_check=connector_cls.check is not BaseSyncConnector.check,
            )
            for connector_cls in CONNECTOR_REGISTRY.values()
        ]
        return ConnectorList(items=items, total=len(items))


def _housekeeping_change(
    updates: dict[str, object], *, previous_schedule: int | None
) -> HousekeepingChange | None:
    """What a source edit changed, for a suggestion it settles; none for a switch-off or
    a switch back on alone, which History already counts as the base's pause or resume."""
    if updates.get("is_active") is False:
        return None
    schedule = updates.get("schedule_minutes", previous_schedule)
    if schedule != previous_schedule:
        return HousekeepingChange(
            what="sync_schedule",
            before=previous_schedule,
            after=schedule if isinstance(schedule, int) else None,
        )
    if updates.get("is_active") is True:
        return None
    return HousekeepingChange(what="sync_source")
