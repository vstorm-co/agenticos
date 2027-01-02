"""The Virtual Tables routes, through the app: the wire contract other components build on.

`tests/api/test_platform_routes.py` proves the collection routes are gated and the
per-table routes delegate to the service; `tests/integration/test_virtual_table_*.py`
proves what the service does against a database. What is left is the wire itself:
status codes, the replay header, the error envelope a client branches on, request
validation, and the OpenAPI document Kacper's external API is generated from.
"""

import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.exceptions import BadRequestError, NotFoundError
from app.core.permissions import OrgRoleName, Perm
from app.db.models.table_import import ImportState
from app.main import app
from app.schemas.agent import RunRequestRead
from app.schemas.presence import TableViewer, TableViewerList
from app.schemas.virtual_table import (
    ImportRead,
    PageSearch,
    RecordBatchResult,
    RecordCommentAnswerList,
    RecordCommentList,
    RecordCommentRead,
    RecordCommentWrite,
    RecordCount,
    RecordExists,
    RecordLinkedFrom,
    RecordList,
    RecordQuery,
    RecordRead,
    RecordRevisionList,
    RecordSource,
    SchemaPreview,
    TableImports,
    TableList,
    TableRead,
    TableScope,
    TableScopeCounts,
)
from app.services.authz.types import Credential, Execution, Principal
from app.services.virtual_tables import RecordWrite
from app.services.virtual_tables.exceptions import (
    IdempotencyKeyReuseError,
    InvalidRecordError,
    RevisionConflictError,
    RevisionRequiredError,
    SchemaDependencyError,
    TableArchivedError,
)
from app.services.virtual_tables.records import RecordExport

pytestmark = pytest.mark.anyio

_ORG = uuid.uuid4()
_TABLE = uuid.uuid4()
_VIEWER = uuid.uuid4()
_RECORD = uuid.uuid4()

OpenClient = Callable[[], AbstractAsyncContextManager[AsyncClient]]


async def _export(*_args: Any) -> RecordExport:
    async def lines() -> AsyncIterator[str]:
        yield "Name\r\n"
        yield "Ada\r\n"

    return RecordExport(filename="Orders.csv", lines=lines())


_AS_OF = datetime(2026, 11, 12, 9, 0, tzinfo=UTC)


def _record(revision: int = 1) -> RecordRead:
    return RecordRead(
        id=_RECORD,
        table_id=_TABLE,
        external_id="A-1",
        schema_version=1,
        values={"c": "x"},
        revision=revision,
        created_at=datetime(2026, 9, 21, tzinfo=UTC),
    )


def _table() -> TableRead:
    return TableRead(
        id=_TABLE,
        name="Orders",
        visibility="private",
        schema_version=1,
        created_at=datetime(2026, 9, 21, tzinfo=UTC),
        columns=[],
    )


@pytest.fixture
def service() -> MagicMock:
    return MagicMock(
        create_table=AsyncMock(return_value=_table()),
        list_tables=AsyncMock(
            return_value=TableList(
                items=[],
                total=0,
                scopes=TableScopeCounts(mine=0, organization=0, agents=0, projects=0, shared=0),
            ),
        ),
        describe_table=AsyncMock(return_value=_table()),
        update_table=AsyncMock(return_value=_table()),
        archive_table=AsyncMock(return_value=_table()),
        unarchive_table=AsyncMock(return_value=_table()),
        update_schema=AsyncMock(return_value=_table()),
        preview_schema=AsyncMock(return_value=SchemaPreview(columns=[])),
        list_schema_versions=AsyncMock(return_value={"items": []}),
        list_records=AsyncMock(return_value=RecordList(items=[], skip=0, limit=50, has_more=False)),
        count_records=AsyncMock(return_value=RecordCount(count=3, capped=False)),
        write_batch=AsyncMock(
            return_value=(RecordBatchResult(created=1, failed=[], as_of=_AS_OF), False)
        ),
        export_records=AsyncMock(side_effect=_export),
        record_exists=AsyncMock(return_value=True),
        get_record=AsyncMock(return_value=_record()),
        get_record_by_external_id=AsyncMock(return_value=_record()),
        create_record=AsyncMock(
            return_value=RecordWrite(record=_record(), created=True, replayed=False)
        ),
        update_record=AsyncMock(
            return_value=RecordWrite(record=_record(2), created=False, replayed=False)
        ),
        upsert_record=AsyncMock(
            return_value=RecordWrite(record=_record(), created=True, replayed=False)
        ),
        delete_record=AsyncMock(return_value=None),
        table_viewers=AsyncMock(
            return_value=TableViewerList(
                items=[TableViewer(user_id=_VIEWER, name="Anna", record_id=_TABLE)]
            )
        ),
    )


@pytest.fixture
def client(mock_redis: MagicMock, service: MagicMock) -> Iterator[OpenClient]:
    context = Principal(
        user_id=uuid.uuid4(),
        organization_id=_ORG,
        active_member_role=OrgRoleName.OWNER,
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
        custom_role_id=None,
        role_perms=None,
    )
    app.dependency_overrides[deps.get_auth_context] = lambda: context
    app.dependency_overrides[deps.get_redis] = lambda: mock_redis
    app.dependency_overrides[deps.get_virtual_table_service] = lambda: service
    app.dependency_overrides[deps.get_streaming_virtual_table_service] = lambda: service

    @asynccontextmanager
    async def open_client() -> AsyncIterator[AsyncClient]:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as opened:
            yield opened

    yield open_client
    app.dependency_overrides.clear()


def _url(suffix: str = "") -> str:
    return f"{settings.API_V1_STR}/tables{suffix}"


def _records(suffix: str = "") -> str:
    return _url(f"/{_TABLE}/records{suffix}")


async def test_a_table_is_created_with_201_and_listed_with_its_total(client, service):
    async with client() as http:
        created = await http.post(_url(), json={"name": "Orders", "columns": []})
        listed = await http.get(_url(), params={"q": "ord", "include_archived": "true"})

    assert created.status_code == 201 and created.json()["name"] == "Orders"
    assert listed.json() == {
        "items": [],
        "total": 0,
        "scopes": {"mine": 0, "organization": 0, "agents": 0, "projects": 0, "shared": 0},
    }
    assert service.list_tables.await_args.kwargs == {
        "include_archived": True,
        "search": "ord",
        "sort": "name",
        "scope": None,
        "skip": 0,
        "limit": 50,
    }


async def test_the_listing_can_be_asked_to_sort_by_most_recently_changed(client, service):
    async with client() as http:
        await http.get(_url(), params={"sort": "updated_at"})

    assert service.list_tables.await_args.kwargs["sort"] == "updated_at"


