"""Comments on a record: who reads, writes, edits and deletes them, and who is told (#3900)."""

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.exceptions import AuthorizationError, NotFoundError
from app.schemas.virtual_table import (
    ColumnDef,
    RecordCommentCreate,
    RecordCommentUpdate,
    RecordSource,
)
from app.services.authz.types import Action, Credential, Decision, Execution, Principal, Reason
from app.services.virtual_tables import VirtualTableService
from app.services.virtual_tables.comments import record_title

pytestmark = pytest.mark.anyio

MODULE = "app.services.virtual_tables.comments"
ME, READER, OUTSIDER = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
AT = datetime(2026, 12, 9, tzinfo=UTC)
TITLE = uuid.uuid4()
COLUMNS = [
    ColumnDef(id=uuid.uuid4(), label="Old", type="text", archived=True),
    ColumnDef(id=uuid.uuid4(), label="Count", type="integer"),
    ColumnDef(id=TITLE, label="Title", type="text"),
]
PERSON = RecordSource(kind="user", id=ME, name="Ada").stored()
AGENT = RecordSource(kind="agent", id=uuid.uuid4(), name="Scout").stored()


def _ctx(user: uuid.UUID | None = ME) -> Principal:
    return Principal(
        user_id=user,
        organization_id=uuid.uuid4(),
        active_member_role="viewer",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


def _comment(**fields) -> SimpleNamespace:
    return SimpleNamespace(
        id=fields.get("id", uuid.uuid4()),
        record_id=uuid.uuid4(),
        parent_id=fields.get("parent_id"),
        author_user_id=fields.get("author", ME),
        source=fields.get("source", PERSON),
        body=fields.get("body", "Looks right"),
        mentions=fields.get("mentions", []),
        created_at=AT,
        updated_at=None,
    )


class _Patched:
    """Every collaborator of the comment operations, replaced and inspectable."""

    def __init__(self, *, comment=None, edits_table=False, readable=(READER,)) -> None:
        self.record = SimpleNamespace(id=uuid.uuid4(), values={str(TITLE): " Acme deal "})
        self.table = SimpleNamespace(id=uuid.uuid4(), name="Deals")
        self.comment = comment
        self.edits_table = edits_table
        self.readable = set(readable)
        self.repo = MagicMock()
        self.repo.get = AsyncMock(return_value=comment)
        self.repo.add = AsyncMock(side_effect=lambda _db, **row: _comment(**_added(row)))
        self.repo.edit = AsyncMock(
            side_effect=lambda _db, row, *, body, mentions: _comment(
                id=row.id, body=body, mentions=mentions, source=row.source
            )
        )
        self.repo.delete = AsyncMock()
        self.repo.list_for_record = AsyncMock(return_value=[])
        self.notices = MagicMock()
        self.notices.mentioned_in_comment = AsyncMock()
        self.quotas = MagicMock(lock_storage=AsyncMock(), enforce_storage=AsyncMock())

    async def access(self, ctx, action, _target) -> Decision:
        if action is Action.TABLES_EDIT:
            return Decision(Reason.ALLOWED if self.edits_table else Reason.MISSING_PERMISSION)
        allowed = ctx.user_id in self.readable
        return Decision(Reason.ALLOWED if allowed else Reason.NOT_ADMITTED)

    async def member(self, *, organization_id, user_id):
        return None if user_id == OUTSIDER and OUTSIDER not in self.readable else _ctx(user_id)

    def __enter__(self) -> VirtualTableService:
        names = {ME: "Ada", READER: "Rita", OUTSIDER: "Otto"}
        self._patches = [
            patch(f"{MODULE}.comment_repo", self.repo),
            patch(f"{MODULE}.quotas", self.quotas),
            patch(f"{MODULE}.virtual_table_repo.get_record", AsyncMock(return_value=self.record)),
            patch(
                f"{MODULE}.member_repo.get_names_for_users",
                AsyncMock(
                    side_effect=lambda _db, *, organization_id, user_ids: {
                        user: names[user] for user in user_ids if user in names
                    }
                ),
            ),
            patch(f"{MODULE}.AuthorizationService.authorize", self.access),
            patch(f"{MODULE}.PrincipalService.for_tool_member", self.member),
            patch(f"{MODULE}.NotificationService", MagicMock(return_value=self.notices)),
            patch(
                f"{MODULE}.source_for",
                AsyncMock(return_value=RecordSource.model_validate(PERSON)),
            ),
        ]
        service = VirtualTableService(MagicMock())
        self._patches += [
            patch.object(service, "_load_table", AsyncMock(return_value=self.table)),
            patch.object(service, "_columns", AsyncMock(return_value=COLUMNS)),
        ]
        for item in self._patches:
            item.start()
        return service

    def __exit__(self, *_exc: object) -> None:
        for item in reversed(self._patches):
            item.stop()


def _added(row: dict) -> dict:
    return {
        "parent_id": row["parent_id"],
        "author": row["author_user_id"],
        "source": row["source"],
        "body": row["body"],
        "mentions": row["mentions"],
    }


def test_a_record_is_called_by_its_first_live_text_cell_or_else_its_table():
    values = {str(COLUMNS[0].id): "old", str(TITLE): "  Acme  "}
    assert record_title(values, COLUMNS, "Deals") == "Acme"
    assert record_title({str(TITLE): " "}, COLUMNS, "Deals") == "Deals"


async def test_a_comment_tells_who_can_open_the_table_and_names_who_cannot():
    patched = _Patched(readable=(ME, READER))
    with patched as service:
        written = await service.create_comment(
            _ctx(),
            uuid.uuid4(),
            uuid.uuid4(),
            RecordCommentCreate(
                body="@Rita @Otto please check",
                mentions=[READER, READER, OUTSIDER, ME, uuid.uuid4()],
            ),
        )

    assert [item.name for item in written.comment.mentions] == ["Rita", "Otto", "Ada"]
    assert written.unreached == ["Otto"]
    assert (written.comment.can_edit, written.comment.can_delete) == (True, True)
    told = patched.notices.mentioned_in_comment.await_args_list
    assert [call.kwargs["recipient"] for call in told] == [READER]
    assert told[0].kwargs["record_title"] == "Acme deal"
    assert told[0].kwargs["author"] == "Ada"


async def test_a_comment_is_written_under_the_storage_ceiling():
    patched = _Patched()
    with patched as service:
        await service.create_comment(
            _ctx(), uuid.uuid4(), uuid.uuid4(), RecordCommentCreate(body="+1")
        )
    patched.quotas.lock_storage.assert_awaited_once()
    patched.quotas.enforce_storage.assert_awaited_once()


async def test_a_reply_to_a_reply_joins_the_thread_of_its_first_comment():
    root = uuid.uuid4()
    patched = _Patched(comment=_comment(parent_id=root))
    with patched as service:
        written = await service.create_comment(
            _ctx(), uuid.uuid4(), uuid.uuid4(), RecordCommentCreate(body="+1", parent_id=root)
        )
    assert written.comment.parent_id == root

    patched = _Patched(comment=_comment(id=root))
    with patched as service:
        written = await service.create_comment(
            _ctx(), uuid.uuid4(), uuid.uuid4(), RecordCommentCreate(body="+1", parent_id=root)
        )
    assert written.comment.parent_id == root


async def test_a_missing_record_or_comment_is_not_found():
    patched = _Patched()
    with patched as service:
        with (
            patch(f"{MODULE}.virtual_table_repo.get_record", AsyncMock(return_value=None)),
            pytest.raises(NotFoundError, match="Record"),
        ):
            await service.list_comments(_ctx(), uuid.uuid4(), uuid.uuid4())
        with pytest.raises(NotFoundError, match="Comment"):
            await service.delete_comment(_ctx(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4())


async def test_the_list_pages_and_says_what_each_reader_may_do():
    rows = [_comment(), _comment(author=READER), _comment(source=AGENT), _comment()]
    patched = _Patched()
    patched.repo.list_for_record = AsyncMock(return_value=rows)
    with patched as service:
        listed = await service.list_comments(_ctx(), uuid.uuid4(), uuid.uuid4(), limit=3)

    assert listed.has_more is True
    assert [(item.can_edit, item.can_delete) for item in listed.items] == [
        (True, True),
        (False, False),
        (False, True),
    ]
    assert listed.items[2].author.name == "Scout"
    listed_with = patched.repo.list_for_record.await_args
    assert listed_with is not None and listed_with.kwargs["limit"] == 4


async def test_a_comment_with_an_unreadable_source_is_shown_as_the_system():
    patched = _Patched()
    patched.repo.list_for_record = AsyncMock(return_value=[_comment(source={"kind": "?"})])
    with patched as service:
        listed = await service.list_comments(_ctx(), uuid.uuid4(), uuid.uuid4())
    assert (listed.items[0].author.kind, listed.has_more) == ("system", False)


async def test_an_edit_tells_only_the_people_it_names_for_the_first_time():
    patched = _Patched(comment=_comment(mentions=[{"id": str(READER), "name": "Rita"}]))
    with patched as service:
        written = await service.update_comment(
            _ctx(),
            uuid.uuid4(),
            uuid.uuid4(),
            uuid.uuid4(),
            RecordCommentUpdate(body="@Rita @Otto", mentions=[READER, OUTSIDER]),
        )
    assert written.comment.body == "@Rita @Otto"
    assert written.unreached == ["Otto"]
    patched.notices.mentioned_in_comment.assert_not_awaited()


@pytest.mark.parametrize(
    "comment",
    [_comment(author=READER), _comment(source=AGENT)],
    ids=["somebody-else's", "an-agent's-on-my-behalf"],
)
async def test_only_the_person_who_wrote_a_comment_changes_it(comment):
    with _Patched(comment=comment, edits_table=True) as service, pytest.raises(AuthorizationError):
        await service.update_comment(
            _ctx(), uuid.uuid4(), uuid.uuid4(), comment.id, RecordCommentUpdate(body="x")
        )


async def test_its_member_or_a_table_editor_deletes_a_comment_and_nobody_else():
    mine = _Patched(comment=_comment(source=AGENT))
    with mine as service:
        await service.delete_comment(_ctx(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4())
    mine.repo.delete.assert_awaited_once()

    editor = _Patched(comment=_comment(author=READER), edits_table=True)
    with editor as service:
        await service.delete_comment(_ctx(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4())
    editor.repo.delete.assert_awaited_once()

    reader = _Patched(comment=_comment(author=READER))
    with reader as service, pytest.raises(AuthorizationError):
        await service.delete_comment(_ctx(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4())
    reader.repo.delete.assert_not_awaited()


async def test_a_comment_mention_links_the_record_page_and_has_its_own_wording():
    from app.db.models.notification import NotificationEventType
    from app.schemas.notification import _worded
    from app.services.notifications import NotificationService

    recipient, org, table, record, comment = (uuid.uuid4() for _ in range(5))
    write = AsyncMock()
    with patch("app.services.notification_center.NotificationCenterService.write", new=write):
        await NotificationService(MagicMock()).mentioned_in_comment(
            recipient=recipient,
            organization_id=org,
            table_id=table,
            record_id=record,
            comment_id=comment,
            record_title="Acme deal",
            author="Ada",
            excerpt="",
            actor_user_id=ME,
        )

    assert write.await_args is not None
    sent = write.await_args.kwargs
    assert sent["event_type"] is NotificationEventType.MENTIONED
    assert sent["occurrence_id"] == f"comment:{comment}:{recipient}"
    assert sent["summary"] == "Ada mentioned you in a comment on 'Acme deal'."
    assert sent["context_url"] == f"/tables/{table}/records/{record}?comment={comment}&org={org}"
    assert _worded(sent["render_context"]) == {
        "wording": "comment_mentioned",
        "mentioned_by": "Ada",
        "record_title": "Acme deal",
    }
