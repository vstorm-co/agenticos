"""Older editions are left out of every search, in the store's own statement (#4304)."""

import uuid
from collections.abc import Sequence

import pytest
from sqlalchemy import event, text, update
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.models.rag_document import DocumentStatus, RAGDocument
from app.schemas.document_group import EditionQuery, GroupingChange
from app.services.document_group import DocumentGroupService
from app.services.rag.filters import (
    DocumentSelection,
    RetrievalFilters,
    TenantScope,
    UnscopedScope,
    compose,
)
from app.services.rag.overlay import KnowledgeOverlay, OverlayDocument, with_overlay
from tests.integration.editions_world import World
from tests.integration.test_document_groups import change, confirmed, owner

pytestmark = pytest.mark.anyio


@pytest.fixture
async def world(engine: AsyncEngine) -> World:
    return await World(engine).open()


async def _editions(world: World, count: int = 3) -> list[RAGDocument]:
    """The house rules in several editions, each nearer to the question than the catering page."""
    return [
        await world.add(
            f"House rules {2020 + n}.pdf", (f"Clear the hall, {2020 + n}", 0.9 + n / 100)
        )
        for n in range(count)
    ]


async def test_only_the_current_edition_is_returned_and_frees_the_slots(world: World) -> None:
    files = await _editions(world)
    await world.add("Catering.pdf", ("Late-night catering", 0.5))
    assert "Late-night catering" not in await world.found(limit=3)
    await world.group("House rules", *files)
    assert await world.found(limit=3) == ["Clear the hall, 2022", "Late-night catering"]


async def test_an_ungrouped_file_is_always_searched(world: World) -> None:
    files = await _editions(world)
    await world.group("House rules", *files[:2])
    assert await world.found() == ["Clear the hall, 2022", "Clear the hall, 2021"]


async def test_files_at_one_place_are_all_searched(world: World) -> None:
    old, pdf, docx = await _editions(world)
    asked = change("House rules", [old, pdf, docx])
    asked.groups[0].files[2].position = 2
    async with world.factory() as db:
        service = DocumentGroupService(db)
        preview = await service.preview(world.ctx, world.kb.id, asked)
        await service.save(world.ctx, world.kb.id, confirmed(preview, asked))
        await db.commit()
    assert await world.found() == ["Clear the hall, 2022", "Clear the hall, 2021"]


async def test_a_newer_edition_takes_over_once_indexed_and_deleting_it_brings_the_older_back(
    world: World,
) -> None:
    old, current = await _editions(world, 2)
    row_id = await world.open_row("House rules 2030.pdf")
    await world.group("House rules", old, current, await world.row(row_id))
    assert await world.found() == ["Clear the hall, 2021"], "nothing of the new one is searchable"

    vector_id = await world.write("House rules 2030.pdf", [("New hall", 0.7)], row_id=row_id)
    await world.settle(row_id, vector_id)
    assert await world.found() == ["New hall"]

    async with world.factory() as db:
        await db.delete(await db.get_one(RAGDocument, row_id))
        await db.commit()
    await world.store.delete_document(world.kb.collection_name, vector_id, world.kb.vector_scope)
    assert await world.found() == ["Clear the hall, 2021"]


@pytest.mark.parametrize("status", [DocumentStatus.PROCESSING, DocumentStatus.ERROR])
async def test_retrying_pictures_or_a_failed_upload_changes_nothing(
    world: World, status: DocumentStatus
) -> None:
    """A status says how an attempt is going, not whether the stored chunks can be searched."""
    old, current = await _editions(world, 2)
    await world.group("House rules", old, current)
    async with world.factory() as db:
        await db.execute(
            update(RAGDocument).where(RAGDocument.id == current.id).values(status=status)
        )
        await db.commit()
    assert await world.found() == ["Clear the hall, 2021"]


async def test_indexing_the_current_edition_again_never_leaves_no_edition(world: World) -> None:
    """Chunks and rows are written in turn, so each step between them is a search somebody runs."""
    old, current = await _editions(world, 2)
    await world.group("House rules", old, current)
    row_id = await world.open_row(current.filename)

    vector_id = await world.write(current.filename, [("Clear it, 2021 again", 0.95)], row_id=row_id)
    assert set(await world.found()) == {"Clear it, 2021 again", "Clear the hall, 2021"}
    assert current.vector_document_id is not None
    await world.store.delete_document(
        world.kb.collection_name, current.vector_document_id, world.kb.vector_scope
    )
    assert await world.found() == ["Clear it, 2021 again"]
    await world.settle(row_id, vector_id, replaced=current.vector_document_id)
    assert await world.found() == ["Clear it, 2021 again"]


