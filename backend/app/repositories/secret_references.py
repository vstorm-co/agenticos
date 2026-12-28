"""What refers to a vault secret, for telling which secrets nothing refers to any more.

A secret records no use, so the only evidence that one is needed is a reference to
it. Three kinds count:

- a binding: a column of a live resource naming the secret, such as a bot's
  speech-to-text key or a model profile's key;
- history: a record that a run, a voice call or an ML call was paid with it;
- a document: an agent spec, a workflow graph, a routine, a watch, a
  conversation task, a knowledge base's ingestion settings or an organization
  setting naming its id anywhere, matched
  as text, so a field added later - a native runtime's Gemini key in a
  routine's local target, say - is covered without a change here.

Some secrets are found by something other than their id - an OAuth app by its
kind, an MCP OAuth client by its server URL, the local sandbox token by its name,
a subscription account through a personal grant - and an event source keeps the
id of the vault key it verifies with inside a sealed envelope. No query can show
those are unused, so they are never offered.
"""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    Select,
    SQLColumnExpression,
    Text,
    and_,
    cast,
    exists,
    false,
    func,
    inspect,
    literal,
    or_,
    select,
    true,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.core.secret_kinds import SecretKind
from app.core.secret_purposes import LOCAL_SANDBOX_TOKEN_NAME
from app.db.base import Base
from app.db.models.agent import Agent, AgentVersion
from app.db.models.agent_environment import (
    AgentEnvironment,
    AgentEnvironmentConnection,
    ConnectionKind,
)
from app.db.models.agent_run import AgentRun
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.channel_bot import ChannelBot
from app.db.models.conversation_task import ConversationTask
from app.db.models.credential import ModelProfile
from app.db.models.event_source import EventSource
from app.db.models.external_agent import ExternalAgent
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.ml_service_call import MLServiceCall
from app.db.models.organization import Organization
from app.db.models.organization_secret import OrganizationSecret
from app.db.models.sandbox_connection import SandboxConnection
from app.db.models.service_connection import ServiceConnection
from app.db.models.sync_source import SyncSource
from app.db.models.voice_call import VoiceCall
from app.db.models.watch import Watch
from app.db.models.workflow import Workflow, WorkflowVersion
from app.schemas.secret import SecretUserKind

BINDINGS: tuple[InstrumentedAttribute[UUID | None], ...] = (
    ChannelBot.speech_to_text_secret_id,
    KnowledgeBase.embedding_secret_id,
    SyncSource.secret_id,
    ModelProfile.secret_id,
    ServiceConnection.secret_id,
    SandboxConnection.secret_id,
    ExternalAgent.secret_id,
    AgentEnvironment.logfire_token_secret_id,
    AgentEnvironmentConnection.test_secret_id,
    Organization.speech_to_text_secret_id,
)
"""Every column of a live resource with a foreign key to a secret."""

HISTORY: tuple[InstrumentedAttribute[UUID | None], ...] = (
    AgentRun.secret_id,
    VoiceCall.secret_id,
    MLServiceCall.secret_id,
)
"""Every column recording that something was paid with a secret."""

type _Scanned = (
    Agent
    | AgentVersion
    | Workflow
    | WorkflowVersion
    | AgentTrigger
    | Watch
    | ConversationTask
    | KnowledgeBase
)

DOCUMENT_MODELS: tuple[type[_Scanned], ...] = (
    Agent,
    AgentVersion,
    Workflow,
    WorkflowVersion,
    AgentTrigger,
    Watch,
    ConversationTask,
    KnowledgeBase,
)
"""Rows of the organization whose JSON may name a secret by id, in any field."""

REFERENCED_BY_ID: frozenset[str] = frozenset(
    {
        SecretKind.API_KEY.value,
        SecretKind.WEBHOOK_CREDENTIALS.value,
        SecretKind.AZURE_OPENAI.value,
        SecretKind.AWS_CREDENTIALS.value,
        SecretKind.GCP_SERVICE_ACCOUNT.value,
        SecretKind.GIT_TOKEN.value,
        SecretKind.HTTP_CREDENTIAL.value,
        SecretKind.SMTP_ACCOUNT.value,
    }
)
"""The kinds every consumer finds by id, so a missing reference means nothing uses them."""