async def test_a_table_starts_from_a_template_and_the_templates_are_listed(client, service):
    templates = MagicMock(create=AsyncMock(return_value=_table()))
    app.dependency_overrides[deps.get_table_template_service] = lambda: templates
    try:
        async with client() as http:
            listed = await http.get(_url("/templates"))
            started = await http.post(_url(), json={"name": "Plan", "template": "roadmap"})
            mixed = await http.post(
                _url(),
                json={
                    "name": "Plan",
                    "template": "roadmap",
                    "columns": [{"label": "Mine", "type": "text"}],
                },
            )
    finally:
        app.dependency_overrides.pop(deps.get_table_template_service, None)

    assert {item["id"] for item in listed.json()["items"]} == {
        "note",
        "calendar",
        "roadmap",
        "crm",
        "meeting_notes",
        "sprint",
    }
    assert started.status_code == 201
    assert templates.create.await_args.args[1] == "roadmap"
    service.create_table.assert_not_awaited()
    assert mixed.status_code == 422


async def test_a_record_s_revisions_are_listed_and_one_is_restored(client, service):
    service.list_revisions = AsyncMock(return_value=RecordRevisionList(items=[], has_more=False))
    service.restore_revision = AsyncMock(
        return_value=RecordWrite(record=_record(), created=False, replayed=False)
    )
    record = uuid.uuid4()
    async with client() as http:
        listed = await http.get(_url(f"/{_TABLE}/records/{record}/revisions?limit=20&skip=5"))
        restored = await http.post(
            _url(f"/{_TABLE}/records/{record}/revisions/3/restore"),
            json={"expected_revision": 7},
        )
        zero = await http.post(
            _url(f"/{_TABLE}/records/{record}/revisions/0/restore"),
            json={"expected_revision": 7},
        )
        too_many = await http.get(_url(f"/{_TABLE}/records/{record}/revisions?limit=101"))

    assert (listed.status_code, listed.json()) == (200, {"items": [], "has_more": False})
    assert service.list_revisions.await_args.kwargs == {"skip": 5, "limit": 20}
    assert restored.status_code == 200
    args = service.restore_revision.await_args.args
    assert (args[3], args[4].expected_revision) == (3, 7)
    assert (zero.status_code, too_many.status_code) == (422, 422)


async def test_a_record_s_comments_are_listed_written_changed_and_deleted(client, service):
    comment = RecordCommentRead(
        id=uuid.uuid4(),
        record_id=_RECORD,
        parent_id=None,
        body="Looks right",
        author=RecordSource(kind="user", name="Ada"),
        mentions=[],
        created_at=datetime(2026, 12, 9, tzinfo=UTC),
        can_edit=True,
        can_delete=True,
    )
    service.list_comments = AsyncMock(return_value=RecordCommentList(items=[], has_more=False))
    service.create_comment = AsyncMock(
        return_value=RecordCommentWrite(comment=comment, unreached=["Bo"])
    )
    service.update_comment = AsyncMock(return_value=RecordCommentWrite(comment=comment))
    service.delete_comment = AsyncMock(return_value=None)
    base = f"/{_TABLE}/records/{_RECORD}/comments"
    async with client() as http:
        listed = await http.get(_url(f"{base}?limit=10"))
        created = await http.post(_url(base), json={"body": "Looks right"})
        empty = await http.post(_url(base), json={"body": ""})
        changed = await http.patch(_url(f"{base}/{comment.id}"), json={"body": "Fixed"})
        deleted = await http.delete(_url(f"{base}/{comment.id}"))

    assert (listed.status_code, service.list_comments.await_args.kwargs) == (
        200,
        {"skip": 0, "limit": 10},
    )
    assert (created.status_code, created.json()["unreached"]) == (201, ["Bo"])
    assert empty.status_code == 422
    assert (changed.status_code, changed.json()["comment"]["body"]) == (200, "Looks right")
    assert deleted.status_code == 204


async def test_an_asked_agent_s_answer_is_listed_posted_and_discarded_by_its_asker(client, service):
    comment = RecordCommentRead(
        id=uuid.uuid4(),
        record_id=_RECORD,
        parent_id=uuid.uuid4(),
        body="Call Acme.",
        author=RecordSource(kind="agent", name="Scout"),
        mentions=[],
        created_at=datetime(2026, 12, 10, tzinfo=UTC),
        can_edit=False,
        can_delete=True,
    )
    service.comment_answers = AsyncMock(return_value=RecordCommentAnswerList(items=[]))
    service.post_answer = AsyncMock(return_value=RecordCommentWrite(comment=comment))
    service.dismiss_answer = AsyncMock(return_value=None)
    request_id = uuid.uuid4()
    base = f"/{_TABLE}/records/{_RECORD}/comments/answers"
    async with client() as http:
        listed = await http.get(_url(base))
        posted = await http.post(_url(f"{base}/{request_id}"))
        discarded = await http.delete(_url(f"{base}/{request_id}"))

    assert (listed.status_code, listed.json()) == (200, {"items": []})
    assert (posted.status_code, posted.json()["comment"]["body"]) == (201, "Call Acme.")
    assert discarded.status_code == 204
    assert service.comment_answers.await_args.args[1:] == (_TABLE, _RECORD)
    assert service.post_answer.await_args.args[1:] == (_TABLE, _RECORD, request_id)
    assert service.dismiss_answer.await_args.args[1:] == (_TABLE, _RECORD, request_id)


@pytest.mark.security
async def test_a_key_not_issued_for_runs_reaches_no_waiting_answer(client, service):
    """Codex on #3959: an answer not yet posted is run output, which a key reads only
    when issued for `agents:run`, as `GET /run-requests/{id}` asks."""
    narrow = Principal(
        user_id=uuid.uuid4(),
        organization_id=_ORG,
        active_member_role=OrgRoleName.OWNER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.API_KEY,
        impersonator_id=None,
        key_scopes=frozenset({Perm.TABLES_VIEW, Perm.TABLES_EDIT}),
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
        api_key_id=uuid.uuid4(),
    )
    app.dependency_overrides[deps.get_auth_context] = lambda: narrow
    base = f"/{_TABLE}/records/{_RECORD}/comments/answers"
    async with client() as http:
        refused = [
            await http.get(_url(base)),
            await http.post(_url(f"{base}/{uuid.uuid4()}")),
            await http.delete(_url(f"{base}/{uuid.uuid4()}")),
        ]

    assert [answer.status_code for answer in refused] == [403, 403, 403]
    assert refused[0].json()["error"]["details"] == {"permission": "agents:run"}
    service.comment_answers.assert_not_called()


async def test_what_links_to_a_record_is_read_from_the_service(client, service):
    service.linked_from = AsyncMock(
        return_value=RecordLinkedFrom(records=[], projects=[], has_more=False)
    )
    async with client() as http:
        found = await http.get(_url(f"/{_TABLE}/records/{_RECORD}/linked-from"))
    assert (found.status_code, found.json()) == (
        200,
        {"records": [], "projects": [], "has_more": False},
    )
    assert service.linked_from.await_args.args[1:] == (_TABLE, _RECORD)


