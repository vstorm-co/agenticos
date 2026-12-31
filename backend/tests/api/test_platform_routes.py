"""Authorization at the route layer - the failure unit tests cannot see.

A service can be perfectly guarded and the platform still wide open. The gate is
one argument on a decorator, so a route that forgets `require(...)` or names
the wrong permission breaks no unit test anywhere: the service it calls is still
tested, still correct, and now reachable by anyone. Only a request through the
real app says otherwise, which is what everything here does.

The load-bearing test is :class:`TestEveryPlatformRouteIsGuarded`. The rest
prove that today's gates behave; that one proves the *next* route will have a
gate at all.

Callers are built from synthetic roles rather than the real ones - a role
holding exactly one permission, and a role holding every permission except one.
Driving the tests from `owner` and `viewer` would only show that some role
is refused somewhere; isolating a single permission is what makes "this route is
gated on *this* permission, and nothing else" an assertion rather than a hope.
"""

import re
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, Protocol
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from fastapi.routing import APIRoute, APIWebSocketRoute, RouteContext, iter_route_contexts
from httpx import ASGITransport, AsyncClient

from app.agents.ask_user import QuestionItem
from app.api import deps
from app.core.config import settings
from app.core.exceptions import NotFoundError, RunExecutionError
from app.core.permissions import ROLE_PERMS, OrgRoleName, Perm, Scope
from app.db.models.ml_service_call import MLServiceCall
from app.db.models.resource_grant import Visibility
from app.main import app
from app.repositories.agent_run import (
    ApprovalRow,
    PeopleUsage,
    WindowAggregates,
    WindowBreakdown,
)
from app.schemas.agent import AgentRunResult, ParkedCall, ParkedQuestion
from app.services.agent_runner import RunSegment
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.ml import MLService
from app.services.parked_runs import Continued, DecidedApproval
from app.services.sharing import SharingService
from app.services.stats import StatsService
from app.services.transcript import RecordedToolCall

pytestmark = pytest.mark.anyio

_ORGANIZATION_ID = uuid4()
_CALLER_ID = uuid4()
_SOME_ID = UUID("00000000-0000-0000-0000-0000000000ff")

# Path parameters are irrelevant to an authorization decision - the gate runs
# before the handler ever loads a row - so every one of them gets the same id.
_PATH_PARAM = re.compile(r"\{[^}]+\}")


def _url(path: str, query: str = "") -> str:
    return f"{settings.API_V1_STR}{_PATH_PARAM.sub(str(_SOME_ID), path.replace('{installation_key}', 'trial'))}{query}"


# -- callers ------------------------------------------------------------------


def only(permission: Perm) -> str:
    """Name of a role holding this permission and nothing else."""
    return f"test:only:{permission.value}"


def all_but(permission: Perm) -> str:
    """Name of a role holding every permission except this one."""
    return f"test:all-but:{permission.value}"


def exactly(permissions: tuple[Perm, ...]) -> str:
    """Name of a role holding these permissions and nothing else."""
    return "test:exactly:" + "+".join(permission.value for permission in permissions)


@pytest.fixture
def synthetic_roles(monkeypatch: pytest.MonkeyPatch) -> None:
    """Install the two isolating roles for every permission in the catalog.

    Permission helpers read `ROLE_PERMS` by role name, so
    adding entries there is enough to describe a caller the product does not
    ship - which is the point: a real role holds too much to tell which of its
    permissions a route is actually checking.
    """
    for permission in Perm:
        monkeypatch.setitem(ROLE_PERMS, only(permission), {permission: Scope.ALL})
        monkeypatch.setitem(
            ROLE_PERMS,
            all_but(permission),
            {other: Scope.ALL for other in Perm if other is not permission},
        )
    for call in CALLS:
        if call.also:
            held = (call.permission, *call.also)
            monkeypatch.setitem(ROLE_PERMS, exactly(held), dict.fromkeys(held, Scope.ALL))


class _Absent:
    """A service stand-in whose every call reports its target as missing.

    Routes past the gate then answer 404, which makes "not 403" a statement
    about the gate rather than an accident of what a stub happened to return.
    A permitted caller reaching a handler is the whole assertion; what the
    handler would have found is another test's business.
    """

    def __getattr__(self, name: str) -> Any:
        # One route reaches through its service to the session underneath it
        # (`service.db`), so the stand-in has to answer as both.
        if name == "db":
            return self

        def absent(*args: Any, **kwargs: Any) -> Any:
            # Raising at call time rather than await time serves both shapes
            # of call site: an `await service.method()` never reaches the
            # await, and the one sync method in the surface
            # (`list_connectors`) refuses instead of handing FastAPI a
            # coroutine it cannot serialize.
            raise NotFoundError(message=f"nothing for {name}", details={})

        return absent


_SERVICE_DEPS = (
    deps.get_agent_registry_service,
    deps.get_agent_presence_service,
    deps.get_portability_service,
    # The org-wide `GET /triggers` and `POST /triggers/readiness` are the gated trigger
    # routes, so past their gate the stub answers 404 like the rest; the per-agent
    # routes are ungated and never reach this sweep.
    deps.get_agent_trigger_service,
    deps.get_agent_exposure_service,
    # Same shape again: a widget is one agent's public face, so who may publish
    # or take one down is `agents:publish` on that agent, resolved against its
    # grants rather than tested as a role.
    deps.get_agent_embed_service,
    deps.get_agent_runner_service,
    deps.get_approval_service,
    deps.get_skill_service,
    deps.get_skill_package_service,
    deps.get_context_service,
    deps.get_virtual_table_service,
    deps.get_durable_task_service,
    deps.get_memory_service,
    deps.get_model_profile_service,
    deps.get_sharing_service,
    deps.get_mcp_connection_service,
    deps.get_secret_service,
    deps.get_openai_codex_service,
    # Authorizing a Dropbox app is a secret written another way: renewing one in
    # place is the secret service's rotation, per-secret `secrets:edit` and grants
    # included, and the callback is bound to whoever started it by its state.
    deps.get_dropbox_authorization_service,
    deps.get_chatgpt_plan_service,
    deps.get_knowledge_base_service,
    deps.get_collection_access_service,
    deps.get_sync_source_service,
    deps.get_rag_document_service,
    deps.get_stats_service,
    deps.get_ml_service,
    deps.get_workflow_registry_service,
    deps.get_voice_usage_service,
    deps.get_solution_service,
    deps.get_room_service,
)


class _VisibleRunCosts:
    """The route contract projects a supplied run; disclosure policy has its own tests."""

    async def run_result(self, _ctx: Principal, data: AgentRunResult) -> AgentRunResult:
        return data


Provider = Callable[[], object]


class ClientFactory(Protocol):
    def __call__(
        self, role: str, overrides: dict[Callable[..., object], Provider] | None = None
    ) -> AbstractAsyncContextManager[AsyncClient]: ...


