"""Private drafting, optimistic edits and the boundaries of versioned review."""

import io
import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.v1 import artifact_workspace as routes
from app.core.exceptions import AuthorizationError, BadRequestError, ConflictError, NotFoundError
from app.db.models.artifact import Artifact, ArtifactMediaType, ArtifactVersion
from app.db.models.artifact_workspace import ArtifactComment, ArtifactPresence, ArtifactRevision
from app.db.models.notification import Notification, NotificationEventType
from app.repositories import artifact_repo, member_repo
from app.repositories import artifact_workspace as repo
from app.schemas.artifact_workspace import (
    CommentCreate,
    DecideSuggestion,
    DraftCreate,
    DraftRead,
    DraftWrite,
    PresenceInput,
    PublishDraft,
    ResolveComment,
    RevisionRef,
    TemplateCreate,
)
from app.services import artifact_discussion as discussion
from app.services import artifact_workspace as workspace
from app.services.artifact import ArtifactService
from app.services.authz.types import Credential, Decision, Execution, Principal, Reason
from app.services.notification_center import NotificationCenterService
from app.services.notifications import NotificationService

pytestmark = pytest.mark.anyio


def _person() -> Principal:
    return Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


def _page(ctx: Principal) -> Artifact:
    return Artifact(
        id=uuid4(),
        organization_id=ctx.organization_id,
        owner_user_id=ctx.user_id,
        title="Shared document",
        name="shared",
        visibility="private",
    )


def _draft(page: Artifact) -> ArtifactRevision:
    return ArtifactRevision(
        organization_id=page.organization_id,
        artifact_id=page.id,
        author_id=page.owner_user_id,
        revision=1,
        base_version_id=None,
        media_type="text/markdown",
        content="Red blue",
        published=False,
        created_at=datetime.now(UTC),
    )


def _comment(page: Artifact) -> ArtifactComment:
    return ArtifactComment(
        id=uuid4(),
        organization_id=page.organization_id,
        artifact_id=page.id,
        author_id=page.owner_user_id,
        quote="Red",
        body="Change",
        replacement="Green",
        resolved=False,
        created_at=datetime.now(UTC),
    )


@pytest.mark.parametrize(
    ("current", "proposed", "expected"),
    [
        ("blue!", "blue!", "blue!"),
        ("blue!", "blue", "blue!"),
        ("blue", "blue!", "blue!"),
        ("blue!", "sky blue", "sky blue!"),
        ("sky blue", "blue!", "sky blue!"),
        ("lue", "blu", "lu"),
        ("blu!", "b!ue", "b!u!"),
    ],
)
def test_rebase_preserves_independent_edits(current: str, proposed: str, expected: str) -> None:
    assert workspace.merge_edits("blue", current, proposed) == expected


@pytest.mark.parametrize(("current", "proposed"), [("a", "b"), ("bXue", "bYue"), ("b", "blZ")])
def test_overlap_needs_a_decision(current: str, proposed: str) -> None:
    with pytest.raises(ConflictError):
        workspace.merge_edits("blue", current, proposed)


def test_refuse_invalid_requests() -> None:
    with pytest.raises(AuthorizationError):
        workspace.editor_id(
            Principal(
                user_id=uuid4(),
                api_key_id=uuid4(),
                organization_id=uuid4(),
                active_member_role="owner",
                account_is_app_admin=False,
                execution=Execution.REQUEST,
                credential=Credential.SESSION,
                impersonator_id=None,
                key_scopes=None,
                deployment_admin_granted=False,
            )
        )
    with pytest.raises(BadRequestError):
        workspace.validate_source("x\\y\x00")
    with pytest.raises(ValidationError):
        CommentCreate(version_id=None, body="Review", agent_id=uuid4())
    with pytest.raises(ValidationError):
        CommentCreate(version_id=None, body="Review", parent_id=uuid4(), quote="Other")
    with pytest.raises(ValidationError):
        CommentCreate.model_validate({"version_id": None, "body": "Review", "author_id": uuid4()})


