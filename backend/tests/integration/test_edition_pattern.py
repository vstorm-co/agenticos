"""A name pattern groups files, in a preview and as they arrive, and never beats a person (#4304)."""

import asyncio
import uuid
from typing import Any
from unittest.mock import MagicMock

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.audit import AppAdminAuditLog
from app.core.exceptions import ConflictError
from app.core.permissions import AuthContext
from app.db.models.knowledge_base import KnowledgeBase
from app.db.models.rag_document import DocumentStatus, RAGDocument
from app.db.models.rag_document_claim import RAGDocumentClaim
from app.db.models.rag_document_group import RAGDocumentGroup
from app.db.models.sync_source import SyncSource
from app.repositories.rag_document import CollectionScope
from app.schemas.document_group import (
    EditionOverview,
    EditionQuery,
    GroupingChange,
    GroupingPreview,
    GroupingSave,
)
from app.services.document_group import DocumentGroupService
from app.services.rag.models import IngestionResult, IngestionStatus
from app.services.rag_document import RAGDocumentService
from app.services.sync_source import SyncSourceService
from app.worker.tasks import rag_tasks
from tests.integration.test_document_delete_mid_ingest import _until_a_statement_waits_on_a_lock
from tests.integration.test_document_groups import (
    base,
    change,
    confirmed,
    file,
    grouped,
    owner,
    place_of,
)

pytestmark = pytest.mark.anyio

LETTERS = {"template": "{name} rev {version}", "order": "letters"}


def _with_pattern(preview: GroupingPreview, pattern: Any, **more: Any) -> GroupingSave:
    return GroupingSave.model_validate(
        {
            "groups": [group.model_dump() for group in preview.groups],
            "patterns": [] if pattern is None else [pattern],
            "preview_token": preview.preview_token,
            **more,
        }
    )


async def _set_up(
    db: AsyncSession, ctx: AuthContext, kb: KnowledgeBase, pattern: dict[str, Any]
) -> EditionOverview:
    """Preview and save a pattern, as somebody who changes nothing in the preview."""
    service = DocumentGroupService(db)
    preview = await service.preview(
        ctx, kb.id, GroupingChange.model_validate({"patterns": [pattern]})
    )
    return await service.save(ctx, kb.id, _with_pattern(preview, pattern))


async def _automatic(
    db: AsyncSession, pattern: dict[str, Any] | None = None
) -> tuple[AuthContext, KnowledgeBase]:
    ctx = await owner(db)
    kb = await base(db, ctx)
    await _set_up(db, ctx, kb, {**(pattern or LETTERS), "automatic": True})
    return ctx, kb


async def _settle(db: AsyncSession, row: RAGDocument, *, replaced: str | None = None) -> None:
    assert await RAGDocumentService(db).complete_ingestion(
        str(row.id),
        f"v-{uuid.uuid4().hex}",
        chunk_count=4,
        replaced_document_id=replaced,
        warnings=None,
        attempt=1,
    )


async def _arrives(db: AsyncSession, kb: KnowledgeBase, name: str, **more: Any) -> RAGDocument:
    """Index a new file, the way an upload and a sync both end."""
    row = await file(db, kb, name, indexed=False)
    await _settle(db, row, **more)
    await db.refresh(row)
    return row


async def _order(db: AsyncSession, kb: KnowledgeBase, ctx: AuthContext) -> dict[str, list[str]]:
    overview = await DocumentGroupService(db).overview(ctx, kb.id, EditionQuery())
    return {group.name: [f.filename for f in group.files] for group in overview.groups}


async def test_a_pattern_is_previewed_with_the_groups_it_makes_and_saved_with_them(
    db: AsyncSession,
) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    for name in ("House rules rev B.pdf", "House rules rev AA.pdf", "House rules rev Z.pdf"):
        await file(db, kb, name)
    await file(db, kb, "stray.pdf")
    waits = await file(db, kb, "House rules rev AB.pdf", indexed=False)
    service = DocumentGroupService(db)

    asked = GroupingChange.model_validate({"patterns": [LETTERS]})
    preview = await service.preview(ctx, kb.id, asked)

    (document,) = preview.groups
    assert (document.id, document.name) == (None, "House rules")
    assert [(f.label, f.searched_after, f.decided_by) for f in document.files] == [
        ("B", False, "pattern"),
        ("Z", False, "pattern"),
        ("AA", True, "pattern"),
    ]
    assert [f.filename for f in preview.unmatched] == ["stray.pdf"]
    assert (await service.overview(ctx, kb.id, EditionQuery())).patterns == []

    saved = await service.save(ctx, kb.id, _with_pattern(preview, LETTERS))

    assert [p.automatic for p in saved.patterns] == [False]
    assert [f.decided_by for f in saved.groups[0].files] == ["pattern"] * 3
    assert await place_of(db, waits) == (None, None, None), "it is not indexed yet"