@pytest.fixture
def as_role(mock_redis: MagicMock) -> Iterator[ClientFactory]:
    """Open a client whose caller holds exactly the permissions of `role`.

    Overriding `get_auth_context` replaces the token, the organization header
    and the membership lookup in one move: none of its sub-dependencies run, so
    the request exercises the gate and nothing else. `overrides` replaces
    individual dependencies for the tests that need a service to actually do
    something.
    """

    @asynccontextmanager
    async def open_client(
        role: str, overrides: dict[Callable[..., object], Provider] | None = None
    ) -> AsyncIterator[AsyncClient]:
        context = Principal(
            user_id=_CALLER_ID,
            organization_id=_ORGANIZATION_ID,
            active_member_role=str(role),
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        absent = _Absent()
        app.dependency_overrides[deps.get_auth_context] = lambda: context
        app.dependency_overrides[deps.get_redis] = lambda: mock_redis
        app.dependency_overrides[deps.get_db_session] = lambda: absent
        for factory in _SERVICE_DEPS:
            app.dependency_overrides[factory] = lambda: absent
        app.dependency_overrides[deps.get_chat_cost_visibility_service] = _VisibleRunCosts
        app.dependency_overrides.update(overrides or {})
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client

    yield open_client
    app.dependency_overrides.clear()


# -- what each route is gated on ----------------------------------------------


@dataclass(frozen=True)
class Call:
    """One request, and the permission the platform intends to demand for it."""

    method: str
    path: str
    permission: Perm
    body: dict[str, Any] | None = None
    also: tuple[Perm, ...] = ()
    """Further permissions the route demands together with `permission`."""

    alternatives: tuple[Perm, ...] = ()
    """Any of these permissions also suffices on a require_any route."""

    query: str = ""
    """Appended verbatim, so it carries its own `?` - there is no route here that
    needs one twice and no reason for this to guess."""

    upload_field: str = "file"
    upload: bool = False
    """A multipart route, which is sent a token file rather than a JSON body.

    Without it the sweep posts JSON to a route declaring `UploadFile` and the
    request is refused as malformed. That is not a passing gate test: the
    admitted-caller assertion excludes 422 on purpose, so the route would fail
    for a reason that has nothing to do with the permission it demands.
    """

    def __str__(self) -> str:
        return f"{self.method} {self.path}"


async def _send(client: AsyncClient, call: Call) -> Any:
    """Make one call's request, as JSON or as a multipart upload."""
    if call.upload:
        return await client.request(
            call.method,
            _url(call.path, call.query),
            files={call.upload_field: ("probe.pdf", b"%PDF-1.4", "application/pdf")},
            data=call.body or {},
        )
    return await client.request(call.method, _url(call.path, call.query), json=call.body)


_SPEC: dict[str, Any] = {"name": "Support"}

# The intended gate for every platform route, written by hand. This is the
# specification the tests below check the app against - so it must not be
# derived from the app, or a route wired to the wrong permission would simply
# rewrite its own expectation.
# Only routes that carry a role-level `require()` gate belong here.
#
# Deliberately absent: everything acting on a single agent or skill. Those
# delegate to a service that reads the role scope *and* the grants on that row,
# because a role-level gate would refuse a viewer holding an explicit edit grant
# before the grant was ever consulted. Their refusals are proven in
# tests/test_agent_registry.py, tests/test_skills.py and the grant flows in
# tests/integration/test_platform_flows.py.
CALLS: tuple[Call, ...] = (
    Call(
        "POST",
        "/solutions/plan",
        Perm.AGENTS_VIEW,
        body={"name": "trial", "contexts": [{"key": "policy", "data": {"name": "Policy"}}]},
    ),
    Call(
        "POST",
        "/solutions/install",
        Perm.AGENTS_CREATE,
        body={
            "installation_key": "trial",
            "expected_manifest_hash": "0" * 64,
            "manifest": {
                "name": "trial",
                "contexts": [{"key": "policy", "data": {"name": "Policy"}}],
            },
        },
    ),
    Call(
        "POST",
        "/solutions/prepare",
        Perm.AGENTS_CREATE,
        body={"name": "trial", "contexts": [{"key": "policy", "data": {"name": "Policy"}}]},
    ),
    Call(
        "POST",
        "/solutions/install-plan",
        Perm.AGENTS_CREATE,
        body={
            "plan_id": "00000000-0000-4000-8000-000000000001",
            "installation_key": "trial",
            "expected_manifest_hash": "0" * 64,
        },
    ),
    Call("GET", "/solutions/installations/{installation_key}", Perm.AGENTS_CREATE),
    Call("GET", "/approvals/consents", Perm.APPROVALS_DECIDE),
    Call("DELETE", "/approvals/{approval_id}/consent", Perm.APPROVALS_DECIDE),
    Call("GET", "/api-keys/scopes", Perm.API_KEYS_CREATE),
    Call(
        "POST",
        "/api-keys",
        Perm.API_KEYS_CREATE,
        body={"name": "ci", "scopes": ["agents:view"]},
    ),
    Call("PATCH", "/assistant", Perm.ORG_SETTINGS, body={"enabled": False}),
    Call("GET", "/conversations/search", Perm.AGENTS_VIEW),
    Call("GET", "/assistant/configuration", Perm.ORG_SETTINGS),
    Call("POST", "/assistant/install", Perm.ORG_SETTINGS),
    Call("GET", "/agents/capabilities", Perm.AGENTS_VIEW),
    Call("GET", "/agents/presence", Perm.AGENTS_VIEW),
    Call("GET", "/agents/capabilities/mirage/backends", Perm.AGENTS_VIEW),
    Call("GET", "/agents/prompt-variables", Perm.AGENTS_VIEW),
    Call("GET", "/agents/templates", Perm.AGENTS_VIEW),
    Call("GET", "/agents/platform-mcp-tools", Perm.AGENTS_VIEW),
    Call(
        "POST",
        "/agents/templates/install",
        Perm.AGENTS_CREATE,
        body={"key": "healthcare/procedure-assistant"},
    ),
    Call("GET", "/agents/mcp-catalog", Perm.AGENTS_VIEW),
    Call("GET", "/agents", Perm.AGENTS_VIEW),
    # How close the organization is to its agent limit: only a caller who can
    # create an agent has a use for it.
    Call("GET", "/agents/ceiling", Perm.AGENTS_CREATE),
    Call(
        "GET",
        "/agents/import-destinations",
        Perm.AGENTS_CREATE,
        alternatives=(Perm.WORKFLOWS_CREATE, Perm.PROJECTS_CREATE),
        query="?kind=agent",
    ),
    Call("POST", "/agents/import-preview", Perm.AGENTS_CREATE, body={"text": "{}"}),
    Call(
        "POST",
        "/agents/import",
        Perm.AGENTS_CREATE,
        body={
            "operation_id": str(_SOME_ID),
            "bundle": {
                "roots": [f"agent/{_SOME_ID}"],
                "resources": [{"key": f"agent/{_SOME_ID}", "kind": "agent", "name": "Draft"}],
            },
            "choices": {},
        },
    ),
    Call("POST", "/agents", Perm.AGENTS_CREATE, body={"spec": _SPEC}),
    # A system agent is an agent too, so it is gated like `create`.
    Call("POST", "/agents/system", Perm.AGENTS_CREATE, body={"kind": "judge", "name": "Grader"}),
    # Promoting a specialist creates an agent, so it is gated like `create` - and
    # this is where "a specialist created inside someone else's run does not become
    # their agent" is enforced: a caller without `agents:edit` is refused before the
    # conversion runs.
    Call(
        "POST",
        "/agents/promote",
        Perm.AGENTS_CREATE,
        body={
            "specialist": {
                "name": "invoice-parser",
                "description": "Pulls line items out of an invoice",
                "instructions": "Read the invoice and return its line items.",
            }
        },
    ),
    # The org-wide trigger listing: a collection route gated on seeing agents, the
    # same coarse door as `GET /agents`. Per-agent trigger routes stay ungated and
    # let the service resolve `agents:run` per row.
    Call("GET", "/triggers", Perm.AGENTS_VIEW),
    Call("POST", "/triggers/readiness", Perm.AGENTS_VIEW, body={"trigger_ids": [str(uuid4())]}),
    Call("GET", "/trigger-portals", Perm.AGENTS_VIEW),
    # The trigger-templates catalog, gated on `agents:view` like `/trigger-portals`
    # beside it - browsing ready-made schedules, not acting on one agent.
    Call("GET", "/trigger-templates", Perm.AGENTS_VIEW),
    # `/trigger-portals/{portal_key}/targets` carries no role gate: it feeds one
    # agent's trigger create, so the service resolves `agents:run` on the agent
    # named in the query - a role gate refused the Viewer whose one run grant is
    # exactly what lets them create the trigger there.
    Call("GET", "/runs", Perm.RUNS_VIEW),
    Call("GET", "/watches", Perm.RUNS_VIEW),
    Call("GET", "/runs/rag", Perm.RUNS_VIEW),
    Call(
        "GET",
        "/runs/rag/export",
        Perm.RUNS_VIEW,
        query="?started_from=2020-01-01T00:00:00&started_to=2020-01-02T00:00:00",
    ),
    Call("GET", "/runs/rag/{call_id}", Perm.RUNS_VIEW),
    Call(
        "GET",
        "/runs/export",
        Perm.RUNS_VIEW,
        query="?started_from=2020-01-01T00:00:00&started_to=2020-01-02T00:00:00",
    ),
    Call("GET", "/runs/{run_id}", Perm.RUNS_VIEW),
    Call("GET", "/runs/{run_id}/outcomes", Perm.RUNS_VIEW),
    Call(
        "POST",
        "/runs/{run_id}/outcomes",
        Perm.RUNS_VIEW,
        body={"label": "deal_won", "verdict": "good"},
        # A report becomes evidence Improve acts on, so a read-only key may not file one.
        also=(Perm.AGENTS_RUN,),
    ),
    Call(
        "GET",
        "/approvals/export",
        Perm.APPROVALS_DECIDE,
        query="?created_from=2020-01-01T00:00:00&created_to=2020-01-02T00:00:00",
    ),
    Call("GET", "/spend", Perm.RUNS_VIEW),
    Call(
        "GET",
        "/spend/export",
        Perm.RUNS_VIEW,
        query="?from=2020-01-01T00:00:00&to=2020-01-02T00:00:00",
    ),
    Call(
        "POST",
        "/skills/import/preview",
        Perm.SKILLS_CREATE,
        body={"format": "zip"},
        upload=True,
        upload_field="files",
    ),
    Call(
        "POST",
        "/skills/import",
        Perm.SKILLS_CREATE,
        body={"format": "zip", "fingerprint": "a" * 64},
        upload=True,
        upload_field="files",
    ),
    Call(
        "POST",
        "/skills/with-files",
        Perm.SKILLS_CREATE,
        body={"skill": '{"name":"refunds","description":"How refunds work"}'},
        upload=True,
        upload_field="files",
    ),
    Call(
        "POST",
        "/skills/github/preview",
        Perm.SKILLS_CREATE,
        body={"repository": "octo/skills"},
    ),
    Call(
        "POST",
        "/skills/github/import",
        Perm.SKILLS_CREATE,
        body={
            "repository": "octo/skills",
            "branch": "main",
            "commit_sha": "a" * 40,
            "paths": ["review"],
        },
    ),
    Call("GET", "/skills", Perm.SKILLS_VIEW),
    Call("GET", "/skills/sections", Perm.SKILLS_VIEW, query="?arrange=agent"),
    Call("GET", "/skills/gallery", Perm.SKILLS_VIEW),
    Call("GET", "/skills/gallery/preview", Perm.SKILLS_VIEW, query="?key=healthcare/consent"),
    Call("GET", "/skills/behind-main", Perm.SKILLS_VIEW),
    Call("GET", "/skills/github/attention", Perm.SKILLS_VIEW),
    Call(
        "POST",
        "/skills/gallery/install",
        Perm.SKILLS_CREATE,
        body={"keys": ["healthcare/consent-explainer"]},
    ),
    Call(
        "POST",
        "/skills",
        Perm.SKILLS_CREATE,
        body={"name": "refunds", "description": "How refunds work"},
    ),
    Call("GET", "/context", Perm.CONTEXT_VIEW),
    Call(
        "POST",
        "/context",
        Perm.CONTEXT_CREATE,
        body={"name": "glossary", "description": "What the words mean"},
    ),
    Call(
        "POST",
        "/memory/claims/shared",
        Perm.CONTEXT_EDIT,
        body={"statement": "Atlas is a client"},
    ),
    Call(
        "POST",
        "/memory/notes/shared",
        Perm.CONTEXT_EDIT,
        body={"name": "handoff.md", "content": "Atlas handoff"},
    ),
    Call("GET", "/datasets", Perm.DATASETS_VIEW),
    Call("POST", "/datasets", Perm.DATASETS_CREATE, body={"name": "refund questions"}),
    # A knowledge gap is made of people's questions, so every route reads them
    # only with runs:view; which collection, agent and dataset is the service's.
    Call("GET", "/knowledge-gaps", Perm.RUNS_VIEW),
    Call("GET", "/knowledge-gaps/collections/{knowledge_base_id}", Perm.RUNS_VIEW),
    Call("POST", "/knowledge-gaps/collections/{knowledge_base_id}/regroup", Perm.RUNS_VIEW),
    Call("POST", "/knowledge-gaps/collections/{knowledge_base_id}/classify", Perm.RUNS_VIEW),
    Call("GET", "/knowledge-gaps/agents/{agent_id}", Perm.RUNS_VIEW),
    Call("GET", "/knowledge-gaps/{topic_id}", Perm.RUNS_VIEW),
    Call("POST", "/knowledge-gaps/{topic_id}/dismiss", Perm.RUNS_VIEW),
    Call("POST", "/knowledge-gaps/{topic_id}/reopen", Perm.RUNS_VIEW),
    Call("POST", "/knowledge-gaps/{topic_id}/draft", Perm.RUNS_VIEW),
    Call("GET", "/knowledge-gaps/{topic_id}/draft/estimate", Perm.RUNS_VIEW),
    Call(
        "PUT",
        "/knowledge-gaps/{topic_id}/draft",
        Perm.RUNS_VIEW,
        body={"title": "Parking", "content": "Visitors park on level -1."},
    ),
    Call(
        "POST",
        "/knowledge-gaps/{topic_id}/document",
        Perm.RUNS_VIEW,
        body={"title": "Parking", "content": "Visitors park on level -1."},
    ),
    Call(
        "POST",
        "/knowledge-gaps/{topic_id}/dataset",
        Perm.RUNS_VIEW,
        body={"dataset_id": "00000000-0000-0000-0000-000000000001"},
    ),
    Call("GET", "/datasets/review-queue", Perm.DATASETS_VIEW),
    Call("GET", "/eval-runs/recent", Perm.RUNS_VIEW),
    Call(
        "GET",
        "/datasets/judge-agreement",
        Perm.DATASETS_VIEW,
        query="?judge=00000000-0000-0000-0000-000000000001",
    ),
    Call("GET", "/tables", Perm.TABLES_VIEW),
    Call("POST", "/tables", Perm.TABLES_CREATE, body={"name": "orders"}),
    # Rooms (#3902): opening one is the gated act; every other room route is the
    # caller's own list or one room, which membership decides in the service.
    Call("POST", "/rooms", Perm.ROOMS_CREATE, body={"name": "Launch"}),
    Call("POST", "/rooms/direct", Perm.ROOMS_CREATE, body={"user_id": str(uuid4())}),
    Call("GET", "/tables/templates", Perm.TABLES_VIEW),
    Call("GET", "/tables/pages", Perm.TABLES_VIEW, query="?search=plan"),
    Call("POST", "/workflows/check-expression", Perm.WORKFLOWS_VIEW, body={"expression": "source"}),
    Call("GET", "/workflows/node-catalog", Perm.WORKFLOWS_VIEW),
    Call("GET", "/workflows/summary", Perm.WORKFLOWS_VIEW, query="?from=2020-01-01&to=2020-01-07"),
    Call("GET", "/workflows", Perm.WORKFLOWS_VIEW),
    Call("POST", "/workflows", Perm.WORKFLOWS_CREATE, body={"name": "Import orders"}),
    Call(
        "POST",
        "/workflows/prepare",
        Perm.WORKFLOWS_CREATE,
        body={
            "name": "Prepare orders",
            "graph": {
                "entry_node_id": str(_SOME_ID),
                "nodes": [
                    {
                        "id": str(_SOME_ID),
                        "definition_id": "trigger.manual",
                        "definition_version": 1,
                        "config": {},
                        "layout": {"x": 0, "y": 0},
                    }
                ],
            },
        },
    ),
    Call("POST", "/workflows/import", Perm.WORKFLOWS_CREATE, body={"name": "Imported"}),
    Call("POST", "/workflows/bundle-import-preview", Perm.WORKFLOWS_CREATE, body={"text": "{}"}),
    Call(
        "POST",
        "/workflows/bundle-import",
        Perm.WORKFLOWS_CREATE,
        body={
            "operation_id": str(_SOME_ID),
            "bundle": {
                "roots": [f"workflow/{_SOME_ID}"],
                "resources": [{"key": f"workflow/{_SOME_ID}", "kind": "workflow", "name": "Draft"}],
            },
            "choices": {},
        },
    ),
    Call("GET", "/workflow-runs", Perm.WORKFLOWS_VIEW),
    # Which providers exist and what shape of credential each takes is read by
    # the Builder's model picker, so it is gated on seeing agents rather than on
    # managing connections. Knowing Bedrock wants a key pair is not a secret.
    Call("GET", "/providers/catalog", Perm.AGENTS_VIEW),
    Call("GET", "/providers/currencies", Perm.AGENTS_VIEW),
    # Which models a provider offers, for the field where one is typed. Gated
    # on seeing agents like the catalog beside it: the answer is a public list
    # for OpenRouter and a list of model names for everyone else.
    Call("GET", "/providers/{provider}/models", Perm.AGENTS_VIEW),
    # Which providers can draw an image and which of their models may be asked to.
    # Gated the same way and for the same reason: it is the Builder's picker, and
    # "OpenAI draws through the Responses API" is not a secret.
    Call("GET", "/agents/mcp-servers", Perm.AGENTS_VIEW),
    Call("GET", "/providers/image-models", Perm.AGENTS_VIEW),
    Call("GET", "/providers/speech-to-text-models", Perm.AGENTS_VIEW),
    Call("GET", "/providers/text-to-speech-models", Perm.AGENTS_VIEW),
    Call("GET", "/providers/video-models", Perm.AGENTS_VIEW),
    Call("GET", "/providers/realtime-models", Perm.AGENTS_VIEW),
    # The organization's call minutes by agent, for the dashboard figure and the
    # Voice card: what the organization spent time on, read like its runs.
    Call(
        "GET",
        "/voice/usage",
        Perm.RUNS_VIEW,
        query="?start=2020-01-01T00:00:00Z&end=2020-01-02T00:00:00Z",
    ),
    Call("GET", "/providers/model-profiles", Perm.AGENTS_VIEW),
    Call(
        "POST",
        "/providers/model-profiles",
        Perm.MODELS_MANAGE,
        # A model names the vault secret it is keyed by; there is no second key
        # store to leave it out and fall back on.
        body={
            "label": "GPT-4.1",
            "provider": "openai",
            "model": "gpt-4.1",
            "secret_id": "00000000-0000-0000-0000-000000000001",
        },
    ),
    Call(
        "PATCH",
        "/providers/model-profiles/{profile_id}",
        Perm.MODELS_MANAGE,
        body={"secret_id": "00000000-0000-0000-0000-000000000001"},
    ),
    Call("DELETE", "/providers/model-profiles/{profile_id}", Perm.MODELS_MANAGE),
    Call("GET", "/audit", Perm.AUDIT_READ),
    Call("GET", "/audit/member-accounts", Perm.ORG_DELETE),
    Call("GET", "/audit/member-accounts/{user_id}", Perm.AUDIT_READ),
    Call(
        "GET",
        "/audit/export",
        Perm.AUDIT_READ,
        query="?created_from=2020-01-01T00:00:00&created_to=2020-01-02T00:00:00",
    ),
    # The organization's MCP servers, per-resource routes included. That is the
    # same rule the agent routes follow, not an exception to it: a role gate is
    # wrong where a resource grant could widen the answer, and a connection has
    # no grants and nobody to share it with. `mcp:manage` is the whole
    # decision - the permission the catalog names for MCP servers, which used
    # to be advertised in the matrix and checked nowhere.
    Call("GET", "/mcp-connections", Perm.MCP_MANAGE),
    Call(
        "PUT",
        "/mcp-connections/templates/{slug}",
        Perm.MCP_MANAGE,
        body={
            "name": "Helpdesk",
            "url": "https://helpdesk.example/mcp",
            "personal_fields": [{"name": "KEY", "label": "Key", "header": "X-API-Key"}],
        },
    ),
    Call(
        "DELETE",
        "/mcp-connections/templates/{slug}",
        Perm.MCP_MANAGE,
        query="?revision=" + "a" * 64,
    ),
    Call(
        # Declared above `/{connection_id}`, which would otherwise read the
        # literal segment as a malformed UUID and answer 422 before the gate.
        "POST",
        "/mcp-connections/oauth/start",
        Perm.MCP_MANAGE,
        body={"name": "github", "url": "https://mcp.example.com/mcp"},
    ),
    Call(
        # The GitHub OAuth App variant: fixed endpoints, the org's stored creds,
        # keyed to a trigger portal rather than a raw server URL.
        "POST",
        "/mcp-connections/oauth/start/github",
        Perm.MCP_MANAGE,
        body={"portal_key": "github"},
    ),
    Call(
        # The polled variant: no webhook to register, the deployment's own client,
        # and the same permission - connecting an account for the organization.
        "POST",
        "/mcp-connections/oauth/start/portal",
        Perm.MCP_MANAGE,
        body={"portal_key": "google"},
    ),
    Call(
        # The App variant, which is not an OAuth start at all: an App has no
        # consent flow, so connecting it is recording which installation this
        # organization's triggers belong to. Same permission for the same reason.
        "POST",
        "/mcp-connections/portals/github-app",
        Perm.MCP_MANAGE,
        body={"installation_id": "42"},
    ),
    Call(
        "POST",
        "/mcp-connections",
        Perm.MCP_MANAGE,
        body={"name": "github", "url": "https://mcp.example.com/mcp"},
    ),
    Call(
        # A polled mailbox's check interval, one setting for every trigger on it.
        "PUT",
        "/mcp-connections/portals/{connection_id}/poll-interval",
        Perm.MCP_MANAGE,
        body={"poll_interval_minutes": 5},
    ),
    Call(
        "PATCH",
        "/mcp-connections/{connection_id}",
        Perm.MCP_MANAGE,
        body={"is_enabled": False},
    ),
    # Believing a server's `readOnlyHint` lets an eval call its tools live, so it is
    # the same authority as editing the connection, not a lesser one.
    Call(
        "PATCH",
        "/mcp-connections/{connection_id}",
        Perm.MCP_MANAGE,
        body={"trust_read_only_hints": True},
    ),
    Call("DELETE", "/mcp-connections/{connection_id}", Perm.MCP_MANAGE),
    Call("GET", "/mcp-connections/{connection_id}/calls", Perm.MCP_MANAGE),
    Call("POST", "/mcp-connections/{connection_id}/test", Perm.MCP_MANAGE),
    # Knowledge bases: the collection routes carry the role gate; every
    # per-resource route hands the decision to the service, which resolves the
    # caller's scope and grants against the row - `readable_kb`/`writable_kb`.
    Call("GET", "/kb", Perm.COLLECTIONS_VIEW),
    Call("POST", "/kb", Perm.COLLECTIONS_CREATE, body={"name": "Docs", "scope": "org"}),
    Call(
        "POST",
        "/kb/embedding-probe",
        Perm.COLLECTIONS_CREATE,
        body={
            "embedding_endpoint_id": "00000000-0000-0000-0000-000000000001",
            "embedding_model": "m",
        },
    ),
    # The exception under /kb/{kb_id}: the organization's integrations - every
    # base's, not this one's - which `/org/integrations` gates the same way, so
    # no grant on the base in the path could widen it (#2745).
    Call("GET", "/kb/{kb_id}/sync-sources/org-integrations", Perm.CONNECTIONS_MANAGE),
    # Org-level sync integrations hold encrypted credentials, so the whole
    # surface is `connections:manage` - the permission, not a role-name list,
    # which is what this router used to check.
    Call("GET", "/org/integrations", Perm.CONNECTIONS_MANAGE),
    Call("GET", "/org/integrations/connectors", Perm.CONNECTIONS_MANAGE),
    Call(
        "POST",
        "/org/integrations",
        Perm.CONNECTIONS_MANAGE,
        body={"name": "Drive", "connector_type": "gdrive", "config": {"folder_id": "abc"}},
    ),
    Call(
        "POST",
        "/org/integrations/check",
        Perm.CONNECTIONS_MANAGE,
        body={
            "connector_type": "sharepoint",
            "config": {},
            "secret_id": "00000000-0000-0000-0000-000000000001",
        },
    ),
    Call("DELETE", "/org/integrations/{source_id}", Perm.CONNECTIONS_MANAGE),
    Call("POST", "/org/integrations/{source_id}/trigger", Perm.CONNECTIONS_MANAGE),
    Call("GET", "/org/integrations/{source_id}/logs", Perm.CONNECTIONS_MANAGE),
    # The organization's secrets. Same permission as the provider keys, for the
    # A secret is a shared resource now: it has an owner, a visibility and
    # grants, so the *collection* routes carry a role gate and the per-row ones
    # (PATCH, DELETE) hand the decision to the service - a gate there would
    # refuse a member holding an explicit grant before `resolve_access` could
    # widen their access.
    Call(
        "POST",
        "/secrets/openai-chatgpt",
        Perm.SECRETS_CREATE,
        body={
            "name": "My plan",
            "callback_url": "http://127.0.0.1:1455/auth/callback?code=c&state=s",
        },
    ),
    Call("GET", "/secrets/kinds", Perm.SECRETS_VIEW, alternatives=(Perm.SECRETS_CREATE,)),
    Call("GET", "/secrets/purposes", Perm.SECRETS_VIEW, alternatives=(Perm.SECRETS_CREATE,)),
    Call("GET", "/secrets", Perm.SECRETS_VIEW),
    Call("GET", "/secrets/references", Perm.SECRETS_VIEW),
    Call(
        "POST",
        "/secrets",
        Perm.SECRETS_CREATE,
        body={
            "name": "Weather API",
            "value": {"kind": "api_key", "api_key": "not-a-real-key"},
        },
    ),
    Call("GET", "/secrets/dropbox/redirect-uri", Perm.SECRETS_CREATE),
    Call(
        "POST",
        "/secrets/dropbox/held",
        Perm.SECRETS_CREATE,
        body={"hold": "h" * 43, "hold_id": "i" * 22, "name": "Dropbox"},
    ),
    Call(
        "POST",
        "/secrets/dropbox/authorize",
        Perm.SECRETS_CREATE,
        body={
            "browser_nonce": "n" * 43,
            "app_key": "abcdefghij12345",
            "app_secret": "app-secret-value",
            "name": "Dropbox",
        },
    ),
    Call(
        "POST",
        "/secrets/openai-codex",
        Perm.SECRETS_CREATE,
        body={
            "name": "ChatGPT",
            "callback_url": "http://localhost:1455/auth/callback?code=c&state=s",
        },
    ),
    # Where sandboxes run, split across two gates. The reads carry
    # `connections:view` - a session list, an activity log and a host's ceilings
    # are what an operator watches when an agent keeps hitting a memory limit, and
    # that authority reaches no credential. The writes stay `connections:manage`,
    # the same permission the vault carries, because registering a host decides
    # which one an agent's shell runs on and attaches the secret that starts
    # containers there. Every route including the per-resource ones: a connection
    # has no grants, so a gate here cannot refuse somebody a grant would have
    # admitted.
    Call("GET", "/service-connections", Perm.CONNECTIONS_VIEW),
    Call(
        "POST",
        "/service-connections",
        Perm.CONNECTIONS_MANAGE,
        body={
            "name": "GPU box",
            "kind": "embedding",
            "provider": "ollama",
            "base_url": "http://ollama:11434/v1",
        },
    ),
    Call("PATCH", "/service-connections/{service_id}", Perm.CONNECTIONS_MANAGE, body={}),
    # A test spends embedding quota and writes nothing; it is `connections:manage`
    # because it sends a base's text to the address under test.
    Call("GET", "/service-connections/{service_id}/probe/estimate", Perm.CONNECTIONS_MANAGE),
    Call("POST", "/service-connections/{service_id}/probe", Perm.CONNECTIONS_MANAGE, body={}),
    # A Docling test sends a stored key to the address under test and stores nothing.
    Call(
        "POST",
        "/service-connections/test",
        Perm.CONNECTIONS_MANAGE,
        body={
            "kind": "document_parser",
            "provider": "docling",
            "base_url": "http://docling.internal:5001",
        },
    ),
    # The standalone ML services, all on one permission. `ml:invoke` is separate
    # from `agents:run` so that an integration which parses documents cannot also
    # spend the organization's model budget.
    Call("GET", "/ml/services", Perm.ML_INVOKE),
    Call("POST", "/ml/documents/analyze", Perm.ML_INVOKE, upload=True),
    Call("POST", "/ml/documents/ocr", Perm.ML_INVOKE, upload=True),
    Call("POST", "/ml/audio/transcriptions", Perm.ML_INVOKE, upload=True),
    Call("POST", "/ml/privacy/pii", Perm.ML_INVOKE, body={"text": "hello"}),
    Call("GET", "/ml/calls", Perm.ML_INVOKE),
    # The transcription summary names agents and bots, so it reads like `/spend`:
    # `ml:invoke` alone (every Member) is not enough (#1797).
    Call("GET", "/ml/calls/summary", Perm.RUNS_VIEW),
    Call("GET", "/ml/calls/{call_id}", Perm.ML_INVOKE),
    Call("DELETE", "/service-connections/{service_id}", Perm.CONNECTIONS_MANAGE),
    Call("GET", "/sandbox-connections", Perm.CONNECTIONS_VIEW),
    Call(
        "POST",
        "/sandbox-connections",
        Perm.CONNECTIONS_MANAGE,
        body={"name": "Local Docker", "kind": "docker", "base_url": "http://sandboxd:8080"},
    ),
    # Asking what this deployment can already see, and testing an address before a
    # row exists for it, are the same authority as registering one: both reach a
    # host, and the second unseals a credential to do it. `manage`, not `view`.
    Call("GET", "/sandbox-connections/local", Perm.CONNECTIONS_MANAGE),
    # The runtime catalog contacts nothing and names what this deployment's images
    # are built from - a read the connection form needs before an operator can
    # even see which runtimes a host allows, so it rides on `connections:view`.
    Call("GET", "/sandbox-connections/runtimes", Perm.CONNECTIONS_VIEW),
    Call("POST", "/sandbox-connections/local/credential", Perm.CONNECTIONS_MANAGE),
    Call(
        "POST",
        "/sandbox-connections/probe",
        Perm.CONNECTIONS_MANAGE,
        body={"base_url": "http://sandboxd:8080"},
    ),
    Call("PATCH", "/sandbox-connections/{connection_id}", Perm.CONNECTIONS_MANAGE, body={}),
    Call("DELETE", "/sandbox-connections/{connection_id}", Perm.CONNECTIONS_MANAGE),
    Call("GET", "/sandbox-connections/{connection_id}/policy", Perm.CONNECTIONS_VIEW),
    Call("GET", "/sandbox-connections/{connection_id}/sessions", Perm.CONNECTIONS_VIEW),
    # The durable record, read across sessions rather than under one connection: a
    # sandbox outlives the connection row it was opened through (#1061).
    Call("GET", "/sandbox-connections/operations", Perm.CONNECTIONS_VIEW),
    Call(
        "GET",
        "/sandbox-connections/{connection_id}/sessions/{session_id}/events",
        Perm.CONNECTIONS_VIEW,
    ),
    # `raw` is the download and the image preview. Ungated for the same reason as
    # the rest of the workspace routes - the service scopes it, and a download must
    # not be the way around that.
    # The workspaces themselves carry no gate, and that is the change rather than
    # an omission: `connections:manage` widens the listing to the organization, and
    # a member sees the workspaces they are part of. A gate refused them outright,
    # which made a listing of their *own* files an operator screen.
    # `tests/test_sandbox_workspace.py::TestWorkspacesAreScopedToTheirReader` is
    # where the narrowing and the refusals are proven.
    # What an agent proposed changing about a skill. Reading one is reading a
    # candidate version of the organization's own instructions, so whoever may
    # read it is exactly whoever may accept it.
    Call("GET", "/skill-changes", Perm.RUNS_VIEW, alternatives=(Perm.SKILLS_EDIT,)),
    Call("GET", "/skill-changes/{proposal_id}", Perm.RUNS_VIEW),
    Call("POST", "/skill-changes/{proposal_id}/apply", Perm.RUNS_VIEW, body={"revision": 1}),
    Call("POST", "/skill-changes/{proposal_id}/discard", Perm.RUNS_VIEW, body={"revision": 1}),
    Call("GET", "/context-changes", Perm.CONTEXT_EDIT),
    Call("GET", "/context-changes/{proposal_id}", Perm.CONTEXT_EDIT),
    Call("POST", "/context-changes/{proposal_id}/apply", Perm.CONTEXT_EDIT, body={"revision": 1}),
    Call("POST", "/context-changes/{proposal_id}/discard", Perm.CONTEXT_EDIT, body={"revision": 1}),
)

# Planning validates caller-supplied content without reading resources or writing;
# POST keeps the manifest out of query strings and access logs. Routine readiness
# writes nothing either: POST carries up to 100 ids a query string would not.
_READ_ONLY_POSTS = frozenset(
    {
        "/solutions/plan",
        "/triggers/readiness",
        # Parsing editor input reads no workflow and writes nothing.
        "/workflows/check-expression",
        # An embedding test sends a few stored chunks out and stores nothing.
        "/kb/embedding-probe",
        "/service-connections/{service_id}/probe",
        "/service-connections/test",
    }
)
WRITE_CALLS: tuple[Call, ...] = tuple(
    call for call in CALLS if call.method != "GET" and call.path not in _READ_ONLY_POSTS
)


@pytest.mark.security
@pytest.mark.parametrize("call", [call for call in CALLS if call.alternatives], ids=str)
@pytest.mark.usefixtures("synthetic_roles")
async def test_any_one_alternative_permission_suffices(
    call: Call, as_role: ClientFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    allowed = (call.permission, *call.alternatives)
    for permission in allowed:
        async with as_role(only(permission)) as client:
            response = await _send(client, call)
            if call.path in {"/secrets/kinds", "/secrets/purposes"}:
                assert response.status_code == 200 and response.json()["items"]
            elif call.path == "/skill-changes" and permission == Perm.SKILLS_EDIT:
                assert response.status_code == 200
                assert response.json() == {"items": [], "total": 0}
            else:
                # The service stand-in answers 404 once the permission check succeeds.
                assert response.status_code == 404
    other = tuple(permission for permission in Perm if permission not in allowed)
    monkeypatch.setitem(ROLE_PERMS, exactly(other), dict.fromkeys(other, Scope.ALL))
    async with as_role(exactly(other)) as client:
        assert (await _send(client, call)).status_code == 403


class TestEachRouteDemandsItsOwnPermission:
    """The gate is exactly the permission the platform says it is.

    Two directions, because each catches a different mistake: refusing a caller
    who holds everything else catches a missing gate, and admitting a caller who
    holds only the one permission catches a gate wired to the wrong one - or to
    more permissions than the route needs.
    """

    @pytest.mark.security
    @pytest.mark.parametrize("call", [call for call in CALLS if not call.alternatives], ids=str)
    @pytest.mark.usefixtures("synthetic_roles")
    async def test_a_caller_missing_only_that_permission_is_refused(
        self, call: Call, as_role: ClientFactory
    ) -> None:
        async with as_role(all_but(call.permission)) as client:
            response = await _send(client, call)

        assert response.status_code == 403, (
            f"{call} admitted a caller holding every permission except {call.permission.value}"
        )

    @pytest.mark.security
    @pytest.mark.parametrize("call", [call for call in CALLS if not call.alternatives], ids=str)
    @pytest.mark.usefixtures("synthetic_roles")
    async def test_a_caller_holding_only_that_permission_gets_through(
        self, call: Call, as_role: ClientFactory
    ) -> None:
        """Past the gate the services are stubbed, so anything but 403 is a pass.

        422 is excluded as well: a request the app rejects as malformed never
        reached the gate, and would make this test pass for the wrong reason.
        """
        role = exactly((call.permission, *call.also)) if call.also else only(call.permission)
        async with as_role(role) as client:
            response = await _send(client, call)

        assert response.status_code not in (403, 422), (
            f"{call} refused a caller holding {call.permission.value}"
        )

    @pytest.mark.security
    @pytest.mark.parametrize("call", [call for call in CALLS if call.also], ids=str)
    @pytest.mark.usefixtures("synthetic_roles")
    async def test_a_caller_missing_a_further_permission_is_refused(
        self, call: Call, as_role: ClientFactory
    ) -> None:
        for permission in call.also:
            async with as_role(all_but(permission)) as client:
                response = await _send(client, call)

            assert response.status_code == 403, (
                f"{call} admitted a caller holding every permission except {permission.value}"
            )


class TestViewersCannotWrite:
    @pytest.mark.parametrize("call", WRITE_CALLS, ids=str)
    async def test_a_viewer_is_refused(self, call: Call, as_role: ClientFactory) -> None:
        """A real role, not a synthetic one: this is the shipped configuration.

        Viewer is the role handed to auditors, contractors and anyone parked in
        an organization while their access is decided. Every mutation on the
        platform must be closed to it.
        """
        async with as_role(OrgRoleName.VIEWER) as client:
            response = await _send(client, call)

        assert response.status_code == 403


# The sandbox-connections reads an operator was written for, and the writes that
# stay closed to them. Real roles, not synthetic ones - this is the shipped
# configuration the issue is about, so a regression in `ROLE_PERMS` fails here
# rather than only in the synthetic-role gate sweep above.
_OPERATOR_MAY_READ: tuple[Call, ...] = (
    Call("GET", "/sandbox-connections", Perm.CONNECTIONS_VIEW),
    Call("GET", "/sandbox-connections/runtimes", Perm.CONNECTIONS_VIEW),
    Call("GET", "/sandbox-connections/{connection_id}/policy", Perm.CONNECTIONS_VIEW),
    Call("GET", "/sandbox-connections/{connection_id}/sessions", Perm.CONNECTIONS_VIEW),
    Call(
        "GET",
        "/sandbox-connections/{connection_id}/sessions/{session_id}/events",
        Perm.CONNECTIONS_VIEW,
    ),
)

_OPERATOR_MAY_NOT_WRITE: tuple[Call, ...] = (
    Call(
        "POST",
        "/sandbox-connections",
        Perm.CONNECTIONS_MANAGE,
        body={"name": "Local Docker", "kind": "docker", "base_url": "http://sandboxd:8080"},
    ),
    Call("PATCH", "/sandbox-connections/{connection_id}", Perm.CONNECTIONS_MANAGE, body={}),
    Call("DELETE", "/sandbox-connections/{connection_id}", Perm.CONNECTIONS_MANAGE),
    Call("POST", "/sandbox-connections/local/credential", Perm.CONNECTIONS_MANAGE),
    Call(
        "POST",
        "/sandbox-connections/probe",
        Perm.CONNECTIONS_MANAGE,
        body={"base_url": "http://sandboxd:8080"},
    ),
    # Reading what this deployment can already see unseals its own service token,
    # so it is a manage authority despite being a GET.
    Call("GET", "/sandbox-connections/local", Perm.CONNECTIONS_MANAGE),
)


class TestOperatorCanWatchSandboxesButNotManageThem:
    """The split, at the route layer and in the shipped `operator` role.

    An operator holds `connections:view` and not `connections:manage`, so the
    session list, the activity log and a host's ceilings answer while every route
    that points a host somewhere or unseals its credential refuses - which is the
    whole reason the permission was split rather than granted whole.
    """

    @pytest.mark.parametrize("call", _OPERATOR_MAY_READ, ids=str)
    async def test_an_operator_reaches_the_read(self, call: Call, as_role: ClientFactory) -> None:
        """Past the gate the service is stubbed, so anything but 403/422 is a pass."""
        async with as_role(OrgRoleName.OPERATOR) as client:
            response = await _send(client, call)

        assert response.status_code not in (403, 422), (
            f"{call} refused an operator holding connections:view"
        )

    @pytest.mark.parametrize("call", _OPERATOR_MAY_NOT_WRITE, ids=str)
    async def test_an_operator_is_refused_the_write(
        self, call: Call, as_role: ClientFactory
    ) -> None:
        async with as_role(OrgRoleName.OPERATOR) as client:
            response = await _send(client, call)

        assert response.status_code == 403, (
            f"{call} admitted an operator holding only connections:view"
        )


class TestBuilderStillReachesEverySandboxRoute:
    """The split must not narrow a role that managed connections before it.

    Builder held `connections:manage` and reached every sandbox route; giving it
    `connections:view` alongside keeps the reads it used to get through the one
    permission, and it must lose none of the writes either.
    """

    @pytest.mark.parametrize("call", _OPERATOR_MAY_READ + _OPERATOR_MAY_NOT_WRITE, ids=str)
    async def test_a_builder_reaches_it(self, call: Call, as_role: ClientFactory) -> None:
        async with as_role(OrgRoleName.BUILDER) as client:
            response = await _send(client, call)

        assert response.status_code not in (403, 422), (
            f"{call} refused a builder after the connections split"
        )


class TestPermissionIntrospectionIsOpenToEveryMember:
    """The UI cannot render a permissions matrix it is not allowed to read.

    Both endpoints describe the platform's rules rather than the organization's
    data, so gating them would only break the screen that explains to a member
    why they cannot do something.
    """

    @pytest.fixture(autouse=True)
    def no_custom_roles(self) -> Iterator[None]:
        """An organization that has defined none, so the catalog reads no rows."""
        roles = SimpleNamespace(
            held=AsyncMock(return_value=None),
            list_roles=AsyncMock(return_value=[]),
            may_manage=AsyncMock(return_value=False),
        )
        app.dependency_overrides[deps.get_custom_role_service] = lambda: roles
        yield
        app.dependency_overrides.pop(deps.get_custom_role_service, None)

    @pytest.mark.parametrize("role", list(OrgRoleName), ids=lambda role: role.value)
    async def test_every_role_can_read_its_own_permissions(
        self, role: OrgRoleName, as_role: ClientFactory
    ) -> None:
        async with as_role(role) as client:
            response = await client.get(f"{settings.API_V1_STR}/me/permissions")

        assert response.status_code == 200
        assert response.json()["role"] == role.value
        assert response.json()["run_agent_id"] is None

    @pytest.mark.parametrize("role", list(OrgRoleName), ids=lambda role: role.value)
    async def test_every_role_can_read_the_role_catalog(
        self, role: OrgRoleName, as_role: ClientFactory
    ) -> None:
        async with as_role(role) as client:
            response = await client.get(f"{settings.API_V1_STR}/roles/catalog")

        assert response.status_code == 200
        assert {entry["name"] for entry in response.json()["roles"]} >= {
            member.value for member in OrgRoleName
        }


# -- the guard ----------------------------------------------------------------

# Path prefixes owned by the platform layer. Everything the generated template
# brought with it authenticates differently and is not this file's business.
_PLATFORM_PREFIXES = (
    "/agents",
    # Organization API keys. Issuing gates on `api_keys:create`; listing and
    # revoking act on the caller's own keys unless they hold `api_keys:view` or `api_keys:revoke`,
    # which the service decides per row.
    "/api-keys",
    # The organization's AI Architect (#2063): reading it is every member's,
    # changing it is `org:settings`.
    "/assistant",
    # Consenting to and disconnecting MCP clients (#2059): every route acts on the
    # caller's own consent or grants, which the service decides per row.
    "/mcp-oauth",
    "/runs",
    "/approvals",
    "/spend",
    # The dashboard's aggregates. Without the prefixes here the sweep would
    # pass over them silently - the worst kind of pass, since these routes
    # carry no `require()` at all and depend entirely on the service deciding
    # per scope. `/ratings` does not collide with the app-admin
    # `/admin/ratings`, whose tail starts with `/admin`.
    "/stats",
    "/ratings",
    "/skills",
    # Context files, shaped exactly like skills: the collection routes gate on
    # context:view/edit, the per-file routes resolve grants in the service.
    "/context",
    # Datasets, the same shape: collection routes gate on datasets:view/edit,
    # the per-dataset routes - cases, versions, import, export - in the service.
    "/datasets",
    "/knowledge-gaps",
    # Eval runs resolve the agent's and the dataset's grants in the service; the
    # organization-wide recent list gates on runs:view.
    "/eval-runs",
    # Virtual tables, shaped the same way: the collection routes gate on
    # tables:view and tables:create, every per-table route resolves the table's
    # visibility and grants in the service.
    "/tables",
    # Workflows, shaped the same way again: the collection routes (list,
    # create, the node catalog) gate on workflows:view/create, every
    # per-workflow route resolves the workflow's visibility and grants in
    # the service.
    "/workflows",
    # Workflow runs (#1788): `POST`/`GET` a run names an existing workflow -
    # in the body or the path - and every one of these routes resolves
    # access against *that* workflow rather than gating on a role, the same
    # split `/workflows` itself uses. `GET /workflow-runs` (the true
    # collection: it can list across every workflow the caller may see) is
    # the one exception and keeps a `workflows:view` gate.
    "/workflow-runs",
    # Memory routes carry no `require()`: every one acts on one agent's memory and the
    # service resolves access against that agent, so the sweep must reach them here.
    "/memory",
    "/providers",
    "/audit",
    # The organization's MCP servers. `/me/mcp-connections` is a different
    # surface with a different owner and does not match this prefix, which is
    # the distinction this file is here to keep honest.
    "/mcp-connections",
    "/secrets",
    # Knowledge bases moved into the platform layer when their access rules
    # did: the service resolves scope and grants per row, so this sweep is
    # what notices the next /kb route that resolves neither.
    "/kb",
    "/org/integrations",
    # Where sandboxes run, what is running on them, and the files agents kept.
    # Every one of these is an operator surface holding a credential or another
    # tenant's work; without the prefixes here the sweep passed over them and the
    # claim that it proves their gates was simply untrue.
    "/sandbox-connections",
    "/sandbox-workspaces",
    "/skill-changes",
    # The org-wide trigger listing, gated on `agents:view` like its siblings
    # `GET /agents` and `GET /runs`, with the service still resolving scope and
    # grants per agent behind the gate. Without the prefix the sweep would pass
    # over `GET /triggers` and its "gated or resource-aware" claim would not
    # actually cover it. (Per-agent triggers live under `/agents`.)
    "/triggers",
    # Everybody else's watches, read with the run history.
    "/watches",
    # The trigger-portals catalog, gated on `agents:view` like `/mcp-catalog` -
    # a distinct path, not a `/triggers` prefix, so it needs its own entry.
    "/trigger-portals",
    # The trigger-templates catalog, the prompt counterpart of the portals
    # catalog above, gated the same way and needing its own prefix entry too.
    "/trigger-templates",
    "/solutions",
    # Where an organization's embedding and OCR servers are, on the deployment's
    # own network - the rows a collection names instead of a vault key.
    "/service-connections",
    # The standalone ML services. Reached by another component holding a key
    # rather than by a person in a browser, which is precisely why the sweep has
    # to see them: nobody would notice an ungated one from the console.
    "/ml",
    # Call minutes (#54). The call socket itself is `/ws/voice`, outside this
    # prefix, and an agent's readiness lives under `/agents`.
    "/voice",
    # Rooms (#3902). Only creating one is gated; who reaches a room that exists
    # is its membership, which the service decides.
    "/rooms",
)


def _is_platform(tail: str) -> bool:
    """Whether a path belongs to the platform layer rather than the template."""
    return tail == "/conversations/search" or tail.startswith(_PLATFORM_PREFIXES)


def _api_routes() -> Iterator[RouteContext]:
    """Every route the app serves, each with its fully-prefixed path.

    **Not** `for route in app.routes if isinstance(route, APIRoute)`. FastAPI
    0.141 stopped flattening included routers into `app.routes`: what sits there
    now is one `_IncludedRouter` wrapper per `include_router` call, so that
    isinstance check matched *nothing* and every sweep in this file passed over
    zero routes while reporting success. The failure was loud only because
    `test_the_permission_table_has_no_stale_entries` compares in the other
    direction and said all 38 gated routes had vanished.

    `iter_route_contexts` is the public replacement. A `RouteContext` carries the
    final `path` (prefixes applied, which is what these tests compare against)
    and `original_route`, which is the `APIRoute` whose dependency tree the
    permission sweeps read.
    """
    for context in iter_route_contexts(app.routes):
        if isinstance(context.original_route, APIRoute):
            yield context


def _platform_routes() -> list[tuple[str, RouteContext]]:
    """Every (method, route) pair the platform layer serves."""
    found = []
    for route in _api_routes():
        tail = route.path.removeprefix(settings.API_V1_STR)
        if not _is_platform(tail):
            continue
        for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
            found.append((method, route))
    return found


def _cell_values(call: Any) -> Iterator[Any]:
    for cell in getattr(call, "__closure__", None) or ():
        try:
            yield cell.cell_contents
        except ValueError:  # pragma: no cover - an empty cell cannot hold perms
            continue


def _required_permissions(route: RouteContext) -> frozenset[Perm]:
    """The permissions this route's dependency tree actually demands.

    Read out of the closure `require()` builds rather than off the source: a
    dependency that is declared but never wired in - the exact mistake this file
    exists to catch - is invisible to anything that reads the decorator.
    """
    required: set[Perm] = set()
    pending = list(route.original_route.dependant.dependencies)
    while pending:
        dependant = pending.pop()
        pending.extend(dependant.dependencies)
        for value in _cell_values(dependant.call):
            if isinstance(value, tuple) and value and all(isinstance(x, Perm) for x in value):
                required.update(value)
    return frozenset(required)


# Services whose read path calls `resolve_access`, and which therefore decide
# per row rather than per role. A route that depends on one of these is
# authorized even without a `require()` gate - and *must* be, for anything
# acting on a single resource.
RESOURCE_AWARE_SERVICES = (
    deps.get_sharing_service,
    # A room's access is its membership: every room route but `POST /rooms`
    # acts on one room, or on the caller's own list, and the service decides by
    # who is in it - a viewer put in a room must reach it past any role gate.
    deps.get_room_service,
    # Listing and revoking API keys act on the caller's own unless they hold
    # `api_keys:revoke`; the service decides per key, and answers a key that is
    # somebody else's as missing.
    deps.get_api_key_service,
    deps.get_oauth_server_service,
    deps.get_agent_registry_service,
    # Every exposure route acts on one agent, and the service resolves access to
    # it before touching a binding - so where an agent is available is decided
    # by the same grants that decide whether it can be published at all.
    deps.get_agent_exposure_service,
    # Triggers follow the exposures' shape exactly: every route acts on one agent,
    # and scheduling it to run itself is `agents:run` on that agent, resolved
    # against its grants - so a viewer with an explicit run grant is not refused
    # before the service can widen their access.
    deps.get_agent_trigger_service,
    # Environments follow the exposures' shape exactly: every route acts on one
    # agent, and which version answers under which name is `agents:publish` on
    # that agent, resolved against its grants.
    deps.get_agent_environment_service,
    # A secret is a shared resource: who may edit or delete one is its grants'
    # answer, resolved inside the service exactly as it is for an agent.
    deps.get_secret_service,
    # A ChatGPT sign-in is a secret written another way: putting a new one in
    # place of an old one is the secret service's rotation, grants and all.
    deps.get_openai_codex_service,
    deps.get_chatgpt_plan_service,
    # Same shape again: a widget is one agent's public face, so who may publish
    # or take one down is `agents:publish` on that agent, resolved against its
    # grants rather than tested as a role.
    deps.get_agent_embed_service,
    deps.get_agent_runner_service,
    # The approvals queue is the organization's for `approvals:decide`; anybody else
    # reads only their own waiting platform calls, which only they may approve.
    deps.get_approval_service,
    deps.get_skill_service,
    # A context file is a shared resource shaped like a skill: who may read, edit
    # or delete one is its grants' answer, resolved inside the service. Every
    # per-file route (`GET/PATCH/DELETE /context/{id}`) depends on it.
    deps.get_context_service,
    # A dataset is a shared resource like a context file: who may read its cases,
    # change them, import or export them is its grants' answer, in the service.
    deps.get_dataset_service,
    # A knowledge gap belongs to a collection: reading one resolves the caller's
    # access to that knowledge base, and adding it to a dataset to that dataset.
    deps.get_knowledge_gap_service,
    # Scoring acts on one dataset: configuring it, scoring against it and
    # recording a verdict resolve the dataset's grants in the service.
    deps.get_scoring_service,
    # Generated cases ride on their dataset: drafting and deciding them is
    # `datasets:edit` on that dataset, resolved against its grants in the service.
    deps.get_case_generation_service,
    # An agent's test set acts on one agent, resolved against its grants in the
    # service, which also refuses a role that may not edit datasets.
    deps.get_agent_test_set_service,
    # An eval run acts on one agent and one dataset, each resolved against its
    # grants in the service.
    deps.get_eval_run_service,
    # A table is a shared resource like a context file: who may read or write it
    # (and every record in it) is its grants' answer, resolved inside the service.
    deps.get_virtual_table_service,
    deps.get_durable_task_service,
    # The same service on the session a CSV export streams from.
    deps.get_streaming_virtual_table_service,
    # A workflow is a shared resource shaped the same way: who may read, edit the
    # draft or publish it is its grants' answer, resolved inside the service.
    # Every per-workflow route (`GET/PATCH .../draft/POST .../publish`) depends on it.
    deps.get_workflow_registry_service,
    # A workflow's figures are read for whoever may view that workflow, resolved
    # against its grants inside the service, exactly as the workflow itself is.
    deps.get_workflow_stats_service,
    # A step's evals are its workflow's: writing and trying them is
    # `workflows:edit` on that workflow, resolved against its grants.
    deps.get_workflow_eval_service,
    # Exporting a workflow reads it through the same registry, so the file is
    # `workflows:view` on that workflow, resolved against its grants (#1953).
    deps.get_workflow_portable_service,
    # A workflow run has no grants of its own: `WorkflowExecutionService`
    # resolves access against the *workflow* it belongs to, the same
    # indirection `get_agent_exposure_service` uses for a binding and its
    # agent. `POST /workflow-runs`, `GET/POST .../{id}...` all depend on it.
    deps.get_workflow_execution_service,
    # A workflow's webhooks and schedules have no grants of their own either:
    # `WorkflowExposureService` resolves `workflows:view`/`edit`/`run` against
    # the workflow in the path, per workflow rather than per role (#1792).
    deps.get_workflow_exposure_service,
    # A webhook's test URL is the same: opening one and reading what it caught
    # resolve `workflows:edit` against the workflow in the path (#1949).
    deps.get_workflow_webhook_test_service,
    # A saved view is a sub-resource of one table: listing and reading resolve
    # against the table's own grants, and changing or deleting one additionally
    # requires being its owner or a `tables:edit` scope of `ALL`, decided inside
    # the service rather than at a route gate.
    deps.get_table_view_service,
    # A table's triggers are a sub-resource of one table too: every route
    # resolves `tables:view`/`edit` against the table in the path, and making or
    # changing one also resolves `workflows:run` on its workflow (#1785).
    deps.get_table_trigger_service,
    # A memory file rides on its parent agent: every `/memory` route resolves access
    # to the agent, per agent rather than per role.
    deps.get_memory_service,
    # A knowledge base is a shared resource like the rest: reads resolve
    # through `readable_kb`, writes through `get_for_write`, both of which end
    # at `resolve_access` for org rows. Every per-KB route depends on it.
    deps.get_knowledge_base_service,
    # The per-base embedding test resolves the base through `get_for_write`, the
    # decision a save makes, so a test is available to exactly who may change it.
    deps.get_embedding_probe_service,
    # A workspace is not a shared resource with grants, but the decision is the
    # same shape: the service scopes every read to what the caller is part of -
    # their own user-scoped files, their own conversations, the shared workspace of
    # an agent they have talked to - and widens to the organization only for
    # `connections:manage`. A route gate would have refused a member outright,
    # which is what made a listing of *their own* files an operator screen.
    # `TestWorkspacesAreScopedToTheirReader` is where those refusals are proven.
    deps.get_sandbox_workspace_service,
    # The stats service decides per *scope parameter* rather than per grant on
    # a row - org-wide numbers demand runs:view, a caller's own rows demand
    # only that there is a caller. A route gate would refuse a member's
    # scope=own before the parameter was ever read. Same principle as the
    # rest of this list (the layer that can see the deciding fact decides),
    # new shape; `TestStatsScopeIsDecidedInTheService` proves the refusals.
    deps.get_stats_service,
)


def _delegates_to_a_resource_service(route: RouteContext) -> bool:
    """Whether the route hands the decision to a service that can see the grants."""
    pending = list(route.original_route.dependant.dependencies)
    while pending:
        dependant = pending.pop()
        pending.extend(dependant.dependencies)
        if dependant.call in RESOURCE_AWARE_SERVICES:
            return True
    return False


class TestEveryPlatformRouteIsGuarded:
    """The point of this file: the next ungated route fails here.

    Every other test in it names a route explicitly, which means none of them
    can notice a route that nobody remembered to name.
    """

    @pytest.mark.security
    def test_no_platform_route_decides_nothing(self) -> None:
        """Authorization happens at the gate, or inside the sharing service.

        Every route acting on a *single* resource is the deliberate second
        case. A `require()` gate tests the *role*, so a viewer holding an
        explicit edit grant on one agent would be refused before
        `resolve_access` ever got to widen their access - contradicting the
        rule the access layer is built on. Those routes therefore carry no gate
        and let the service decide per row, which is proven by
        `TestSharingRoutesRefuseWithoutAGrant` below and by the grant flows in
        `tests/integration/test_platform_flows.py`.

        Routes acting on the *collection* - listing, creating, catalogs - keep
        their gate, because there is no resource whose grants could change the
        answer.
        """
        undecided = sorted(
            f"{method} {route.path}"
            for method, route in _platform_routes()
            if not _required_permissions(route) and not _delegates_to_a_resource_service(route)
        )
        assert not undecided, f"platform routes with no authorization at all: {undecided}"

    def test_every_gated_route_is_named_in_the_permission_table(self) -> None:
        """A new gated route must state which permission it is gated on.

        Failing here is not a bug report about the route - it is a missing entry
        in `CALLS`, without which nothing checks that its gate is the right one.
        """
        tested = {(call.method, f"{settings.API_V1_STR}{call.path}") for call in CALLS}
        untested = sorted(
            f"{method} {route.path}"
            for method, route in _platform_routes()
            if _required_permissions(route) and (method, route.path) not in tested
        )
        assert not untested, f"gated routes missing from CALLS: {untested}"

    def test_the_permission_table_has_no_stale_entries(self) -> None:
        """A route that was renamed or removed must not leave a test passing on nothing."""
        served = {(method, route.path) for method, route in _platform_routes()}
        stale = sorted(
            str(call)
            for call in CALLS
            if (call.method, f"{settings.API_V1_STR}{call.path}") not in served
        )
        assert not stale, f"CALLS names routes the app does not serve: {stale}"


# -- the sharing routes, whose gate lives one layer down ----------------------


@dataclass
class _SomeoneElsesResource:
    """A private row in the caller's organization, owned by somebody else."""

    organization_id: UUID
    id: UUID = field(default_factory=uuid4)
    owner_user_id: UUID = field(default_factory=uuid4)
    visibility: str = Visibility.PRIVATE.value
    # What an MCP server's loader checks first: an organization's, not a member's own.
    scope: str = "org"


class _NoRows:
    def scalar_one_or_none(self) -> None:
        return None

    def scalars(self) -> _NoRows:
        return self

    def all(self) -> list[object]:
        return []


class _NoGrantsSession:
    """Serves one resource and no grants - a member who was never shared with."""

    def __init__(self, resource: _SomeoneElsesResource) -> None:
        self._resource = resource

    async def get(self, model: Any, primary_key: Any) -> _SomeoneElsesResource:
        return self._resource

    async def execute(self, statement: Any) -> _NoRows:
        return _NoRows()


def _sharing_calls() -> list[tuple[str, str, dict[str, Any] | None]]:
    """Every sharing route the app serves, with a body it will accept."""
    bodies: dict[str, dict[str, Any] | None] = {
        "GET": None,
        "PUT": {"subject_user_id": str(uuid4()), "level": "edit"},
        "DELETE": None,
        "PATCH": {"visibility": "org"},
    }
    return [
        (method, route.path.removeprefix(settings.API_V1_STR), bodies[method])
        for method, route in _platform_routes()
        if "/sharing" in route.path
    ]


class TestSharingRoutesRefuseWithoutAGrant:
    """What the missing `require()` on those routes is replaced by.

    The caller here is a Member - a role that *holds* `collections:edit`, just
    not on this row. That is the case a role-level gate cannot express and the
    reason these routes delegate: the answer depends on the row, not the role.
    """

    @pytest.mark.parametrize(
        ("method", "path", "body"),
        _sharing_calls(),
        ids=lambda value: value if isinstance(value, str) else "",
    )
    async def test_a_member_who_was_not_shared_with_is_refused(
        self, method: str, path: str, body: dict[str, Any] | None, as_role: ClientFactory
    ) -> None:
        session = _NoGrantsSession(_SomeoneElsesResource(organization_id=_ORGANIZATION_ID))
        overrides = {
            deps.get_db_session: lambda: session,
            deps.get_sharing_service: lambda: SharingService(session),
        }
        async with as_role(OrgRoleName.MEMBER, overrides) as client:
            response = await client.request(method, _url(path), json=body)

        # A row the caller cannot view is reported as missing, reading and
        # changing alike, so the sharing routes cannot be used to probe ids (#2619).
        assert response.status_code == 404

    @pytest.mark.parametrize(
        ("method", "path", "body"),
        # An MCP server is seen and managed by one permission, so nobody can view
        # one they may not edit.
        [
            call
            for call in _sharing_calls()
            if call[0] != "GET" and not call[1].startswith("/mcp-connections/")
        ],
        ids=lambda value: value if isinstance(value, str) else "",
    )
    async def test_a_member_who_can_view_but_not_edit_is_forbidden(
        self, method: str, path: str, body: dict[str, Any] | None, as_role: ClientFactory
    ) -> None:
        """An org-visible row: they know it exists, so the refusal can say why."""
        resource = _SomeoneElsesResource(
            organization_id=_ORGANIZATION_ID, visibility=Visibility.ORG.value
        )
        session = _NoGrantsSession(resource)
        overrides = {
            deps.get_db_session: lambda: session,
            deps.get_sharing_service: lambda: SharingService(session),
        }
        async with as_role(OrgRoleName.MEMBER, overrides) as client:
            response = await client.request(method, _url(path), json=body)

        # Agent discovery no longer grants access to its sharing configuration.
        assert response.status_code == (404 if path.startswith("/agents/") else 403)


class TestReadingWhatARunIsParkedOn:
    """`GET /runs/{run_id}/parked` hands a reloaded surface what the live frame had.

    The `tool_approval_required` frame exists only for whoever was watching the
    run park; reloading the conversation lost the panel and the only way to
    finish the run was the approvals queue on another page (#601). This is the
    same payload, read back off the rows.
    """

    async def test_the_parked_calls_come_back_with_the_approval_to_decide(
        self, as_role: ClientFactory, synthetic_roles: None
    ) -> None:
        run = MagicMock(id=uuid4())
        approval_id = uuid4()

        class _Parked:
            async def get_run(self, *args: Any, **kwargs: Any) -> Any:
                return run

            async def parked_calls(self, *args: Any, **kwargs: Any) -> list[ParkedCall]:
                return [
                    ParkedCall(
                        id=approval_id,
                        tool_call_id="call-1",
                        tool_name="send_email",
                        tool_args={"to": "ada@example.com"},
                    ),
                    ParkedCall(
                        id=shared_id,
                        tool_call_id="call-2",
                        tool_name="change_ticket",
                        tool_args={"table_id": "6f1c"},
                        capability_tool_id="update_record",
                        context={"table": "Support"},
                    ),
                ]

        shared_id = uuid4()
        overrides = {deps.get_agent_runner_service: lambda: _Parked()}
        async with as_role(only(Perm.APPROVALS_DECIDE), overrides) as client:
            response = await client.get(_url(f"/runs/{run.id}/parked"))

        assert response.status_code == 200
        # The names a reloaded card puts into its sentence travel with the arguments,
        # and a call nobody described says so with a null rather than an empty object.
        assert response.json() == [
            {
                "id": str(approval_id),
                "tool_call_id": "call-1",
                "tool_name": "send_email",
                "tool_args": {"to": "ada@example.com"},
                "capability_tool_id": None,
                "context": None,
                "account": None,
                "can_remember": False,
                "subagent_name": None,
                "subagent_agent_id": None,
                "content_hidden": False,
                "always_asks": False,
                "platform_call": False,
                "may_decide": False,
                "may_approve": False,
                "waits_for": None,
            },
            {
                "id": str(shared_id),
                "tool_call_id": "call-2",
                # Renamed by its binding: the stable id is what the card words it by.
                "tool_name": "change_ticket",
                "tool_args": {"table_id": "6f1c"},
                "capability_tool_id": "update_record",
                "context": {"table": "Support"},
                "account": None,
                "can_remember": False,
                "subagent_name": None,
                "subagent_agent_id": None,
                "content_hidden": False,
                "always_asks": False,
                "platform_call": False,
                "may_decide": False,
                "may_approve": False,
                "waits_for": None,
            },
        ]

    async def test_a_run_in_another_organization_reads_as_absent(
        self, as_role: ClientFactory, synthetic_roles: None
    ) -> None:
        """The service resolves the run against the caller's organization before
        anything is read off it, so a foreign id answers the same 404 an unknown
        one does - the response cannot be used to learn that a run exists."""

        class _Elsewhere:
            async def get_run(self, *args: Any, **kwargs: Any) -> Any:
                raise NotFoundError(message="Run not found", details={})

        overrides = {deps.get_agent_runner_service: lambda: _Elsewhere()}
        async with as_role(only(Perm.APPROVALS_DECIDE), overrides) as client:
            response = await client.get(_url(f"/runs/{uuid4()}/parked"))

        assert response.status_code == 404


class TestTheQueueNamesWhatItAsks:
    """`GET /approvals` carries each row's `context`, the names its ids stand for."""

    async def test_a_described_row_comes_back_with_its_names(
        self, as_role: ClientFactory, synthetic_roles: None
    ) -> None:
        row = ApprovalRow(
            id=uuid4(),
            run_id=uuid4(),
            agent_id=uuid4(),
            agent_name="Support",
            tool_id="change_ticket",
            tool_args={"table_id": "6f1c"},
            capability_tool_id="update_record",
            context={"table": "Support"},
            account=None,
            subagent_name=None,
            subagent_agent_id=None,
            status="pending",
            triggered_by_user_id=None,
            triggered_by_email=None,
            decided_by_user_id=None,
            decided_by_email=None,
            decided_at=None,
            decided_via="click",
            note=None,
            created_at=None,
        )

        class _Queue:
            async def list_approvals(self, *args: Any, **kwargs: Any) -> Any:
                return [row], 1

        overrides = {deps.get_approval_service: lambda: _Queue()}
        async with as_role(only(Perm.APPROVALS_DECIDE), overrides) as client:
            response = await client.get(_url("/approvals"))

        assert response.status_code == 200
        [item] = response.json()["items"]
        assert item["context"] == {"table": "Support"}
        assert item["tool_args"] == {"table_id": "6f1c"}
        assert (item["tool_id"], item["capability_tool_id"]) == ("change_ticket", "update_record")


class TestResumeConveysAFailedContinuation:
    """A resume whose continuation raised is a 5xx that still names the run's status.

    The service records the run terminal and re-raises `RunExecutionError` carrying
    that status (agenticos#262). This proves the HTTP layer does not discard it: the
    failure is a 500 - not swallowed into a success - and the recorded status rides
    in the error envelope's `details`, which is the only place a web-chat surface can
    read a delegate's outcome when the resume did not return.
    """

    async def test_a_failed_resume_answers_5xx_with_the_status_in_the_body(
        self, as_role: ClientFactory, synthetic_roles: None
    ) -> None:
        run_id = uuid4()

        class _Failing:
            async def get_run(self, *args: Any, **kwargs: Any) -> Any:
                return MagicMock(surface="web", source_room_ids=None)

            async def resume(self, *args: Any, **kwargs: Any) -> Any:
                raise RunExecutionError(
                    details={"run_id": str(run_id), "status": "failed"}
                ) from RuntimeError("the tool the approval unblocked then failed")

        overrides = {deps.get_agent_runner_service: lambda: _Failing()}
        async with as_role(only(Perm.APPROVALS_DECIDE), overrides) as client:
            response = await client.post(_url(f"/runs/{run_id}/resume"))

        assert response.status_code == 500
        body = response.json()
        assert body["error"]["code"] == "RUN_EXECUTION_FAILED"
        assert body["error"]["details"] == {"run_id": str(run_id), "status": "failed"}


class TestResumeAnswersWithWhatTheContinuationDid:
    """The steps of the second half of a turn, which nothing else carries.

    A continuation executes inside this request rather than on the socket the
    conversation streams, so its tool calls reach no client unless this response
    holds them. Without them a surface could draw the approved call finishing and
    nothing after it - which is how approving a command showed no command running,
    and a second approval request arrived for a step that had never appeared.
    """

    async def test_the_continuations_tool_calls_are_in_the_response(
        self, as_role: ClientFactory, synthetic_roles: None
    ) -> None:
        run = MagicMock(
            id=uuid4(),
            conversation_id=uuid4(),
            status="awaiting_approval",
            cost_usd=Decimal("0.02"),
            partial_reason=None,
            input_tokens=13,
            output_tokens=7,
            cache_read_tokens=9,
            cache_write_tokens=2,
        )

        class _Resuming:
            async def get_run(self, *args: Any, **kwargs: Any) -> Any:
                return MagicMock(surface="web")

            async def resume(self, *args: Any, **kwargs: Any) -> Any:
                return RunSegment(
                    output="",
                    run=run,
                    settled={"call-0": "read 6 sheets"},
                    tool_calls=[
                        RecordedToolCall(
                            tool_call_id="call-1",
                            tool_name="execute",
                            args={"command": "python read.py"},
                            result="6 sheets",
                        ),
                        RecordedToolCall(
                            tool_call_id="call-2",
                            tool_name="execute",
                            args={"command": "python parse.py"},
                        ),
                    ],
                )

            async def parked_calls(self, *args: Any, **kwargs: Any) -> list[Any]:
                return []

            async def parked_questions(self, *args: Any, **kwargs: Any) -> list[Any]:
                return []

        runner = _Resuming()
        parked = MagicMock(resume=AsyncMock(return_value=Continued(await runner.resume(), False)))
        overrides = {
            deps.get_agent_runner_service: lambda: runner,
            deps.get_parked_run_service: lambda: parked,
        }
        async with as_role(only(Perm.APPROVALS_DECIDE), overrides) as client:
            response = await client.post(_url(f"/runs/{run.id}/resume"))

        assert response.status_code == 200
        steps = response.json()["steps"]
        assert [(step["tool_name"], step["args"], step["result"]) for step in steps] == [
            ("execute", {"command": "python read.py"}, "6 sheets"),
            # The call the run has parked on again: no result, because it has not
            # run - it is the one being decided.
            ("execute", {"command": "python parse.py"}, None),
        ]
        # And what the call the approver decided returned. It is not a step - the
        # caller drew that one before the run parked - so it arrives separately and
        # updates it, rather than putting the same command in the turn twice.
        assert response.json()["settled"] == [
            {"tool_call_id": "call-0", "result": "read 6 sheets", "ui_visibility": None}
        ]
        assert response.json()["conversation_id"] == str(run.conversation_id)
        # The cache split, so the resumed turn's cost can be read like any other (#2170).
        assert (response.json()["cache_read_tokens"], response.json()["cache_write_tokens"]) == (
            9,
            2,
        )


class TestAContinuationSaysWhereItsAnswerGoes:
    async def test_a_continuation_result_says_whether_its_answer_goes_to_the_chat(self) -> None:
        from app.api.routes.v1._run_results import run_result

        run = MagicMock(
            id=uuid4(),
            conversation_id=None,
            status="completed",
            cost_usd=Decimal("0"),
            cost_is_partial=False,
            partial_reason=None,
            input_tokens=0,
            output_tokens=0,
            cache_read_tokens=0,
            cache_write_tokens=0,
        )
        segment = RunSegment(output="done", run=run, tool_calls=[], settled={})
        service = MagicMock(
            parked_calls=AsyncMock(return_value=[]), parked_questions=AsyncMock(return_value=[])
        )
        ctx = Principal(
            user_id=uuid4(),
            organization_id=uuid4(),
            active_member_role=OrgRoleName.OWNER,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )

        told = await run_result(service, ctx, segment, continues_in_chat=True)
        plain = await run_result(service, ctx, segment)

        assert told.continues_in_chat is True
        assert plain.continues_in_chat is False


# -- the stats routes, whose gate is the scope parameter ----------------------


_STATS_PATHS = ("/stats/usage", "/ratings/summary")


class TestStatsScopeIsDecidedInTheService:
    """The stats routes carry no `require()`; the service decides per scope.

    Same principle as the sharing rows - the layer that can see the deciding
    fact decides - but the fact is the `scope` parameter rather than a grant:
    org-wide numbers demand `runs:view`, a caller's own rows demand only that
    there is a caller. A route gate would refuse a member's `scope=own`
    before the parameter was ever read.
    """

    @pytest.fixture
    def stats_repos(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Every aggregate answers zero, so a 200 is a statement about the gate."""
        for name, value in (
            ("count_runs", 0),
            ("runs_by_agent", []),
            ("latency_percentiles_ms", (None, None)),
            ("sum_cost_window", Decimal(0)),
            ("count_distinct_users", 0),
            ("count_pending_approval_runs", 0),
            ("usage_by_user", PeopleUsage(rows=[])),
            (
                "window_aggregates",
                WindowAggregates(
                    total=0,
                    cost_usd=Decimal(0),
                    distinct_users=0,
                    p50_ms=None,
                    p95_ms=None,
                    eval_cost_usd=Decimal(0),
                ),
            ),
            ("window_totals", (0, Decimal(0), Decimal(0), Decimal(0), Decimal(0))),
            ("runs_by_bin", []),
            ("window_spend_by_provider", []),
            (
                "window_breakdown",
                WindowBreakdown(by_day=[], by_surface=[], by_status=[], by_model=[]),
            ),
        ):
            monkeypatch.setattr(
                f"app.services.stats.agent_run_repo.{name}", AsyncMock(return_value=value)
            )
        monkeypatch.setattr(
            "app.services.stats.member_repo.count_for_org", AsyncMock(return_value=0)
        )
        monkeypatch.setattr(
            "app.services.stats.watch_repo.agents_watching", AsyncMock(return_value=set())
        )
        monkeypatch.setattr(
            "app.services.stats.agent_repo.get_by_slug", AsyncMock(return_value=None)
        )
        # The window's cost is runs plus ingestion, so the second ledger is
        # stubbed alongside the first - otherwise a 500 from an unmocked query
        # would read as the gate refusing.
        monkeypatch.setattr(
            "app.services.stats.ingestion_spend_repo.sum_cost_window",
            AsyncMock(return_value=Decimal(0)),
        )
        monkeypatch.setattr(
            "app.services.stats.message_rating_repo.get_rating_summary_scoped",
            AsyncMock(
                return_value={
                    "total_ratings": 0,
                    "like_count": 0,
                    "dislike_count": 0,
                    "average_rating": 0.0,
                    "with_comments": 0,
                    "ratings_by_day": [],
                }
            ),
        )

    @staticmethod
    def _service() -> dict[Callable[..., object], Provider]:
        return {deps.get_stats_service: lambda: StatsService(MagicMock())}

    @pytest.mark.parametrize("path", _STATS_PATHS)
    async def test_org_scope_without_runs_view_is_refused(
        self, synthetic_roles: None, stats_repos: None, as_role: ClientFactory, path: str
    ) -> None:
        async with as_role(all_but(Perm.RUNS_VIEW), self._service()) as client:
            response = await client.get(_url(path, "?scope=org"))

        assert response.status_code == 403

    @pytest.mark.parametrize("path", _STATS_PATHS)
    async def test_org_scope_with_runs_view_is_answered(
        self, synthetic_roles: None, stats_repos: None, as_role: ClientFactory, path: str
    ) -> None:
        async with as_role(only(Perm.RUNS_VIEW), self._service()) as client:
            response = await client.get(_url(path, "?scope=org"))

        assert response.status_code == 200

    @pytest.mark.parametrize("path", _STATS_PATHS)
    async def test_a_member_is_refused_org_scope_but_answered_own(
        self, stats_repos: None, as_role: ClientFactory, path: str
    ) -> None:
        """The pair that a route-level gate cannot express."""
        async with as_role(OrgRoleName.MEMBER, self._service()) as client:
            refused = await client.get(_url(path, "?scope=org"))
            answered = await client.get(_url(path, "?scope=own"))

        assert refused.status_code == 403
        assert answered.status_code == 200

    @pytest.mark.parametrize("path", _STATS_PATHS)
    async def test_a_viewer_gets_their_own_rows_not_a_refusal(
        self, stats_repos: None, as_role: ClientFactory, path: str
    ) -> None:
        """Zero rows is the honest answer for a viewer; 403 would be a lie."""
        async with as_role(OrgRoleName.VIEWER, self._service()) as client:
            response = await client.get(_url(path, "?scope=own"))

        assert response.status_code == 200

    async def test_who_needs_attention_is_refused_without_runs_view(
        self,
        synthetic_roles: None,
        as_role: ClientFactory,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Counts over everybody's runs: the gate `scope=org` has, with no scope to ask."""
        for target, value in (
            ("message_rating_repo.down_rated_by_agent", {}),
            ("agent_run_repo.failed_by_agent", {}),
            ("eval_suite_repo.list_for_organization", []),
            ("eval_suite_repo.latest_results", {}),
            ("agent_repo.get_many", {}),
            ("AuthorizationService.accessible_ids", set()),
        ):
            monkeypatch.setattr(f"app.services.stats.{target}", AsyncMock(return_value=value))
        async with as_role(all_but(Perm.RUNS_VIEW), self._service()) as client:
            refused = await client.get(_url("/stats/attention"))
        async with as_role(only(Perm.RUNS_VIEW), self._service()) as client:
            answered = await client.get(_url("/stats/attention"))

        assert refused.status_code == 403
        assert answered.status_code == 200 and answered.json()["items"] == []

    async def test_naming_the_organizations_people_is_refused_without_runs_view(
        self, synthetic_roles: None, stats_repos: None, as_role: ClientFactory
    ) -> None:
        """group_by=user is the one shape that answers with names, not counts."""
        async with as_role(all_but(Perm.RUNS_VIEW), self._service()) as client:
            response = await client.get(_url("/stats/usage", "?scope=org&group_by=user"))

        assert response.status_code == 403

    async def test_a_member_may_still_ask_the_person_table_about_themselves(
        self, stats_repos: None, as_role: ClientFactory
    ) -> None:
        async with as_role(OrgRoleName.MEMBER, self._service()) as client:
            response = await client.get(_url("/stats/usage", "?scope=own&group_by=user"))

        assert response.status_code == 200


class TestTheMLCallLogsAttribution:
    """`GET /ml/calls` is `ml:invoke`, and the agent, bot and surface on it are
    `runs:view` - the summary's gate, since filtering by agent is its breakdown
    asked for one row at a time (#1797). A route gate cannot say "this half of
    the answer needs more", so the service and the serializer do."""

    _AGENT = uuid4()

    @pytest.fixture
    def logged(self, monkeypatch: pytest.MonkeyPatch) -> None:
        row = MLServiceCall(
            id=uuid4(),
            organization_id=_ORGANIZATION_ID,
            service="speech_to_text",
            status="succeeded",
            input_bytes=10,
            units=3,
            unit="seconds",
            duration_ms=900,
            provider="openai",
            model="whisper-1",
            surface="chat",
            agent_id=self._AGENT,
            audio_ms=2500,
            created_at=datetime.now(UTC),
        )
        repo = "app.services.ml.facade.ml_service_call_repo"
        monkeypatch.setattr(f"{repo}.list_for", AsyncMock(return_value=[row]))
        monkeypatch.setattr(f"{repo}.count_for", AsyncMock(return_value=1))
        monkeypatch.setattr(f"{repo}.get", AsyncMock(return_value=row))

    @staticmethod
    def _service() -> dict[Callable[..., object], Provider]:
        return {deps.get_ml_service: lambda: MLService(MagicMock())}

    @pytest.mark.parametrize(
        "query", ["agent_id=" + str(_SOME_ID), "channel_bot_id=" + str(_SOME_ID), "surface=chat"]
    )
    async def test_an_attribution_filter_without_runs_view_is_refused(
        self, synthetic_roles: None, logged: None, as_role: ClientFactory, query: str
    ) -> None:
        async with as_role(all_but(Perm.RUNS_VIEW), self._service()) as client:
            response = await client.get(_url("/ml/calls", f"?{query}"))

        assert response.status_code == 403

    async def test_ml_invoke_alone_reads_the_log_without_the_attribution(
        self, synthetic_roles: None, logged: None, as_role: ClientFactory
    ) -> None:
        async with as_role(only(Perm.ML_INVOKE), self._service()) as client:
            listed = await client.get(_url("/ml/calls"))
            one = await client.get(_url("/ml/calls/{call_id}"))

        assert listed.status_code == 200
        (item,) = listed.json()["items"]
        for read in (item, one.json()):
            assert (read["agent_id"], read["channel_bot_id"], read["surface"]) == (None, None, None)
            assert (read["provider"], read["audio_ms"]) == ("openai", 2500)

    async def test_runs_view_reads_and_filters_by_the_attribution(
        self, synthetic_roles: None, logged: None, as_role: ClientFactory
    ) -> None:
        async with as_role(all_but(Perm.CONNECTIONS_MANAGE), self._service()) as client:
            listed = await client.get(_url("/ml/calls", f"?agent_id={self._AGENT}"))
            one = await client.get(_url("/ml/calls/{call_id}"))

        assert listed.status_code == 200
        (item,) = listed.json()["items"]
        assert (item["agent_id"], item["surface"]) == (str(self._AGENT), "chat")
        assert one.json()["agent_id"] == str(self._AGENT)


# -- the inverse guard, for routes that are deliberately open -----------------

# What `/public` serves to somebody with no account. The first route is an
# artifact's public link (#70); an agent exposed to anonymous visitors arrives
# with the identity work that makes it defensible.
#
# Adding a route under `/public` means adding it here. That is the whole point:
# `TestEveryPlatformRouteIsGuarded` proves a route demands *something*, which a
# route that demands nothing by design would pass by accident. This one proves
# somebody wrote down that it is open, and where its refusals are tested.
PUBLIC_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", f"{settings.API_V1_STR}/public/apps/{{public_key}}"),
        # The same, at the path it had before apps were called that (#2071).
        ("GET", f"{settings.API_V1_STR}/public/artifacts/{{public_key}}"),
        # The same link behind a password (#1972): the password in the body, the
        # link's own bucket bounding a guessing loop.
        ("POST", f"{settings.API_V1_STR}/public/apps/{{public_key}}/unlock"),
        ("POST", f"{settings.API_V1_STR}/public/artifacts/{{public_key}}/unlock"),
        # A public page's values for the one form its version declares: the
        # link's own bucket and the form's per-form allowance both count it.
        ("POST", f"{settings.API_V1_STR}/public/apps/{{public_key}}/form"),
        ("POST", f"{settings.API_V1_STR}/public/artifacts/{{public_key}}/form"),
        # A workflow's form (`trigger.form`). The link is the page's only
        # credential, minted at publish with 192 bits and replaced on request;
        # reading and submitting are counted per form before anything is read, and
        # each submission is a run as the member who published the form.
        ("GET", f"{settings.API_V1_STR}/public/workflow-forms/{{token}}"),
        ("POST", f"{settings.API_V1_STR}/public/workflow-forms/{{token}}"),
        # The public API's own OpenAPI document (#1796): the contract an
        # integrator writes a client against, before they hold a key.
        ("GET", f"{settings.API_V1_STR}/public/openapi.json"),
    }
)

_AUTHENTICATED_CALLER_DEPS = (
    deps.get_auth_context,
    deps.get_current_user,
    deps.get_active_organization,
    # The WebSocket pair. A browser cannot set headers on a handshake, so the
    # socket reads its token from a subprotocol and its organization from the
    # query string - a different mechanism, the same claim, and it has to count
    # as authentication or the sweep below would report `/ws/agent` as open.
    deps.get_current_user_ws,
    deps.get_active_organization_ws,
)


def _public_routes() -> list[tuple[str, RouteContext]]:
    found = []
    for route in _api_routes():
        if not route.path.removeprefix(settings.API_V1_STR).startswith("/public"):
            continue
        for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
            found.append((method, route))
    return found


def _depends_on_a_caller(route: RouteContext | APIWebSocketRoute) -> bool:
    original = getattr(route, "original_route", route)
    pending = list(original.dependant.dependencies)
    while pending:
        dependant = pending.pop()
        pending.extend(dependant.dependencies)
        if dependant.call in _AUTHENTICATED_CALLER_DEPS:
            return True
    return False


class TestLiteralPathsOutrankTheirParameters:
    """`/agents/capabilities` must not be read as an agent named "capabilities".

    Starlette matches in declaration order, so a literal segment that sits below
    an `{agent_id}` route is answered by that route instead - as a 422 about a
    malformed UUID, before any gate or handler runs. Nothing else in the suite
    would notice: the gate test only asks whether a request is refused, and a 422
    is not a 403.
    """

    @pytest.mark.parametrize("literal", ["capabilities", "mcp-catalog"])
    def test_the_catalogs_are_matched_before_the_agent_detail_route(self, literal: str) -> None:
        # Declaration order is what matters here, and `iter_route_contexts`
        # preserves it - which is the order Starlette matches in.
        paths = [
            route.path
            for route in _api_routes()
            if route.path.startswith(f"{settings.API_V1_STR}/agents")
        ]

        assert paths.index(f"{settings.API_V1_STR}/agents/{literal}") < paths.index(
            f"{settings.API_V1_STR}/agents/{{agent_id}}"
        )


V1 = settings.API_V1_STR

# Every route in the application that anybody can call without a session, and
# the reason it has to be one.
#
# `TestEveryPlatformRouteIsGuarded` asks whether a route decides *something*,
# which a route deciding nothing by design passes without a sound. `/public`
# has the table above for exactly that reason - and `/public` was the wrong
# boundary to draw it at: `GET /rag/status/stream` shipped with no
# authentication and no tenant in its payload, nowhere near that prefix, and
# nothing in this suite had an opinion. It answered 500 in production only
# because its own dependency was constructed wrong.
#
# So the table covers the whole app. Adding an unauthenticated route means adding
# it here, next to routes whose openness somebody argued for; a route that lands
# in the diff of this list is a route a reviewer will look at.
UNAUTHENTICATED_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        # MCP servers fetch these public keys to verify identity assertions without a session.
        ("GET", "/.well-known/agenticos/identity-jwks.json"),
        # Sandbox supervisors use an exact workspace binding token, never session JWTs.
        # Every file RPC additionally reauthorizes the live run and Project lease.
        ("GET", f"{V1}/project-filesystem/bindings/{{binding_id}}"),
        ("POST", f"{V1}/project-filesystem/bindings/{{binding_id}}/fs"),
        # Twilio fetches staged MMS bytes with an expiring, media-bound token.
        ("GET", f"{V1}/sms/media/{{media_id}}"),
        # A BlueBubbles bridge supplies its configured bearer credential, not a user session.
        ("POST", f"{V1}/imessage/{{bot_id}}/webhook"),
        # Twilio callbacks verify the provider signature and call/endpoint binding.
        ("POST", f"{V1}/phone/inbound/{{endpoint_id}}"),
        ("POST", f"{V1}/phone/inbound-status/{{endpoint_id}}"),
        ("POST", f"{V1}/phone/status/{{call_id}}"),
        # Media streams additionally require the call's signed nonce and receipt.
        ("WEBSOCKET", f"{V1}/phone/media/{{call_id}}"),
        # Custom brand icons. The consumer is a CSS mask URL in the browser,
        # which cannot attach a bearer token; what they reveal - which marks
        # this deployment ships - is what any signed-in page renders anyway.
        ("GET", f"{V1}/catalog/icons"),
        ("GET", f"{V1}/catalog/icons/{{name}}"),
        # Liveness and readiness. Called by the load balancer, which has no
        # session, and they report nothing but whether this process can reach
        # Postgres and Redis.
        ("GET", f"{V1}/health"),
        # The public API's OpenAPI document (#1796). It describes the routes a
        # key may call - the documented contract - and nothing about any tenant.
        ("GET", f"{V1}/public/openapi.json"),
        ("GET", f"{V1}/health/live"),
        ("GET", f"{V1}/health/ready"),
        ("GET", f"{V1}/ready"),
        # Becoming authenticated. Each of these is the request a caller makes
        # *before* they have anything to authenticate with; `refresh` and
        # `logout` carry their own credential in an HttpOnly cookie.
        ("POST", f"{V1}/auth/login"),
        ("POST", f"{V1}/auth/register"),
        ("POST", f"{V1}/auth/refresh"),
        ("POST", f"{V1}/auth/logout"),
        ("POST", f"{V1}/auth/password-reset/request"),
        ("POST", f"{V1}/auth/password-reset/confirm"),
        ("POST", f"{V1}/auth/magic-link/request"),
        ("POST", f"{V1}/auth/magic-link/verify"),
        # The pending first factor and second-factor code must both verify
        # before this route creates a session.
        ("POST", f"{V1}/auth/mfa/verify"),
        # A phone signing in by scanning the code a signed-in console shows
        # (#2097). The phone has no session yet - that is what it is getting -
        # and the single-use, one-minute code is the credential, as a magic
        # link's token is.
        ("POST", f"{V1}/auth/pairing-codes/redeem"),
        # Preview uses the same short-lived code without creating a session.
        ("POST", f"{V1}/auth/pairing-codes/preview"),
        # Confirming a staged email address (#1772). The link is followed from
        # the *new* address, routinely in a different browser from the one that
        # asked for the change, so there is no session to carry - the token is
        # the whole of the proof, and it is refused unless the address it names
        # is still the one staged on that account.
        ("POST", f"{V1}/auth/email-change/confirm"),
        # Cancelling a staged email change from the link mailed to the current
        # address. Whoever asked for the change may hold the sessions, so the
        # person reading that mailbox must be able to stop it without signing
        # in; the single-use token names the one request it cancels.
        ("POST", f"{V1}/auth/email-change/cancel"),
        # Signing in with a directory account (#1773): an LDAP password, checked
        # by binding as the account, and a domain-joined browser's Kerberos
        # ticket. Both are the request made *before* there is a session, and both
        # answer 404 on a deployment that configured neither.
        ("POST", f"{V1}/auth/ldap/login"),
        ("GET", f"{V1}/auth/kerberos/login"),
        # One pair for every identity provider: `google`, and the deployment's
        # own `oidc` (#1419). A provider it does not offer is a 404 from
        # `sign_in_client`, not an authenticated route.
        ("GET", f"{V1}/oauth/{{provider}}/login"),
        ("GET", f"{V1}/oauth/{{provider}}/callback"),
        # The sign-in code exchange (#14). The callback redirects the browser
        # with a single-use, one-minute code instead of the tokens; the frontend
        # swaps it here server to server. There is no session yet - the code is
        # the credential, and it redeems exactly once.
        ("POST", f"{V1}/oauth/exchange"),
        # Redirect targets. The provider drives the browser back here with a
        # code, and it cannot be asked to carry our session while doing so; the
        # code itself is the credential.
        ("POST", f"{V1}/me/mcp-connections/oauth/callback"),
        # Staging an invitation deep link (#1414). An invitee follows the link
        # while signed out, so this runs before they have a session; the token
        # they hold is the credential, and it is exchanged here for an opaque
        # httpOnly-cookie handle so it never rides the sign-in round trip. It
        # returns nothing but the handle and refuses a forged token uniformly.
        ("POST", f"{V1}/invitations/stage"),
        # What that staged handle stands for: the organization, the role and
        # whether the invited address has an account, so the console can open
        # sign-up instead of sign-in. Read with the handle alone, peeked not spent.
        ("GET", f"{V1}/invitations/staged"),
        # Bearer-token surfaces where the token is in the URL, not a header.
        # A share link is a capability: whoever holds the token is the audience,
        # which is the whole point of being able to send it to somebody.
        ("GET", f"{V1}/conversations/shared/{{token}}"),
        # An artifact's "anyone with the link" address (#70). The same bargain as a
        # share link: the key is the capability, 192 bits, revoked by clearing it
        # and rotated by asking again. It answers the title and a signed content
        # address, never who published it, and a bucket per key bounds a
        # hammered link. Refusals: `tests/api/test_artifact_routes.py`.
        ("GET", f"{V1}/public/apps/{{public_key}}"),
        # Its deprecated alias from before apps were called that (#2071).
        ("GET", f"{V1}/public/artifacts/{{public_key}}"),
        # The bytes of one artifact version. Deliberately cookieless - the page is
        # agent-authored script and may be served from another origin entirely -
        # so what authorises it is a short-lived token this deployment signed
        # after a grant or a public link admitted the caller. Every response
        # carries a `sandbox` policy with no `allow-same-origin`, and a bucket per
        # address bounds one replayed on a loop.
        ("GET", f"{V1}/artifact-content/{{token}}"),
        # Media inside the sandbox cannot rely on a session cookie either.
        # Every range or preview request needs the same signed view token and
        # a file owned by the App and referenced in that token's version.
        ("GET", f"{V1}/artifact-content/{{token}}/files/{{file_id}}"),
        # An MCP server's page for a tool call (#3450), cookieless for the same
        # reason: a third party's script in an opaque origin. Authorised by a
        # five-minute token signed for the call and the person it was minted for,
        # with the connection checked again on every load; served under a sandbox
        # with scripts alone, and counted per address.
        ("GET", f"{V1}/artifact-content/mcp-app/{{token}}"),
        # The same link with its password (#1972). Refusals: a wrong password is a
        # 403 that names nothing, and the link's bucket counts every attempt.
        ("POST", f"{V1}/public/apps/{{public_key}}/unlock"),
        ("POST", f"{V1}/public/artifacts/{{public_key}}/unlock"),
        # A public page's values for the form its version declares. The link is the
        # credential, behind its password when it has one; the link's bucket and the
        # form's own per-form allowance both count each one, and the run is the form's
        # publisher's, as from the form's own page. Refusals:
        # `tests/api/test_artifact_routes.py::TestStrangersSendingAForm`.
        ("POST", f"{V1}/public/apps/{{public_key}}/form"),
        ("POST", f"{V1}/public/artifacts/{{public_key}}/form"),
        # A workflow's form. The link is the page's only credential, 192 bits,
        # replaced on request; reading and submitting are counted per form before
        # anything is read, and a submission is a run as the form's publisher.
        # Refusals: `tests/integration/test_workflow_exposures.py::TestForms`.
        ("GET", f"{V1}/public/workflow-forms/{{token}}"),
        ("POST", f"{V1}/public/workflow-forms/{{token}}"),
        # The library set a published page may load (#1971): static files this
        # repository ships, named in `ARTIFACT_LIBRARY` - a path, since three.js
        # keeps its package layout (#2171) - which a page in an opaque origin
        # fetches with no credentials by construction.
        ("GET", f"{V1}/artifact-content/lib/{{name:path}}"),
        # The renderer a visual is drawn in (#2171): one fixed page holding no
        # drawing - the console posts it in - under the app sandbox policy, framed
        # only by the console.
        ("GET", f"{V1}/artifact-content/visual-frame"),
        # Map tiles for a visual or an app (#2302): every page loads them, saved
        # or shared, from an opaque origin with no credentials. Three numbers
        # checked against the zoom, fetched from the operator's tile server, and
        # counted per address - nothing of a tenant's is reachable here.
        ("GET", f"{V1}/artifact-content/tiles/{{z}}/{{x}}/{{y}}"),
        # The document another site frames for a public link (#1973). The key is
        # the capability, as for the link itself, and its policy lets only the
        # origins the artifact names frame it.
        ("GET", f"{V1}/artifact-embed/{{public_key}}"),
        # An owner enables one workflow for visitors. Status and downloads
        # additionally require the receipt for the visitor's own task.
        ("POST", f"{V1}/artifact-embed/{{public_key}}/tasks"),
        ("POST", f"{V1}/artifact-embed/{{public_key}}/tasks/state"),
        ("POST", f"{V1}/artifact-embed/{{public_key}}/tasks/files/{{file_id}}"),
        # Avatars, rendered by `<img src>` in contexts that have no session -
        # an invitation email, a public share. An id, and a picture the owner
        # uploaded to be seen.
        ("GET", f"{V1}/users/avatar/{{user_id}}"),
        # This deployment's own name, mark and access policy, plus the two images
        # it brands itself with. Open because the surfaces that need them have no
        # session by construction: a favicon is fetched above every tenant, the
        # sign-in page renders before anybody has one, and a maintenance page has
        # to be able to say why the deployment is closed. What it publishes is what
        # a stranger loading that login screen sees anyway - and the announcement,
        # which is an operator talking to their own users, is deliberately behind
        # `/branding/notice` instead.
        ("GET", f"{V1}/branding"),
        ("GET", f"{V1}/branding/logo"),
        ("GET", f"{V1}/branding/favicon"),
        # Deployment configuration rather than tenant data: which parsers this
        # build has, and which embedding models it can index with. The same
        # answer for every caller, so there is nothing here to scope - and
        # nothing to protect either.
        ("GET", f"{V1}/rag/supported-formats"),
        ("GET", f"{V1}/rag/embedding-models"),
        # Inbound webhooks. Slack and Telegram will not send our tokens; they
        # sign or secret their own requests, and each handler verifies that
        # itself against the bot named in the path. A session dependency here
        # would simply mean the integration never worked.
        ("POST", f"{V1}/slack/{{bot_id}}/events"),
        ("POST", f"{V1}/telegram/{{bot_id}}/webhook"),
        # Feishu / Lark encrypts and signs each event with the app's Encrypt Key and
        # names the app and its Verification Token in the body; the handler checks
        # the signature, token, application and tenant before admitting any work.
        ("POST", f"{V1}/feishu/{{bot_id}}/events"),
        # SMS and e-mail are the same arrangement: Twilio signs its request with the
        # account's auth token, and a mail relay signs its own with the bot's secret;
        # each handler verifies that against the bot named in the path (#2082).
        ("POST", f"{V1}/sms/{{bot_id}}/webhook"),
        ("POST", f"{V1}/email/{{bot_id}}/inbound"),
        # Mattermost is the same arrangement with a weaker primitive: it does
        # not sign bodies, so the handler compares the shared token the
        # integration was created with, and refuses when none is configured.
        ("POST", f"{V1}/mattermost/{{bot_id}}/webhook"),
        # A button pressed in a chat and Slack's `/agent` (#2064, #2067, #2068):
        # Slack signs both like its events; Mattermost signs nothing, so each
        # button carries this deployment's own signature over its value, and the
        # presser is resolved through their linked account before anything acts.
        ("POST", f"{V1}/slack/{{bot_id}}/interactions"),
        ("POST", f"{V1}/slack/{{bot_id}}/commands"),
        ("POST", f"{V1}/mattermost/{{bot_id}}/actions"),
        # Mattermost's `/agent` and the "what was wrong?" dialog (#2084): the
        # command carries the slash command's token, the dialog this
        # deployment's signature over its state - neither has a session.
        ("POST", f"{V1}/mattermost/{{bot_id}}/commands"),
        ("POST", f"{V1}/mattermost/{{bot_id}}/dialogs"),
        # An A2A agent card (#2092): read before a caller authenticates, because
        # it is what says how to. Only an agent its organization chose to serve
        # has one; every other id is a 404.
        ("GET", f"{V1}/a2a/{{agent_id}}/.well-known/agent-card.json"),
        # Teams (#1985): every activity carries a Bot Connector JWT, verified
        # against the issuer's published keys, this bot's app id as audience and
        # the activity's own service before anything in the body is used.
        ("POST", f"{V1}/teams/{{bot_id}}/messages"),
        # WhatsApp (#2076): the POST is believed only after Meta's HMAC-SHA256 over
        # the raw body under the bot's own app secret, and refuses every request
        # for a bot with no secret; the GET is Meta's subscription handshake and
        # answers only to the bot's stored verify token, compared in constant time.
        ("GET", f"{V1}/whatsapp/{{bot_id}}/webhook"),
        ("POST", f"{V1}/whatsapp/{{bot_id}}/webhook"),
        # Google Chat: every event carries a Google-signed ID token, verified
        # against Google's published keys with this bot's own endpoint as audience
        # and Chat's service account as subject before anything in the body is read.
        ("POST", f"{V1}/google-chat/{{bot_id}}/events"),
        # Zalo: `X-Bot-Api-Secret-Token` is compared with this bot's own sealed
        # secret before anything in the body is read.
        ("POST", f"{V1}/zalo/{{bot_id}}/webhook"),
        # An event trigger's inbound webhook. Same arrangement as Slack: GitHub
        # and the email relay sign the body with the trigger's own secret, and the
        # service verifies that HMAC against the trigger named in the path. A
        # session here would mean the integration could never deliver.
        ("POST", f"{V1}/webhooks/triggers/{{source}}/{{trigger_id}}"),
        # Reusable sources verify the sender against the named source's credentials.
        ("POST", f"{V1}/webhooks/{{source_id:uuid}}"),
        # A GitHub App's single delivery URL. The same arrangement with the routing
        # moved into the body: an App has one URL and one signing secret per
        # installation, so the path names nothing and the installation id in the
        # payload selects the grant whose secret verifies the HMAC (#1072).
        ("POST", f"{V1}/webhooks/github-app"),
        # A workflow webhook's inbound door (#1792). The sender signs the body with
        # the exposure's own secret and the service verifies that HMAC against the
        # exposure in the path; the run then acts as the member who set it up.
        ("POST", f"{V1}/workflow-webhooks/{{exposure_id}}"),
        # A webhook's test URL (#1949). The draft it is for has no signing secret
        # yet, so the unguessable token in the path is the credential: minted by
        # an editor, open for one call for two minutes, and the call is only kept
        # for that editor to read - it never starts a run.
        ("POST", f"{V1}/workflow-webhook-tests/{{token}}"),
        # A GitHub trigger's door. GitHub signs the body under the trigger's own
        # secret in `X-Hub-Signature-256`, verified like a webhook's before
        # anything is read past the row; the run acts as the publisher.
        ("POST", f"{V1}/workflow-github/{{exposure_id}}"),
        # A run's resume link (#1947). The link a Resume link step hands on is the
        # credential: the run's id and a MAC of it under the deployment's secret,
        # compared in constant time, and a wrong one answers as if no run existed.
        ("POST", f"{V1}/workflow-resume/{{run_id}}/{{token}}"),
        # The public face of an embedded agent. There is no session to have:
        # these are reached from a stranger's browser on somebody else's site.
        # What authorises them is the widget's key plus the `Origin` the browser
        # reports, checked against the allow-list on the row - and, in `jwt`
        # mode, a token the customer's own backend signed. `widget.js` carries
        # no secret and decides nothing; the socket is where admission happens.
        ("GET", f"{V1}/embed/{{public_key}}/config"),
        ("GET", f"{V1}/embed/{{public_key}}/widget.js"),
        ("WEBSOCKET", f"{V1}/embed/{{public_key}}/ws"),
        # The hosted page (#517), and the difference is worth writing down
        # rather than filing under the three above: it has **no origin check**.
        # An allow-list is a rule about other people's sites, and this page is
        # ours, so what protects a hosted link in `public` mode is the key's
        # unguessability, the embed's rate bucket, its budget and its pause
        # switch - nothing else. `jwt` mode cannot be hosted at all, refused by
        # the service and by a CHECK constraint, because the token would have to
        # travel in the URL. `/logo` serves one image the operator already
        # uploaded through the authenticated avatar paths, which stay
        # authenticated; hosting adds a way to read that one file and no way to
        # write any.
        ("GET", f"{V1}/embed/{{public_key}}/hosted"),
        ("GET", f"{V1}/embed/{{public_key}}/logo"),
        # A widget's agent picture, on the same terms as a page's logo (#2006).
        ("GET", f"{V1}/embed/{{public_key}}/avatar"),
        # A file an agent generated for a hosted page's visitor, who has no
        # session (#2309). An `<img>` or `<video>` cannot send a header, so the
        # credential is a short-lived link signed for that one file on that one
        # page, minted only for a file the visitor's own run stored, and counted
        # per link by its rate bucket.
        ("GET", f"{V1}/embed/{{public_key}}/generated/{{filename}}"),
        # The one open route on this surface that *writes*, and the only one whose
        # exemption is about more than a read. It exists because a page whose
        # operator ticked "a visitor may attach a file" has to accept bytes from
        # somebody with no account; what bounds it is the page's own switch, a cap
        # of this surface's own, the MIME allowlist every upload goes through, and
        # a per-visitor-per-page limit in the shared Redis. The row is attributed
        # to whoever published the page, because `chat_files.user_id` is NOT NULL
        # and a stranger has nobody to be.
        ("POST", f"{V1}/embed/{{public_key}}/files"),
        # Dictation on a hosted page or a widget set to `server` (#1797). Admitted
        # as the surface it arrives on - a widget by its allow-list and token, a
        # page by its continuity key - and refused unless that embed's own setting
        # is `server`. Nothing is stored; each attempt is a paid call to the
        # organization's provider, bounded per address, per link and, for a `jwt`
        # widget, per visitor.
        ("POST", f"{V1}/embed/{{public_key}}/dictation"),
        # A visitor's voice call (#54). Admitted as the embed's own socket - a
        # widget by its allow-list and token, a page by this deployment's origin
        # and its continuity key - and only while that embed's voice switch is
        # on. Each call is a paid realtime session: starts are bounded per address
        # and per link, each call by the organization's call cap, monthly minutes
        # and the agent's budget, and tools needing approval are left out.
        ("WEBSOCKET", f"{V1}/embed/{{public_key}}/voice/ws"),
        # The widget's call UI, fetched by `widget.js` when a visitor opens the
        # panel of a widget whose calls are on. A script like `widget.js`: no
        # secret, decides nothing, 404 unless that widget is active with its
        # voice switch on; the socket above is where a call is admitted.
        ("GET", f"{V1}/embed/{{public_key}}/voice.js"),
    }
)


