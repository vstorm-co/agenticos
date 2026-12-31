"""Maintenance edits only consented Notes and leaves an undoable history."""

import json
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, ConflictError, NotFoundError
from app.core.memory_keys import person_owner_key
from app.core.permissions import OrgRoleName
from app.db.models.agent import Agent, AgentVersion
from app.db.models.agent_run import AgentRun, RunStatus
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.conversation import Conversation, Message
from app.db.models.conversation_share import ConversationShare
from app.db.models.memory import AgentMemoryFile, MemoryNoteRevision
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.user import User
from app.repositories import memory_repo
from app.repositories.memory_claim import ClaimScope
from app.schemas.memory import (
    MemoryNoteAutoUpdate,
    MemoryNoteCreate,
    MemoryNoteEdit,
    MemoryNoteRestore,
)
from app.services.authz.types import Credential, Execution, Principal
from app.services.memory import MemoryService, extraction, runtime

pytestmark = [pytest.mark.anyio, pytest.mark.security]

QUOTE = "Use the rollout checklist at the next handoff."


@dataclass(frozen=True)
class World:
    owner: Principal
    agent_id: UUID
    version_id: UUID
    note: AgentMemoryFile


async def world(db: AsyncSession) -> World:
    user = User(email=f"{uuid4()}@example.test")
    db.add(user)
    await db.flush()
    org = Organization(name="Atlas", slug=f"atlas-{uuid4()}", created_by_user_id=user.id)
    db.add(org)
    await db.flush()
    agent = Agent(name="Helper", slug="helper", organization_id=org.id)
    db.add_all([agent, OrganizationMember(organization_id=org.id, user_id=user.id, role="owner")])
    await db.flush()
    version = AgentVersion(
        organization_id=org.id,
        agent_id=agent.id,
        version=1,
        spec={"name": "Assistant", "capabilities": [{"id": "memory_files"}]},
    )
    db.add(version)
    note = await memory_repo.create(
        db,
        organization_id=org.id,
        agent_id=agent.id,
        owner_key=person_owner_key(user.id),
        name="rollout",
        description=None,
        content="Initial content",
        content_format="md",
        kind="note",
    )
    await db.commit()
    return World(
        Principal(
            user_id=user.id,
            organization_id=org.id,
            active_member_role=OrgRoleName.OWNER,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        ),
        agent.id,
        version.id,
        note,
    )


async def session(
    db: AsyncSession, data: World, *, at: datetime, content: str = QUOTE
) -> tuple[UUID, UUID]:
    ctx = data.owner
    conversation = Conversation(user_id=ctx.subject_id, organization_id=ctx.organization_id)
    db.add(conversation)
    await db.flush()
    run = AgentRun(
        organization_id=ctx.organization_id,
        user_id=ctx.subject_id,
        agent_id=data.agent_id,
        agent_version_id=data.version_id,
        conversation_id=conversation.id,
        status=RunStatus.COMPLETED.value,
        started_at=datetime.now(UTC),
    )
    db.add(run)
    await db.flush()
    message = Message(
        conversation_id=conversation.id, role="user", content=content, created_at=at, run_id=run.id
    )
    db.add(message)
    await db.commit()
    return run.id, message.id