async def test_a_gap_draft_is_still_found(world: World) -> None:
    """A draft has no stored document, so its id is null in the statement."""
    await world.group("House rules", *await _editions(world, 2))
    assert world.kb.organization_id is not None
    draft = OverlayDocument(
        topic_id=uuid.uuid4(),
        organization_id=world.kb.organization_id,
        collection_name=world.kb.collection_name,
        title="Proposed answer",
        content="The hall must be cleared by 23:00.",
    )
    with with_overlay(KnowledgeOverlay((draft,))):
        assert set(await world.found()) == {draft.content, "Clear the hall, 2021"}
        only = frozenset({"no such document"})
        assert await world.found(selection=DocumentSelection(only=only)) == []
        with_drafts = DocumentSelection(only=only, or_drafts=True)
        assert await world.found(selection=with_drafts) == [draft.content]


async def test_an_empty_selection_matches_nothing(world: World) -> None:
    await _editions(world, 2)
    assert await world.found(selection=DocumentSelection(only=frozenset())) == []


async def test_parent_doc_id_of_an_older_edition_still_answers(world: World) -> None:
    old, current = await _editions(world, 2)
    await world.group("House rules", old, current)
    filters = RetrievalFilters.model_validate({"parent_doc_id": old.vector_document_id})
    assert await world.found(filters=filters) == ["Clear the hall, 2020"]


async def test_the_newest_is_chosen_before_the_other_filters(world: World) -> None:
    old = await world.add("House rules 2020.txt", ("Clear the hall, 2020", 0.9))
    current = await world.add("House rules 2021.pdf", ("Clear the hall, 2021", 0.9))
    await world.group("House rules", old, current)
    assert await world.found(filters=RetrievalFilters(source=["upload"])) == []
    async with world.factory() as db:
        await db.execute(
            text(
                f"UPDATE rag_{world.kb.collection_name} SET metadata = metadata || "  # noqa: S608
                "jsonb_build_object('source', 'upload') WHERE parent_doc_id = :id"
            ),
            {"id": old.vector_document_id},
        )
        await db.commit()
    assert await world.found(filters=RetrievalFilters(source=["upload"])) == []


async def test_an_operators_unscoped_search_reads_everything(world: World) -> None:
    await world.group("House rules", *await _editions(world, 2))
    results = await world.service.retrieve(
        "x", world.kb.collection_name, scope=UnscopedScope(), limit=5
    )
    assert len(results) == 2


@pytest.mark.security
async def test_two_bases_with_one_collection_name_keep_their_own_groups(world: World) -> None:
    twin = await world.another_base(collection=world.kb.collection_name)
    mine = await _editions(world, 2)
    theirs = [
        await world.add(f"r {n}.pdf", (f"Twin {n}", 0.8 + n / 100), kb=twin) for n in range(2)
    ]
    await world.group("House rules", *theirs, kb=twin)
    assert len(await world.found()) == 2
    found = await world.service.retrieve(
        "x", twin.collection_name, scope=world.scope(twin), limit=5
    )
    assert [result.content for result in found] == ["Twin 1"]

    # An agent bound to both reads them as one scope, each with its own groups.
    both = world.scope().model_copy(update={"additional_knowledge_base_ids": (twin.id,)})
    found = await world.service.retrieve("x", twin.collection_name, scope=both, limit=5)
    assert {result.content for result in found} == {
        "Clear the hall, 2020",
        "Clear the hall, 2021",
        "Twin 1",
    }
    assert len(mine) == 2


@pytest.mark.security
async def test_another_organizations_group_hides_nothing(world: World) -> None:
    await _editions(world, 2)
    async with world.factory() as db:
        stranger = await owner(db)
        await db.commit()
    foreign = await world.another_base(ctx=stranger, collection=world.kb.collection_name)
    files = [await world.add(f"r {n}.pdf", (f"Theirs {n}", 0.99), kb=foreign) for n in range(2)]
    await world.group("House rules", *files, kb=foreign, ctx=stranger)
    assert await world.found() == ["Clear the hall, 2021", "Clear the hall, 2020"]