async def test_a_draft_is_queued_and_answers_where_to_poll(client, service):
    queued = RunRequestRead(
        id=uuid.uuid4(),
        status="queued",
        conversation_id=uuid.uuid4(),
        created_at=datetime(2026, 12, 9, tzinfo=UTC),
    )
    service.ask_for_draft = AsyncMock(return_value=queued)
    agent = uuid.uuid4()
    async with client() as http:
        asked = await http.post(
            _url(f"/{_TABLE}/records/{_RECORD}/drafts"),
            json={"agent_id": str(agent), "instruction": "Summarise"},
        )
    assert asked.status_code == 202
    assert asked.headers["location"] == f"{settings.API_V1_STR}/run-requests/{queued.id}"
    assert asked.json()["id"] == str(queued.id)
    _ctx, table, record, data = service.ask_for_draft.await_args.args
    assert (table, record, data.agent_id, data.instruction) == (
        _TABLE,
        _RECORD,
        agent,
        "Summarise",
    )


async def test_pages_are_searched_by_title(client, service):
    service.search_pages = AsyncMock(return_value=PageSearch(items=[], has_more=False))
    async with client() as http:
        found = await http.get(_url("/pages"), params={"search": "acme", "limit": 5})
        empty = await http.get(_url("/pages"), params={"search": ""})
    assert (found.status_code, found.json()) == (200, {"items": [], "has_more": False})
    assert service.search_pages.await_args.args[1:] == ("acme",)
    assert service.search_pages.await_args.kwargs == {"limit": 5}
    assert empty.status_code == 422


async def test_the_listing_narrows_to_one_tab_of_the_tables_home(client, service):
    async with client() as http:
        await http.get(_url(), params={"scope": "agents"})
        refused = await http.get(_url(), params={"scope": "everyone"})

    assert service.list_tables.await_args.kwargs["scope"] is TableScope.AGENTS
    assert refused.status_code == 422


async def test_the_per_table_routes_answer_with_the_table(client):
    async with client() as http:
        responses = [
            await http.get(_url(f"/{_TABLE}")),
            await http.patch(_url(f"/{_TABLE}"), json={"name": "Renamed"}),
            await http.post(_url(f"/{_TABLE}/archive")),
            await http.post(_url(f"/{_TABLE}/unarchive")),
            await http.put(_url(f"/{_TABLE}/schema"), json={"expected_version": 1, "columns": []}),
        ]
        versions = await http.get(_url(f"/{_TABLE}/schema-versions"))

    assert [r.status_code for r in responses] == [200, 200, 200, 200, 200]
    assert versions.json() == {"items": []}


async def test_who_has_the_table_open_is_read_through_the_service(client, service):
    async with client() as http:
        answer = await http.get(_url(f"/{_TABLE}/viewers"))

    assert answer.status_code == 200
    assert answer.json()["items"][0]["user_id"] == str(_VIEWER)
    assert answer.json()["items"][0]["record_id"] == str(_TABLE)
    assert service.table_viewers.await_args.args[1] == _TABLE


async def test_a_schema_preview_reads_the_same_body_and_its_time_zone(client, service):
    body = {"expected_version": 1, "columns": [], "time_zone": "Europe/Warsaw"}
    async with client() as http:
        preview = await http.post(_url(f"/{_TABLE}/schema/preview"), json=body)
        unknown = await http.post(
            _url(f"/{_TABLE}/schema/preview"), json={**body, "time_zone": "Mars/Base"}
        )

    assert preview.status_code == 200 and preview.json() == {"columns": []}
    assert service.preview_schema.await_args.args[2].time_zone == "Europe/Warsaw"
    assert unknown.status_code == 422


async def test_a_column_fill_is_estimated_started_stopped_and_followed(client, service):
    from datetime import UTC, datetime
    from decimal import Decimal

    from app.schemas.virtual_table import FillEstimate, FillOutcome, FillRead, FillStatus

    column = uuid.uuid4()
    read = FillRead(
        id=uuid.uuid4(),
        column_id=column,
        agent_id=uuid.uuid4(),
        runs_as_user_id=None,
        started_by=None,
        trigger="manual",
        refill=False,
        state="stopped",
        stop_reason="asked",
        total=3,
        filled=1,
        review=0,
        failed=0,
        skipped=0,
        queued=2,
        cost_usd=Decimal("0.04"),
        created_at=datetime.now(UTC),
        finished_at=datetime.now(UTC),
    )
    estimate = FillEstimate(cells=3, more=0, basis="none")
    service.start_fill = AsyncMock(return_value=FillOutcome(estimate=estimate))
    service.stop_fill = AsyncMock(return_value=read)
    service.fill_status = AsyncMock(return_value=FillStatus(fill=read))
    base = _url(f"/{_TABLE}/columns/{column}/fill")
    async with client() as http:
        started = await http.post(base, json={"dry_run": True, "refill": True})
        stopped = await http.post(f"{base}/stop")
        status = await http.get(base)
        unknown = await http.post(base, json={"cells": 3})

    assert started.status_code == 200 and started.json()["estimate"]["cells"] == 3
    assert service.start_fill.await_args.args[3].refill is True
    assert stopped.json()["stop_reason"] == "asked" and stopped.json()["queued"] == 2
    assert status.json()["fill"]["id"] == str(read.id)
    assert unknown.status_code == 422


async def test_an_undo_archives_only_an_unchanged_table(client, service):
    from datetime import UTC, datetime

    from app.core.exceptions import ConflictError

    async with client() as http:
        plain = await http.post(_url(f"/{_TABLE}/archive"))
        moment = "2026-12-12T10:00:00+00:00"
        guarded = await http.post(_url(f"/{_TABLE}/archive"), params={"unchanged_since": moment})
        service.archive_table.side_effect = ConflictError(
            message="The table changed", details={"changed": "records", "changed_by": "Ada"}
        )
        refused = await http.post(_url(f"/{_TABLE}/archive"), params={"unchanged_since": moment})

    assert plain.status_code == guarded.status_code == 200
    assert service.archive_table.await_args_list[0].kwargs == {"unchanged_since": None}
    assert service.archive_table.await_args_list[1].kwargs == {
        "unchanged_since": datetime(2026, 12, 12, 10, tzinfo=UTC)
    }
    assert refused.status_code == 409
    assert refused.json()["error"]["details"]["changed_by"] == "Ada"


async def test_cells_to_review_are_listed_and_one_accepted(client, service):
    from app.schemas.virtual_table import RecordList

    column, record = uuid.uuid4(), _record()
    service.cells_to_review = AsyncMock(
        return_value=RecordList(items=[record], skip=50, limit=10, has_more=False)
    )
    service.accept_cell = AsyncMock(return_value=record)
    base = _url(f"/{_TABLE}/columns/{column}/fill/review")
    async with client() as http:
        listed = await http.get(base, params={"skip": 50, "limit": 10})
        accepted = await http.post(
            f"{base}/{record.id}/accept", json={"revision": 4, "run_id": str(_TABLE)}
        )
        unbound = await http.post(f"{base}/{record.id}/accept")
        too_many = await http.get(base, params={"limit": 101})

    assert listed.status_code == 200 and listed.json()["items"][0]["id"] == str(record.id)
    assert service.cells_to_review.await_args.kwargs == {"skip": 50, "limit": 10}
    assert accepted.status_code == 200
    assert service.accept_cell.await_args.args[1:] == (_TABLE, column, record.id)
    assert service.accept_cell.await_args.kwargs == {"revision": 4, "run_id": _TABLE}
    # Keeping an answer names the revision it was read at.
    assert unbound.status_code == 422
    assert service.accept_cell.await_count == 1
    assert too_many.status_code == 422


