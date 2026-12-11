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

from datetime import datetime
from uuid import UUID

from sqlalchemy import ColumnElement, Text, cast, exists, inspect, or_, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.core.secret_kinds import SecretKind
from app.core.secret_purposes import LOCAL_SANDBOX_TOKEN_NAME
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
from app.db.models.knowledge_base import KnowledgeBase
from app.db.models.ml_service_call import MLServiceCall
from app.db.models.organization import Organization
from app.db.models.organization_secret import OrganizationSecret
from app.db.models.sandbox_connection import SandboxConnection
from app.db.models.service_connection import ServiceConnection
from app.db.models.sync_source import SyncSource
from app.db.models.voice_call import VoiceCall
from app.db.models.watch import Watch
from app.db.models.workflow import Workflow, WorkflowVersion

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