def _routes_with_dependencies() -> list[tuple[str, str]]:
    """Every (method, path) the app serves, WebSocket handshakes included.

    Sockets are swept too because they are the easiest place to leave a hole:
    their authentication is hand-rolled - a token in a subprotocol, an
    organization in the query string - and none of it is visible in the
    decorator.
    """
    found = []
    for context in iter_route_contexts(app.routes):
        route = context.original_route
        if isinstance(route, APIRoute):
            methods = sorted(context.methods - {"HEAD", "OPTIONS"})
            path = context.path
        elif isinstance(route, APIWebSocketRoute):
            methods = ["WEBSOCKET"]
            # FastAPI 0.141 leaves `RouteContext.path` empty for a websocket, and
            # `route.path` is the one the router was declared with - no include
            # prefix. `url_path_for` is the public way to the served path; the
            # placeholders go back in because these are compared as templates.
            path = _websocket_path(route)
        else:  # openapi.json, /docs, /redoc - served by Starlette, not us
            continue
        found.extend((method, path) for method in methods)
    return found


def _websocket_path(route: APIWebSocketRoute) -> str:
    """The full path a websocket route is served at, placeholders intact."""
    # `_PATH_PARAM` matches include their braces, so the placeholder is the match
    # itself and the keyword is that match without them.
    params = {
        placeholder.strip("{}"): placeholder for placeholder in _PATH_PARAM.findall(route.path)
    }
    return str(app.url_path_for(route.name, **params))