async def test_creating_a_record_is_a_201_and_passes_the_operation_key_through(client, service):
    async with client() as http:
        response = await http.post(
            _records(),
            json={"external_id": "A-1", "values": {"c": "x"}},
            headers={"Idempotency-Key": "import-17"},
        )

    assert response.status_code == 201
    assert "idempotent-replayed" not in response.headers
    assert response.json()["revision"] == 1
    assert service.create_record.await_args.kwargs == {"operation_key": "import-17"}


async def test_a_replayed_write_says_so_in_a_header(client, service):
    service.create_record.return_value = RecordWrite(record=_record(), created=True, replayed=True)

    async with client() as http:
        response = await http.post(
            _records(), json={"values": {}}, headers={"Idempotency-Key": "k"}
        )

    assert response.status_code == 201
    assert response.headers["idempotent-replayed"] == "true"


async def test_an_upsert_is_201_when_it_creates_and_200_when_it_updates(client, service):
    async with client() as http:
        created = await http.put(_records("/by-external-id/A-1"), json={"values": {}})
        service.upsert_record.return_value = RecordWrite(
            record=_record(2), created=False, replayed=False
        )
        updated = await http.put(
            _records("/by-external-id/A-1"), json={"values": {}, "expected_revision": 1}
        )

    assert (created.status_code, updated.status_code) == (201, 200)
    assert service.upsert_record.await_args.args[2:3] == ("A-1",)


async def test_an_update_is_200_and_needs_its_expected_revision(client, service):
    async with client() as http:
        ok = await http.patch(
            _records(f"/{_RECORD}"), json={"expected_revision": 1, "values": {"c": "y"}}
        )
        missing = await http.patch(_records(f"/{_RECORD}"), json={"values": {}})
        misspelled = await http.patch(
            _records(f"/{_RECORD}"), json={"expected_revison": 1, "values": {}}
        )

    assert ok.status_code == 200 and ok.json()["revision"] == 2
    assert missing.status_code == 422 and misspelled.status_code == 422
    assert service.update_record.await_count == 1


async def test_a_delete_is_204_and_needs_its_expected_revision(client, service):
    async with client() as http:
        deleted = await http.delete(_records(f"/{_RECORD}"), params={"expected_revision": 3})
        missing = await http.delete(_records(f"/{_RECORD}"))

    assert deleted.status_code == 204 and deleted.content == b""
    assert missing.status_code == 422
    assert service.delete_record.await_args.kwargs["expected_revision"] == 3


async def test_the_literal_record_routes_are_not_swallowed_by_the_record_id_route(client):
    async with client() as http:
        exists = await http.get(_records("/exists"), params={"external_id": "A-1"})
        by_key = await http.get(_records("/by-external-id/A-1"))
        one = await http.get(_records(f"/{_RECORD}"))

    assert exists.json() == RecordExists(exists=True).model_dump()
    assert by_key.status_code == 200 and one.status_code == 200


async def test_listing_and_querying_records_hand_the_service_one_bounded_query(client, service):
    body = {
        "filters": [{"column_id": str(uuid.uuid4()), "op": "gte", "value": 3}],
        "sort": {"by": "updated_at", "direction": "desc"},
        "skip": 5,
        "limit": 10,
    }
    async with client() as http:
        plain = await http.get(
            _records(), params={"sort": "updated_at", "direction": "desc", "skip": 5, "limit": 10}
        )
        queried = await http.post(_records("/query"), json=body)
        too_many = await http.get(_records(), params={"limit": 101})
        too_deep = await http.post(_records("/query"), json={"skip": 10_001})

    assert plain.status_code == queried.status_code == 200
    assert (too_many.status_code, too_deep.status_code) == (422, 422)
    listed, searched = (call.args[2] for call in service.list_records.await_args_list)
    assert isinstance(listed, RecordQuery)
    assert (listed.sort.by, listed.sort.direction, listed.skip, listed.limit) == (
        "updated_at",
        "desc",
        5,
        10,
    )
    assert searched.filters[0].op == "gte" and searched.skip == 5


async def test_a_batch_hands_the_service_at_most_two_hundred_records(client, service):
    async with client() as http:
        written = await http.post(_records("/batch"), json={"records": [{"values": {}}]})
        empty = await http.post(_records("/batch"), json={"records": []})
        too_many = await http.post(_records("/batch"), json={"records": [{"values": {}}] * 201})

    assert written.status_code == 200
    assert written.json() == {
        "created": 1,
        "updated": 0,
        "failed": [],
        "as_of": _AS_OF.isoformat().replace("+00:00", "Z"),
    }
    assert "idempotent-replayed" not in written.headers
    assert (empty.status_code, too_many.status_code) == (422, 422)
    assert len(service.write_batch.await_args.args[2].records) == 1
    assert service.write_batch.await_args.kwargs["operation_key"] is None


async def test_a_batch_naming_a_time_without_a_zone_is_refused(client, service):
    async with client() as http:
        naive = await http.post(
            _records("/batch"),
            json={"records": [{"values": {}}], "as_of": "2026-11-12T09:00:00"},
        )

    assert naive.status_code == 422
    service.write_batch.assert_not_awaited()


async def test_a_batch_sent_again_under_its_key_says_it_was_replayed(client, service):
    service.write_batch.return_value = (
        RecordBatchResult(created=1, failed=[], as_of=_AS_OF),
        True,
    )
    async with client() as http:
        replayed = await http.post(
            _records("/batch"),
            json={"records": [{"values": {}}]},
            headers={"Idempotency-Key": "import-1"},
        )

    assert replayed.headers["idempotent-replayed"] == "true"
    assert service.write_batch.await_args.kwargs["operation_key"] == "import-1"


async def test_an_export_answers_a_csv_file_named_after_its_table(client, service):
    column_id = str(uuid.uuid4())
    async with client() as http:
        exported = await http.post(_records("/export"), json={"columns": [column_id]})

    assert exported.status_code == 200
    assert exported.headers["content-type"] == "text/csv; charset=utf-8"
    assert exported.headers["content-disposition"] == 'attachment; filename="Orders.csv"'
    assert exported.text == "Name\r\nAda\r\n"
    assert [str(c) for c in service.export_records.await_args.args[2].columns] == [column_id]


async def test_a_count_hands_the_service_the_filters_and_search_and_nothing_else(client, service):
    column_id = str(uuid.uuid4())
    async with client() as http:
        counted = await http.post(
            _records("/count"),
            json={
                "filters": [{"column_id": column_id, "op": "is_null", "value": True}],
                "search": " ada ",
            },
        )
        paged = await http.post(_records("/count"), json={"skip": 5})

    assert counted.status_code == 200
    assert counted.json() == {"count": 3, "capped": False}
    assert paged.status_code == 422
    query = service.count_records.await_args.args[2]
    assert (str(query.filters[0].column_id), query.search) == (column_id, "ada")