async def test_note_overwrite_requires_consent_and_restores_the_prior_body(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = await world(db)
    svc = MemoryService(db)
    note = data.note
    now = datetime.now(UTC)
    run, _ = await session(db, data, at=now - timedelta(days=1))
    seen: list[list[dict[str, str]]] = []

    async def think(_self, _ctx, *, prompt, output_type, **_kwargs):
        seen.append(json.loads(prompt)["notes"])
        return output_type.model_validate(
            {
                "note": {
                    "action": "update",
                    "before": "Initial content",
                    "name": note.name,
                    "content": "New checklist",
                    "evidence": QUOTE,
                }
            }
        )

    monkeypatch.setattr(extraction.ProactiveThinker, "think", think)
    await extraction.extract(db, data.owner.organization_id, run)
    assert seen == [[]]
    assert note.content == "Initial content"
    assert not note.auto_update

    enabled = await svc.set_note_auto_update(
        data.owner, note.id, MemoryNoteAutoUpdate(enabled=True, expected_updated_at=note.updated_at)
    )
    assert enabled.auto_update is True
    await db.commit()
    newer, source = await session(db, data, at=datetime.now(UTC))
    await extraction.extract(db, data.owner.organization_id, newer)
    assert seen[-1] == [{"name": note.name, "content": "Initial content"}]
    assert note.content == "New checklist"
    assert note.maintenance_source_message_id == source

    await extraction.extract(db, data.owner.organization_id, newer)
    page = await svc.note_revisions(data.owner, note.id, skip=0, limit=5)
    assert page.total == 1
    assert page.items[0].content == "Initial content"
    assert page.items[0].changed_by == "maintenance"
    assert page.items[0].source_conversation_id is not None
    assert (
        await memory_repo.note_revision_sources(
            db, organization_id=data.owner.organization_id, owner_id=uuid4(), message_ids=[source]
        )
        == {}
    )

    restored = await svc.restore_note_revision(
        data.owner,
        note.id,
        page.items[0].id,
        MemoryNoteRestore(expected_updated_at=note.updated_at),
    )
    assert restored.content == "Initial content"
    await db.commit()
    await extraction.extract(db, data.owner.organization_id, run)
    assert note.content == "Initial content"
    revisions = await svc.note_revisions(data.owner, note.id, skip=0, limit=5)
    assert [row.content for row in revisions.items] == ["New checklist", "Initial content"]

    outsider = Principal(
        user_id=uuid4(),
        organization_id=data.owner.organization_id,
        active_member_role=OrgRoleName.OWNER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    with pytest.raises(NotFoundError):
        await svc.note_revisions(outsider, note.id, skip=0, limit=5)
    with pytest.raises(ConflictError):
        await svc.restore_note_revision(
            data.owner, note.id, page.items[0].id, MemoryNoteRestore(expected_updated_at=None)
        )
    with pytest.raises(NotFoundError):
        await svc.restore_note_revision(
            data.owner, note.id, uuid4(), MemoryNoteRestore(expected_updated_at=note.updated_at)
        )
    await svc.delete_note(data.owner, note.id)
    assert not (await db.scalars(select(MemoryNoteRevision.id))).all()


async def test_maintenance_does_not_overwrite_a_change_during_the_model_call(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = await world(db)
    svc = MemoryService(db)
    note = data.note
    await svc.set_note_auto_update(
        data.owner, note.id, MemoryNoteAutoUpdate(enabled=True, expected_updated_at=note.updated_at)
    )
    await db.commit()
    run, _ = await session(db, data, at=datetime.now(UTC))

    async def think(_self, _ctx, *, output_type, **_kwargs):
        await svc.edit_note(
            data.owner,
            note.id,
            MemoryNoteEdit(content="Human correction", expected_updated_at=note.updated_at),
        )
        await db.commit()
        return output_type.model_validate(
            {
                "note": {
                    "action": "update",
                    "before": "Initial content",
                    "name": note.name,
                    "content": "Obsolete version",
                    "evidence": QUOTE,
                }
            }
        )

    monkeypatch.setattr(extraction.ProactiveThinker, "think", think)
    await extraction.extract(db, data.owner.organization_id, run)
    assert note.content == "Human correction"
    page = await svc.note_revisions(data.owner, note.id, skip=0, limit=5)
    assert [row.changed_by for row in page.items] == ["person"]


async def test_maintenance_can_create_a_private_note_and_cannot_replace_a_name_on_create(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = await world(db)
    run, source = await session(db, data, at=datetime.now(UTC))
    name = "handoff-checklist"
    quote = "Only the assistant said this."

    async def think(_self, _ctx, *, output_type, **_kwargs):
        return output_type.model_validate(
            {"note": {"action": "create", "name": name, "content": "New note", "evidence": quote}}
        )

    monkeypatch.setattr(extraction.ProactiveThinker, "think", think)
    await extraction.extract(db, data.owner.organization_id, run)
    assert await db.scalar(select(AgentMemoryFile).where(AgentMemoryFile.name == name)) is None
    quote = QUOTE
    await extraction.extract(db, data.owner.organization_id, run)
    await extraction.extract(db, data.owner.organization_id, run)
    note = (await db.scalars(select(AgentMemoryFile).where(AgentMemoryFile.name == name))).one()
    assert note.content == "New note"
    assert note.maintenance_source_message_id == source
    assert note.auto_update
    name = data.note.name
    await extraction.extract(db, data.owner.organization_id, run)
    assert data.note.content == "Initial content"


async def test_a_linked_note_only_accepts_objects_from_the_same_owner_store(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from contextlib import asynccontextmanager

    from app.repositories.memory_claim import ClaimScope
    from app.schemas.memory import MemoryObjectRef
    from app.services.memory import NoteObjectUnavailable, _native, claims

    data = await world(db)
    other = await world(db)
    owner_key = person_owner_key(data.owner.subject_id)

    async def save_object(source: World) -> UUID:
        save = await claims.remember(
            db,
            organization_id=source.owner.organization_id,
            scope=ClaimScope(person_owner_key(source.owner.subject_id)),
            statement="Atlas uses a private handoff.",
            subject="handoff",
            kind="fact",
            origin="person",
            conversation_id=None,
            run_id=None,
            object_ref=MemoryObjectRef(kind="company", name="Atlas"),
        )
        assert save.claim.object_id is not None
        return save.claim.object_id

    owned = await save_object(data)
    hidden = await save_object(other)
    await db.commit()

    @asynccontextmanager
    async def use_db():
        yield db

    monkeypatch.setattr(_native, "get_db_context", use_db)

    async def create(object_id: UUID) -> bool:
        return await _native.write_file(
            organization_id=data.owner.organization_id,
            agent_id=data.agent_id,
            owner_key=owner_key,
            name="atlas-handoff",
            content="Checklist",
            description=None,
            kind="note",
            run_id=None,
            object_id=object_id,
        )

    with pytest.raises(NoteObjectUnavailable):
        await create(hidden)
    assert await create(owned)
    page = await MemoryService(db).mine(data.owner, skip=0, limit=5)
    note = next(item for item in page.items if item.name == "atlas-handoff")
    assert note.object_id == owned


async def test_maintenance_respects_an_opt_out_during_the_model_call(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = await world(db)
    svc = MemoryService(db)
    note = data.note
    await svc.set_note_auto_update(
        data.owner, note.id, MemoryNoteAutoUpdate(enabled=True, expected_updated_at=note.updated_at)
    )
    await db.commit()
    run, _ = await session(db, data, at=datetime.now(UTC))

    async def think(_self, _ctx, *, output_type, **_kwargs):
        await svc.set_note_auto_update(
            data.owner,
            note.id,
            MemoryNoteAutoUpdate(enabled=False, expected_updated_at=note.updated_at),
        )
        await db.commit()
        return output_type.model_validate(
            {
                "note": {
                    "action": "update",
                    "before": "Initial content",
                    "name": note.name,
                    "content": "No consent",
                    "evidence": QUOTE,
                }
            }
        )

    monkeypatch.setattr(extraction.ProactiveThinker, "think", think)
    await extraction.extract(db, data.owner.organization_id, run)
    assert note.content == "Initial content"
    assert not note.auto_update


async def test_existing_automatic_note_cannot_be_blindly_overwritten_by_an_agent(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from contextlib import asynccontextmanager

    from app.services.memory import NoteChangedDuringRead, _native

    data = await world(db)
    note = data.note
    await MemoryService(db).set_note_auto_update(
        data.owner, note.id, MemoryNoteAutoUpdate(enabled=True, expected_updated_at=note.updated_at)
    )
    await db.commit()

    @asynccontextmanager
    async def use_db():
        yield db

    monkeypatch.setattr(_native, "get_db_context", use_db)
    with pytest.raises(NoteChangedDuringRead):
        await _native.edit_file(
            organization_id=data.owner.organization_id,
            agent_id=data.agent_id,
            owner_key=person_owner_key(data.owner.subject_id),
            name=note.name,
            content="Blind edit",
            run_id=None,
        )
    assert note.content == "Initial content"


async def test_an_older_relevant_note_is_considered_before_newer_unrelated_notes(
    db: AsyncSession,
) -> None:
    data = await world(db)
    owner_key = person_owner_key(data.owner.subject_id)
    note = data.note
    note.auto_update = True
    note.written_at = datetime.now(UTC) - timedelta(days=10)
    for suffix in range(5):
        await memory_repo.create(
            db,
            organization_id=data.owner.organization_id,
            agent_id=data.agent_id,
            owner_key=owner_key,
            name=f"unrelated-{suffix}",
            description=None,
            content="Design reference",
            content_format="md",
            kind="note",
            auto_update=True,
        )
    selected = await memory_repo.automatic_notes(
        db,
        organization_id=data.owner.organization_id,
        agent_id=data.agent_id,
        owner_key=owner_key,
        terms=["rollout", "checklist"],
        max_chars=4000,
        limit=1,
    )
    assert [item.id for item in selected] == [note.id]


async def test_a_fact_over_by_the_time_it_is_read_is_not_recorded(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = await world(db)
    quote = "I was in Lisbon last week. I prefer short answers."
    run, _ = await session(db, data, at=datetime.now(UTC), content=quote)
    past = (datetime.now(UTC) - timedelta(days=3)).date().isoformat()

    async def think(_self, _ctx, *, output_type, **_kwargs):
        return output_type.model_validate(
            {
                "claims": [
                    {
                        "statement": "In Lisbon",
                        "evidence": "I was in Lisbon last week.",
                        "until_date": past,
                    },
                    {"statement": "Prefers short answers", "evidence": "I prefer short answers."},
                ]
            }
        )

    monkeypatch.setattr(extraction.ProactiveThinker, "think", think)
    assert await extraction.extract(db, data.owner.organization_id, run) == 1
    page = await MemoryService(db).my_claims(data.owner, skip=0, limit=10, history=False)
    assert {claim.statement for claim in page.items} == {"Prefers short answers"}


async def test_one_session_can_record_the_same_property_on_distinct_projects(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = await world(db)
    quote = "Anna owns Atlas. Piotr owns Boreal."
    run, message_id = await session(db, data, at=datetime.now(UTC), content=quote)

    async def think(_self, _ctx, *, output_type, **_kwargs):
        return output_type.model_validate(
            {
                "claims": [
                    {
                        "statement": sentence,
                        "subject": "owner",
                        "evidence": sentence,
                        "object_ref": {"kind": "project", "name": project},
                    }
                    for sentence, project in [
                        ("Anna owns Atlas.", "Atlas"),
                        ("Piotr owns Boreal.", "Boreal"),
                    ]
                ]
            }
        )

    monkeypatch.setattr(extraction.ProactiveThinker, "think", think)
    assert await extraction.extract(db, data.owner.organization_id, run) == 2
    page = await MemoryService(db).my_claims(data.owner, skip=0, limit=10, history=False)
    assert {claim.statement for claim in page.items} == {"Anna owns Atlas.", "Piotr owns Boreal."}
    assert len({claim.object_id for claim in page.items} - {None}) == 2

    @asynccontextmanager
    async def current_db():
        yield db

    monkeypatch.setattr(runtime, "get_db_context", current_db)
    owner = data.owner.subject_id
    owner_key = person_owner_key(owner)

    async def recall_atlas(destination_id: UUID | None = None):
        return await runtime.recall(
            organization_id=data.owner.organization_id,
            scopes=[ClaimScope(owner_key, data.agent_id)],
            query="Atlas",
            reading_member=owner,
            include_conversation_links=True,
            destination_conversation_id=destination_id,
        )

    hits = await recall_atlas()
    (source,) = hits[0].evidence
    assert source.quote == "Anna owns Atlas."
    message = await db.get_one(Message, message_id)
    conversation_id = message.conversation_id
    assert source.source_url == (
        f"/chat?id={conversation_id}&message={message_id}&org={data.owner.organization_id}"
    )

    destination = Conversation(user_id=owner, organization_id=data.owner.organization_id)
    db.add(destination)
    await db.flush()
    assert (await recall_atlas(destination.id))[0].evidence
    share = ConversationShare(
        conversation_id=destination.id, shared_by=owner, share_token="public", permission="view"
    )
    db.add(share)
    await db.flush()
    assert (await recall_atlas(destination.id))[0].evidence == ()

    conversation = await db.get_one(Conversation, conversation_id)
    conversation.user_id = None
    await db.flush()
    assert (await recall_atlas())[0].evidence == ()
    notes = await runtime.find_notes(
        organization_id=data.owner.organization_id,
        agent_id=data.agent_id,
        owner_key=owner_key,
        query="initial",
        object_id=None,
        reading_member=owner,
    )
    assert [note.name for note in notes] == [data.note.name]
    outsider = uuid4()
    assert (
        await runtime.find_notes(
            organization_id=data.owner.organization_id,
            agent_id=data.agent_id,
            owner_key=person_owner_key(outsider),
            query="initial",
            object_id=None,
            reading_member=outsider,
        )
        == []
    )


async def test_note_consent_rejects_stale_revisions_and_oversized_bodies(db: AsyncSession) -> None:
    data = await world(db)
    svc = MemoryService(db)
    note = data.note

    with pytest.raises(ConflictError, match="note changed"):
        await svc.set_note_auto_update(
            data.owner,
            note.id,
            MemoryNoteAutoUpdate(enabled=True, expected_updated_at=datetime.now(UTC)),
        )
    note.content = "x" * 4001
    await db.flush()
    await db.refresh(note)
    revision = note.updated_at
    with pytest.raises(ConflictError, match="at most 4000 characters"):
        await svc.set_note_auto_update(
            data.owner,
            note.id,
            MemoryNoteAutoUpdate(enabled=True, expected_updated_at=revision),
        )

    # A retry of the current setting does not modify the consent revision.
    again = await svc.set_note_auto_update(
        data.owner,
        note.id,
        MemoryNoteAutoUpdate(enabled=False, expected_updated_at=revision),
    )
    assert again.updated_at == revision and not again.auto_update
    audited = await db.scalar(
        select(func.count())
        .select_from(AppAdminAuditLog)
        .where(
            AppAdminAuditLog.action == "memory.note.auto_update",
            AppAdminAuditLog.target_id == str(note.id),
        )
    )
    assert audited == 0


async def test_blank_maintenance_output_does_not_create_or_version_notes(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = await world(db)
    run, _ = await session(db, data, at=datetime.now(UTC))

    async def think(_self, _ctx, *, output_type, **_kwargs):
        return output_type.model_validate(
            {"note": {"action": "create", "name": "blank", "content": "  ", "evidence": QUOTE}}
        )

    monkeypatch.setattr(extraction.ProactiveThinker, "think", think)
    await extraction.extract(db, data.owner.organization_id, run)
    listing = await MemoryService(db).mine(data.owner, skip=0, limit=10)
    assert [note.name for note in listing.items] == ["rollout"]
    assert await db.scalar(select(MemoryNoteRevision.id)) is None


async def test_unchanged_note_has_no_new_revision_and_candidates_can_be_unranked(
    db: AsyncSession,
) -> None:
    data = await world(db)
    note = data.note
    await memory_repo.replace_content(db, file=note, content=note.content, changed_by="person")
    assert await db.scalar(select(MemoryNoteRevision.id)) is None
    note.auto_update = True
    await db.flush()
    candidates = await memory_repo.automatic_notes(
        db,
        organization_id=data.owner.organization_id,
        agent_id=data.agent_id,
        owner_key=person_owner_key(data.owner.subject_id),
        terms=[],
        max_chars=4000,
        limit=4,
    )
    assert [row.id for row in candidates] == [note.id]


async def test_a_note_keeps_only_its_newest_earlier_bodies(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each edit keeps a whole earlier body, so the history is bounded per note."""
    monkeypatch.setattr(memory_repo, "MAX_NOTE_REVISIONS", 3)
    data = await world(db)
    note = data.note
    first = note.content
    for body in ("one", "two", "three", "four", "five"):
        await memory_repo.replace_content(db, file=note, content=body, changed_by="person")

    kept, total = await memory_repo.note_revisions(
        db, organization_id=note.organization_id, note_id=note.id, skip=0, limit=10
    )
    assert total == 3
    assert [row.content for row in kept] == ["four", "three", "two"]
    assert first not in {row.content for row in kept}


async def test_a_person_s_own_notes_stop_at_their_allowance(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A note of 100,000 characters per request with no total let one member fill the
    shared database. Creating, correcting and restoring count against one allowance,
    and the bodies a history keeps count too, so shrinking a note frees nothing."""
    from app.services.memory import facade

    monkeypatch.setattr(facade, "MAX_PERSONAL_NOTE_CHARS", 59)
    data = await world(db)
    svc = MemoryService(db)
    await svc.create_note(
        data.owner, MemoryNoteCreate(agent_id=data.agent_id, name="second", content="x" * 20)
    )
    with pytest.raises(BadRequestError) as full:
        await svc.create_note(
            data.owner, MemoryNoteCreate(agent_id=data.agent_id, name="third", content="y" * 30)
        )
    assert full.value.details == {"used": 35, "limit": 59}

    note = data.note
    # The 15-character body it replaces stays in the history: 20 + 10 + 15 kept.
    edited = await svc.edit_note(
        data.owner,
        note.id,
        MemoryNoteEdit(content="z" * 10, expected_updated_at=note.updated_at),
    )
    assert (
        await memory_repo.personal_note_chars(
            db, organization_id=data.owner.organization_id, owner_key=note.owner_key
        )
        == 45
    )
    with pytest.raises(BadRequestError):
        await svc.edit_note(
            data.owner,
            note.id,
            MemoryNoteEdit(content="z" * 16, expected_updated_at=edited.updated_at),
        )
    (earlier,), _ = await memory_repo.note_revisions(
        db, organization_id=note.organization_id, note_id=note.id, skip=0, limit=10
    )
    with pytest.raises(BadRequestError):
        await svc.restore_note_revision(
            data.owner,
            note.id,
            earlier.id,
            MemoryNoteRestore(expected_updated_at=edited.updated_at),
        )


@pytest.mark.parametrize(
    ("body", "before", "replacement"),
    [
        ("Initial content\nInitial content", "Initial content", "New checklist"),
        ("Initial content", "Initial content", "Initial content"),
        ("Initial content\nPreserve this section", "Initial content", "x" * 4000),
    ],
)
async def test_maintenance_preserves_the_note_when_a_patch_is_ambiguous_or_over_budget(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch, body: str, before: str, replacement: str
) -> None:
    data = await world(db)
    note = data.note
    note.content = body
    note.auto_update = True
    await db.commit()
    run, _ = await session(db, data, at=datetime.now(UTC))

    async def think(_self, _ctx, *, output_type, **_kwargs):
        return output_type.model_validate(
            {
                "note": {
                    "action": "update",
                    "name": note.name,
                    "before": before,
                    "content": replacement,
                    "evidence": QUOTE,
                }
            }
        )

    monkeypatch.setattr(extraction.ProactiveThinker, "think", think)
    await extraction.extract(db, data.owner.organization_id, run)
    assert note.content == body
    assert await db.scalar(select(MemoryNoteRevision.id)) is None


async def test_maintenance_stops_at_the_person_s_note_allowance(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#3959 review: maintenance created and rewrote notes past the allowance that
    then refused the person's own saves."""
    from app.services.memory import facade

    data = await world(db)
    note = data.note
    note.auto_update = True
    await db.commit()
    used = await memory_repo.personal_note_chars(
        db, organization_id=data.owner.organization_id, owner_key=note.owner_key
    )
    monkeypatch.setattr(facade, "MAX_PERSONAL_NOTE_CHARS", used + 3)
    run, _ = await session(db, data, at=datetime.now(UTC))
    changes = [
        {"action": "create", "name": "fresh-note", "content": "New note", "evidence": QUOTE},
        {
            "action": "update",
            "name": note.name,
            "before": "Initial",
            "content": "Changed",
            "evidence": QUOTE,
        },
    ]

    for change in changes:

        async def think(_self, _ctx, *, output_type, _change=change, **_kwargs):
            return output_type.model_validate({"note": _change})

        monkeypatch.setattr(extraction.ProactiveThinker, "think", think)
        await extraction.extract(db, data.owner.organization_id, run)

    assert (
        await db.scalar(select(AgentMemoryFile).where(AgentMemoryFile.name == "fresh-note")) is None
    )
    assert note.content == "Initial content"