async def test_without_a_pattern_or_with_the_switch_off_nothing_is_grouped(
    db: AsyncSession,
) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    first = await _arrives(db, kb, "House rules rev A.pdf")
    assert await place_of(db, first) == (None, None, None)
    await _set_up(db, ctx, kb, LETTERS)
    second = await _arrives(db, kb, "House rules rev B.pdf")
    assert await place_of(db, second) == (None, None, None)
    again = await DocumentGroupService(db).preview(
        ctx, kb.id, GroupingChange.model_validate({"patterns": [LETTERS]})
    )
    assert [f.filename for f in again.groups[0].files] == [
        "House rules rev A.pdf",
        "House rules rev B.pdf",
    ], "it is still proposed"


async def test_a_new_file_that_fits_joins_its_document_or_starts_one(db: AsyncSession) -> None:
    ctx, kb = await _automatic(db)
    first = await _arrives(db, kb, "House rules rev A.pdf")
    assert await place_of(db, first) == ("House rules", "pattern", 1)
    await _arrives(db, kb, "house_rules rev C.docx")
    late = await _arrives(db, kb, "House rules rev B.pdf")
    twin = await _arrives(db, kb, "House rules rev C.pdf")
    stray = await _arrives(db, kb, "Menu.pdf")
    assert await place_of(db, late) == ("House rules", "pattern", 2), (
        "late, and not the current one"
    )
    assert await place_of(db, twin) == ("House rules", "pattern", 3), "the same edition, both read"
    assert await place_of(db, stray) == (None, None, None)
    overview = await DocumentGroupService(db).overview(ctx, kb.id, EditionQuery())
    assert [f.searched_now for f in overview.groups[0].files] == [False, False, True, True]
    assert [f.filename for f in overview.waiting] == ["Menu.pdf"]


async def test_each_placement_is_audited_with_what_stopped_being_current(db: AsyncSession) -> None:
    _, kb = await _automatic(db)
    await _arrives(db, kb, "House rules rev A.pdf")
    await _arrives(db, kb, "House rules rev B.pdf")
    entries = (
        await db.scalars(
            select(AppAdminAuditLog)
            .where(AppAdminAuditLog.action == "knowledge_base.edition_placed")
            .order_by(AppAdminAuditLog.created_at)
        )
    ).all()
    assert {entry.actor_user_id for entry in entries} == {None}
    details = {entry.details["file"]: entry.details for entry in entries}
    assert details["House rules rev B.pdf"] == {
        "file": "House rules rev B.pdf",
        "document": "House rules",
        "label": "B",
        "no_longer_searched": ["House rules rev A.pdf"],
    }
    assert details["House rules rev A.pdf"]["no_longer_searched"] == []


async def test_a_place_after_a_name_without_an_edition_is_left_to_a_person(
    db: AsyncSession,
) -> None:
    """After "B final", nothing says whether C comes next, nor where a late B belongs."""
    ctx, kb = await _automatic(db)
    a, final = await file(db, kb, "House rules rev A.pdf"), await file(db, kb, "House final.pdf")
    await grouped(db, ctx, kb, "House rules", [a, final])
    for name in ("House rules rev C.pdf", "House rules rev B.pdf"):
        assert await place_of(db, await _arrives(db, kb, name)) == (None, None, None)
    assert await _order(db, kb, ctx) == {
        "House rules": ["House rules rev A.pdf", "House final.pdf"]
    }


