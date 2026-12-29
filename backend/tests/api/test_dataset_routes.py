"""The dataset routes, through the app.

`tests/api/test_platform_routes.py` proves the collection routes are gated and
the per-dataset routes delegate to the service; `tests/integration/test_datasets.py`
proves what the service does against Postgres. What is left is the HTTP layer
itself: which status each route answers with, that an upload reaches the service
as the bytes and name it was sent with, that `format` is the query parameter a
client writes, and that an export downloads as a file of the right type.
"""

import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.exceptions import NotFoundError
from app.core.permissions import OrgRoleName
from app.main import app
from app.schemas.dataset import (
    NO_EXPECTATION,
    DatasetCaseList,
    DatasetCaseRead,
    DatasetList,
    DatasetRead,
    DatasetSourcePrivacy,
    DatasetVersionList,
    DatasetVersionRead,
)
from app.services import dataset_files
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.exporting import ExportResult

pytestmark = pytest.mark.anyio

OpenClient = Callable[[], AbstractAsyncContextManager[AsyncClient]]

_NOW = datetime(2026, 10, 13, tzinfo=UTC)
_RUN_ID = uuid.uuid4()
_DATASET = DatasetRead(
    helper_defaults={"judge": "Grade", "generator": "Generate", "improver": "Improve"},
    id=uuid.uuid4(),
    name="refunds",
    visibility="private",
    latest_version=1,
    case_count=1,
    can_edit=True,
    created_at=_NOW,
)
_CASE = DatasetCaseRead(
    id=uuid.uuid4(), case_id=uuid.uuid4(), input="q", source="manual", created_at=_NOW
)
_VERSION = DatasetVersionRead(
    id=uuid.uuid4(), number=2, case_count=3, change="import", changed_cases=2, created_at=_NOW
)


@pytest.fixture
def service() -> MagicMock:
    stub = MagicMock()
    stub.list_readable = AsyncMock(return_value=DatasetList(items=[_DATASET], total=1))
    stub.create = AsyncMock(return_value=_DATASET)
    stub.read = AsyncMock(return_value=_DATASET)
    stub.read_case = AsyncMock(return_value=_CASE)
    stub.update = AsyncMock(return_value=_DATASET)
    stub.delete = AsyncMock(return_value=None)
    stub.list_versions = AsyncMock(return_value=DatasetVersionList(items=[_VERSION], total=1))
    stub.list_cases = AsyncMock(return_value=DatasetCaseList(items=[_CASE], total=1, version=1))
    stub.add_case = AsyncMock(return_value=_CASE)
    stub.add_from_message = AsyncMock(return_value=_CASE)
    stub.update_case = AsyncMock(return_value=_CASE)
    stub.remove_case = AsyncMock(return_value=None)
    stub.import_cases = AsyncMock(return_value=_VERSION)
    stub.export = AsyncMock(
        return_value=ExportResult(content="input\nq\n", filename="dataset_v1.csv", row_count=1)
    )
    return stub


@pytest.fixture
def client(mock_redis: MagicMock, service: MagicMock) -> Iterator[OpenClient]:
    context = Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role=OrgRoleName.OWNER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    app.dependency_overrides[deps.get_auth_context] = lambda: context
    app.dependency_overrides[deps.get_redis] = lambda: mock_redis
    app.dependency_overrides[deps.get_dataset_service] = lambda: service

    @asynccontextmanager
    async def open_client() -> AsyncIterator[AsyncClient]:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as opened:
            yield opened

    yield open_client
    app.dependency_overrides.clear()


def _url(suffix: str = "") -> str:
    return f"{settings.API_V1_STR}/datasets{suffix}"