async def test_every_refusal_answers_in_the_one_envelope_with_its_own_code(client, service):
    record_id = uuid.uuid4()
    cases: list[tuple[Any, int, str, dict[str, Any]]] = [
        (
            RevisionConflictError(record_id=record_id, expected_revision=1, current_revision=4),
            409,
            "REVISION_CONFLICT",
            {"record_id": str(record_id), "expected_revision": 1, "current_revision": 4},
        ),
        (
            RevisionRequiredError(record_id=record_id, current_revision=4),
            428,
            "REVISION_REQUIRED",
            {"record_id": str(record_id), "current_revision": 4},
        ),
        (InvalidRecordError([("values.x", "Expected text")]), 422, "INVALID_RECORD", {}),
        (TableArchivedError(table_id=_TABLE), 409, "TABLE_ARCHIVED", {"table_id": str(_TABLE)}),
        (IdempotencyKeyReuseError(operation="record.create"), 422, "IDEMPOTENCY_KEY_REUSED", {}),
        (SchemaDependencyError([{"kind": "view", "id": record_id}]), 409, "SCHEMA_DEPENDENCY", {}),
    ]
    async with client() as http:
        for error, status_code, code, details in cases:
            service.update_record.side_effect = error
            response = await http.patch(
                _records(f"/{_RECORD}"), json={"expected_revision": 1, "values": {}}
            )
            body = response.json()
            assert response.status_code == status_code
            assert list(body) == ["error"]
            assert body["error"]["code"] == code
            assert details.items() <= (body["error"]["details"] or {}).items()


async def test_restoring_a_table_answers_with_it_or_the_refusal_a_console_branches_on(
    client, service
):
    restored = _table().model_copy(update={"can_edit": True})
    service.unarchive_table.return_value = restored
    async with client() as http:
        answered = await http.post(_url(f"/{_TABLE}/unarchive"))
        service.unarchive_table.side_effect = BadRequestError(
            message="Table 'Orders' is not archived", details={"table_id": _TABLE}
        )
        live = await http.post(_url(f"/{_TABLE}/unarchive"))
        service.unarchive_table.side_effect = NotFoundError(
            message="Table not found", details={"table_id": _TABLE}
        )
        unreachable = await http.post(_url(f"/{_TABLE}/unarchive"))

    assert answered.status_code == 200
    assert (answered.json()["can_edit"], answered.json()["can_restore"]) == (True, False)
    assert service.unarchive_table.await_args.args[1] == _TABLE
    assert (live.status_code, live.json()["error"]["code"]) == (400, "BAD_REQUEST")
    assert (unreachable.status_code, unreachable.json()["error"]["code"]) == (404, "NOT_FOUND")
    operation = app.openapi()["paths"][f"{settings.API_V1_STR}/tables/{{table_id}}/unarchive"]
    assert {"400", "404", "409", "429"} <= set(operation["post"]["responses"])


def test_the_openapi_document_types_the_write_contract():
    document = app.openapi()

    path = document["paths"][f"{settings.API_V1_STR}/tables/{{table_id}}/records/{{record_id}}"]
    patch = path["patch"]
    assert patch["responses"]["409"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ErrorEnvelope"
    }
    assert {"idempotency-key"} <= {p["name"] for p in patch["parameters"]}
    request = document["components"]["schemas"]["RecordUpdate"]
    assert set(request["required"]) == {"expected_revision", "values"}
    assert request["additionalProperties"] is False
    assert {"created_at", "updated_at"} <= set(
        document["components"]["schemas"]["RecordRead"]["properties"]
    )
    upsert = document["paths"][
        f"{settings.API_V1_STR}/tables/{{table_id}}/records/by-external-id/{{external_id}}"
    ]["put"]
    assert {"200", "201", "428"} <= set(upsert["responses"])


NUL = chr(0)


@pytest.mark.parametrize("spelling", ["2026/ORD-1", "2026%2FORD-1"])
async def test_an_external_id_containing_a_slash_is_reachable_by_both_routes(
    client, service, spelling
):
    async with client() as http:
        read = await http.get(_records(f"/by-external-id/{spelling}"))
        write = await http.put(_records(f"/by-external-id/{spelling}"), json={"values": {}})

    assert (read.status_code, write.status_code) == (200, 201)
    assert service.get_record_by_external_id.await_args.args[2] == "2026/ORD-1"
    assert service.upsert_record.await_args.args[2] == "2026/ORD-1"


async def test_an_external_id_that_would_hit_the_database_limit_or_hold_nul_is_a_422(
    client, service
):
    too_long = "x" * 256
    async with client() as http:
        responses = [
            await http.get(_records(f"/by-external-id/{too_long}")),
            await http.put(_records(f"/by-external-id/{too_long}"), json={"values": {}}),
            await http.get(_records("/by-external-id/a%00b")),
            await http.put(_records("/by-external-id/a%00b"), json={"values": {}}),
            await http.get(_records("/exists"), params={"external_id": f"a{NUL}b"}),
            await http.get(_url(), params={"q": f"a{NUL}b"}),
            await http.post(_records(), json={"external_id": f"a{NUL}b", "values": {}}),
            await http.post(_records(), json={"external_id": too_long, "values": {}}),
        ]

    assert [r.status_code for r in responses] == [422] * 8
    service.upsert_record.assert_not_awaited()
    service.create_record.assert_not_awaited()


@pytest.mark.parametrize(
    "body",
    [
        {"name": f"a{NUL}b"},
        {"name": "ok", "description": f"a{NUL}b"},
        {"name": "ok", "columns": [{"label": f"a{NUL}b", "type": "text"}]},
        {
            "name": "ok",
            "columns": [
                {"label": "Pick", "type": "single_select", "options": [{"label": f"a{NUL}b"}]}
            ],
        },
    ],
)
async def test_nul_in_a_name_description_or_label_is_a_422_not_a_database_error(
    client, service, body
):
    async with client() as http:
        response = await http.post(_url(), json=body)

    assert response.status_code == 422
    service.create_table.assert_not_awaited()


@pytest.mark.parametrize("raw", ["abc%0A", "a%0Ab", "a%0Db", "%0A"])
async def test_an_external_id_holding_a_line_break_is_a_422_not_a_silent_match_or_a_404(
    client, service, raw
):
    """`abc%0A` used to reach the route as `abc`, and `a%0Ab` matched nothing at all."""
    async with client() as http:
        read = await http.get(_records(f"/by-external-id/{raw}"))
        write = await http.put(_records(f"/by-external-id/{raw}"), json={"values": {}})

    assert (read.status_code, write.status_code) == (422, 422)
    assert read.json()["error"]["code"] == "VALIDATION_ERROR"
    service.get_record_by_external_id.assert_not_awaited()
    service.upsert_record.assert_not_awaited()


@pytest.mark.parametrize("external_id", ["abc\n", "a\nb", "a\rb"])
async def test_creating_a_record_with_a_line_break_in_its_external_id_is_a_422(
    client, service, external_id
):
    async with client() as http:
        response = await http.post(_records(), json={"external_id": external_id, "values": {}})

    assert response.status_code == 422
    service.create_record.assert_not_awaited()