async def test_a_name_without_an_edition_among_the_older_ones_is_no_obstacle(
    db: AsyncSession,
) -> None:
    ctx, kb = await _automatic(db)
    draft, b = await file(db, kb, "House draft.pdf"), await file(db, kb, "House rules rev B.pdf")
    await grouped(db, ctx, kb, "The house rules", [draft, b])
    c = await _arrives(db, kb, "House rules rev C.pdf")
    assert await place_of(db, c) == ("The house rules", "pattern", 3)
    assert (await place_of(db, draft))[1:] == ("person", 1)


@pytest.mark.parametrize("order", [["B", "A"], ["A", "A"]])
async def test_an_order_a_person_changed_is_not_continued(
    db: AsyncSession, order: list[str]
) -> None:
    ctx, kb = await _automatic(db)
    files = [await file(db, kb, f"House rules rev {letter}.pdf") for letter in order]
    await grouped(db, ctx, kb, "House rules", files)
    c = await _arrives(db, kb, "House rules rev C.pdf")
    assert await place_of(db, c) == (None, None, None)


async def test_two_editions_a_person_put_at_one_place_are_not_continued(db: AsyncSession) -> None:
    ctx, kb = await _automatic(db)
    a, b = [await file(db, kb, f"House rules rev {letter}.pdf") for letter in "AB"]
    asked = change("House rules", [a, b])
    asked.groups[0].files[1].position = 1
    service = DocumentGroupService(db)
    await service.save(ctx, kb.id, confirmed(await service.preview(ctx, kb.id, asked), asked))
    c = await _arrives(db, kb, "House rules rev C.pdf")
    assert await place_of(db, c) == (None, None, None)


async def test_a_document_found_twice_or_a_name_taken_leaves_the_file_waiting(
    db: AsyncSession,
) -> None:
    ctx, kb = await _automatic(db)
    a, b = [await file(db, kb, f"House rules rev {letter}.pdf") for letter in "AB"]
    await grouped(db, ctx, kb, "Rules one", [a])
    await grouped(db, ctx, kb, "Rules two", [b])
    c = await _arrives(db, kb, "House rules rev C.pdf")
    await grouped(db, ctx, kb, "menu", [await file(db, kb, "lunch.pdf")])
    menu = await _arrives(db, kb, "Menu rev A.pdf")
    for row in (c, menu):
        assert await place_of(db, row) == (None, None, None)
        assert row.status == DocumentStatus.DONE and row.vector_document_id


@pytest.mark.security
async def test_what_a_person_decided_is_never_changed(db: AsyncSession) -> None:
    ctx, kb = await _automatic(db)
    out = await _arrives(db, kb, "House rules rev A.pdf")
    service = DocumentGroupService(db)
    asked = GroupingChange(not_editions=[out.id])
    await service.save(ctx, kb.id, confirmed(await service.preview(ctx, kb.id, asked), asked))
    replaced = out.vector_document_id
    new = await file(db, kb, "House rules rev A.pdf", indexed=False)
    await _settle(db, new, replaced=replaced)
    assert await place_of(db, new) == (None, "person", None), "its replacement stays out too"
    preview = await service.preview(
        ctx, kb.id, GroupingChange.model_validate({"patterns": [LETTERS]})
    )
    assert preview.groups == []


async def test_what_a_person_changed_in_the_preview_is_theirs_and_the_rest_the_patterns(
    db: AsyncSession,
) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    rows = {n: await file(db, kb, f"House rules rev {n}.pdf") for n in "ABCD"}
    service = DocumentGroupService(db)
    pattern = {**LETTERS, "automatic": True}
    first = await service.preview(
        ctx, kb.id, GroupingChange.model_validate({"patterns": [pattern]})
    )
    (document,) = [group.model_dump() for group in first.groups]
    document["name"] = "Rules of the house"
    document["files"] = [f for f in document["files"] if f["label"] != "A"]
    document["files"][-1]["label"] = "D (draft)"
    edited = {"groups": [document], "not_editions": [rows["A"].id], "patterns": [pattern]}

    preview = await service.preview(ctx, kb.id, GroupingChange.model_validate(edited))
    saved = await service.save(
        ctx, kb.id, _with_pattern(preview, pattern, not_editions=[rows["A"].id])
    )

    assert [(f.label, f.decided_by) for f in saved.groups[0].files] == [
        ("B", "pattern"),
        ("C", "pattern"),
        ("D (draft)", "person"),
    ]
    assert await place_of(db, rows["A"]) == (None, "person", None)
    e = await _arrives(db, kb, "House rules rev E.pdf")
    assert await place_of(db, e) == ("Rules of the house", "pattern", 4)