def test_suggestions_change_text_without_modifying_code() -> None:
    page = DraftRead(
        revision=1,
        base_version_id=None,
        media_type="text/html",
        content='<p title="tag">Hello</p><script>doWork()</script>',
        published=False,
    )
    assert discussion.apply_suggestion(page, "Hello", "Tea & coffee").startswith(
        '<p title="tag">Tea &amp; coffee'
    )
    for quote in ("tag", "doWork"):
        with pytest.raises(BadRequestError):
            discussion.apply_suggestion(page, quote, "bad")
    for quote in ("", "missing", "p"):
        with pytest.raises(ConflictError):
            discussion.apply_suggestion(page, quote, "bad")
    start = '<script id="agenticos-slides" type="application/json">'
    end = "</script><script>player()</script>"
    page.content = start + '{"slides":[{"items":[{"kind":"text","text":"Hello"}]}]}' + end
    result = discussion.apply_suggestion(page, "Hello", 'Say "yes" <')
    assert r"Say \"yes\" \u003c" in result
    for unsafe in ("player", "kind"):
        with pytest.raises(BadRequestError):
            discussion.apply_suggestion(page, unsafe, "bad")
    page.content = (
        start
        + '{"slides":[{"items":[{"kind":"chart","points":[{"label":"Hello","value":2}]}]}]}'
        + end
    )
    for invalid in ("", "line\nbreak", "a" * 129, "💡" * 65):
        with pytest.raises(BadRequestError, match="Invalid slide text"):
            discussion.apply_suggestion(page, "Hello", invalid)
    assert "💡" * 64 in discussion.apply_suggestion(page, "Hello", "💡" * 64)
    page.content = page.content.replace("Hello", r"\u0041")
    with pytest.raises(BadRequestError, match="Invalid slide text"):
        discussion.apply_suggestion(page, "0041", "broken")
    page.content = (
        start + '{"slides":[null,{},{"items":[{"kind":"unknown","text":"Hello"}]}]}' + end
    )
    with pytest.raises(BadRequestError):
        discussion.apply_suggestion(page, "Hello", "bad")
    for broken in (start + "{}", start + "not-json" + end):
        page.content = broken
        with pytest.raises(BadRequestError):
            discussion.apply_suggestion(page, "A", "B")


def test_html_suggestions_match_only_one_decoded_text_node() -> None:
    prefix = '<script>const name = "R&D"</script>\r\n<!-- R&D -->\n<p title="R&D">'
    suffix = "</p><p>Another &amp; untouched</p>"
    page = DraftRead(
        revision=1,
        base_version_id=None,
        media_type="text/html",
        content=prefix + "🧪 Research: R&amp;D 2026" + suffix,
        published=False,
    )
    assert discussion.apply_suggestion(page, "R&D", "A & <B>") == (
        prefix + "🧪 Research: A &amp; &lt;B&gt; 2026" + suffix
    )
    page.content = "<span>Before</span>R&#38;D\r\nteams"
    assert discussion.apply_suggestion(page, "R&D\nteams", "Research") == (
        "<span>Before</span>Research"
    )
    for content in ("<p>R&amp;D</p><p>R&D</p>", "<p>R&#x26;D R&amp;D</p>"):
        page.content = content
        with pytest.raises(ConflictError):
            discussion.apply_suggestion(page, "R&D", "new")
    page.content = "<p>R&amp;D</p>"
    with pytest.raises(BadRequestError):
        discussion.apply_suggestion(page, "amp", "new")
    with pytest.raises(ConflictError):
        discussion.apply_suggestion(page, "other", "new")


def test_suggestions_refuse_incomplete_markup_and_ambiguous_markdown() -> None:
    page = DraftRead(
        revision=1,
        base_version_id=None,
        media_type="text/html",
        content="<p>1 < 2</p>",
        published=False,
    )
    with pytest.raises(BadRequestError, match="source editor"):
        discussion.apply_suggestion(page, "<", "more")
    page.media_type = "text/markdown"
    page.content = "aaa"
    for quote in ("aa", "gone"):
        with pytest.raises(ConflictError):
            discussion.apply_suggestion(page, quote, "new")