@pytest.mark.security
async def test_an_edition_the_caller_may_not_read_is_neither_named_nor_counted(
    world: World,
) -> None:
    old, middle, secret = await _editions(world)
    await world.group("House rules", old, middle, secret)
    scope = world.scope().model_copy(
        update={
            "authorized_document_ids": frozenset(
                {old.vector_document_id, middle.vector_document_id}
            )
        }
    )
    older = await world.store.older_editions(world.kb.collection_name, scope)
    assert [(o.document_id, o.current_ids) for o in older] == [
        (old.vector_document_id, (middle.vector_document_id,))
    ]


async def test_a_copy_placed_earlier_is_left_out(world: World) -> None:
    original = await world.add("House rules.pdf", ("Clear the hall by 23:00", 0.9))
    copy = await world.add("Copy of house rules.pdf", ("Clear the hall by 23:00.", 0.9))
    await world.group("House rules", copy, original)
    assert await world.found() == ["Clear the hall by 23:00"]


async def test_without_groups_the_statement_and_the_results_are_unchanged(
    world: World, engine: AsyncEngine
) -> None:
    await _editions(world)
    statements: list[str] = []

    def seen(_conn: object, _cursor: object, statement: str, *_rest: object) -> None:
        if "<=>" in statement:
            statements.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", seen)
    try:
        by_default = await world.found()
        query = compose(world.scope(), None)
        before = await world.store.search(world.kb.collection_name, "x", query, limit=10)
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", seen)
    assert by_default == [result.content for result in before]
    assert statements[0] == statements[1]
    assert "parent_doc_id =" not in statements[0] and "ALL" not in statements[0]


async def test_several_collections_each_leave_out_their_own(world: World) -> None:
    other = await world.another_base()
    await world.group("House rules", *await _editions(world, 2))
    menus = [
        await world.add(f"Menu {n}.pdf", (f"Menu {n}", 0.5 + n / 10), kb=other) for n in range(2)
    ]
    await world.group("Menu", *menus, kb=other)
    names = [world.kb.collection_name, other.collection_name]
    scopes = {names[0]: world.scope(), names[1]: world.scope(other)}
    found = await world.service.retrieve_multi("x", names, scopes=scopes)
    assert [result.content for result in found] == ["Clear the hall, 2021", "Menu 1"]
    chosen = {names[1]: DocumentSelection(only=frozenset({menus[0].vector_document_id or ""}))}
    found = await world.service.retrieve_multi("x", names, scopes=scopes, selections=chosen)
    assert [result.content for result in found] == ["Clear the hall, 2021", "Menu 0"]


async def test_a_scope_that_names_no_base_has_no_editions(world: World) -> None:
    await world.group("House rules", *await _editions(world, 2))
    assert world.kb.organization_id is not None
    scope = TenantScope(organization_id=world.kb.organization_id)
    assert await world.store.older_editions(world.kb.collection_name, scope) == ()


@pytest.mark.parametrize("order", [(0, 1, 2), (2, 0, 1), (1, 2, 0)])
async def test_what_the_preview_marks_as_searched_is_what_a_search_returns(
    world: World, order: Sequence[int]
) -> None:
    files = await _editions(world)
    await world.add("Catering.pdf", ("Late-night catering", 0.5))
    unindexed = await world.row(await world.open_row("House rules 2031.pdf"))
    asked = change("House rules", [*(files[n] for n in order), unindexed])
    async with world.factory() as db:
        service = DocumentGroupService(db)
        preview = await service.preview(world.ctx, world.kb.id, asked)
        await service.save(world.ctx, world.kb.id, confirmed(preview, asked))
        await db.commit()
        overview = await service.overview(world.ctx, world.kb.id, EditionQuery())
    shown = {f.filename: f.searched_after for f in preview.groups[0].files}
    shown |= {f.filename: f.searched_after for f in preview.unmatched}
    results = await world.service.retrieve(
        "x", world.kb.collection_name, scope=world.scope(), limit=10
    )
    found = {str(result.metadata["filename"]) for result in results}
    assert found == {name for name, searched in shown.items() if searched}
    assert [f.searched_now for f in overview.groups[0].files] == [
        f.searched_after for f in preview.groups[0].files
    ]


async def test_breaking_a_document_up_brings_every_edition_back(world: World) -> None:
    await world.group("House rules", *await _editions(world))
    async with world.factory() as db:
        service = DocumentGroupService(db)
        (group,) = (await service.overview(world.ctx, world.kb.id, EditionQuery())).groups
        assert group.id is not None
        asked = GroupingChange(delete=[group.id])
        preview = await service.preview(world.ctx, world.kb.id, asked)
        await service.save(world.ctx, world.kb.id, confirmed(preview, asked))
        await db.commit()
    assert len(await world.found()) == 3