async def test_files_moved_in_the_preview_are_a_persons(db: AsyncSession) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    for letter in "ABC":
        await file(db, kb, f"House rules rev {letter}.pdf")
    service = DocumentGroupService(db)
    first = await service.preview(
        ctx, kb.id, GroupingChange.model_validate({"patterns": [LETTERS]})
    )
    (document,) = [group.model_dump() for group in first.groups]
    a, b, _ = document["files"]
    a["position"], b["position"] = 2, 1
    preview = await service.preview(
        ctx, kb.id, GroupingChange.model_validate({"groups": [document], "patterns": [LETTERS]})
    )
    assert [(f.label, f.decided_by) for f in preview.groups[0].files] == [
        ("B", "person"),
        ("A", "person"),
        ("C", "pattern"),
    ]


async def test_adding_an_edition_by_hand_decides_about_no_other(db: AsyncSession) -> None:
    ctx, kb = await _automatic(db)
    a, c = [await _arrives(db, kb, f"House rules rev {letter}.pdf") for letter in "AC"]
    odd = await file(db, kb, "rules, second.pdf")
    service = DocumentGroupService(db)
    asked = change("House rules", [a, odd, c], group_id=a.document_group_id)
    for each, label in zip(asked.groups[0].files, ("A", "B", "C"), strict=True):
        each.label = label
    saved = await service.save(
        ctx, kb.id, confirmed(await service.preview(ctx, kb.id, asked), asked)
    )
    assert [(f.label, f.decided_by) for f in saved.groups[0].files] == [
        ("A", "pattern"),
        ("B", "person"),
        ("C", "pattern"),
    ]
    assert len(saved.patterns) == 1, "a change without a pattern keeps the one there is"


async def test_changing_or_removing_the_pattern_leaves_the_documents(db: AsyncSession) -> None:
    ctx, kb = await _automatic(db)
    for letter in "AB":
        await _arrives(db, kb, f"House rules rev {letter}.pdf")
    before = await _order(db, kb, ctx)
    dates = {"template": "{name} {version}", "order": "dates", "automatic": True}
    await _set_up(db, ctx, kb, dates)
    assert await _order(db, kb, ctx) == before
    service = DocumentGroupService(db)
    asked = GroupingChange.model_validate({"patterns": []})
    preview = await service.preview(ctx, kb.id, asked)
    saved = await service.save(ctx, kb.id, _with_pattern(preview, None))
    assert saved.patterns == [] and await _order(db, kb, ctx) == before
    c = await _arrives(db, kb, "House rules rev C.pdf")
    assert await place_of(db, c) == (None, None, None)


async def test_a_file_that_arrived_after_the_preview_is_placed_by_the_save_that_turns_it_on(
    db: AsyncSession,
) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    await file(db, kb, "House rules rev A.pdf")
    service = DocumentGroupService(db)
    for automatic in (False, True):
        pattern = {**LETTERS, "automatic": automatic}
        preview = await service.preview(
            ctx, kb.id, GroupingChange.model_validate({"patterns": [pattern]})
        )
        late = await file(db, kb, f"House rules rev {'C' if automatic else 'B'}.pdf")
        saved = await service.save(ctx, kb.id, _with_pattern(preview, pattern))
        assert (late.filename in [f.filename for f in saved.waiting]) is not automatic
    assert [f.label for f in saved.groups[0].files] == ["A", "B", "C"]


async def test_the_preview_is_good_for_its_own_pattern_only(db: AsyncSession) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    await file(db, kb, "House rules rev A.pdf")
    service = DocumentGroupService(db)
    preview = await service.preview(
        ctx, kb.id, GroupingChange.model_validate({"patterns": [LETTERS]})
    )
    with pytest.raises(ConflictError):
        await service.save(ctx, kb.id, _with_pattern(preview, {**LETTERS, "automatic": True}))