def _unauthenticated_routes() -> list[tuple[str, str]]:
    by_path: dict[str, Any] = {}
    for context in iter_route_contexts(app.routes):
        route = context.original_route
        if isinstance(route, APIRoute):
            by_path[context.path] = context
        elif isinstance(route, APIWebSocketRoute):
            by_path[_websocket_path(route)] = route
    return [
        (method, path)
        for method, path in _routes_with_dependencies()
        if not _depends_on_a_caller(by_path[path])
    ]


class TestEveryUnauthenticatedRouteIsDeliberate:
    """A route that needs no session must have been chosen, not forgotten.

    The list it checks against is the argument; this class only makes forgetting
    to write one impossible.
    """

    def test_every_open_route_is_declared(self) -> None:
        undeclared = sorted(
            f"{method} {path}"
            for method, path in _unauthenticated_routes()
            if (method, path) not in UNAUTHENTICATED_ROUTES
        )
        assert not undeclared, (
            "routes reachable without a session that nothing declares as open: "
            f"{undeclared} - either add the caller dependency or add it to "
            "UNAUTHENTICATED_ROUTES with the reason it has to be open"
        )

    def test_the_declaration_has_no_stale_entries(self) -> None:
        """A route that gained a gate must lose its exemption, or the next one inherits it."""
        open_now = set(_unauthenticated_routes())
        stale = sorted(
            f"{method} {path}"
            for method, path in UNAUTHENTICATED_ROUTES
            if (method, path) not in open_now
        )
        assert not stale, f"UNAUTHENTICATED_ROUTES names routes that are not open: {stale}"

    def test_the_sweep_can_tell_the_two_apart(self) -> None:
        """Without this the guard passes by answering "authenticated" to everything.

        `_depends_on_a_caller` walks a dependency tree; if it stopped finding
        anything, every route would look open and both tests above would fail
        loudly - but if it started finding something everywhere, they would both
        pass on an empty set. This is the direction that fails quietly.
        """
        open_now = set(_unauthenticated_routes())

        assert ("GET", f"{V1}/health") in open_now
        assert ("GET", f"{V1}/agents") not in open_now
        assert ("WEBSOCKET", f"{V1}/ws/agent") not in open_now


