"""The claims ledger as a run uses it: one short session per operation (#2090).

Same reason as `_native`: a run must not read or write memory on the session it
runs on. Each function opens its own session, does one thing and commits, so a
claim written in a run that later fails still persists - which is what a memory is
for.

Authorization is decided here and not in the tool: the tool says what the model
asked for, this module says whether the run's person may have it.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.exceptions import ConflictError
from app.core.memory_keys import (
    GROUP_PREFIX,
    ORGANIZATION_PREFIX,
    PROJECT_PREFIX,
    organization_owner_key,
    person_owner_key,
    project_owner_key,
)
from app.core.permissions import Perm, Scope
from app.db.models.agent_run import AgentRun
from app.db.models.conversation import Conversation
from app.db.models.memory_claim import MemoryClaim
from app.db.models.project import Project
from app.db.session import get_db_context
from app.repositories import conversation_search as search_repo
from app.repositories import memory_claim as claim_repo
from app.repositories import memory_repo
from app.repositories.memory_claim import ClaimScope
from app.schemas.decision_episode import DecisionEpisode
from app.schemas.memory import (
    MemoryClaimEvidenceRead,
    MemoryObjectRef,
    MemoryRelationRef,
    MemoryValue,
)
from app.services.access import PROJECT, resolve_access
from app.services.authz import PrincipalService
from app.services.conversation_search import readable_message_conversations
from app.services.memory import _claims
from app.services.memory._native import (
    MemoryFileIndexEntry,
    person_still_exists,
    refuse_if_erased_during_run,
)
from app.services.memory_access import shared_memory_keys


@dataclass(frozen=True)
class ClaimView:
    """A claim as the model sees it: enough to quote, correct or share it."""

    id: UUID
    statement: str
    subject: str | None
    kind: str
    origin: str
    status: str
    scope: str
    effective_from: datetime | None
    observed_at: datetime
    episode: DecisionEpisode | None = None
    object_id: UUID | None = None
    related_object_id: UUID | None = None
    effective_to: datetime | None = None
    value: MemoryValue | None = None
    evidence: tuple[MemoryClaimEvidenceRead, ...] = ()


def _view(claim: MemoryClaim) -> ClaimView:
    scope = claim.scope_key.split(":", 1)[0]
    if scope == "person":
        scope = "profile" if claim.agent_id is None else "this agent"
    return ClaimView(
        id=claim.id,
        object_id=claim.object_id,
        related_object_id=claim.related_object_id,
        effective_to=claim.effective_to,
        statement=claim.statement,
        value=claim.value,
        subject=claim.subject,
        kind=claim.kind,
        origin=claim.origin,
        status=claim.status,
        scope=scope,
        effective_from=claim.effective_from,
        observed_at=claim.observed_at,
        episode=DecisionEpisode.model_validate(claim.episode)
        if claim.episode is not None
        else None,
    )


async def project_of(conversation_id: UUID | None) -> UUID | None:
    """The project a conversation belongs to, or `None`."""
    if conversation_id is None:
        return None
    async with get_db_context() as db:
        return await db.scalar(
            select(Conversation.project_id).where(Conversation.id == conversation_id)
        )


async def remember(
    *,
    organization_id: UUID,
    scope: ClaimScope,
    statement: str,
    subject: str | None,
    kind: str,
    author_user_id: UUID | None,
    conversation_id: UUID | None,
    run_id: UUID | None,
    effective_from: datetime | None,
    episode: DecisionEpisode | None = None,
    effective_to: datetime | None = None,
    object_ref: MemoryObjectRef | None = None,
    value: MemoryValue | None = None,
    relation: MemoryRelationRef | None = None,
) -> tuple[ClaimView, bool, bool] | None:
    """Record a claim. `None` when its person is gone; else (claim, created, disputed).

    Raises:
        ErasedDuringRun: The scope was erased after `run_id` started.
    """
    async with get_db_context() as db:
        if not await person_still_exists(db, scope.scope_key):
            return None
        await refuse_if_erased_during_run(
            db, owner_key=scope.scope_key, agent_id=scope.agent_id, run_id=run_id
        )
        result = await _claims.remember(
            db,
            organization_id=organization_id,
            scope=scope,
            statement=statement,
            subject=subject,
            kind=kind,
            origin="agent",
            author_user_id=author_user_id,
            conversation_id=conversation_id,
            run_id=run_id,
            effective_from=effective_from,
            effective_to=effective_to,
            object_ref=object_ref,
            value=value,
            relation=relation,
            episode=episode,
        )
        return _view(result.claim), result.created, result.disputed


async def find_notes(
    *,
    organization_id: UUID,
    agent_id: UUID,
    owner_key: str,
    query: str,
    object_id: UUID | None,
    reading_member: UUID | None,
) -> list[MemoryFileIndexEntry]:
    """Return only the active notes this run can open with read_memory."""
    async with get_db_context() as db:
        if (
            reading_member is not None
            and owner_key == person_owner_key(reading_member)
            and await PrincipalService(db).for_deferred_agent_tool(
                organization_id, str(reading_member)
            )
            is None
        ):
            return []
        rows = await memory_repo.search_notes(
            db,
            organization_id=organization_id,
            agent_id=agent_id,
            owner_key=owner_key,
            terms=_claims.search_terms(query),
            object_id=object_id,
            limit=4,
        )
    return [
        MemoryFileIndexEntry(name=row.name, description=row.description, kind=row.kind)
        for row in rows
    ]


async def _shared_evidence(
    db: AsyncSession, row: MemoryClaim
) -> tuple[MemoryClaimEvidenceRead, ...]:
    if row.observation_source is None and row.mail_event_id is None and not row.derived_from:
        return ()
    return tuple(
        MemoryClaimEvidenceRead(
            kind="webhook" if event.provider == "webhook" else "gmail",
            source_id=str(event.id),
            quote=event.quote,
            occurred_at=event.received_at,
        )
        for event in await claim_repo.mail_evidence(db, claim=row, limit=2)
    )


async def recall(
    *,
    organization_id: UUID,
    scopes: Sequence[ClaimScope],
    query: str,
    as_of: datetime | None = None,
    known_at: datetime | None = None,
    reading_member: UUID | None = None,
    include_groups: bool = False,
    include_conversation_links: bool = False,
    destination_conversation_id: UUID | None = None,
    object_id: UUID | None = None,
    related_to: UUID | None = None,
    subject: str | None = None,
) -> list[ClaimView]:
    async with get_db_context() as db:
        allowed = list(scopes)
        if reading_member is not None:
            member = await PrincipalService(db).for_deferred_agent_tool(
                organization_id, str(reading_member)
            )
            if member is None:
                return []
            shared = await shared_memory_keys(db, member, include_groups=include_groups)
            # Group membership may change between preparing a run and recalling a claim.
            # Only the current private audience can add group keys.
            allowed = [
                scope
                for scope in allowed
                if not scope.scope_key.startswith(GROUP_PREFIX)
                and (
                    not scope.scope_key.startswith(ORGANIZATION_PREFIX) or scope.scope_key in shared
                )
            ]
            allowed.extend(ClaimScope(key) for key in shared if key.startswith(GROUP_PREFIX))
        rows = await _claims.recall(
            db,
            organization_id=organization_id,
            scopes=allowed,
            query=query,
            as_of=as_of,
            known_at=known_at,
            object_id=object_id,
            related_to=related_to,
            subject=subject,
        )
        views = [_view(row) for row in rows]
        if known_at is None:
            personal_key = person_owner_key(reading_member) if reading_member is not None else None
            if (
                personal_key is not None
                and destination_conversation_id is not None
                and await search_repo.destination_is_shared(
                    db, organization_id=organization_id, conversation_id=destination_conversation_id
                )
            ):
                personal_key = None
            personal_sources = {
                row.id: await claim_repo.message_evidence(db, row.id, limit=2)
                for row in rows
                if row.scope_key == personal_key
            }
            source_conversations = None
            if include_conversation_links and reading_member is not None:
                source_conversations = await readable_message_conversations(
                    db,
                    message_ids={
                        item.message_id for items in personal_sources.values() for item in items
                    },
                    organization_id=organization_id,
                    user_id=reading_member,
                )
            return [
                replace(
                    view,
                    evidence=tuple(
                        MemoryClaimEvidenceRead(
                            kind="message",
                            source_id=f"message:{item.message_id}",
                            quote=item.quote,
                            occurred_at=item.occurred_at,
                            source_url=(
                                f"/chat?id={source_conversations[item.message_id]}"
                                f"&message={item.message_id}&org={organization_id}"
                                if source_conversations is not None
                                else None
                            ),
                        )
                        for item in personal_sources[row.id]
                        if source_conversations is None or item.message_id in source_conversations
                    )
                    if row.id in personal_sources
                    else await _shared_evidence(db, row),
                )
                for row, view in zip(rows, views, strict=True)
            ]
        states = await claim_repo.states_known_at(db, rows=rows, known_at=known_at)
        return [
            replace(view, status=state.status, effective_to=state.effective_to)
            if (state := states.get(view.id)) is not None
            else view
            for view in views
        ]


async def profile_block(*, organization_id: UUID, scopes: Sequence[ClaimScope]) -> str:
    """The bounded standing profile for a private run, or an empty string."""
    async with get_db_context() as db:
        rows = await _claims.profile(db, organization_id=organization_id, scopes=scopes)
        return _claims.profile_text(rows)


class ShareRefused(Exception):
    """The run's person may not write to that wider scope."""


