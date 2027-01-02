"""Which files are editions of one document: what is stored, previewed, refused and kept (#4304)."""

import asyncio
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.audit import AppAdminAuditLog
from app.core.exceptions import (
    AuthorizationError,
    BadRequestError,
    ConflictError,
    NotFoundError,
)
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.rag_document import DocumentStatus, RAGDocument
from app.db.models.rag_document_group import RAGDocumentGroup
from app.db.models.resource_grant import Visibility
from app.db.models.user import User
from app.repositories import knowledge_base_repo, rag_document_group_repo
from app.schemas.document_group import EditionQuery, GroupingChange, GroupingPreview, GroupingSave
from app.schemas.knowledge_base import KnowledgeBaseUpdate
from app.schemas.rag import KBDocumentQuery
from app.schemas.resource_bundle import BundleContentLayer, BundleResource, BundleResourceKind
from app.services.authz.types import Credential, Execution, Principal
from app.services.document_group import DocumentGroupService
from app.services.file_storage import LocalFileStorage
from app.services.knowledge_base import KnowledgeBaseService
from app.services.portability.content import KnowledgeBaseContent
from app.services.portability.knowledge import KnowledgeTransfer
from app.services.rag_document import RAGDocumentService

pytestmark = pytest.mark.anyio

START = datetime(2026, 1, 1, tzinfo=UTC)