EVENT_SOURCE_KINDS: frozenset[str] = frozenset(
    {SecretKind.API_KEY.value, SecretKind.WEBHOOK_CREDENTIALS.value}
)
"""The kinds an event source may verify with, through an id sealed with its credential."""


type _Document = _Scanned | Organization


def _names_secret(model: type[_Document]) -> ColumnElement[bool]:
    """Whether any JSON column of the row holds the secret's id as text."""
    text_id = cast(OrganizationSecret.id, Text)
    return or_(
        *(
            cast(column, Text).contains(text_id)
            for column in inspect(model).columns
            if isinstance(column.type, JSONB)
        )
    )


def _referenced() -> ColumnElement[bool]:
    return or_(
        *(exists().where(column == OrganizationSecret.id) for column in (*BINDINGS, *HISTORY)),
        exists().where(
            AgentEnvironmentConnection.kind == ConnectionKind.SECRET.value,
            AgentEnvironmentConnection.production_id == OrganizationSecret.id,
        ),
        *(
            exists().where(
                model.organization_id == OrganizationSecret.organization_id, _names_secret(model)
            )
            for model in DOCUMENT_MODELS
        ),
        exists().where(
            Organization.id == OrganizationSecret.organization_id, _names_secret(Organization)
        ),
    )


async def unreferenced(
    db: AsyncSession, *, organization_id: UUID, created_before: datetime
) -> list[OrganizationSecret]:
    """The organization's secrets created at or before `created_before` that nothing refers to."""
    has_event_source = await db.scalar(
        select(exists().where(EventSource.organization_id == organization_id))
    )
    kinds = REFERENCED_BY_ID - EVENT_SOURCE_KINDS if has_event_source else REFERENCED_BY_ID
    result = await db.execute(
        select(OrganizationSecret).where(
            OrganizationSecret.organization_id == organization_id,
            OrganizationSecret.created_at <= created_before,
            OrganizationSecret.kind.in_(kinds),
            OrganizationSecret.name != LOCAL_SANDBOX_TOKEN_NAME,
            ~_referenced(),
        )
    )
    return list(result.scalars().all())


async def referenced(db: AsyncSession, *, organization_id: UUID, ids: list[UUID]) -> set[UUID]:
    """Which of these secrets something refers to now."""
    if not ids:
        return set()
    result = await db.execute(
        select(OrganizationSecret.id).where(
            OrganizationSecret.organization_id == organization_id,
            OrganizationSecret.id.in_(ids),
            _referenced(),
        )
    )
    return set(result.scalars().all())


@dataclass(frozen=True)
class SecretReferrer:
    """Something that refers to a secret now, named for the Vault's Used by.

    A referrer in one member's own space - their watch, a task in their chat, their
    personal knowledge base or MCP connection - carries its kind alone: no id, name
    or parent, so the Vault shows "a member's watch" and nothing a member kept to
    themselves.

    Attributes:
        kind: What refers to the secret.
        id: The referrer, for its link; None for a member's own.
        name: What the console calls it; None for a member's own.
        parent_id: The resource it belongs to, whose access decides who sees it: a
            sync source's knowledge base, an environment's or a routine's agent.
    """

    kind: SecretUserKind
    id: UUID | None = None
    name: str | None = None
    parent_id: UUID | None = None


_NO_PARENT: SQLColumnExpression[UUID | None] = literal(None, PG_UUID(as_uuid=True))
_SHARED: SQLColumnExpression[bool] = false()


@dataclass(frozen=True)
class _Referrer:
    """How to read one kind of referrer from the table holding the reference.

    Attributes:
        kind: What it is.
        table: The table whose column or document names the secret.
        organization: That table's organization column.
        id: The referrer's id - the table's own row, or the resource it belongs to.
        name: What the console calls it.
        parent: The resource it belongs to - a sync source's knowledge base, an
            environment's or a routine's agent.
        own: Whether the row is in one member's own space.
        joins: The tables `id`, `name`, `parent` and `own` read from, besides `table`.
        outer: Whether those joins keep a row with nothing to join.
    """

    kind: SecretUserKind
    table: type[Base]
    organization: SQLColumnExpression[UUID | None]
    id: SQLColumnExpression[UUID]
    name: SQLColumnExpression[str | None]
    parent: SQLColumnExpression[UUID | None] = _NO_PARENT
    own: SQLColumnExpression[bool] = _SHARED
    joins: tuple[tuple[type[Base], SQLColumnExpression[bool]], ...] = ()
    outer: bool = False