async def _renamed(db: AsyncSession, kb: KnowledgeBase, row: RAGDocument, name: str) -> None:
    """A sync found the file unchanged under another name."""
    source = SyncSource(
        name="Drive",
        connector_type="gdrive",
        collection_name=kb.collection_name,
        organization_id=kb.organization_id,
        knowledge_base_id=kb.id,
        config={},
    )
    db.add(source)
    await db.flush()
    db.add(RAGDocumentClaim(rag_document_id=row.id, sync_source_id=source.id))
    await db.flush()
    await db.refresh(row)
    assert row.vector_document_id is not None
    await RAGDocumentService(db).refresh_names(
        sync_source_id=source.id,
        scope=CollectionScope.of(kb),
        names={row.vector_document_id: name},
    )


async def test_a_file_uploaded_again_replaces_its_copy_and_keeps_the_order_going(
    db: AsyncSession,
) -> None:
    ctx, kb = await _automatic(db)
    first, again = [await _arrives(db, kb, "House rules rev C.pdf") for _ in range(2)]
    [group] = (await DocumentGroupService(db).overview(ctx, kb.id, EditionQuery())).groups
    assert {f.document_id: f.searched_now for f in group.files} == {
        first.id: False,
        again.id: True,
    }
    d = await _arrives(db, kb, "House rules rev D.pdf")
    assert await place_of(db, d) == ("House rules", "pattern", 2)


async def test_a_file_marked_as_a_duplicate_does_not_stop_the_pattern(db: AsyncSession) -> None:
    ctx, kb = await _automatic(db)
    rows = [await _arrives(db, kb, f"Rules rev {letter}.pdf") for letter in "ABC"]
    service = DocumentGroupService(db)
    [group] = (await service.overview(ctx, kb.id, EditionQuery())).groups
    places = {rows[0].id: 2, rows[1].id: 1, rows[2].id: 2}
    asked = GroupingChange.model_validate(
        {
            "groups": [
                {
                    "id": group.id,
                    "name": group.name,
                    "files": [
                        {
                            "document_id": row.id,
                            "label": row.edition_label,
                            "position": places[row.id],
                            "is_duplicate": row is rows[0],
                        }
                        for row in rows
                    ],
                }
            ]
        }
    )
    await service.save(ctx, kb.id, confirmed(await service.preview(ctx, kb.id, asked), asked))
    d = await _arrives(db, kb, "Rules rev D.pdf")
    assert await place_of(db, d) == ("Rules", "pattern", 3)


async def test_a_document_only_a_duplicate_is_left_of_goes_on_by_its_name(
    db: AsyncSession,
) -> None:
    _, kb = await _automatic(db)
    a = await _arrives(db, kb, "Rules rev A.pdf")
    a.edition_is_duplicate = True
    await db.flush()
    b = await _arrives(db, kb, "Rules rev B.pdf")
    assert await place_of(db, b) == ("Rules", "pattern", 2)


async def test_nothing_is_placed_while_editions_are_switched_off(db: AsyncSession) -> None:
    _, kb = await _automatic(db)
    kb.editions_enabled = False
    await db.flush()
    assert await place_of(db, await _arrives(db, kb, "Rules rev A.pdf")) == (None, None, None)


async def test_several_patterns_group_what_each_fits_and_only_the_automatic_ones_go_on(
    db: AsyncSession,
) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    for name in ("Rules rev A.pdf", "Rules rev B.pdf", "Prices v9.pdf", "Prices v10.pdf"):
        await file(db, kb, name)
    versions = {
        "kind": "regex",
        "template": r"(?P<name>.+) v(?P<version>\d+)",
        "order": "numbers",
    }
    service = DocumentGroupService(db)
    asked = {"patterns": [{**LETTERS, "automatic": True}, versions]}
    preview = await service.preview(ctx, kb.id, GroupingChange.model_validate(asked))
    saved = await service.save(
        ctx,
        kb.id,
        GroupingSave.model_validate(
            {
                "groups": [group.model_dump() for group in preview.groups],
                "preview_token": preview.preview_token,
                **asked,
            }
        ),
    )
    assert [p.kind for p in saved.patterns] == ["simple", "regex"]
    assert await _order(db, kb, ctx) == {
        "Prices": ["Prices v9.pdf", "Prices v10.pdf"],
        "Rules": ["Rules rev A.pdf", "Rules rev B.pdf"],
    }
    assert await place_of(db, await _arrives(db, kb, "Rules rev C.pdf")) == ("Rules", "pattern", 3)
    assert await place_of(db, await _arrives(db, kb, "Prices v11.pdf")) == (None, None, None)