async def owner(db: AsyncSession, role: str = "owner") -> Principal:
    user = User(email=f"{uuid.uuid4()}@example.com", hashed_password="x", is_active=True)
    db.add(user)
    await db.flush()
    organization = Organization(
        name="Conference centre", slug=f"centre-{uuid.uuid4().hex[:8]}", created_by_user_id=user.id
    )
    db.add(organization)
    await db.flush()
    db.add(OrganizationMember(organization_id=organization.id, user_id=user.id, role=role))
    await db.flush()
    return Principal(
        user_id=user.id,
        organization_id=organization.id,
        active_member_role=role,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


async def base(db: AsyncSession, ctx: Principal, *, collection: str | None = None) -> KnowledgeBase:
    kb = KnowledgeBase(
        id=uuid.uuid4(),
        name="House documents",
        scope=KBScope.ORG.value,
        collection_name=collection or f"house_{uuid.uuid4().hex[:8]}",
        embedding_model="text-embedding-3-small",
        embedding_dim=1536,
        embedding_provider="openrouter",
        organization_id=ctx.organization_id,
        owner_user_id=ctx.user_id,
        visibility=Visibility.ORG.value,
    )
    db.add(kb)
    await db.flush()
    return kb


async def file(
    db: AsyncSession,
    kb: KnowledgeBase,
    name: str,
    *,
    indexed: bool = True,
    chunks: int = 4,
    source_path: str | None = None,
) -> RAGDocument:
    count = len((await db.scalars(select(RAGDocument.id))).all())
    row = RAGDocument(
        organization_id=kb.organization_id,
        knowledge_base_id=kb.id,
        writer_kind="document",
        collection_name=kb.collection_name,
        filename=name,
        filesize=1,
        filetype=name.rsplit(".", 1)[-1],
        source_path=source_path,
        status=DocumentStatus.DONE if indexed else DocumentStatus.PROCESSING,
        vector_document_id=f"v-{uuid.uuid4().hex}" if indexed else None,
        chunk_count=chunks if indexed else 0,
        created_at=START + timedelta(minutes=count),
    )
    db.add(row)
    await db.flush()
    return row


def change(
    name: str, files: Sequence[RAGDocument], *, group_id: uuid.UUID | None = None, **more: object
) -> GroupingChange:
    """One document with these files, oldest first."""
    return GroupingChange.model_validate(
        {
            "groups": [
                {
                    "id": group_id,
                    "name": name,
                    "files": [
                        {"document_id": item.id, "position": at}
                        for at, item in enumerate(files, start=1)
                    ],
                }
            ],
            **more,
        }
    )


def confirmed(preview: GroupingPreview, asked: GroupingChange) -> GroupingSave:
    """What the console sends back: the documents as the preview showed them, and its token."""
    return GroupingSave.model_validate(
        {
            "groups": [group.model_dump() for group in preview.groups],
            "delete": asked.delete,
            "not_editions": asked.not_editions,
            "preview_token": preview.preview_token,
        }
    )


async def grouped(
    db: AsyncSession, ctx: Principal, kb: KnowledgeBase, name: str, files: Sequence[RAGDocument]
) -> uuid.UUID:
    """Preview and save one document, answering its id."""
    service = DocumentGroupService(db)
    asked = change(name, files)
    await service.save(ctx, kb.id, confirmed(await service.preview(ctx, kb.id, asked), asked))
    return (
        await db.scalars(
            select(RAGDocumentGroup.id).where(
                RAGDocumentGroup.knowledge_base_id == kb.id, RAGDocumentGroup.name == name
            )
        )
    ).one()


async def place_of(db: AsyncSession, row: RAGDocument) -> tuple[str | None, str | None, int | None]:
    """A file's document, label and decision, read from the database."""
    await db.refresh(row)
    name = None
    if row.document_group_id is not None:
        name = await db.scalar(
            select(RAGDocumentGroup.name).where(RAGDocumentGroup.id == row.document_group_id)
        )
    return name, row.edition_decided_by, row.edition_position


async def test_files_of_any_name_can_be_editions_of_one_document(db: AsyncSession) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    first, final = await file(db, kb, "doc_1.pdf"), await file(db, kb, "doc_1_final.pdf")
    service = DocumentGroupService(db)
    asked = change("House rules", [first, final])

    preview = await service.preview(ctx, kb.id, asked)

    (document,) = preview.groups
    assert [(f.label, f.searched_now, f.searched_after) for f in document.files] == [
        ("doc_1", True, False),
        ("doc_1_final", True, True),
    ]
    assert preview.totals.leaving_search == 1
    assert await place_of(db, first) == (None, None, None), "a preview changes nothing"

    saved = await service.save(ctx, kb.id, confirmed(preview, asked))

    assert [f.searched_now for f in saved.groups[0].files] == [False, True]
    assert await place_of(db, first) == ("House rules", "person", 1)
    assert await place_of(db, final) == ("House rules", "person", 2)


async def test_a_label_defaults_to_the_file_name_cut_to_64_characters(db: AsyncSession) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    long = await file(db, kb, f"{'long ' * 40}.pdf")
    preview = await DocumentGroupService(db).preview(ctx, kb.id, change("House rules", [long]))
    label = preview.groups[0].files[0].label
    assert label is not None and label.startswith("long long") and len(label) <= 64


async def test_a_name_or_label_is_one_line(db: AsyncSession) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    only = await file(db, kb, "rules.pdf")
    asked = GroupingChange.model_validate(
        {
            "groups": [
                {
                    "name": "House\n rules\x00",
                    "files": [{"document_id": only.id, "position": 7, "label": "20\n26"}],
                }
            ]
        }
    )
    (document,) = (await DocumentGroupService(db).preview(ctx, kb.id, asked)).groups
    assert document.name == "House rules"
    assert (document.files[0].label, document.files[0].position) == ("20 26", 1)


async def test_files_at_one_place_are_all_searched(db: AsyncSession) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    old, pdf, docx = [await file(db, kb, n) for n in ("r 1.pdf", "r 2.pdf", "r 2.docx")]
    asked = change("House rules", [old, pdf, docx])
    asked.groups[0].files[2].position = 2
    (document,) = (await DocumentGroupService(db).preview(ctx, kb.id, asked)).groups
    after = {f.filename: (f.searched_after, f.notes) for f in document.files}
    assert after == {
        "r 1.pdf": (False, []),
        "r 2.pdf": (True, ["shares_place"]),
        "r 2.docx": (True, ["shares_place"]),
    }


async def test_a_newest_file_that_is_not_indexed_leaves_the_one_before_it_searched(
    db: AsyncSession,
) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    old = await file(db, kb, "rules 2025.pdf")
    new = await file(db, kb, "rules 2026.pdf", indexed=False)
    preview = await DocumentGroupService(db).preview(ctx, kb.id, change("Rules", [old, new]))
    assert [(f.searched_after, f.notes) for f in preview.groups[0].files] == [
        (True, []),
        (False, ["not_indexed"]),
    ]


async def test_the_preview_points_at_what_deserves_a_look(db: AsyncSession) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    files = [await file(db, kb, f"House rules {year}.pdf", chunks=10) for year in (2023, 2024)]
    menu = await file(db, kb, "Menu 2025.pdf", chunks=1)
    await grouped(db, ctx, kb, "Menu", [menu])
    preview = await DocumentGroupService(db).preview(
        ctx, kb.id, change("House rules", [*files, menu])
    )
    notes = {f.filename: f.notes for f in preview.groups[0].files}
    assert notes == {
        "House rules 2023.pdf": [],
        "House rules 2024.pdf": [],
        "Menu 2025.pdf": ["title_differs", "size_differs", "leaves_group"],
    }


async def test_a_letter_in_the_label_is_no_other_title(db: AsyncSession) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    files = [await file(db, kb, f"House rules rev {letter}.pdf") for letter in "AB"]
    asked = change("House rules", files)
    asked.groups[0].files[0].label, asked.groups[0].files[1].label = "A", "B"
    preview = await DocumentGroupService(db).preview(ctx, kb.id, asked)
    assert [f.notes for f in preview.groups[0].files] == [[], []]


async def test_documents_with_notes_come_first(db: AsyncSession) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    fine = await file(db, kb, "Aisle plan.pdf")
    odd = await file(db, kb, "Zones.pdf", indexed=False)
    asked = change("Aisle plan", [fine])
    asked.groups += change("Zones", [odd]).groups
    preview = await DocumentGroupService(db).preview(ctx, kb.id, asked)
    assert [group.name for group in preview.groups] == ["Zones", "Aisle plan"]


@pytest.mark.security
async def test_a_file_of_another_base_or_organization_is_refused(db: AsyncSession) -> None:
    ctx, stranger = await owner(db), await owner(db)
    kb, sibling, foreign = await base(db, ctx), await base(db, ctx), await base(db, stranger)
    mine = await file(db, kb, "mine.pdf")
    service = DocumentGroupService(db)
    for other in (await file(db, sibling, "x.pdf"), await file(db, foreign, "x.pdf")):
        with pytest.raises(NotFoundError):
            await service.preview(ctx, kb.id, change("Rules", [mine, other]))
    theirs = await grouped(db, stranger, foreign, "Rules", [await file(db, foreign, "y.pdf")])
    for asked in (change("Rules", [mine], group_id=theirs), GroupingChange(delete=[theirs])):
        with pytest.raises(NotFoundError):
            await service.preview(ctx, kb.id, asked)


@pytest.mark.security
async def test_a_file_in_no_base_cannot_be_grouped(db: AsyncSession) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    unfiled = await file(db, kb, "x.pdf")
    unfiled.knowledge_base_id = None
    await db.flush()
    with pytest.raises(NotFoundError):
        await DocumentGroupService(db).preview(ctx, kb.id, change("Rules", [unfiled]))


@pytest.mark.security
async def test_reading_needs_read_access_and_the_rest_write_access(db: AsyncSession) -> None:
    ctx, stranger = await owner(db), await owner(db)
    kb = await base(db, ctx)
    only = await file(db, kb, "x.pdf")
    viewer_id = await owner(db)
    viewer = Principal(
        user_id=viewer_id.user_id,
        organization_id=ctx.organization_id,
        active_member_role="viewer",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    service = DocumentGroupService(db)
    assert (await service.overview(viewer, kb.id, EditionQuery())).waiting_total == 1
    asked = change("Rules", [only])
    with pytest.raises(AuthorizationError):
        await service.preview(viewer, kb.id, asked)
    token = (await service.preview(ctx, kb.id, asked)).preview_token
    with pytest.raises(AuthorizationError):
        await service.save(viewer, kb.id, GroupingSave(preview_token=token))
    with pytest.raises(NotFoundError):
        await service.overview(stranger, kb.id, EditionQuery())


@pytest.mark.security
async def test_a_token_is_good_for_its_caller_and_change_only(db: AsyncSession) -> None:
    ctx, other = await owner(db), await owner(db)
    kb = await base(db, ctx)
    first, second = await file(db, kb, "a.pdf"), await file(db, kb, "b.pdf")
    service = DocumentGroupService(db)
    asked = change("Rules", [first, second])
    save = confirmed(await service.preview(ctx, kb.id, asked), asked)

    colleague = Principal(
        user_id=other.user_id,
        organization_id=ctx.organization_id,
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    with pytest.raises(BadRequestError):
        await service.save(colleague, kb.id, save)
    with pytest.raises(BadRequestError):
        await service.save(ctx, kb.id, save.model_copy(update={"preview_token": "nonsense"}))
    swapped = change("Rules", [second, first])
    with pytest.raises(ConflictError):
        await service.save(
            ctx, kb.id, GroupingSave(groups=swapped.groups, preview_token=save.preview_token)
        )
    assert await place_of(db, first) == (None, None, None)


@pytest.mark.parametrize("moved", ["renamed", "indexed_again", "deleted", "placed", "group_grew"])
async def test_a_save_is_refused_once_something_shown_has_changed(
    db: AsyncSession, moved: str
) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    old, new = await file(db, kb, "a 1.pdf"), await file(db, kb, "a 2.pdf")
    group_id = await grouped(db, ctx, kb, "A", [old])
    service = DocumentGroupService(db)
    asked = change("A", [old, new], group_id=group_id)
    save = confirmed(await service.preview(ctx, kb.id, asked), asked)

    if moved == "renamed":
        new.filename = "b.pdf"
    elif moved == "indexed_again":
        new.vector_document_id = "v-other"
    elif moved == "deleted":
        await db.delete(new)
    elif moved == "placed":
        new.edition_decided_by = "person"
    else:
        late = await file(db, kb, "a 3.pdf")
        late.document_group_id, late.edition_label = group_id, "3"
        late.edition_position, late.edition_decided_by = 2, "pattern"
    await db.flush()

    with pytest.raises(ConflictError) as refused:
        await service.save(ctx, kb.id, save)
    assert refused.value.code == "GROUPING_CHANGED"


async def test_a_file_that_arrived_since_waits_and_refuses_nothing(db: AsyncSession) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    old, new = await file(db, kb, "a 1.pdf"), await file(db, kb, "a 2.pdf")
    service = DocumentGroupService(db)
    asked = change("A", [old, new])
    save = confirmed(await service.preview(ctx, kb.id, asked), asked)
    await file(db, kb, "a 3.pdf")
    saved = await service.save(ctx, kb.id, save)
    assert [f.filename for f in saved.waiting] == ["a 3.pdf"]


async def test_a_file_the_screen_did_not_know_keeps_its_place_in_the_preview(
    db: AsyncSession,
) -> None:
    """A file placed after the screen was loaded is shown, not dropped and not moved to the end."""
    ctx = await owner(db)
    kb = await base(db, ctx)
    files = [await file(db, kb, f"a {n}.pdf") for n in range(1, 6)]
    group_id = await grouped(db, ctx, kb, "A", files)
    twin = await file(db, kb, "a 5.docx")
    twin.document_group_id, twin.edition_label = group_id, "5"
    twin.edition_position, twin.edition_decided_by = 5, "person"
    await db.flush()
    new = await file(db, kb, "a 6.pdf")
    known = [files[0], files[3], files[4], new]
    preview = await DocumentGroupService(db).preview(
        ctx, kb.id, change("A", known, group_id=group_id)
    )
    assert [(f.filename, f.position) for f in preview.groups[0].files] == [
        ("a 1.pdf", 1),
        ("a 2.pdf", 2),
        ("a 3.pdf", 3),
        ("a 4.pdf", 4),
        ("a 5.docx", 5),
        ("a 5.pdf", 5),
        ("a 6.pdf", 6),
    ]


@pytest.mark.parametrize("wrong", ["twice", "group_twice", "deleted_too", "same_name"])
async def test_a_change_that_contradicts_itself_is_refused(db: AsyncSession, wrong: str) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    first, second = await file(db, kb, "a.pdf"), await file(db, kb, "b.pdf")
    group_id = await grouped(db, ctx, kb, "House rules", [first])
    asked = {
        "twice": change("Menu", [second], not_editions=[second.id]),
        "group_twice": GroupingChange(delete=[group_id, group_id]),
        "deleted_too": change("House rules", [first], group_id=group_id, delete=[group_id]),
        "same_name": change("house_RULES", [second]),
    }[wrong]
    with pytest.raises(BadRequestError):
        await DocumentGroupService(db).preview(ctx, kb.id, asked)


async def test_two_documents_can_swap_names_and_an_emptied_one_frees_its_name(
    db: AsyncSession,
) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    first, second = await file(db, kb, "a.pdf"), await file(db, kb, "b.pdf")
    a = await grouped(db, ctx, kb, "Menu", [first])
    b = await grouped(db, ctx, kb, "House rules", [second])
    service = DocumentGroupService(db)
    asked = change("House rules", [first], group_id=a)
    asked.groups += change("Menu", [second], group_id=b).groups
    await service.save(ctx, kb.id, confirmed(await service.preview(ctx, kb.id, asked), asked))
    assert (await place_of(db, first))[0] == "House rules"
    assert (await place_of(db, second))[0] == "Menu"

    # Everything moves to a new document called what one of the two was.
    asked = change("Menu", [first, second])
    await service.save(ctx, kb.id, confirmed(await service.preview(ctx, kb.id, asked), asked))
    names = await rag_document_group_repo.names_of(db, kb.id)
    assert list(names.values()) == ["Menu"]


async def test_deleting_a_document_ungroups_its_files_for_good(db: AsyncSession) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    files = [await file(db, kb, "a.pdf"), await file(db, kb, "b.pdf")]
    group_id = await grouped(db, ctx, kb, "A", files)
    service = DocumentGroupService(db)
    asked = GroupingChange(delete=[group_id])
    preview = await service.preview(ctx, kb.id, asked)
    assert preview.totals.returning_to_search == 1
    saved = await service.save(ctx, kb.id, confirmed(preview, asked))
    assert saved.groups == [] and saved.waiting == []
    for row in files:
        assert (await place_of(db, row))[:2] == (None, "person")


async def test_a_file_taken_out_is_decided_and_does_not_wait(db: AsyncSession) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    first, second = await file(db, kb, "a.pdf"), await file(db, kb, "b.pdf")
    group_id = await grouped(db, ctx, kb, "A", [first, second])
    service = DocumentGroupService(db)
    asked = change("A", [first], group_id=group_id, not_editions=[second.id])
    saved = await service.save(
        ctx, kb.id, confirmed(await service.preview(ctx, kb.id, asked), asked)
    )
    assert [f.searched_now for f in saved.groups[0].files] == [True]
    assert saved.waiting_total == 0
    assert (await place_of(db, second))[:2] == (None, "person")


async def test_the_overview_pages_searches_and_answers_one_document(db: AsyncSession) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    ids = {
        name: await grouped(db, ctx, kb, name, [await file(db, kb, f"{name} 1.pdf")])
        for name in ("Menu", "House rules", "Fire plan")
    }
    await file(db, kb, "stray.pdf")
    service = DocumentGroupService(db)

    page = await service.overview(ctx, kb.id, EditionQuery(skip=1, limit=1))
    assert ([g.name for g in page.groups], page.groups_total) == (["House rules"], 3)
    found = await service.overview(ctx, kb.id, EditionQuery(name_contains="MENU"))
    assert ([g.name for g in found.groups], found.waiting_total) == (["Menu"], 0)
    one = await service.overview(ctx, kb.id, EditionQuery(group_id=ids["Fire plan"]))
    assert [g.name for g in one.groups] == ["Fire plan"]
    assert [f.filename for f in one.waiting] == ["stray.pdf"]


async def test_a_save_is_audited_once_and_tells_the_eval_suites(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    told: list[object] = []

    async def changed(_self: object, **about: object) -> None:
        told.append(about["resource_id"])

    monkeypatch.setattr("app.services.eval_suite.EvalSuiteService.dependency_changed", changed)
    ctx = await owner(db)
    kb = await base(db, ctx)
    files = [await file(db, kb, "a 1.pdf"), await file(db, kb, "a 2.pdf")]
    await grouped(db, ctx, kb, "A", files)
    assert told == [kb.id]
    entries = (
        await db.scalars(
            select(AppAdminAuditLog).where(
                AppAdminAuditLog.action == "knowledge_base.editions_changed"
            )
        )
    ).all()
    assert [entry.details["no_longer_searched"] for entry in entries] == [["a 1.pdf"]]


async def test_a_deployment_wide_base_can_be_grouped(db: AsyncSession) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    kb.scope, kb.organization_id, kb.owner_user_id = KBScope.APP.value, None, None
    kb.visibility = Visibility.ORG.value
    await db.flush()
    only = await file(db, kb, "a.pdf")
    admin = Principal(
        user_id=ctx.user_id,
        organization_id=ctx.organization_id,
        active_member_role="owner",
        account_is_app_admin=True,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    await grouped(db, admin, kb, "A", [only])
    assert (await place_of(db, only))[0] == "A"


async def _replace(
    db: AsyncSession, kb: KnowledgeBase, old: RAGDocument, name: str, *, path: str | None = None
) -> RAGDocument:
    """Index a new row that replaced `old` in the store, as an upload or a sync does."""
    new = await file(db, kb, name, indexed=False, source_path=path)
    replaced = old.vector_document_id
    assert await RAGDocumentService(db).complete_ingestion(
        str(new.id),
        f"v-{uuid.uuid4().hex}",
        chunk_count=4,
        replaced_document_id=replaced,
        warnings=None,
        attempt=1,
    )
    db.expire_all()
    return new


@pytest.mark.parametrize(
    ("old_name", "old_path", "new_name", "new_path", "keeps"),
    [
        ("r.pdf", None, "r.pdf", None, True),
        ("r.pdf", "gdrive://1", "renamed.pdf", "gdrive://1", True),
        ("r.pdf", None, "r.pdf", "s3://b/r.pdf", True),
        ("r.pdf", None, "same bytes.pdf", None, False),
        ("r.pdf", "s3://b/one/r.pdf", "r.pdf", "s3://b/two/r.pdf", False),
    ],
)
async def test_a_copy_that_replaces_a_file_keeps_its_place(
    db: AsyncSession,
    old_name: str,
    old_path: str | None,
    new_name: str,
    new_path: str | None,
    keeps: bool,
) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    first = await file(db, kb, "r 0.pdf")
    old = await file(db, kb, old_name, source_path=old_path)
    await grouped(db, ctx, kb, "Rules", [first, old])
    new = await _replace(db, kb, old, new_name, path=new_path)
    await db.refresh(new)
    assert await place_of(db, new) == (("Rules", "person", 2) if keeps else (None, None, None))
    assert new.edition_label == ("r" if keeps else None)


async def test_a_replacement_of_a_file_taken_out_stays_out(db: AsyncSession) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    old = await file(db, kb, "r.pdf")
    service = DocumentGroupService(db)
    asked = GroupingChange(not_editions=[old.id])
    await service.save(ctx, kb.id, confirmed(await service.preview(ctx, kb.id, asked), asked))
    new = await _replace(db, kb, old, "r.pdf")
    assert await place_of(db, new) == (None, "person", None)


async def test_a_place_given_while_a_file_was_indexing_beats_the_one_it_would_inherit(
    db: AsyncSession,
) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    old = await file(db, kb, "r.pdf")
    await grouped(db, ctx, kb, "Rules", [old])
    new = await file(db, kb, "r.pdf", indexed=False)
    await grouped(db, ctx, kb, "Menu", [new])
    assert old.vector_document_id
    await RAGDocumentService(db).complete_ingestion(
        str(new.id),
        "v-new",
        chunk_count=4,
        replaced_document_id=old.vector_document_id,
        warnings=None,
        attempt=1,
    )
    assert (await place_of(db, new))[0] == "Menu"


async def test_the_database_refuses_a_grouped_file_without_an_edition(db: AsyncSession) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    row = await file(db, kb, "a.pdf")
    group_id = await grouped(db, ctx, kb, "A", [row])
    with pytest.raises(IntegrityError):
        await db.execute(
            text("UPDATE rag_documents SET edition_label = NULL WHERE document_group_id = :id"),
            {"id": group_id},
        )


async def test_deleting_a_base_takes_its_documents(db: AsyncSession) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    await grouped(db, ctx, kb, "A", [await file(db, kb, "a.pdf")])
    await KnowledgeBaseService(db).delete(kb.id, ctx=ctx)
    assert (await db.scalars(select(RAGDocumentGroup))).all() == []


async def test_two_saves_at_once_do_not_overwrite_each_other(engine: AsyncEngine) -> None:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        ctx = await owner(db)
        kb = await base(db, ctx)
        first, second = await file(db, kb, "a.pdf"), await file(db, kb, "b.pdf")
        await db.commit()
    saves = []
    for order in ([first, second], [second, first]):
        async with factory() as db:
            asked = change("Rules", order)
            preview = await DocumentGroupService(db).preview(ctx, kb.id, asked)
            saves.append(confirmed(preview, asked))

    async def save(data: GroupingSave) -> str:
        async with factory() as db:
            try:
                await DocumentGroupService(db).save(ctx, kb.id, data)
            except ConflictError:
                return "refused"
            await db.commit()
            return "saved"

    assert sorted(await asyncio.gather(*(save(data) for data in saves))) == ["refused", "saved"]


async def test_a_teardown_and_a_finishing_file_wait_for_each_other(engine: AsyncEngine) -> None:
    """Both take the base before the document rows, so one waits and neither deadlocks."""
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        ctx = await owner(db)
        kb = await base(db, ctx)
        old = await file(db, kb, "r.pdf")
        await grouped(db, ctx, kb, "Rules", [old])
        new = await file(db, kb, "r.pdf", indexed=False)
        await db.commit()

    async with factory() as finishing, factory() as deleting:
        recorded = await RAGDocumentService(finishing).complete_ingestion(
            str(new.id),
            "v-new",
            chunk_count=4,
            replaced_document_id=old.vector_document_id,
            warnings=None,
            attempt=1,
        )
        assert recorded
        teardown = asyncio.create_task(KnowledgeBaseService(deleting).delete(kb.id, ctx=ctx))
        await asyncio.sleep(0.3)
        assert not teardown.done()
        await finishing.commit()
        await asyncio.wait_for(teardown, 10)
        await deleting.commit()
    async with factory() as db:
        assert (await db.scalars(select(RAGDocument))).all() == []
        assert (await db.scalars(select(RAGDocumentGroup))).all() == []


async def test_grouping_waits_for_no_upload(engine: AsyncEngine) -> None:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        ctx = await owner(db)
        kb = await base(db, ctx)
        await db.commit()
    async with factory() as saving, factory() as uploading:
        assert await knowledge_base_repo.hold_for_editions(saving, kb.id)
        await uploading.execute(text("SET LOCAL lock_timeout = '1s'"))
        await file(uploading, kb, "new.pdf", indexed=False)
        assert await knowledge_base_repo.hold_key_share(uploading, kb.id)


async def test_editions_travel_with_the_documents_of_a_base(
    db: AsyncSession, tmp_path: Path
) -> None:
    source, target = await owner(db), await owner(db)
    kb, copy = await base(db, source), await base(db, target)
    storage = LocalFileStorage(tmp_path / "stored")
    rows = [await file(db, kb, name) for name in ("r 1.txt", "r 2.txt", "menu.txt", "plan.txt")]
    for row in rows:
        row.storage_path = f"source/{row.filename}"
        await storage.save_at(row.storage_path, b"x")
    await db.flush()
    group_id = await grouped(db, source, kb, "House rules", rows[:2])
    service = DocumentGroupService(db)
    asked = GroupingChange(not_editions=[rows[2].id])
    await service.save(source, kb.id, confirmed(await service.preview(source, kb.id, asked), asked))
    for row in rows:
        await db.refresh(row)

    resource = BundleResource(
        key=f"knowledge_base/{kb.id}",
        kind=BundleResourceKind.KNOWLEDGE_BASE,
        name=kb.name,
        included=frozenset({BundleContentLayer.DEFINITION}),
        source_id=kb.id,
        definition=KnowledgeBaseContent(
            name=kb.name,
            embedding_model=kb.embedding_model,
            embedding_provider=kb.embedding_provider,
            embedding_dim=kb.embedding_dim,
        ).model_dump(mode="json"),
    )
    (tmp_path / "staged").mkdir()
    transfer = KnowledgeTransfer(db, storage=storage)
    exported, assets, files, _ = await transfer.export(
        source, resource, frozenset({BundleContentLayer.KB_DOCUMENTS}), tmp_path / "staged"
    )
    documents = {doc["filename"]: doc for doc in exported.definition["documents"]}
    assert documents["r 2.txt"]["edition"]["document"] == "House rules"
    assert "edition" not in documents["plan.txt"], "an older deployment refuses unknown fields"
    await transfer.import_documents(
        target,
        operation=uuid.uuid4(),
        resource=exported,
        kb_id=copy.id,
        assets=assets,
        files=files,
    )

    imported = (
        await db.scalars(select(RAGDocument).where(RAGDocument.knowledge_base_id == copy.id))
    ).all()
    assert {row.filename: await place_of(db, row) for row in imported} == {
        "r 1.txt": ("House rules", "person", 1),
        "r 2.txt": ("House rules", "person", 2),
        "menu.txt": (None, "person", None),
        "plan.txt": (None, None, None),
    }
    assert group_id not in {row.document_group_id for row in imported}


async def test_a_file_grouped_during_an_export_travels_or_stops_it(
    db: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    storage = LocalFileStorage(tmp_path / "stored")
    row = await file(db, kb, "r 1.txt")
    row.storage_path = "source/r"
    await storage.save_at(row.storage_path, b"x")
    await grouped(db, ctx, kb, "House rules", [row])
    await db.refresh(row)
    resource = BundleResource(
        key=f"knowledge_base/{kb.id}",
        kind=BundleResourceKind.KNOWLEDGE_BASE,
        name=kb.name,
        included=frozenset({BundleContentLayer.DEFINITION}),
        source_id=kb.id,
        definition=KnowledgeBaseContent(
            name=kb.name,
            embedding_model=kb.embedding_model,
            embedding_provider=kb.embedding_provider,
            embedding_dim=kb.embedding_dim,
        ).model_dump(mode="json"),
    )
    (tmp_path / "staged").mkdir()
    layers = frozenset({BundleContentLayer.KB_DOCUMENTS})
    names = await rag_document_group_repo.names_of(db, kb.id)
    # Read before the file was grouped; the second time, the document is gone again.
    for answers, exports in (([{}, names], True), ([{}, {}], False)):
        monkeypatch.setattr(rag_document_group_repo, "names_of", AsyncMock(side_effect=answers))
        export = KnowledgeTransfer(db, storage=storage).export(
            ctx, resource, layers, tmp_path / "staged"
        )
        if exports:
            [document] = (await export)[0].definition["documents"]
            assert document["edition"]["document"] == "House rules"
        else:
            with pytest.raises(ConflictError):
                await export


async def test_names_can_be_swapped_across_the_batches_they_are_written_in(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    monkeypatch.setattr(rag_document_group_repo, "_BATCH", 1)
    first, second = [
        (await rag_document_group_repo.create(db, knowledge_base_id=kb.id, name=name)).id
        for name in ("Rules", "Menu")
    ]
    await rag_document_group_repo.rename(db, {first: "Menu", second: "Rules"})
    assert await rag_document_group_repo.names_of(db, kb.id) == {first: "Menu", second: "Rules"}


async def test_a_duplicate_is_kept_beside_its_file_and_not_searched(db: AsyncSession) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    old, new, copy = [await file(db, kb, name) for name in ("old.pdf", "new.pdf", "copy.pdf")]
    service = DocumentGroupService(db)
    asked = GroupingChange.model_validate(
        {
            "groups": [
                {
                    "name": "Rules",
                    "files": [
                        {"document_id": old.id, "position": 1},
                        {"document_id": new.id, "position": 2},
                        {"document_id": copy.id, "position": 2, "is_duplicate": True},
                    ],
                }
            ]
        }
    )
    preview = await service.preview(ctx, kb.id, asked)
    assert all("shares_place" not in file.notes for file in preview.groups[0].files)
    saved = await service.save(ctx, kb.id, confirmed(preview, asked))
    assert {f.filename: (f.is_duplicate, f.searched_now) for f in saved.groups[0].files} == {
        "old.pdf": (False, False),
        "new.pdf": (False, True),
        "copy.pdf": (True, False),
    }

    documents = RAGDocumentService(db)
    alone = await file(db, kb, "alone.pdf")
    listed = {
        versions: {
            item.filename
            for item in (
                await documents.list_for_kb(kb_id=kb.id, query=KBDocumentQuery(versions=versions))
            ).items
        }
        for versions in ("current", "older", "ungrouped")
    }
    assert listed == {
        "current": {"new.pdf", alone.filename},
        "older": {"old.pdf", "copy.pdf"},
        "ungrouped": {alone.filename},
    }
    everything = await documents.list_for_kb(kb_id=kb.id, query=KBDocumentQuery())
    assert {
        item.filename: (item.edition.number, item.edition.count)
        for item in everything.items
        if item.edition
    } == {"old.pdf": (1, 2), "new.pdf": (2, 2), "copy.pdf": (2, 2)}


async def test_switched_off_every_file_is_its_own_and_the_groups_wait(db: AsyncSession) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    files = [await file(db, kb, name) for name in ("old.pdf", "new.pdf")]
    group_id = await grouped(db, ctx, kb, "Rules", files)
    kbs, groups = KnowledgeBaseService(db), DocumentGroupService(db)

    async def seen() -> tuple[int, int, set[str | None]]:
        editions = await rag_document_group_repo.searchable_editions(
            db, collection_name=kb.collection_name, knowledge_base_ids=[kb.id]
        )
        known = await rag_document_group_repo.known_documents(
            db, collection_name=kb.collection_name, scope=kb.vector_scope
        )
        listed = await RAGDocumentService(db).list_for_kb(kb_id=kb.id, query=KBDocumentQuery())
        marked = sum(item.edition is not None for item in listed.items)
        return len(editions), marked, {document.group_name for document in known}

    assert await seen() == (2, 2, {"Rules"})
    await kbs.update(kb.id, KnowledgeBaseUpdate(editions_enabled=False), ctx=ctx)
    assert await seen() == (0, 0, {None})
    asked = GroupingChange(delete=[group_id])
    with pytest.raises(BadRequestError) as refused:
        await groups.preview(ctx, kb.id, asked)
    assert refused.value.code == "EDITIONS_OFF"

    # Saying it again is no change; on again, everything is as it was.
    await kbs.update(kb.id, KnowledgeBaseUpdate(editions_enabled=False), ctx=ctx)
    await kbs.update(kb.id, KnowledgeBaseUpdate(editions_enabled=True), ctx=ctx)
    assert await seen() == (2, 2, {"Rules"})
    entries = await db.scalars(
        select(AppAdminAuditLog.details)
        .where(AppAdminAuditLog.action == "knowledge_base.editions_switched")
        .order_by(AppAdminAuditLog.seq)
    )
    assert entries.all() == [{"enabled": False}, {"enabled": True}]


async def test_the_listing_says_what_each_file_is_an_edition_of(db: AsyncSession) -> None:
    ctx = await owner(db)
    kb = await base(db, ctx)
    old, new = await file(db, kb, "r 1.pdf"), await file(db, kb, "r 2.pdf")
    await file(db, kb, "stray.pdf")
    group_id = await grouped(db, ctx, kb, "House rules", [old, new])
    db.expire_all()
    service = RAGDocumentService(db)
    kb_id = (await db.scalars(select(KnowledgeBase.id))).one()

    listed = await service.list_for_kb(kb_id=kb_id, query=KBDocumentQuery())
    editions = {item.filename: item.edition for item in listed.items}
    assert editions["stray.pdf"] is None
    older = editions["r 1.pdf"]
    assert older is not None and older.model_dump() == {
        "group_id": group_id,
        "document": "House rules",
        "label": "r 1",
        "number": 1,
        "count": 2,
        "searched": False,
        "duplicate": False,
        "decided_by": "person",
    }
    assert editions["r 2.pdf"] is not None and editions["r 2.pdf"].searched

    alone = await service.list_for_kb(kb_id=kb_id, query=KBDocumentQuery(versions="ungrouped"))
    assert ([item.filename for item in alone.items], alone.total) == (["stray.pdf"], 1)