async def test_each_route_answers_with_its_status(client: OpenClient, service: MagicMock) -> None:
    dataset = f"/{_DATASET.id}"
    case = f"{dataset}/cases/{_CASE.case_id}"
    async with client() as http:
        listed = await http.get(_url())
        runnable = await http.get(_url("?runnable=true&limit=1"))
        asking = await http.get(_url(f"?asks_run={_RUN_ID}"))
        created = await http.post(_url(), json={"name": "refunds"})
        read = await http.get(_url(dataset))
        renamed = await http.patch(_url(dataset), json={"description": "x"})
        versions = await http.get(_url(f"{dataset}/versions"))
        cases = await http.get(_url(f"{dataset}/cases?version=1"))
        twins = await http.post(
            _url(f"{dataset}/cases/twins?limit=1"), json={"input": "Refund window?"}
        )
        added = await http.post(
            _url(f"{dataset}/cases"), json={"input": "q", "reference_answer": "a"}
        )
        from_message = await http.post(
            _url(f"{dataset}/cases/from-message"), json={"message_id": str(uuid.uuid4())}
        )
        edited = await http.patch(_url(case), json={"note": "n"})
        removed = await http.delete(_url(case))
        deleted = await http.delete(_url(dataset))

    assert listed.json()["total"] == 1
    assert runnable.status_code == 200
    assert service.list_readable.call_args_list[1].kwargs["runnable"] is True
    assert asking.status_code == 200
    assert service.list_readable.call_args.kwargs["asked_by_run"] == _RUN_ID
    assert created.status_code == 201
    assert read.json()["can_edit"] is True
    assert renamed.status_code == 200
    assert versions.json()["items"][0]["number"] == 2
    assert cases.json()["version"] == 1
    assert twins.status_code == 200
    assert service.list_cases.call_args.kwargs["same_input"] == "Refund window?"
    assert twins.request.url.query == b"limit=1"
    assert added.status_code == 201
    assert from_message.status_code == 201
    assert edited.status_code == 200
    assert removed.status_code == 204
    assert deleted.status_code == 204


async def test_the_listing_narrows_to_what_the_caller_may_edit_when_asked(
    client: OpenClient, service: MagicMock
) -> None:
    async with client() as http:
        await http.get(_url("?editable=true&limit=1"))
        await http.get(_url())
    asked, plain = service.list_readable.await_args_list
    assert (asked.kwargs["editable"], asked.kwargs["limit"]) == (True, 1)
    assert plain.kwargs["editable"] is False


async def test_the_judge_filter_reaches_the_service(client: OpenClient, service: MagicMock) -> None:
    judge_id = uuid.uuid4()
    async with client() as http:
        await http.get(_url(f"?judge={judge_id}"))
        await http.get(_url())
    narrowed, plain = service.list_readable.await_args_list
    assert (narrowed.kwargs["judge_id"], plain.kwargs["judge_id"]) == (judge_id, None)


async def test_the_agent_filter_reaches_the_service(client: OpenClient, service: MagicMock) -> None:
    agent_id = uuid.uuid4()
    async with client() as http:
        await http.get(_url(f"?agent={agent_id}"))
        await http.get(_url())
    narrowed, plain = service.list_readable.await_args_list
    assert (narrowed.kwargs["agent_id"], plain.kwargs["agent_id"]) == (agent_id, None)


async def test_a_case_that_expects_nothing_is_refused_naming_the_field(
    client: OpenClient, service: MagicMock
) -> None:
    async with client() as http:
        refused = await http.post(_url(f"/{_DATASET.id}/cases"), json={"input": "q"})
    assert refused.status_code == 422
    assert refused.json()["error"]["details"]["fields"] == [
        {"field": "reference_answer", "message": NO_EXPECTATION}
    ]
    service.add_case.assert_not_awaited()


async def test_an_upload_reaches_the_service_with_its_name_and_declared_format(
    client: OpenClient, service: MagicMock
) -> None:
    async with client() as http:
        response = await http.post(
            _url(f"/{_DATASET.id}/import?format=jsonl"),
            files={"file": ("cases.txt", b'{"input": "q"}\n', "text/plain")},
        )
    assert response.status_code == 201
    assert response.json()["change"] == "import"
    kwargs = service.import_cases.await_args.kwargs
    assert kwargs == {"content": b'{"input": "q"}\n', "filename": "cases.txt", "fmt": "jsonl"}