async def test_a_renamed_file_is_placed_again_or_let_go(db: AsyncSession) -> None:
    ctx, kb = await _automatic(db)
    a, b = [await _arrives(db, kb, f"House rules rev {letter}.pdf") for letter in "AB"]
    await _renamed(db, kb, a, "House rules rev C.pdf")
    assert await place_of(db, a) == ("House rules", "pattern", 3)
    await _renamed(db, kb, a, "Something else.pdf")
    assert await place_of(db, a) == (None, None, None)
    await _renamed(db, kb, b, "Menu rev B.pdf")
    assert (await place_of(db, b))[0] == "Menu"
    assert list(await _order(db, kb, ctx)) == ["Menu"], "a document with no file left is gone"
    stray = await _arrives(db, kb, "odd.pdf")
    await _renamed(db, kb, stray, "Menu rev C.pdf")
    assert await place_of(db, stray) == ("Menu", "pattern", 2)


async def test_a_rename_tells_the_eval_suites_before_it_is_audited(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The audit chain is locked last: a file that finishes beside it queues the same suites first."""
    _, kb = await _automatic(db)
    row = await _arrives(db, kb, "House rules rev A.pdf")
    done: list[str] = []

    async def changed(_self: object, **_about: object) -> None:
        done.append("told")

    async def audited(*_args: object, **_entry: object) -> None:
        done.append("audited")

    monkeypatch.setattr("app.services.eval_suite.EvalSuiteService.dependency_changed", changed)
    monkeypatch.setattr("app.services.document_group.record_audit", audited)
    await _renamed(db, kb, row, "House rules rev B.pdf")
    assert done == ["told", "audited"]
    await _renamed(db, kb, row, "House rules rev B.pdf")
    assert done == ["told", "audited"], "nothing moved, so nobody is told"


async def test_a_renamed_file_that_a_person_placed_stays(db: AsyncSession) -> None:
    ctx, kb = await _automatic(db)
    a, b = await file(db, kb, "one.pdf"), await file(db, kb, "two.pdf")
    await grouped(db, ctx, kb, "House rules", [a, b])
    await _renamed(db, kb, a, "Menu rev Z.pdf")
    assert await place_of(db, a) == ("House rules", "person", 1)


async def test_a_file_renamed_and_changed_at_its_source_is_placed_by_its_new_name(
    db: AsyncSession,
) -> None:
    _, kb = await _automatic(db)
    old = await file(db, kb, "House rules rev A.pdf", indexed=False, source_path="gdrive://1")
    await _settle(db, old)
    await _arrives(db, kb, "House rules rev B.pdf")
    await db.refresh(old)
    new = await file(db, kb, "House rules rev C.pdf", indexed=False, source_path="gdrive://1")
    await _settle(db, new, replaced=old.vector_document_id)
    db.expire_all()
    assert await place_of(db, new) == ("House rules", "pattern", 3)


@pytest.mark.parametrize("broken", ["pattern", "write"])
async def test_a_failing_placement_leaves_the_file_indexed_and_waiting(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch, broken: str
) -> None:
    ctx, kb = await _automatic(db)
    if broken == "pattern":
        kb.edition_patterns = [{"template": "from an older release"}]
        await db.flush()
    else:

        async def fail(_db: AsyncSession, places: object) -> None:
            await _db.execute(select(func.no_such_function()))

        monkeypatch.setattr("app.repositories.rag_document_group.place", fail)
    row = await _arrives(db, kb, "House rules rev A.pdf")
    assert row.status == DocumentStatus.DONE and row.vector_document_id
    assert await place_of(db, row) == (None, None, None)
    assert (await db.scalars(select(RAGDocumentGroup))).all() == []
    assert ctx.organization_id == kb.organization_id


async def test_two_files_that_finish_at_once_start_one_document(engine: AsyncEngine) -> None:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        ctx, kb = await _automatic(db)
        rows = [
            await file(db, kb, f"House rules rev {letter}.pdf", indexed=False) for letter in "AB"
        ]
        await db.commit()

    async def finish(row: RAGDocument) -> None:
        async with factory() as db:
            await _settle(db, row)
            await db.commit()

    await asyncio.wait_for(asyncio.gather(*(finish(row) for row in rows)), 20)
    async with factory() as db:
        assert await _order(db, kb, ctx) == {
            "House rules": ["House rules rev A.pdf", "House rules rev B.pdf"]
        }


async def test_a_source_deleted_while_a_file_it_lists_is_placed_ends_both(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The deletion holds the source and then the audit chain, so a placement claims first."""
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        ctx, kb = await _automatic(db)
        source = SyncSource(
            organization_id=kb.organization_id,
            name="Shared folder",
            connector_type="local",
            config={},
            collection_name=kb.collection_name,
            knowledge_base_id=kb.id,
        )
        db.add(source)
        row = await file(db, kb, "House rules rev A.pdf", indexed=False)
        await db.commit()

    settling: list[asyncio.Task[bool]] = []
    record = SyncSourceService._record

    async def record_once_a_file_is_being_placed(*args: Any, **kwargs: Any) -> None:
        # The source is deleted by now, and its audit entry is still to come.
        settling.append(
            asyncio.create_task(
                rag_tasks._settle_document_row(
                    str(row.id),
                    IngestionResult(status=IngestionStatus.DONE, document_id="v-a", chunk_count=4),
                    ingester=MagicMock(scope=kb.vector_scope),
                    collection_name=kb.collection_name,
                    inherited=frozenset({source.id}),
                )
            )
        )
        await _until_a_statement_waits_on_a_lock(factory)
        await record(*args, **kwargs)

    monkeypatch.setattr(SyncSourceService, "_record", record_once_a_file_is_being_placed)
    async with factory() as deleting:
        await asyncio.wait_for(
            SyncSourceService(deleting).delete_source(str(source.id), ctx=ctx), 10
        )
        await deleting.commit()
    assert await asyncio.wait_for(settling[0], 10)
    async with factory() as db:
        assert await _order(db, kb, ctx) == {"House rules": ["House rules rev A.pdf"]}
        assert (await db.scalars(select(RAGDocumentClaim))).all() == []


async def test_two_picture_retries_at_once_move_nothing_and_do_not_wait_for_each_other(
    engine: AsyncEngine,
) -> None:
    """Each already holds its own document's row, so neither may reach for the base."""
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        ctx, kb = await _automatic(db)
        rows = [await _arrives(db, kb, f"House rules rev {letter}.pdf") for letter in "AB"]
        before = await _order(db, kb, ctx)
        await db.commit()

    async with factory() as one, factory() as two:
        for db, row in ((one, rows[0]), (two, rows[1])):
            assert row.vector_document_id is not None
            assert await RAGDocumentService(db).complete_ingestion(
                str(row.id),
                row.vector_document_id,
                chunk_count=4,
                replaced_document_id=None,
                warnings=None,
                attempt=1,
            )
        await one.commit()
        await two.commit()
    async with factory() as db:
        assert await _order(db, kb, ctx) == before


async def test_a_large_base_is_previewed_in_seconds(db: AsyncSession) -> None:
    """Hundreds of documents is what a preview is for."""
    ctx = await owner(db)
    kb = await base(db, ctx)
    db.add_all(
        RAGDocument(
            organization_id=kb.organization_id,
            knowledge_base_id=kb.id,
            writer_kind="document",
            collection_name=kb.collection_name,
            filename=f"Hall {hall} rules rev {letter}.pdf",
            filesize=1,
            filetype="pdf",
            status=DocumentStatus.DONE,
            vector_document_id=f"v-{hall}-{letter}",
            chunk_count=3,
        )
        for hall in range(400)
        for letter in "ABCDE"
    )
    await db.flush()
    asked = GroupingChange.model_validate({"patterns": [LETTERS]})
    started = asyncio.get_running_loop().time()
    preview = await DocumentGroupService(db).preview(ctx, kb.id, asked)
    assert asyncio.get_running_loop().time() - started < 5
    assert (preview.totals.documents, preview.totals.leaving_search) == (400, 1600)
