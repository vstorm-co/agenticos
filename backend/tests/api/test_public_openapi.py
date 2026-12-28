"""The public API's OpenAPI document agrees with the routes a key may call (#1796)."""

import asyncio
import json
import threading
from pathlib import Path
from typing import Any, Literal
from unittest.mock import patch

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.openapi.utils import get_openapi
from httpx import ASGITransport, AsyncClient

from app.api import public_document
from app.api.public_api import (
    INTERNAL,
    PUBLIC,
    public_openapi,
    public_operations,
)
from app.api.routes.v1 import public_openapi as public_openapi_route
from app.core.config import settings
from app.main import app

pytestmark = pytest.mark.anyio


def _refs(node: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str):
            found.add(ref)
        for value in node.values():
            found |= _refs(value)
    elif isinstance(node, list):
        for value in node:
            found |= _refs(value)
    return found


@pytest.fixture
async def document() -> dict[str, Any]:
    app.state.public_openapi = None
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        response = await http.get(f"{settings.API_V1_STR}/public/openapi.json")
    assert response.status_code == 200
    return response.json()


async def test_it_is_served_without_a_credential_and_holds_only_public_routes(
    document: dict[str, Any],
) -> None:
    paths = document["paths"]

    assert f"{settings.API_V1_STR}/agents" in paths
    assert f"{settings.API_V1_STR}/kb/{{kb_id}}/documents" in paths
    assert f"{settings.API_V1_STR}/kb/{{kb_id}}/ingestion" in paths
    # Console-only routes, and key management, are not part of the contract.
    assert f"{settings.API_V1_STR}/api-keys" not in paths
    assert f"{settings.API_V1_STR}/users/me" not in paths
    assert f"{settings.API_V1_STR}/orgs/{{org_id}}/leave" not in paths
    # A directory on the deployment's own disk is never a key's to point at.
    assert f"{settings.API_V1_STR}/rag/sync/local" not in paths
    assert "compatibility" in document["info"]["description"].lower()


async def test_every_reference_resolves_inside_the_document(document: dict[str, Any]) -> None:
    schemas = document["components"]["schemas"]

    for ref in _refs(document["paths"]) | _refs(schemas):
        assert ref.removeprefix("#/components/schemas/") in schemas, ref
    assert "HTTPValidationError" not in schemas


async def test_every_operation_needs_a_key_and_answers_the_error_envelope(
    document: dict[str, Any],
) -> None:
    envelope = {"$ref": "#/components/schemas/ErrorEnvelope"}

    for operations in document["paths"].values():
        for operation in operations.values():
            assert operation["security"] == [{"ApiKey": []}]
            for code in ("401", "403", "404", "422", "429"):
                schema = operation["responses"][code]["content"]["application/json"]["schema"]
                assert schema == envelope
    assert document["components"]["securitySchemes"]["ApiKey"]["scheme"] == "bearer"


async def test_the_document_is_built_once_per_process() -> None:
    app.state.public_openapi = b'{"cached":true}'
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
            response = await http.get(f"{settings.API_V1_STR}/public/openapi.json")
        assert response.json() == {"cached": True}
    finally:
        app.state.public_openapi = None


def test_a_route_mounted_directly_on_an_app_is_read_too() -> None:
    """Not every route arrives through `include_router`; one declared on the app
    itself, or opted out with `INTERNAL`, is answered from the route alone."""
    small = FastAPI()
    router = APIRouter(dependencies=[PUBLIC])

    @router.get("/public-thing")
    async def public_thing() -> dict[str, str]:
        return {}

    @router.get("/console-thing", openapi_extra=INTERNAL)
    async def console_thing() -> dict[str, str]:
        return {}

    @small.get("/bare", dependencies=[PUBLIC])
    async def bare() -> dict[str, str]:
        return {}

    small.include_router(router, prefix="/v1")

    operations = public_operations(small.routes)
    document = public_openapi(get_openapi(title="t", version="1", routes=small.routes), operations)

    assert ("get", "/v1/public-thing") in operations
    assert ("get", "/bare") in operations
    assert ("get", "/v1/console-thing") not in operations
    assert set(document["paths"]) == {"/v1/public-thing", "/bare"}


def test_a_route_can_declare_refusals_of_its_own() -> None:
    """The run route answers 500 and 502 naming the run (#2121); the document says
    so in the envelope, and the instruction that said so is not left in it."""
    small = FastAPI()

    @small.post(
        "/run",
        dependencies=[PUBLIC],
        openapi_extra={"x-error-responses": {"502": "The provider failed."}},
    )
    async def run() -> dict[str, str]:
        return {}

    document = public_openapi(
        get_openapi(title="t", version="1", routes=small.routes), public_operations(small.routes)
    )
    operation = document["paths"]["/run"]["post"]

    assert operation["responses"]["502"]["description"] == "The provider failed."
    assert operation["responses"]["502"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ErrorEnvelope"
    }
    assert "x-error-responses" not in operation