async def _may_write_wide(
    db: AsyncSession,
    *,
    organization_id: UUID,
    run_person: UUID | None,
    run_id: UUID | None,
    scope_key: str,
) -> None:
    """Refuse unless the run's person may change what the whole project or organization reads.

    A claim in the person's own scope is theirs to write; one in a project or in the
    organization is read by everybody there, so changing it needs the same authority as
    sharing into it: `projects:edit` on the project, `context:edit` for the organization.
    Reading it is no such authority - a viewer can recall an organization claim and may not
    rewrite it.

    A run an API key started acts with no more than that key's scopes, kept on the run,
    so the person's role is narrowed to them here as everywhere else (#3893).

    Raises:
        ShareRefused: Nobody is behind the run, the run named is not this organization's,
            or the person, narrowed to the run's key, lacks the permission.
    """
    if not scope_key.startswith((PROJECT_PREFIX, ORGANIZATION_PREFIX)):
        return
    member = await PrincipalService(db).for_agent_tool(
        organization_id, str(run_person) if run_person else None
    )
    if member is None:
        raise ShareRefused("Nobody who may change this is behind the run.")
    if run_id is not None:
        run = await db.get(AgentRun, run_id)
        # Its key's scopes are what bound the run: one we cannot read is one we cannot
        # honour, so a run that is gone, or another organization's, changes nothing wide.
        if run is None or run.organization_id != organization_id:
            raise ShareRefused("The run this came from is not on record.")
        if run.key_scopes is not None:
            ceiling = frozenset(Perm(scope) for scope in run.key_scopes if scope in Perm)
            member = replace(
                member,
                key_scopes=ceiling if member.key_scopes is None else ceiling & member.key_scopes,
            )
    if scope_key.startswith(ORGANIZATION_PREFIX):
        if PrincipalService.scope_for(member, Perm.CONTEXT_EDIT) != Scope.ALL:
            raise ShareRefused("Changing what the whole organization reads needs context:edit.")
        return
    project = await db.get(Project, UUID(scope_key.removeprefix(PROJECT_PREFIX)))
    if project is None or project.organization_id != organization_id:
        raise ShareRefused("This conversation is not in a project.")
    if not await resolve_access(db, member, project, Perm.PROJECTS_EDIT, resource_type=PROJECT):
        raise ShareRefused("You may not edit this project.")