class TestEveryPublicRouteIsDeliberate:
    """A route nobody has to authenticate for must have been chosen, not left.

    The guarded-route test above asks whether a route decides *anything*. A
    public route decides nothing by design and would sail through it, which is
    exactly the shape of the mistake worth catching here: a handler mounted
    outside the platform prefixes, reachable by anyone, that nobody reviewed.
    """

    def test_every_public_route_is_declared(self) -> None:
        undeclared = sorted(
            f"{method} {route.path}"
            for method, route in _public_routes()
            if (method, route.path) not in PUBLIC_ROUTES
        )
        assert not undeclared, (
            f"routes served under /public that nothing declares as open: {undeclared}"
        )

    def test_the_declaration_has_no_stale_entries(self) -> None:
        served = {(method, route.path) for method, route in _public_routes()}
        stale = sorted(
            f"{method} {path}" for method, path in PUBLIC_ROUTES if (method, path) not in served
        )
        assert not stale, f"PUBLIC_ROUTES names routes the app does not serve: {stale}"

    def test_no_public_route_quietly_requires_a_session(self) -> None:
        """A public page that 401s for a visitor is not public, it is broken.

        Worth asserting rather than assuming: the dependency that authenticates a
        caller is inherited through `Auth`, so one wrong annotation on a schema
        or a service is enough to pull it in without the route ever mentioning it.
        """
        gated = sorted(
            f"{method} {route.path}"
            for method, route in _public_routes()
            if _depends_on_a_caller(route) or _required_permissions(route)
        )
        assert not gated, f"/public routes demanding an authenticated caller: {gated}"


