"""Write provenance derived from trusted execution context, never submitted cells."""

from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import AuthContext
from app.repositories import agent as agent_repo
from app.repositories import api_key as api_key_repo
from app.repositories import user as user_repo
from app.repositories import workflow as workflow_repo
from app.schemas.virtual_table import RecordSource
from app.services.workflow_execution import context as workflow_context

_agent: ContextVar[tuple[UUID | None] | None] = ContextVar("table_record_agent", default=None)
_drafted: ContextVar[RecordSource | None] = ContextVar("table_record_drafted_by", default=None)
_filling: ContextVar[UUID | None] = ContextVar("table_record_filling", default=None)

SYSTEM_SOURCE = RecordSource(kind="system", name="System")
"""A write the platform made on nobody's behalf."""


@contextmanager
def from_agent(agent_id: UUID | None) -> Generator[None]:
    token = _agent.set((agent_id,))
    try:
        yield
    finally:
        _agent.reset(token)


@contextmanager
def filling(fill_id: UUID) -> Generator[None]:
    """Writes in this block are an agent column's fill (#3900).

    Such a write leaves the cell's provenance for the fill to set, where a person's
    write drops it, and starts no fill of its own: a filled cell that another fill
    reads would otherwise start that fill, and two that read each other would never stop.
    """
    token = _filling.set(fill_id)
    try:
        yield
    finally:
        _filling.reset(token)


def filling_now() -> UUID | None:
    """The fill whose write this is, if one is."""
    return _filling.get()


@contextmanager
def drafted_by(agent: RecordSource) -> Generator[None]:
    """A person's writes in this block accept what `agent` suggested, and say so."""
    token = _drafted.set(agent)
    try:
        yield
    finally:
        _drafted.reset(token)


async def agent_source(db: AsyncSession, ctx: AuthContext, agent_id: UUID | None) -> RecordSource:
    """An agent's write, named as the console names it."""
    agent = (
        None
        if agent_id is None
        else await agent_repo.get(db, agent_id, organization_id=ctx.organization_id)
    )
    return RecordSource(
        kind="agent",
        id=agent_id,
        name=agent.name if agent else "Agent",
        slug=agent.slug if agent else None,
        has_avatar=agent.has_avatar if agent else False,
        avatar_color=agent.avatar_color if agent else None,
    )


async def source_for(db: AsyncSession, ctx: AuthContext) -> RecordSource:
    acting = _agent.get()
    if acting is not None:
        return await agent_source(db, ctx, acting[0])
    if ctx.api_key_id is not None:
        key = await api_key_repo.get(db, ctx.api_key_id, organization_id=ctx.organization_id)
        if key is not None:
            if key.internal:
                return await agent_source(db, ctx, key.source_agent_id)
            return RecordSource(kind="api", id=key.id, name=key.name)
        return RecordSource(kind="api", id=ctx.api_key_id, name="API")
    dispatch = workflow_context.active()
    if dispatch is not None:
        workflow = (
            None
            if dispatch.workflow_id is None
            else await workflow_repo.get(
                db, dispatch.workflow_id, organization_id=ctx.organization_id
            )
        )
        return RecordSource(
            kind="workflow", id=dispatch.workflow_id, name=workflow.name if workflow else "Workflow"
        )
    if ctx.user_id is not None:
        person = await person_source(db, ctx.user_id)
        drafted = _drafted.get()
        if drafted is None:
            return person
        return person.model_copy(
            update={"drafted_by_id": drafted.id, "drafted_by_name": drafted.name}
        )
    return SYSTEM_SOURCE


async def person_source(db: AsyncSession, user_id: UUID) -> RecordSource:
    """A write a person made, named as the console names them."""
    user = await user_repo.get_by_id(db, user_id)
    return RecordSource(
        kind="user", id=user_id, name=(user.full_name or user.email) if user else "User"
    )