async def correct(
    *,
    organization_id: UUID,
    claim_id: UUID,
    scopes: Sequence[ClaimScope],
    statement: str,
    author_user_id: UUID,
    effective_from: datetime | None,
    run_id: UUID | None,
    conversation_id: UUID | None,
    agent_id: UUID | None,
    value: MemoryValue | None = None,
) -> ClaimView | None:
    """An agent's record of a person's correction, in a scope they may read; `None` if none.

    Stored as an `agent` claim naming the run and conversation it came from, and
    audited, because the run may have acted on text it read rather than on the
    person's word.

    Raises:
        ShareRefused: The claim is one the whole project or organization reads and the
            person may not change it.
        ErasedDuringRun: The claim's store was erased after `run_id` started.
    """
    async with get_db_context() as db:
        claim = await claim_repo.get(db, organization_id=organization_id, claim_id=claim_id)
        allowed = {(scope.scope_key, scope.agent_id) for scope in scopes}
        if (
            claim is None
            or (claim.scope_key, claim.agent_id) not in allowed
            or not _claims.mutable(claim)
        ):
            # An id from an earlier `recall` can name a claim since corrected, merged or
            # retracted; correcting it would supersede the current one beside it.
            return None
        if not await person_still_exists(db, claim.scope_key):
            return None
        await refuse_if_erased_during_run(
            db, owner_key=claim.scope_key, agent_id=claim.agent_id, run_id=run_id
        )
        await _may_write_wide(
            db,
            organization_id=organization_id,
            run_person=author_user_id,
            run_id=run_id,
            scope_key=claim.scope_key,
        )
        try:
            fixed = await _claims.correct(
                db,
                claim=claim,
                statement=statement,
                value=value,
                author_user_id=author_user_id,
                effective_from=effective_from,
                origin="agent",
                run_id=run_id,
                conversation_id=conversation_id,
            )
        except ConflictError as exc:
            raise ShareRefused(exc.message) from exc
        await record_audit(
            db,
            actor_user_id=author_user_id,
            organization_id=organization_id,
            action="memory.claim.corrected",
            target_type="memory_claim",
            target_id=str(claim_id),
            # Never the statements: an entry holding what it corrected keeps it.
            details={
                "replacement": str(fixed.id),
                "scope": claim.scope_key.split(":", 1)[0],
                "run_id": None if run_id is None else str(run_id),
                "agent_id": None if agent_id is None else str(agent_id),
            },
        )
        return _view(fixed)