def test_decoded_slide_quote_is_unique_among_display_fields_and_stays_script_safe() -> None:
    start = '<script id="agenticos-slides" type="application/json">'
    end = "</script><script>player()</script>"
    original = 'A "quote"\n< sales \\'
    replacement = 'New "quote"\n</script>'
    items = [
        {"kind": "text", "text": original, "id": "sales"},
        {"kind": "image", "alt": "Background", "src": "sales"},
        {"kind": "chart", "points": [{"label": "Q2", "value": "{{table:source}}"}]},
    ]
    deck = {"slides": [{"items": items}]}
    page = DraftRead(
        revision=1,
        base_version_id=None,
        media_type="text/html",
        published=False,
        content=start + json.dumps(deck).replace("<", "\\u003c") + end,
    )
    result = discussion.apply_suggestion(page, original, replacement)
    assert result.startswith(start) and result.endswith(end)
    body = result[len(start) : -len(end)]
    assert "<" not in body
    assert json.loads(body)["slides"][0]["items"] == [{**items[0], "text": replacement}, *items[1:]]
    assert '"alt":"Backdrop"' in discussion.apply_suggestion(page, "Background", "Backdrop")
    assert '"text":"A \\"quote\\"\\n\\u003c costs \\\\"' in discussion.apply_suggestion(
        page, "sales", "costs"
    )
    with pytest.raises(ConflictError):
        discussion.apply_suggestion(page, "absent", "new")
    for duplicate in ("sales", "aaa"):
        page.content = start + json.dumps(deck).replace("Background", duplicate) + end
        with pytest.raises(ConflictError):
            discussion.apply_suggestion(page, "aa" if duplicate == "aaa" else duplicate, "new")


def test_workspace_ddl_round_trip() -> None:
    revision = ScriptDirectory("alembic").get_revision("0492_artifact_workspace")
    assert revision is not None
    output = io.StringIO()
    ctx = MigrationContext.configure(
        dialect_name="postgresql", opts={"as_sql": True, "output_buffer": output}
    )
    with Operations.context(ctx):
        revision.module.upgrade()
        revision.module.downgrade()
    sql = output.getvalue()
    for model in (ArtifactRevision, ArtifactPresence, ArtifactComment):
        table = model.__tablename__
        assert "CREATE TABLE " + table in sql and "DROP TABLE " + table in sql
        for column in model.__table__.columns:
            assert column.name in sql.split("CREATE TABLE " + table + " (", 1)[1].split(";", 1)[0]
    assert "ADD COLUMN discussion" in sql and "DROP COLUMN discussion" in sql