async def test_an_upload_is_read_only_one_byte_past_the_limit(
    client: OpenClient, service: MagicMock
) -> None:
    """Enough for the service to refuse it by size, without holding all of it."""
    async with client() as http:
        await http.post(
            _url(f"/{_DATASET.id}/import"),
            files={
                "file": ("big.csv", b"x" * (settings.DATASET_IMPORT_MAX_BYTES + 10), "text/csv")
            },
        )
    assert len(service.import_cases.await_args.kwargs["content"]) == (
        settings.DATASET_IMPORT_MAX_BYTES + 1
    )


async def test_an_upload_past_the_limit_is_a_bad_request_naming_the_file(
    client: OpenClient, service: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The byte past the limit is the service's to refuse, as a domain 400 - not a 413 or
    a 500 from a request the server gave up reading."""
    monkeypatch.setattr(settings, "DATASET_IMPORT_MAX_BYTES", 10 * 1024 * 1024)
    service.import_cases.side_effect = lambda *_, content, **__: dataset_files.parse(content, "csv")
    async with client() as http:
        response = await http.post(
            _url(f"/{_DATASET.id}/import"),
            files={
                "file": ("big.csv", b"x" * (settings.DATASET_IMPORT_MAX_BYTES + 10), "text/csv")
            },
        )
    assert response.status_code == 400
    assert response.json()["error"]["details"]["fields"] == [
        {"field": "file", "message": "An import is at most 10 MB; split the file"}
    ]


@pytest.mark.parametrize(("fmt", "media"), [("csv", "text/csv"), ("jsonl", "application/x-ndjson")])
async def test_an_export_downloads_as_a_file(
    client: OpenClient, service: MagicMock, fmt: str, media: str
) -> None:
    async with client() as http:
        response = await http.get(_url(f"/{_DATASET.id}/export?format={fmt}&version=1"))
    assert response.status_code == 200
    assert response.headers["content-type"].startswith(media)
    assert "attachment" in response.headers["content-disposition"]
    assert service.export.await_args.kwargs == {"version": 1, "fmt": fmt}


async def test_a_dataset_the_service_will_not_show_is_a_404(
    client: OpenClient, service: MagicMock
) -> None:
    service.read.side_effect = NotFoundError(message="Dataset not found", details={})
    async with client() as http:
        response = await http.get(_url(f"/{uuid.uuid4()}"))
    assert response.status_code == 404


async def test_one_case_is_read_at_the_version_asked(
    client: OpenClient, service: MagicMock
) -> None:
    async with client() as http:
        read = await http.get(_url(f"/{_DATASET.id}/cases/{_CASE.case_id}?version=2"))

    assert read.json()["case_id"] == str(_CASE.case_id)
    _, kwargs = service.read_case.call_args
    assert kwargs == {"version": 2}


async def test_a_messages_source_check_is_not_read_as_a_dataset(
    client: OpenClient, service: MagicMock
) -> None:
    message_id = uuid.uuid4()
    service.source_privacy = AsyncMock(
        side_effect=[
            DatasetSourcePrivacy(private_to_other=True, owner_name="Pat"),
            NotFoundError(message="Message not found", details={}),
        ]
    )
    async with client() as http:
        private = await http.get(_url(f"/messages/{message_id}/source"))
        unknown = await http.get(_url(f"/messages/{uuid.uuid4()}/source"))

    assert private.status_code == 200
    assert private.json() == {"private_to_other": True, "owner_name": "Pat"}
    assert service.source_privacy.await_args_list[0].args[1] == message_id
    assert unknown.status_code == 404
    service.read.assert_not_called()