async def test_the_idempotency_key_header_is_bounded(client, service):
    async with client() as http:
        too_long = await http.post(
            _records(), json={"values": {}}, headers={"Idempotency-Key": "k" * 129}
        )

    assert too_long.status_code == 422
    service.create_record.assert_not_awaited()


async def test_the_exists_query_refuses_a_line_break_in_the_external_id(client, service):
    async with client() as http:
        response = await http.get(_records("/exists"), params={"external_id": "a\nb"})

    assert response.status_code == 422
    service.record_exists.assert_not_awaited()


def test_a_url_for_the_upsert_route_carries_the_external_id_through_unchanged():
    """Building a URL runs the converter the other way, and must not touch the text."""
    path = app.url_path_for("upsert_record", table_id=_TABLE, external_id="2026/ORD-1")

    assert path.endswith(f"/tables/{_TABLE}/records/by-external-id/2026/ORD-1")


def test_the_openapi_document_lists_403_on_the_gated_routes_and_only_on_them():
    paths = app.openapi()["paths"]
    prefix = f"{settings.API_V1_STR}/tables"
    table_routes = {
        (path, method): operation
        for path, item in paths.items()
        if path.startswith(prefix) and "/sharing" not in path
        for method, operation in item.items()
    }

    with_403 = {key for key, operation in table_routes.items() if "403" in operation["responses"]}

    # The collection's role gate, and refusals about something the caller can already
    # see, so answered outright rather than as a 404: changes to a task board itself, a
    # view's visibility, which only its owner changes, resuming a table trigger
    # without the right to run its workflow, somebody else's comment, and a draft or a
    # comment's question for an agent the caller may read but not run.
    assert with_403 == {
        (prefix, "get"),
        (prefix, "post"),
        (f"{prefix}/pages", "get"),
        (f"{prefix}/templates", "get"),
        (f"{prefix}/{{table_id}}", "patch"),
        (f"{prefix}/{{table_id}}/archive", "post"),
        (f"{prefix}/{{table_id}}/unarchive", "post"),
        (f"{prefix}/{{table_id}}/schema", "put"),
        (f"{prefix}/{{table_id}}/schema/preview", "post"),
        (f"{prefix}/{{table_id}}/triggers/{{trigger_id}}", "patch"),
        (f"{prefix}/{{table_id}}/views/{{view_id}}", "patch"),
        (f"{prefix}/{{table_id}}/views/{{view_id}}", "delete"),
        (f"{prefix}/{{table_id}}/records/{{record_id}}/comments/{{comment_id}}", "patch"),
        (f"{prefix}/{{table_id}}/records/{{record_id}}/comments/{{comment_id}}", "delete"),
        (f"{prefix}/{{table_id}}/records/{{record_id}}/drafts", "post"),
        (f"{prefix}/{{table_id}}/records/{{record_id}}/comments", "post"),
    }
    refusal = table_routes[(prefix, "post")]["responses"]["403"]
    assert refusal["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ErrorEnvelope"
    }
    assert len(table_routes) > 10


@pytest.mark.security
@pytest.mark.parametrize("role", [OrgRoleName.VIEWER, OrgRoleName.OPERATOR])
async def test_a_role_without_tables_create_gets_the_403_the_document_promises(
    client, service, role
):
    """Checked against the real gate, not assumed: the status and the envelope's code."""
    viewer = Principal(
        user_id=uuid.uuid4(),
        organization_id=_ORG,
        active_member_role=role,
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
        custom_role_id=None,
        role_perms=None,
    )
    app.dependency_overrides[deps.get_auth_context] = lambda: viewer

    async with client() as http:
        refused = await http.post(_url(), json={"name": "Orders"})
        allowed_to_read = await http.get(_url())

    assert refused.status_code == 403
    body = refused.json()
    assert list(body) == ["error"]
    assert body["error"]["code"] == "AUTHORIZATION_ERROR"
    assert body["error"]["details"]["required"] == ["tables:create"]
    assert allowed_to_read.status_code == 200
    service.create_table.assert_not_awaited()


async def test_a_lone_surrogate_in_a_values_key_or_a_name_is_a_422_not_an_encoding_error(
    client, service
):
    """The refusal used to echo the key into its own body and fail to encode it."""
    escaped = chr(92) + "ud800"
    headers = {"content-type": "application/json"}
    async with client() as http:
        by_key = await http.post(
            _records(), content=('{"values": {"a' + escaped + '": 1}}').encode(), headers=headers
        )
        by_name = await http.post(
            _url(), content=('{"name": "a' + escaped + '"}').encode(), headers=headers
        )

    assert (by_key.status_code, by_name.status_code) == (422, 422)
    assert by_key.json()["error"]["code"] == "VALIDATION_ERROR"
    service.create_record.assert_not_awaited()
    service.create_table.assert_not_awaited()


class _CountingLimiter:
    """The shared Redis' fixed-window counter, per key, in memory."""

    def __init__(self) -> None:
        self.counts: dict[str, int] = {}
        self.keys: list[str] = []

    async def count_in_window(self, key: str, *, ttl: int) -> int:
        self.keys.append(key)
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key]


@pytest.fixture
def limiter(monkeypatch) -> Iterator[_CountingLimiter]:
    from app.services import rate_limit

    counter = _CountingLimiter()
    monkeypatch.setattr(settings, "RATE_LIMIT_TABLE_WRITES_PER_MINUTE", 3)
    rate_limit.configure(counter)
    yield counter
    rate_limit.configure(None)


def _as(user_id: uuid.UUID, org_id: uuid.UUID = _ORG, role=OrgRoleName.OWNER) -> None:
    app.dependency_overrides[deps.get_auth_context] = lambda: Principal(
        user_id=user_id,
        organization_id=org_id,
        active_member_role=role,
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
        custom_role_id=None,
        role_perms=None,
    )


_MUTATIONS = [
    ("post", _url(), {"name": "Orders"}),
    ("patch", _url(f"/{_TABLE}"), {"name": "Renamed"}),
    ("post", _url(f"/{_TABLE}/archive"), None),
    ("post", _url(f"/{_TABLE}/unarchive"), None),
    ("put", _url(f"/{_TABLE}/schema"), {"expected_version": 1, "columns": []}),
    ("post", _records(), {"values": {}}),
    ("patch", _records(f"/{_RECORD}"), {"expected_revision": 1, "values": {}}),
    ("put", _records("/by-external-id/A-1"), {"values": {}}),
    ("delete", _records(f"/{_RECORD}?expected_revision=1"), None),
]