async def test_history_and_limits() -> None:
    ctx = _person()
    page = _page(ctx)
    db = MagicMock(spec=AsyncSession)
    row = _draft(page)
    note = _comment(page)
    presence = ArtifactPresence(
        user_id=ctx.user_id, organization_id=page.organization_id, artifact_id=page.id
    )
    assert "Red" not in repr(row) + repr(note) + repr(presence)
    counts = MagicMock()
    counts.one.return_value = (2, 128)
    db.execute.side_effect = [
        None,
        [(2, 4), (1, repo.HISTORY_BYTES)],
        counts,
        None,
        None,
        [(n, 1) for n in range(50, 0, -1)],
        counts,
        None,
        [],
        counts,
    ]
    usage = await repo.locked_draft_usage(db, page.organization_id, page.id, 8)
    assert usage == repo.DraftUsage(3, 140, 1)
    await repo.append(db, row, prune_through=usage.prune_through)
    assert "DELETE FROM artifact_revisions" in str(db.execute.call_args.args[0])
    usage = await repo.locked_draft_usage(db, page.organization_id, page.id, 8)
    assert usage == repo.DraftUsage(3, 128 + 49 + 8, 1)
    usage = await repo.locked_draft_usage(db, page.organization_id, page.id, 8)
    assert usage == repo.DraftUsage(3, 136, None)
    await repo.append(db, row, prune_through=usage.prune_through)
    db.execute.side_effect = [None, None, [(uuid4(), None, "editor@example.com", None, 6)]]
    people = await repo.heartbeat(db, page, workspace.editor_id(ctx), 0, show_members=True)
    assert people[0].name == "editor@example.com" and people[0].position == 6
    db.execute.side_effect = [None, None, [(uuid4(), None, "private@example.com", "face", 5)]]
    hidden = await repo.heartbeat(db, page, workspace.editor_id(ctx), 0, show_members=False)
    assert hidden[0].name == "" and hidden[0].avatar_url is None and hidden[0].position == 5
    reader = Principal(
        user_id=uuid4(),
        organization_id=page.organization_id,
        active_member_role="custom",
        role_perms=(),
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    assert (
        await workspace.ArtifactWorkspace(db).author_names(reader, {workspace.editor_id(ctx)}) == {}
    )
    reply = _comment(page)
    reply.parent_id = note.id
    db.scalars.side_effect = [[row], [note], [reply], [note]]
    assert await repo.history(db, page) == [row]
    assert await repo.thread(db, page, None) == [note]
    assert await repo.thread(db, page, None) == [note, reply]
    db.scalar.side_effect = [1, None, row, row, note]
    assert await repo.head_number(db, page, None) == 1
    assert "content" not in str(db.scalar.call_args.args[0])
    assert await repo.head_number(db, page, uuid4()) == 0
    assert await repo.revision(db, page) == await repo.revision(db, page, 1) == row
    assert await repo.comment(db, page, note.id) == note
    await repo.add_comment(db, note)
    db.refresh.assert_awaited_once_with(note)


async def test_draft_capacity_precedes_both_inserts_and_counts_utf8_bytes() -> None:
    db = MagicMock(spec=AsyncSession)
    ctx = _person()
    editor = workspace.ArtifactWorkspace(db)
    counts = MagicMock()
    counts.one.side_effect = [
        (workspace.MAX_DRAFT_APPS_PER_ORG, 0),
        (0, workspace.MAX_DRAFT_BYTES_PER_ORG - 1),
        (workspace.MAX_DRAFT_APPS_PER_ORG - 1, workspace.MAX_DRAFT_BYTES_PER_ORG - 2),
    ]
    db.execute.return_value = counts
    data = DraftCreate(title="Quota", media_type="text/markdown", content="ą")
    with patch.object(artifact_repo, "create") as create, patch.object(repo, "append") as append:
        for _ in range(2):
            with pytest.raises(BadRequestError, match="draft storage limit") as exc:
                await editor.create(ctx, data)
            assert exc.value.details == {"reason": "organization_draft_quota"}
        create.assert_not_awaited()
        append.assert_not_awaited()
        assert await editor._admit_revision(ctx.organization_id, None, data.content) is None


async def test_blank_draft_cannot_create_a_published_version() -> None:
    ctx = _person()
    db = MagicMock(spec=AsyncSession)
    with (
        patch("app.services.artifact.get_file_storage") as storage,
        pytest.raises(BadRequestError, match="The page is empty"),
    ):
        await ArtifactService(db).publish_draft(
            ctx, _page(ctx), None, ArtifactMediaType.MARKDOWN, " \n\t"
        )
    storage.assert_not_called()
    db.flush.assert_not_awaited()


async def test_republish_rechecks_standalone_form_before_writing() -> None:
    ctx = _person()
    page = _page(ctx)
    db = MagicMock(spec=AsyncSession)
    latest = ArtifactVersion(
        actions=[{"form_workflow_id": str(uuid4()), "node_id": str(uuid4())}],
        bindings=[],
    )
    with (
        patch.object(ArtifactService, "_publishing_spec", return_value=None) as current_spec,
        pytest.raises(AuthorizationError, match="agent is gone"),
    ):
        await ArtifactService(db).publish_draft(
            ctx, page, latest, ArtifactMediaType.MARKDOWN, "Draft"
        )
    current_spec.assert_awaited_once_with(page)


@pytest.mark.security
async def test_copy_uses_readable_template_or_requires_edit_for_local_source() -> None:
    ctx = _person()
    original, destination = _page(ctx), _page(ctx)
    db = MagicMock(spec=AsyncSession)
    source = DraftCreate(title="Copy", media_type="text/markdown", content=f"app-file:{uuid4()}")
    template = TemplateCreate(template_id=original.id)
    with pytest.raises(ValidationError):
        TemplateCreate.model_validate({"template_id": original.id, "content": "unpublished"})
    with (
        patch.object(workspace.ArtifactWorkspace, "template", return_value=source) as read,
        patch.object(workspace.ArtifactWorkspace, "editable", return_value=original) as edit,
        patch.object(artifact_repo, "create", return_value=destination) as create,
        patch.object(repo, "locked_draft_usage", return_value=repo.DraftUsage(1, 44, None)),
        patch.object(repo, "append") as append,
        patch.object(ArtifactService, "detail", return_value=SimpleNamespace(id=destination.id)),
        patch.object(workspace.artifact_files, "copy_references", return_value="remapped") as copy,
    ):
        result = await routes.create_draft(ctx, db, template)
        assert result.id == destination.id
        read.assert_awaited_once_with(ctx, original.id)
        edit.assert_not_awaited()
        copy.assert_awaited_once_with(db, original.id, destination, source.content)
        assert append.await_args is not None
        assert append.await_args.args[1].content == "remapped"
        assert append.await_args.args[1].base_version_id is None
        local = source.model_copy(
            update={"copy_files_from": original.id, "content": "working copy"}
        )
        await routes.create_draft(ctx, db, local)
        edit.assert_awaited_once_with(ctx, original.id)
        copy.assert_awaited_with(db, original.id, destination, "working copy")
        edit.side_effect = AuthorizationError(message="Denied", details={})
        with pytest.raises(AuthorizationError):
            await routes.create_draft(ctx, db, local)
        read.side_effect = NotFoundError(message="App not found", details={})
        with pytest.raises(NotFoundError):
            await routes.create_draft(ctx, db, template)
        assert create.await_count == copy.await_count == append.await_count == 2


async def test_save_poll_publish_and_template() -> None:
    ctx = _person()
    page = _page(ctx)
    db = MagicMock(spec=AsyncSession)
    row = _draft(page)
    version = ArtifactVersion(id=uuid4(), artifact_id=page.id, media_type="text/markdown")
    detail = SimpleNamespace(current_version=None)
    with (
        patch.object(ArtifactService, "get", return_value=page),
        patch.object(artifact_repo, "lock", return_value=True) as lock,
        patch.object(artifact_repo, "create", return_value=page) as create,
        patch.object(artifact_repo, "latest_version", return_value=None) as latest,
        patch.object(ArtifactService, "kept", return_value=version),
        patch.object(ArtifactService, "detail", return_value=detail),
        patch.object(ArtifactService, "publish_draft", return_value=version) as publish,
        patch.object(repo, "locked_draft_usage", return_value=repo.DraftUsage(1, 8, None)),
        patch.object(repo, "append") as append,
        patch.object(repo, "heartbeat", return_value=[]),
        patch.object(repo, "head_number", return_value=1) as head,
        patch.object(repo, "revision", return_value=row) as revision,
        patch.object(repo, "history", return_value=[row]),
        patch.object(member_repo, "get_names_for_users", return_value={ctx.user_id: "Alex"}),
        patch.object(workspace, "version_source_text", return_value="Red blue"),
    ):
        result = await routes.create_draft(
            ctx, db, DraftCreate(title="Test", media_type="text/markdown", content=row.content)
        )
        assert result == detail and create.call_args.kwargs["owner_user_id"] == ctx.user_id
        assert append.call_count == 1 and append.call_args.args[1].content == "Red blue"
        with pytest.raises(NotFoundError):
            await routes.template(ctx, db, page.id)
        assert (await routes.history(ctx, db, page.id))[0].author == "Alex"
        assert (await routes.revision(ctx, db, page.id, 1)).content == "Red blue"
        poll = await routes.poll(ctx, db, page.id, PresenceInput())
        assert poll.draft.revision == 1
        known = RevisionRef(revision=1, base_version_id=None)
        assert (await routes.poll(ctx, db, page.id, PresenceInput(known=known))).draft is None
        save = DraftWrite(revision=1, base_version_id=None, content=row.content)
        assert (await routes.save(ctx, db, page.id, save)).revision == 1
        save.content = "Green"
        assert (await routes.save(ctx, db, page.id, save)).revision == 2
        lock.return_value = False
        with pytest.raises(NotFoundError):
            await routes.save(ctx, db, page.id, save)
        lock.return_value = True
        with pytest.raises(ConflictError):
            await routes.publish(ctx, db, page.id, PublishDraft(revision=2, base_version_id=None))
        await routes.publish(ctx, db, page.id, PublishDraft(revision=1, base_version_id=None))
        assert publish.call_args.args[-1] == "Red blue" and row.published
        latest.return_value = version
        detail.current_version = version
        assert (await routes.template(ctx, db, page.id)).content == "Red blue"
        repeat = PublishDraft(revision=1, base_version_id=version.id, rendered="Red blue")
        with pytest.raises(ConflictError):
            await routes.publish(ctx, db, page.id, repeat)
        repeat.rendered = "New value"
        await routes.publish(ctx, db, page.id, repeat)
        assert publish.call_args.args[-1] == "New value" and append.call_args.args[1].revision == 2
        with pytest.raises(ConflictError):
            await routes.save(ctx, db, page.id, save)
        save.revision = 0
        save.base_version_id = version.id
        with pytest.raises(ConflictError):
            await routes.save(ctx, db, page.id, save)
        revision.return_value = None
        assert (await routes.poll(ctx, db, page.id, PresenceInput())).draft.content == "Red blue"
        head.return_value = 0
        old = RevisionRef(revision=0, base_version_id=version.id)
        assert (await routes.poll(ctx, db, page.id, PresenceInput(known=old))).draft is None
        assert (await routes.save(ctx, db, page.id, save)).revision == 1
        with pytest.raises(NotFoundError):
            await routes.revision(ctx, db, page.id, 1)
        latest.return_value = None
        with pytest.raises(NotFoundError):
            await routes.poll(ctx, db, page.id, PresenceInput())


async def test_external_publish_keeps_old_revision_and_allows_editing_latest() -> None:
    ctx = _person()
    page = _page(ctx)
    editor = workspace.ArtifactWorkspace(MagicMock(spec=AsyncSession))
    previous = _draft(page)
    latest = ArtifactVersion(id=uuid4(), media_type="text/markdown")
    with (
        patch.object(artifact_repo, "latest_version", return_value=latest),
        patch.object(repo, "revision", return_value=previous) as read,
        patch.object(repo, "head_number", return_value=0),
        patch.object(repo, "locked_draft_usage", return_value=repo.DraftUsage(1, 8, None)),
        patch.object(repo, "append") as append,
        patch.object(workspace, "version_source_text", return_value="New publication"),
    ):
        known = RevisionRef(revision=0, base_version_id=latest.id)
        assert await editor.current(page, latest, known) is None
        read.assert_not_awaited()
        fresh = await editor.current(page, latest)
        assert fresh and fresh.content == "New publication" and not fresh.outdated
        with pytest.raises(ConflictError):
            await editor.save_locked(
                ctx, page, DraftWrite(revision=1, base_version_id=None, content="Old")
            )
        append.assert_not_awaited()
        saved = await editor.save_locked(
            ctx, page, DraftWrite(revision=0, base_version_id=latest.id, content="New")
        )
        assert saved.revision == 2 and saved.base_version_id == latest.id
        assert previous.content == "Red blue"


async def test_concurrent_rebase_requires_same_publication_and_kept_base() -> None:
    ctx = _person()
    page = _page(ctx)
    editor = workspace.ArtifactWorkspace(MagicMock(spec=AsyncSession))
    first = _draft(page)
    current = _draft(page)
    current.revision = 2
    current.content = "Red blue!"
    save = DraftWrite(revision=1, base_version_id=None, content="Green blue")
    with (
        patch.object(artifact_repo, "latest_version", return_value=None) as latest,
        patch.object(repo, "revision", return_value=current) as read,
        patch.object(repo, "locked_draft_usage", return_value=repo.DraftUsage(1, 8, None)),
        patch.object(repo, "append"),
        patch.object(workspace, "version_source_text", return_value=first.content),
    ):
        read.side_effect = [current, first, current]
        assert (await editor.save_locked(ctx, page, save)).content == "Green blue!"
        read.side_effect = [current, None]
        with pytest.raises(ConflictError):
            await editor.save_locked(ctx, page, save)
        save.revision = 0
        read.side_effect = None
        with pytest.raises(ConflictError):
            await editor.save_locked(ctx, page, save)
        version = ArtifactVersion(id=uuid4())
        latest.return_value = version
        save.base_version_id = current.base_version_id = version.id
        assert (await editor.save_locked(ctx, page, save)).content == "Green blue!"


@pytest.mark.security
async def test_discussion_access_never_follows_a_read_grant_into_a_draft() -> None:
    ctx = _person()
    page = _page(ctx)
    review = discussion.ArtifactDiscussion(MagicMock(spec=AsyncSession))
    version = uuid4()
    with (
        patch.object(
            discussion.AuthorizationService,
            "authorize",
            new_callable=AsyncMock,
            return_value=Decision(Reason.MISSING_PERMISSION),
        ) as allowed,
        patch.object(artifact_repo, "get_version", return_value=None),
        patch.object(
            discussion, "served", return_value=SimpleNamespace(version=SimpleNamespace(id=version))
        ),
        patch.object(
            discussion.resource_grant_repo, "discussion_access", return_value={"comment"}
        ) as levels,
    ):
        assert await review.access(ctx, page, version) == "hidden"
        allowed.return_value = Decision(Reason.ALLOWED)
        assert await review.access(ctx, page, version) == "hidden"
        assert await review.access(ctx, page, None) == "edit"
        allowed.side_effect = [Decision(Reason.ALLOWED), Decision(Reason.MISSING_PERMISSION)] * 6
        assert await review.access(ctx, page, None) == "hidden"
        assert await review.access(ctx, page, uuid4()) == "hidden"
        assert await review.access(ctx, page, version) == "comment"
        levels.return_value = {"view"}
        assert await review.access(ctx, page, version) == "view"
        levels.return_value = set()
        assert await review.access(ctx, page, version) == "hidden"


@pytest.mark.security
async def test_private_proposal_approval_and_thread_lifecycle() -> None:
    from app.services.api_runs import ApiRunService

    ctx = _person()
    page = _page(ctx)
    db = MagicMock(spec=AsyncSession)
    note = _comment(page)
    row = _draft(page)
    recipient, agent, request = uuid4(), uuid4(), uuid4()
    with (
        patch.object(ArtifactService, "get", return_value=page),
        patch.object(artifact_repo, "lock", return_value=True),
        patch.object(artifact_repo, "latest_version", return_value=None),
        patch.object(repo, "revision", return_value=row),
        patch.object(repo, "locked_draft_usage", return_value=repo.DraftUsage(1, 8, None)),
        patch.object(repo, "append"),
        patch.object(discussion.PrincipalService, "for_member", return_value=ctx),
        patch.object(discussion.NotificationService, "mentioned_in_app") as notify,
        patch.object(discussion.ArtifactDiscussion, "access", return_value="hidden") as access,
        patch.object(ApiRunService, "queue", return_value=SimpleNamespace(id=request)) as queue,
        patch.object(repo, "thread", return_value=[note]),
        patch.object(repo, "comment", return_value=note) as find,
        patch.object(member_repo, "get_names_for_users", return_value={ctx.user_id: "Alex"}),
    ):

        def allocate(item: ArtifactComment) -> None:
            item.id = uuid4()

        db.refresh.side_effect = allocate
        query = CommentCreate(
            body="Improve",
            version_id=None,
            quote="Red",
            mentions=[recipient, recipient],
            agent_id=agent,
        )
        with pytest.raises(AuthorizationError):
            await routes.post_comment(ctx, db, page.id, query)
        assert not (await routes.comments(ctx, db, page.id)).comments
        with pytest.raises(NotFoundError):
            await routes.resolve_comment(ctx, db, page.id, note.id, ResolveComment(resolved=True))
        access.return_value = "edit"
        queue.side_effect = NotFoundError(message="Unknown agent", details={})
        with pytest.raises(NotFoundError):
            await routes.post_comment(ctx, db, page.id, query)
        db.add.assert_not_called()
        queue.side_effect = None
        posted = await routes.post_comment(ctx, db, page.id, query)
        assert posted.request_id == request
        assert "Red" in queue.call_args.args[2].prompt and queue.call_args.kwargs["quotes_others"]
        notify.assert_awaited_once()
        access.side_effect = ["edit", "hidden"]
        await routes.post_comment(ctx, db, page.id, query)
        notify.assert_awaited_once()
        access.side_effect = None
        note.request_id = request
        assert (await routes.comments(ctx, db, page.id)).comments[0].request_id == request
        assert (await routes.comments(_person(), db, page.id)).comments[0].request_id is None
        reply = CommentCreate(body="Okay", version_id=None, parent_id=note.id)
        assert (await routes.post_comment(ctx, db, page.id, reply)).request_id is None
        await routes.resolve_comment(ctx, db, page.id, note.id, ResolveComment(resolved=True))
        assert note.resolved
        with pytest.raises(ConflictError):
            await routes.post_comment(ctx, db, page.id, reply)
        access.return_value = "comment"
        with pytest.raises(AuthorizationError):
            await routes.resolve_comment(
                _person(), db, page.id, note.id, ResolveComment(resolved=False)
            )
        await routes.resolve_comment(ctx, db, page.id, note.id, ResolveComment(resolved=False))
        assert not note.resolved
        access.return_value = "edit"
        action = DecideSuggestion(revision=1, base_version_id=None, accept=True)
        changed = await routes.decide_suggestion(ctx, db, page.id, note.id, action)
        assert changed.content == "Green blue" and note.decision == "accepted"
        with pytest.raises(ConflictError):
            await routes.decide_suggestion(ctx, db, page.id, note.id, action)
        other = _comment(page)
        find.return_value = other
        action.accept = False
        assert (
            await routes.decide_suggestion(ctx, db, page.id, other.id, action)
        ).content == row.content
        assert other.decision == "rejected"
        find.return_value = None
        with pytest.raises(NotFoundError):
            await routes.post_comment(ctx, db, page.id, reply)
        with pytest.raises(NotFoundError):
            await routes.resolve_comment(ctx, db, page.id, note.id, ResolveComment(resolved=True))
        with pytest.raises(NotFoundError):
            await routes.decide_suggestion(ctx, db, page.id, note.id, action)


@pytest.mark.security
@pytest.mark.parametrize("published", [True, False])
async def test_mention_links_only_open_while_the_thread_is_visible(published: bool) -> None:
    ctx = _person()
    assert ctx.user_id
    db = MagicMock(spec=AsyncSession)
    page = _page(ctx)
    version = uuid4() if published else None
    thread = uuid4()
    write = AsyncMock()
    with patch.object(NotificationCenterService, "write", new=write):
        await NotificationService(db).mentioned_in_app(
            recipient=ctx.user_id, app=page, comment=thread, version_id=version, author=uuid4()
        )
    write.assert_awaited_once()
    assert write.await_args
    kwargs = write.await_args.kwargs
    assert kwargs["event_type"] is NotificationEventType.MENTIONED
    assert f"/apps/{page.id}?comment={thread}" in kwargs["context_url"]
    assert (f"&version={version}" if published else "&draft=1") in kwargs["context_url"]
    assert kwargs["render_context"] == {
        "resource_kind": "app_comment",
        "artifact_id": str(page.id),
        "version_id": str(version) if version else None,
        "comment_id": str(thread),
    }
    notices = [
        Notification(
            id=uuid4(),
            recipient_user_id=ctx.user_id,
            organization_id=ctx.organization_id,
            event_type=NotificationEventType.MENTIONED.value,
            render_context=kwargs["render_context"],
        )
        for _ in range(2)
    ]
    center = NotificationCenterService(db)
    with (
        patch.object(artifact_repo, "get_by_ids", return_value=[page]) as pages,
        patch.object(discussion.ArtifactDiscussion, "access", return_value="view") as access,
    ):
        cache = await center._build_gate_cache(ctx, notices)
        for notice in notices:
            assert (await center.gate_for(ctx, notice, cache)).visible
        pages.assert_awaited_once_with(db, [page.id], organization_id=ctx.organization_id)
        access.assert_awaited_once_with(ctx, page, version)
        access.return_value = "hidden"
        assert not (await center.gate_for(ctx, notices[0])).visible
        access.reset_mock()
        page.archived_at = datetime.now(UTC)
        assert not (await center.gate_for(ctx, notices[0])).visible
        pages.return_value = []
        assert not (await center.gate_for(ctx, notices[0])).visible
        notices[0].organization_id = uuid4()
        assert not (await center.gate_for(ctx, notices[0])).visible
        access.assert_not_awaited()