def _own(kind: SecretUserKind, table: type[Watch] | type[ConversationTask]) -> _Referrer:
    return _Referrer(kind, table, table.organization_id, table.id, literal(None, Text), own=true())


def _environment(table: type[AgentEnvironment] | type[AgentEnvironmentConnection]) -> _Referrer:
    joins: tuple[tuple[type[Base], SQLColumnExpression[bool]], ...] = (
        (Agent, Agent.id == AgentEnvironment.agent_id),
    )
    if table is AgentEnvironmentConnection:
        joins = (
            (AgentEnvironment, AgentEnvironment.id == AgentEnvironmentConnection.environment_id),
            *joins,
        )
    return _Referrer(
        "agent_environment",
        table,
        table.organization_id,
        AgentEnvironment.id,
        Agent.name.concat(" · ").concat(AgentEnvironment.name),
        parent=Agent.id,
        joins=joins,
    )


_PERSONAL_BASE = KnowledgeBase.scope == KBScope.PERSONAL.value

_KNOWLEDGE_BASE = _Referrer(
    "knowledge_base",
    KnowledgeBase,
    KnowledgeBase.organization_id,
    KnowledgeBase.id,
    KnowledgeBase.name,
    own=_PERSONAL_BASE,
)
_ORGANIZATION = _Referrer(
    "organization", Organization, Organization.id, Organization.id, Organization.name
)

BINDING_REFERRERS: dict[InstrumentedAttribute[UUID | None], _Referrer] = {
    ChannelBot.speech_to_text_secret_id: _Referrer(
        "channel_bot", ChannelBot, ChannelBot.organization_id, ChannelBot.id, ChannelBot.name
    ),
    KnowledgeBase.embedding_secret_id: _KNOWLEDGE_BASE,
    SyncSource.secret_id: _Referrer(
        "sync_source",
        SyncSource,
        SyncSource.organization_id,
        SyncSource.id,
        SyncSource.name,
        parent=SyncSource.knowledge_base_id,
        own=func.coalesce(_PERSONAL_BASE, false()),
        joins=((KnowledgeBase, KnowledgeBase.id == SyncSource.knowledge_base_id),),
        outer=True,
    ),
    ModelProfile.secret_id: _Referrer(
        "model_profile",
        ModelProfile,
        ModelProfile.organization_id,
        ModelProfile.id,
        ModelProfile.label,
    ),
    ServiceConnection.secret_id: _Referrer(
        "service_connection",
        ServiceConnection,
        ServiceConnection.organization_id,
        ServiceConnection.id,
        ServiceConnection.name,
    ),
    SandboxConnection.secret_id: _Referrer(
        "sandbox_connection",
        SandboxConnection,
        SandboxConnection.organization_id,
        SandboxConnection.id,
        SandboxConnection.name,
    ),
    ExternalAgent.secret_id: _Referrer(
        "external_agent",
        ExternalAgent,
        ExternalAgent.organization_id,
        ExternalAgent.id,
        ExternalAgent.name,
    ),
    AgentEnvironment.logfire_token_secret_id: _environment(AgentEnvironment),
    AgentEnvironmentConnection.test_secret_id: _environment(AgentEnvironmentConnection),
    Organization.speech_to_text_secret_id: _ORGANIZATION,
}
"""Who each column of `BINDINGS` belongs to, as Used by names it."""