async def share(
    *,
    organization_id: UUID,
    claim_id: UUID,
    scopes: Sequence[ClaimScope],
    to: str,
    run_person: UUID | None,
    run_id: UUID | None,
    conversation_id: UUID | None,
) -> ClaimView | None:
    """Copy a claim into the project or the organization, on an authorized person's say-so.

    Raises:
        ShareRefused: there is no person behind the run, they lack the permission
            for that audience (narrowed to the scopes of the key that started
            `run_id`), or the conversation is not in a project.
    """
    async with get_db_context() as db:
        claim = await claim_repo.get(db, organization_id=organization_id, claim_id=claim_id)
        allowed = {(scope.scope_key, scope.agent_id) for scope in scopes}
        if (
            claim is None
            or (claim.scope_key, claim.agent_id) not in allowed
            or not _claims.mutable(claim)
        ):
            return None
        if run_person is None:
            raise ShareRefused("Nobody who may share this is behind the run.")
        if to == "organization":
            target = ClaimScope(organization_owner_key(organization_id), None)
        else:
            project_id = await db.scalar(
                select(Conversation.project_id).where(Conversation.id == conversation_id)
            )
            if project_id is None:
                raise ShareRefused("This conversation is not in a project.")
            target = ClaimScope(project_owner_key(project_id), None)
        if (claim.scope_key, claim.agent_id) == (target.scope_key, target.agent_id):
            raise ShareRefused("The claim is already in that scope.")
        await _may_write_wide(
            db,
            organization_id=organization_id,
            run_person=run_person,
            run_id=run_id,
            scope_key=target.scope_key,
        )
        try:
            shared = await _claims.share(
                db,
                claim=claim,
                to=target,
                author_user_id=run_person,
                conversation_id=conversation_id,
            )
        except ConflictError as exc:
            raise ShareRefused(exc.message) from exc
        return _view(shared)


async def claim_for_approval(
    *, organization_id: UUID, claim_id: UUID, scopes: Sequence[ClaimScope]
) -> ClaimView | None:
    """The live claim a parked call names, if it is in a scope the run reads; else `None`.

    Read for the person deciding the call, so it answers only what `correct` and
    `share` would act on: a claim since corrected, merged or retracted is `None`.
    """
    async with get_db_context() as db:
        claim = await claim_repo.get(db, organization_id=organization_id, claim_id=claim_id)
        allowed = {(scope.scope_key, scope.agent_id) for scope in scopes}
        if (
            claim is None
            or (claim.scope_key, claim.agent_id) not in allowed
            or not _claims.mutable(claim)
        ):
            return None
        return _view(claim)