class TestAQuestionTheRunParkedOn:
    """Answering an agent's question after the page that showed it is gone (#2064).

    No permission gate: the run asked one person, and the service decides that
    the caller is them. Every role reaches the routes; whose answer counts is the
    service's to say, and is tested there.
    """

    def _run(self) -> MagicMock:
        return MagicMock(
            id=uuid4(),
            conversation_id=None,
            status="completed",
            cost_usd=Decimal("0.01"),
            cost_is_partial=False,
            partial_reason=None,
            input_tokens=3,
            output_tokens=2,
        )

    async def test_the_person_reads_what_they_were_asked(
        self, as_role: ClientFactory, synthetic_roles: None
    ) -> None:
        run = self._run()
        question = ParkedQuestion(
            tool_call_id="ask-1",
            questions=[QuestionItem(question="How formal?", header="Tone")],
        )
        service = MagicMock(
            get_run=AsyncMock(return_value=run),
            parked_questions=AsyncMock(return_value=[question]),
        )
        async with as_role("viewer", {deps.get_agent_runner_service: lambda: service}) as client:
            response = await client.get(_url(f"/runs/{run.id}/questions"))

        assert response.status_code == 200
        assert response.json()[0]["tool_call_id"] == "ask-1"
        assert response.json()[0]["questions"][0]["header"] == "Tone"

    @pytest.mark.security
    async def test_a_question_link_for_another_conversation_cannot_load_the_card(
        self, as_role: ClientFactory, synthetic_roles: None
    ) -> None:
        run = self._run()
        service = MagicMock(get_run=AsyncMock(return_value=run), parked_questions=AsyncMock())
        async with as_role("viewer", {deps.get_agent_runner_service: lambda: service}) as client:
            response = await client.get(
                _url(f"/runs/{run.id}/questions"), params={"conversation_id": str(uuid4())}
            )
        assert response.status_code == 200
        assert response.json() == []
        service.parked_questions.assert_not_called()

    async def test_a_viewer_can_list_their_questions(
        self, as_role: ClientFactory, synthetic_roles: None
    ) -> None:
        service = MagicMock(
            list_waiting_questions=AsyncMock(return_value={"items": [], "total": 0})
        )
        async with as_role("viewer", {deps.get_conversation_service: lambda: service}) as client:
            response = await client.get(
                _url("/conversations/waiting-questions"), params={"skip": "2", "limit": "3"}
            )
        assert response.status_code == 200
        assert response.json() == {"items": [], "total": 0}
        assert service.list_waiting_questions.call_args.kwargs == {"skip": 2, "limit": 3}

    async def test_an_answer_continues_the_run_and_says_what_it_did(
        self, as_role: ClientFactory, synthetic_roles: None
    ) -> None:
        run = self._run()
        service = MagicMock(
            get_run=AsyncMock(return_value=MagicMock(surface="web")),
            answer=AsyncMock(
                return_value=RunSegment(
                    output="Done, casually.", run=run, tool_calls=[], settled={}
                )
            ),
            parked_calls=AsyncMock(return_value=[]),
            parked_questions=AsyncMock(return_value=[]),
        )
        body = {"responses": {"ask-1": [{"selected": ["Casual"]}]}}
        parked = MagicMock(
            answer=AsyncMock(return_value=Continued(service.answer.return_value, False))
        )
        overrides = {
            deps.get_agent_runner_service: lambda: service,
            deps.get_parked_run_service: lambda: parked,
        }
        async with as_role("viewer", overrides) as client:
            response = await client.post(_url(f"/runs/{run.id}/answers"), json=body)

        assert response.status_code == 200
        assert response.json()["output"] == "Done, casually."
        assert parked.answer.call_args.args[2] == {"ask-1": [{"selected": ["Casual"]}]}

    async def test_a_decision_answers_with_whether_it_continues_in_the_chat(
        self, as_role: ClientFactory, synthetic_roles: None
    ) -> None:
        approval = SimpleNamespace(
            id=uuid4(),
            run_id=uuid4(),
            agent_id=uuid4(),
            tool_id="send_email",
            tool_args={},
            status="approved",
            created_at=datetime(2026, 11, 3, tzinfo=UTC),
            decided_at=datetime(2026, 11, 3, tzinfo=UTC),
        )
        parked = MagicMock(decide=AsyncMock(return_value=DecidedApproval(approval, True)))
        async with as_role(
            only(Perm.APPROVALS_DECIDE), {deps.get_parked_run_service: lambda: parked}
        ) as client:
            response = await client.post(_url(f"/approvals/{approval.id}"), json={"approved": True})

        assert response.status_code == 200
        assert response.json()["continues_in_chat"] is True

    async def test_a_resume_answers_with_whether_its_answer_goes_to_the_chat(
        self, as_role: ClientFactory, synthetic_roles: None
    ) -> None:
        run = self._run()
        segment = RunSegment(output="Sent.", run=run, tool_calls=[], settled={})
        parked = MagicMock(resume=AsyncMock(return_value=Continued(segment, True)))
        runner = MagicMock(
            parked_calls=AsyncMock(return_value=[]), parked_questions=AsyncMock(return_value=[])
        )
        overrides = {
            deps.get_parked_run_service: lambda: parked,
            deps.get_agent_runner_service: lambda: runner,
        }
        async with as_role(only(Perm.APPROVALS_DECIDE), overrides) as client:
            response = await client.post(_url(f"/runs/{run.id}/resume"))

        assert response.status_code == 200
        assert response.json()["continues_in_chat"] is True

    async def test_an_answer_with_nothing_in_it_is_refused_before_the_service(
        self, as_role: ClientFactory, synthetic_roles: None
    ) -> None:
        service = MagicMock(answer=AsyncMock())
        async with as_role("viewer", {deps.get_agent_runner_service: lambda: service}) as client:
            response = await client.post(_url(f"/runs/{uuid4()}/answers"), json={"responses": {}})

        assert response.status_code == 422
        service.answer.assert_not_called()


async def test_a_viewer_can_review_a_solution_manifest_without_installing(
    as_role: ClientFactory,
) -> None:
    manifest = {"name": "trial", "contexts": [{"key": "policy", "data": {"name": "Policy"}}]}
    async with as_role(OrgRoleName.VIEWER) as client:
        response = await client.post(f"{settings.API_V1_STR}/solutions/plan", json=manifest)
    assert response.status_code == 200
    assert response.json()["publishes"] is False
    assert response.json()["executes"] is False
    assert response.json()["resources"] == ["policy"]