async def test_table_operations_are_part_of_the_public_contract(document: dict[str, Any]) -> None:
    prefix = f"{settings.API_V1_STR}/tables"
    paths = document["paths"]
    assert "post" in paths[prefix]
    assert "put" in paths[f"{prefix}/{{table_id}}/schema"]
    assert "post" in paths[f"{prefix}/{{table_id}}/records/query"]
    assert "post" in paths[f"{prefix}/{{table_id}}/records"]
    assert "put" in paths[f"{prefix}/{{table_id}}/records/by-external-id/{{external_id}}"]


async def test_workflow_runs_and_authoring_are_public_for_platform_mcp(
    document: dict[str, Any],
) -> None:
    prefix = f"{settings.API_V1_STR}/workflow-runs"
    paths = document["paths"]
    assert "post" in paths[prefix]
    assert "post" in paths[f"{prefix}/with-files"]
    assert "get" in paths[f"{prefix}/{{run_id}}"]
    assert "get" in paths[f"{prefix}/{{run_id}}/events"]
    assert "patch" in paths[f"{settings.API_V1_STR}/workflows/{{workflow_id}}/draft"]


async def test_a_workflows_log_is_readable_with_a_key_and_documented(
    document: dict[str, Any],
) -> None:
    paths = document["paths"]
    prefix = settings.API_V1_STR
    listing = paths[f"{prefix}/workflows/{{workflow_id}}/logs"]["get"]
    summary = paths[f"{prefix}/workflows/{{workflow_id}}/logs/summary"]["get"]
    assert "get" in paths[f"{prefix}/workflow-runs/{{run_id}}/logs"]
    assert "get" in paths[f"{prefix}/workflow-logs"]
    assert "newest first" in listing["description"]
    assert {"from", "to", "q", "include_test", "run", "skip", "limit"} <= {
        parameter["name"] for parameter in listing["parameters"]
    }
    assert "IANA time zone" in summary["description"]
    assert "tz" in {parameter["name"] for parameter in summary["parameters"]}
    assert f"{prefix}/workflows/{{workflow_id}}/log-alerts" not in paths


async def test_filing_an_answer_in_a_dataset_is_the_one_public_dataset_route(
    document: dict[str, Any],
) -> None:
    """A scheduled workflow files the answers people rated down with a key; the
    rest of the datasets stay the console's."""
    prefix = f"{settings.API_V1_STR}/datasets"
    paths = document["paths"]
    operation = paths[f"{prefix}/{{dataset_id}}/cases/from-message"]["post"]

    assert "datasets:edit" in operation["description"]
    assert "409" in operation["description"]
    assert operation["responses"]["409"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ErrorEnvelope"
    }
    assert [path for path in paths if path.startswith(prefix)] == [
        f"{prefix}/{{dataset_id}}/cases/from-message"
    ]
    assert list(paths[f"{prefix}/{{dataset_id}}/cases/from-message"]) == ["post"]


@pytest.fixture
def small(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FastAPI:
    monkeypatch.setattr(public_document, "STORED", tmp_path / "stored.json")
    router = APIRouter(dependencies=[PUBLIC])

    @router.get("/things")
    async def things() -> dict[str, str]:
        return {}

    application = FastAPI(title="Acme", version="1.2.3")
    application.include_router(router)
    return application


def test_the_stored_document_is_the_built_one_under_the_deployments_title(small: FastAPI) -> None:
    built = public_document.render(small)
    public_document.store(small)
    with patch.object(public_document, "build") as build:
        assert public_document.render(small) == built
        small.title = "Renamed"
        renamed = json.loads(public_document.render(small))
    build.assert_not_called()
    assert renamed["info"]["title"] == "Renamed public API"
    assert "/things" in renamed["paths"]


def test_a_document_another_version_stored_is_not_served(small: FastAPI) -> None:
    public_document.store(small)
    small.version = "1.2.4"
    assert json.loads(public_document.render(small))["info"]["version"] == "1.2.4"


def test_a_document_stored_under_another_api_prefix_is_not_served(
    small: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    public_document.store(small)
    monkeypatch.setattr(settings, "API_V1_STR", "/custom/v2")
    with patch.object(public_document, "build", wraps=public_document.build) as build:
        public_document.render(small)
    build.assert_called_once_with(small)


async def test_concurrent_first_requests_render_once_and_off_the_event_loop() -> None:
    threads: list[int] = []
    arrived = 0
    all_arrived = threading.Event()

    class Lock(asyncio.Lock):
        async def acquire(self) -> Literal[True]:
            nonlocal arrived
            arrived += 1
            if arrived == 3:
                all_arrived.set()
            return await super().acquire()

    def render(_app: FastAPI) -> bytes:
        # Held until every request is past the first check, so the later two
        # always find the document already rendered once they get the lock.
        assert all_arrived.wait(timeout=10)
        threads.append(threading.get_ident())
        return b"{}"

    app.state.public_openapi = None
    try:
        with (
            patch.object(public_document, "render", render),
            patch.object(public_openapi_route, "_rendering", Lock()),
        ):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as http:
                url = f"{settings.API_V1_STR}/public/openapi.json"
                answers = await asyncio.gather(*(http.get(url) for _ in range(3)))
    finally:
        app.state.public_openapi = None
    assert [answer.json() for answer in answers] == [{}, {}, {}]
    assert len(threads) == 1
    assert threads[0] != threading.get_ident()