@pytest.mark.security
@pytest.mark.parametrize(
    ("method", "url", "body"),
    _MUTATIONS,
    # Named, not derived from the values: the URLs carry ids minted at import, which differ
    # per xdist worker and make each worker collect differently named tests.
    ids=[
        "create-table",
        "rename-table",
        "archive-table",
        "unarchive-table",
        "change-schema",
        "create-record",
        "update-record",
        "upsert-record",
        "delete-record",
    ],
)
async def test_every_table_write_is_limited_and_the_refusal_says_when_to_come_back(
    client, limiter, method, url, body
):
    async with client() as http:
        answers = [await http.request(method, url, json=body) for _ in range(4)]

    assert [a.status_code == 429 for a in answers] == [False, False, False, True]
    refused = answers[-1]
    assert refused.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
    assert refused.json()["error"]["details"]["retry_after_seconds"] == 60
    assert refused.headers["Retry-After"] == "60"


@pytest.mark.security
async def test_the_allowance_belongs_to_one_member_in_one_organization(client, limiter):
    ada, grace, other_org = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    write = {"json": {"values": {}}}

    async with client() as http:
        _as(ada)
        burst = [await http.post(_records(), **write) for _ in range(4)]
        _as(grace)
        another_member = await http.post(_records(), **write)
        _as(ada, org_id=other_org)
        the_same_member_elsewhere = await http.post(_records(), **write)

    assert [r.status_code for r in burst] == [201, 201, 201, 429]
    assert another_member.status_code == 201
    assert the_same_member_elsewhere.status_code == 201
    assert len(set(limiter.keys)) == 3


@pytest.mark.security
async def test_reads_are_not_counted_and_a_refused_permission_does_not_spend_the_allowance(
    client, limiter
):
    async with client() as http:
        reads = [
            await http.get(_url()),
            await http.get(_url(f"/{_TABLE}")),
            await http.get(_records()),
            await http.post(_records("/query"), json={}),
            await http.post(_records("/count"), json={}),
            await http.post(_records("/export"), json={}),
        ]
        _as(uuid.uuid4(), role=OrgRoleName.VIEWER)
        refused = [await http.post(_url(), json={"name": "Orders"}) for _ in range(4)]

    assert all(r.status_code == 200 for r in reads)
    assert [r.status_code for r in refused] == [403] * 4
    assert limiter.keys == []


@pytest.mark.security
async def test_comments_have_their_own_limit_below_the_table_writes(
    client, limiter, service, monkeypatch
):
    """Each comment can name up to 20 readers who are all told, so a script within the
    table write limit could still send thousands of notifications a minute."""
    from app.services import rate_limit

    monkeypatch.setattr(settings, "RATE_LIMIT_TABLE_WRITES_PER_MINUTE", 100)
    monkeypatch.setattr(rate_limit, "RECORD_COMMENTS_PER_MINUTE", 2)
    comment = RecordCommentRead(
        id=uuid.uuid4(),
        record_id=_RECORD,
        parent_id=None,
        body="Ping",
        author=RecordSource(kind="user", name="Ada"),
        mentions=[],
        created_at=datetime(2026, 12, 12, tzinfo=UTC),
        can_edit=True,
        can_delete=True,
    )
    service.create_comment = AsyncMock(return_value=RecordCommentWrite(comment=comment))
    base = _url(f"/{_TABLE}/records/{_RECORD}/comments")

    async with client() as http:
        answers = [await http.post(base, json={"body": "Ping"}) for _ in range(3)]

    assert answers[-1].status_code == 429
    assert answers[-1].json()["error"]["message"] == (
        "Too many comments in the last minute. Wait and try again."
    )
    assert service.create_comment.await_count == 2


@pytest.mark.security
async def test_a_schema_preview_spends_the_write_allowance(client, limiter, service):
    """Codex on #3959: a preview reads every value of each column it retypes, as the
    change does, so a loop of previews keeps the limit the change keeps."""
    body = {"expected_version": 1, "columns": [], "time_zone": "UTC"}
    async with client() as http:
        answers = [await http.post(_url(f"/{_TABLE}/schema/preview"), json=body) for _ in range(4)]

    assert [a.status_code for a in answers] == [200, 200, 200, 429]
    assert service.preview_schema.await_count == 3


@pytest.mark.security
async def test_a_quota_refused_write_still_spends_the_allowance(client, limiter, service):
    """Unlike a permission refusal, `limit_table_write` is a route dependency that
    runs before the handler ever reaches the service - so a write the service goes
    on to refuse with `QuotaExceededError` has already been counted. A retry loop
    against a quota it will never clear must not also get to hammer the rate limit
    forever."""
    from app.services.virtual_tables.exceptions import QuotaExceededError

    service.create_record.side_effect = QuotaExceededError(
        quota="records", limit=1, message="A table may hold at most 1 record"
    )

    async with client() as http:
        answers = [await http.post(_records(), json={"values": {}}) for _ in range(4)]

    assert [a.status_code for a in answers] == [402, 402, 402, 429]
    assert len(limiter.keys) == 4


@pytest.mark.security
async def test_table_writes_stay_bounded_on_this_worker_when_the_shared_limiter_is_down(
    client, monkeypatch
):
    """`limit_table_write` is a storage boundary, not just a load control, so it must
    not inherit the shared limiter's fail-open default: a Redis that cannot be reached
    would otherwise leave every table write unmetered for the length of the outage, and
    a member could grow the shared database faster than the retention sweep removes it.
    A per-process floor holds the same allowance on this worker instead (#1823)."""
    from app.services import rate_limit

    down = MagicMock()
    down.count_in_window = AsyncMock(side_effect=ConnectionError("redis is down"))
    monkeypatch.setattr(settings, "RATE_LIMIT_TABLE_WRITES_PER_MINUTE", 3)
    monkeypatch.setattr(rate_limit, "_floor", rate_limit.LocalWindows())
    rate_limit.configure(down)

    try:
        async with client() as http:
            answers = [await http.post(_records(), json={"values": {}}) for _ in range(4)]
    finally:
        rate_limit.configure(None)

    assert [a.status_code for a in answers] == [201, 201, 201, 429]
    assert answers[-1].json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"


async def test_a_quota_refusal_is_a_402_in_the_one_envelope_with_no_content(client, service):
    from app.services.virtual_tables.exceptions import QuotaExceededError

    service.create_record.side_effect = QuotaExceededError(
        quota="records", limit=100_000, message="A table may hold at most 100000 records"
    )

    async with client() as http:
        response = await http.post(_records(), json={"values": {"c": "private text"}})

    assert response.status_code == 402
    assert response.json() == {
        "error": {
            "code": "QUOTA_EXCEEDED",
            "message": "A table may hold at most 100000 records",
            "details": {"quota": "records", "limit": 100000},
        }
    }
    assert "private text" not in response.text