DOCUMENT_REFERRERS: dict[type[Base], _Referrer] = {
    Agent: _Referrer("agent", Agent, Agent.organization_id, Agent.id, Agent.name),
    AgentVersion: _Referrer(
        "agent",
        AgentVersion,
        AgentVersion.organization_id,
        Agent.id,
        Agent.name,
        joins=((Agent, Agent.id == AgentVersion.agent_id),),
    ),
    Workflow: _Referrer("workflow", Workflow, Workflow.organization_id, Workflow.id, Workflow.name),
    WorkflowVersion: _Referrer(
        "workflow",
        WorkflowVersion,
        WorkflowVersion.organization_id,
        Workflow.id,
        Workflow.name,
        joins=((Workflow, Workflow.id == WorkflowVersion.workflow_id),),
    ),
    AgentTrigger: _Referrer(
        "routine",
        AgentTrigger,
        AgentTrigger.organization_id,
        AgentTrigger.id,
        func.coalesce(AgentTrigger.name, Agent.name),
        parent=Agent.id,
        joins=((Agent, Agent.id == AgentTrigger.agent_id),),
    ),
    Watch: _own("watch", Watch),
    ConversationTask: _own("conversation_task", ConversationTask),
    KnowledgeBase: _KNOWLEDGE_BASE,
    Organization: _ORGANIZATION,
}
"""Who each document model belongs to, as Used by names it."""


def _rows[T](
    referrer: _Referrer, secret: SQLColumnExpression[T]
) -> Select[UUID, str | None, UUID | None, bool, T]:
    query = select(referrer.id, referrer.name, referrer.parent, referrer.own, secret).select_from(
        referrer.table
    )
    for target, on in referrer.joins:
        query = query.outerjoin(target, on) if referrer.outer else query.join(target, on)
    return query


async def referrers(
    db: AsyncSession, *, organization_id: UUID, secret_ids: list[UUID]
) -> dict[UUID, list[SecretReferrer]]:
    """For each secret, what refers to it now: the bindings and documents `referenced` counts.

    History is left out - a run paid with a key is not a user of it. Each referrer is
    listed once per secret, a member's own once per kind. Every requested id is a key.
    """
    if not secret_ids:
        return {}
    found: dict[UUID, dict[tuple[str, UUID | None], SecretReferrer]] = {
        secret_id: {} for secret_id in secret_ids
    }

    def note(
        referrer: _Referrer,
        secret_id: UUID,
        row_id: UUID,
        name: str | None,
        parent: UUID | None,
        own: bool,
    ) -> None:
        entry = (
            SecretReferrer(referrer.kind)
            if own
            else SecretReferrer(referrer.kind, row_id, name, parent)
        )
        found[secret_id].setdefault((entry.kind, entry.id), entry)

    bindings: list[tuple[_Referrer, InstrumentedAttribute[UUID | None], ColumnElement[bool]]] = [
        (referrer, column, column.in_(secret_ids)) for column, referrer in BINDING_REFERRERS.items()
    ]
    bindings.append(
        (
            BINDING_REFERRERS[AgentEnvironmentConnection.test_secret_id],
            AgentEnvironmentConnection.production_id,
            and_(
                AgentEnvironmentConnection.kind == ConnectionKind.SECRET.value,
                AgentEnvironmentConnection.production_id.in_(secret_ids),
            ),
        )
    )
    for referrer, column, matches in bindings:
        result = await db.execute(
            _rows(referrer, column).where(referrer.organization == organization_id, matches)
        )
        for row_id, name, parent, own, secret_id in result.all():
            assert secret_id is not None
            note(referrer, secret_id, row_id, name, parent, own)
    pattern = "(" + "|".join(str(secret_id) for secret_id in secret_ids) + ")"
    for model in (*DOCUMENT_MODELS, Organization):
        referrer = DOCUMENT_REFERRERS[model]
        for column in inspect(model).columns:
            if not isinstance(column.type, JSONB):
                continue
            as_text = cast(column, Text)
            named = func.regexp_matches(as_text, pattern, "g", type_=ARRAY(Text))[1]
            result = await db.execute(
                _rows(referrer, named).where(
                    referrer.organization == organization_id, as_text.op("~")(pattern)
                )
            )
            for row_id, name, parent, own, secret_id in result.all():
                note(referrer, UUID(secret_id), row_id, name, parent, own)
    return {secret_id: list(entries.values()) for secret_id, entries in found.items()}