def test_the_openapi_document_lists_429_on_every_write_and_402_only_where_something_is_stored():
    paths = app.openapi()["paths"]
    prefix = f"{settings.API_V1_STR}/tables"
    routes = {
        (path, method): operation
        for path, item in paths.items()
        if path.startswith(prefix) and "/sharing" not in path
        for method, operation in item.items()
    }
    writes = {key for key in routes if key[1] in {"post", "patch", "put", "delete"}} - {
        (f"{prefix}/{{table_id}}/records/query", "post"),
        (f"{prefix}/{{table_id}}/records/count", "post"),
        (f"{prefix}/{{table_id}}/records/export", "post"),
        (f"{prefix}/{{table_id}}/imports/{{import_id}}/parts/{{index}}", "put"),
    }
    storing = {
        (f"{prefix}/{{table_id}}/imports", "post"),
        (f"{prefix}/{{table_id}}/media", "post"),
        (prefix, "post"),
        (f"{prefix}/{{table_id}}/records", "post"),
        (f"{prefix}/{{table_id}}/records/{{record_id}}", "patch"),
        (f"{prefix}/{{table_id}}/records/by-external-id/{{external_id}}", "put"),
        (f"{prefix}/{{table_id}}/records/{{record_id}}/revisions/{{revision}}/restore", "post"),
    }

    limited = writes | {(f"{prefix}/{{table_id}}/records/export", "post")}
    assert {k for k, op in routes.items() if "429" in op["responses"]} == limited
    assert {k for k, op in routes.items() if "402" in op["responses"]} == storing
    assert storing <= writes


def test_the_export_is_served_by_a_table_service_on_the_session_it_is_given():
    session = MagicMock()

    assert deps.get_streaming_virtual_table_service(session).db is session


async def test_table_image_upload_and_private_bytes(client, service):
    from app.db.models.virtual_table import VirtualTableMedia

    media_id = uuid.uuid4()
    image = VirtualTableMedia(id=media_id, data=b"\x89PNG\r\n\x1a\n", mime_type="image/png")
    service.upload_image = AsyncMock(return_value=image)
    service.read_image = AsyncMock(return_value=image)
    async with client() as http:
        uploaded = await http.post(
            _url(f"/{_TABLE}/media"), files={"file": ("image.png", image.data, "image/png")}
        )
        assert uploaded.status_code == 201
        assert (
            uploaded.json()["url"]
            == f"/api/tables/{_TABLE}/media/{media_id}?organization_id={_ORG}"
        )
        service.discard_image = AsyncMock()
        discarded = await http.delete(_url(f"/{_TABLE}/media/{media_id}"))
        assert discarded.status_code == 204
        service.discard_image.assert_awaited_once()
        assert service.discard_image.await_args.args[1:] == (_TABLE, media_id)
        assert service.discard_image.await_args.args[0].organization_id == _ORG
        served = await http.get(_url(f"/{_TABLE}/media/{media_id}"))
        assert served.content == image.data
        assert served.headers["cache-control"] == "private, no-store"
        assert served.headers["x-content-type-options"] == "nosniff"
        assert served.headers["content-type"] == "image/png"


async def test_schema_history_accepts_an_exact_positive_version(client, service):
    async with client() as http:
        response = await http.get(_url(f"/{_TABLE}/schema-versions?version=7"))
        invalid = await http.get(_url(f"/{_TABLE}/schema-versions?version=0"))
    assert response.status_code == 200
    assert invalid.status_code == 422
    assert service.list_schema_versions.call_args.kwargs == {"version": 7}


@pytest.mark.security
async def test_starting_and_stopping_a_fill_spend_the_write_allowance(client, limiter, service):
    """Each start makes a fill row and a job; a loop of start and stop must not
    outrun the limit every other table write keeps."""
    from app.schemas.virtual_table import FillEstimate, FillOutcome

    service.start_fill = AsyncMock(
        return_value=FillOutcome(estimate=FillEstimate(cells=0, more=0, basis="none"))
    )
    service.stop_fill = AsyncMock(
        side_effect=NotFoundError(message="No fill of this column is running")
    )
    base = _url(f"/{_TABLE}/columns/{uuid.uuid4()}/fill")
    async with client() as http:
        answers = [
            await http.post(base, json={}),
            await http.post(f"{base}/stop"),
            await http.post(base, json={}),
            await http.post(f"{base}/stop"),
        ]

    assert [a.status_code for a in answers] == [200, 404, 200, 429]
    assert len(limiter.keys) == 4


def _import_read(state: str = "uploading") -> ImportRead:
    return ImportRead(
        id=uuid.uuid4(),
        table_id=_TABLE,
        created_by=None,
        file_name="leads.csv",
        size_bytes=10,
        received_bytes=0,
        part_bytes=8,
        state=ImportState(state),
        offset=0,
        rows=0,
        created=0,
        updated=0,
        refused=0,
        failures=[],
        created_at=_AS_OF,
    )


async def test_a_background_import_is_started_sent_in_parts_watched_and_stopped(client, service):
    read = _import_read()
    service.list_imports = AsyncMock(
        return_value=TableImports(
            imports=[read], records=3, record_limit=100, max_bytes=50, part_bytes=8
        )
    )
    service.start_import = AsyncMock(return_value=read)
    service.get_import = AsyncMock(return_value=read)
    sent: list[bytes] = []

    async def upload(_ctx, _table, _import, _index, read_part):
        sent.append(await read_part(8))
        return _import_read("running")

    service.upload_import_part = AsyncMock(side_effect=upload)
    service.stop_import = AsyncMock(return_value=_import_read("stopped"))
    imports = _url(f"/{_TABLE}/imports")
    async with client() as http:
        listed = await http.get(imports)
        started = await http.post(
            imports,
            json={"file_name": "leads.csv", "size_bytes": 10, "mapping": [None, "external_id"]},
        )
        got = await http.get(f"{imports}/{read.id}")
        part = await http.put(f"{imports}/{read.id}/parts/1", content=b"ab")
        stopped = await http.post(f"{imports}/{read.id}/stop")

    assert listed.json()["records"] == 3
    assert started.status_code == 201
    assert service.start_import.await_args.args[2].mapping == [None, "external_id"]
    assert service.start_import.await_args.args[2].time_zone == "UTC"
    assert got.json()["file_name"] == "leads.csv"
    assert part.json()["state"] == "running"
    assert service.upload_import_part.await_args.args[2:4] == (read.id, 1)
    assert sent == [b"ab"]
    assert stopped.json()["state"] == "stopped"


async def test_an_import_in_a_zone_that_does_not_exist_is_refused(client, service):
    service.start_import = AsyncMock()
    async with client() as http:
        response = await http.post(
            _url(f"/{_TABLE}/imports"),
            json={
                "file_name": "leads.csv",
                "size_bytes": 10,
                "mapping": ["name"],
                "time_zone": "Europe/Atlantis",
            },
        )

    assert response.status_code == 422
    service.start_import.assert_not_awaited()


async def test_a_part_longer_than_a_part_may_be_is_refused_while_it_is_read(
    client, service, monkeypatch
):
    monkeypatch.setattr("app.api.routes.v1.virtual_tables.PART_BYTES", 4)

    async def upload(_ctx, _table, _import, _index, read_part):
        return await read_part(8)

    service.upload_import_part = AsyncMock(side_effect=upload)
    async with client() as http:
        response = await http.put(
            _url(f"/{_TABLE}/imports/{uuid.uuid4()}/parts/0"), content=b"too long"
        )

    assert response.status_code == 400
    # Never past the deployment's largest part, whatever the import asked for.
    assert response.json()["error"]["details"] == {"max_bytes": 4}
