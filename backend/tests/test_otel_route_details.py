"""Why a wrong-method request used to answer 500, and what stops it now.

`GET /api/v1/auth/login` - or any method a route does not declare - returned **500
Internal Server Error** on every route in this API. Not from our code: OpenTelemetry's
FastAPI instrumentation derives a span name by walking `app.routes`, and its
`Match.PARTIAL` branch reads `.path` unguarded. `Match.PARTIAL` *is* "the path
matches and the method does not", and FastAPI 0.141 puts `_IncludedRouter` objects in
that list, which carry no `.path`. The exception escaped in the ASGI middleware above
this app, so the caller got Starlette's plain-text `Internal Server Error` instead of
a refusal, and an unauthenticated caller could make the server log a traceback on any
path.

Two things are pinned here: the shim's own behaviour, and that the upstream defect is
still there - when it is fixed, the last test in this file fails and the module goes
away. What a client actually receives is `tests/api/test_method_not_allowed.py`.
"""

from contextlib import AsyncExitStack
from typing import Any

import fastapi.routing
import pytest
from fastapi.dependencies.models import Dependant
from logfire._internal.integrations.fastapi import patch_fastapi
from starlette.requests import Request

from app.core import otel_compat


class TestTheWrapper:
    def test_it_answers_what_upstream_answers(self, monkeypatch):
        """A wrapper, not a fork: when upstream can name the route, that is the answer."""
        monkeypatch.setattr(
            otel_compat, "_upstream_route_details", lambda scope: "/api/v1/agents/{agent_id}"
        )

        assert (
            otel_compat.route_details({"path": "/api/v1/agents/x"}) == "/api/v1/agents/{agent_id}"
        )

    def test_a_route_object_with_no_path_falls_back_to_the_request_s_own(self, monkeypatch):
        """`scope["path"]` is the fallback upstream already uses in the branch it did
        guard, so this widens their handling rather than inventing a policy."""

        def raises(_scope: Any) -> Any:
            raise AttributeError("'_IncludedRouter' object has no attribute 'path'")

        monkeypatch.setattr(otel_compat, "_upstream_route_details", raises)

        assert otel_compat.route_details({"path": "/api/v1/auth/login"}) == "/api/v1/auth/login"

    def test_a_fallback_path_does_not_name_a_span_after_an_artifact_s_credential(self, monkeypatch):
        """A wrong-method request to a signed content address names its span after
        the raw path, and that span is exported wherever tracing is configured."""

        def raises(_scope: Any) -> Any:
            raise AttributeError("'_IncludedRouter' object has no attribute 'path'")

        monkeypatch.setattr(otel_compat, "_upstream_route_details", raises)

        assert (
            otel_compat.route_details({"path": "/api/v1/artifact-content/eyJsecret.eyJx.sig"})
            == "/api/v1/artifact-content/[REDACTED]"
        )

    def test_a_scope_with_no_path_is_still_answered(self, monkeypatch):
        def raises(_scope: Any) -> Any:
            raise AttributeError("no path")

        monkeypatch.setattr(otel_compat, "_upstream_route_details", raises)

        assert otel_compat.route_details({}) is None

    def test_anything_that_is_not_an_attribute_error_propagates(self, monkeypatch):
        """A span name is not worth swallowing an unrelated failure for."""

        def raises(_scope: Any) -> Any:
            raise RuntimeError("something else entirely")

        monkeypatch.setattr(otel_compat, "_upstream_route_details", raises)

        with pytest.raises(RuntimeError):
            otel_compat.route_details({"path": "/x"})


class TestTheRouteListIsFlattenedOnce:
    """Upstream rebuilt every included router's dependants on every request to
    produce the same list - the largest single cost of a request on prod (#2226)."""

    def test_the_same_list_is_flattened_once(self, monkeypatch):
        calls: list[int] = []

        def upstream(routes: list[Any]) -> Any:
            calls.append(len(routes))
            return iter(routes)

        monkeypatch.setattr(otel_compat, "_upstream_flatten_routes", upstream)
        monkeypatch.setattr(otel_compat, "_flattened", {})
        routes = ["a", "b"]

        assert list(otel_compat.flatten_routes(routes)) == ["a", "b"]
        assert list(otel_compat.flatten_routes(routes)) == ["a", "b"]
        assert calls == [2]

    def test_a_list_that_grows_is_flattened_again(self, monkeypatch):
        """A test adding a route to the app must see it matched."""
        monkeypatch.setattr(otel_compat, "_upstream_flatten_routes", iter)
        monkeypatch.setattr(otel_compat, "_flattened", {})
        routes = ["a"]
        otel_compat.flatten_routes(routes)

        routes.append("b")

        assert list(otel_compat.flatten_routes(routes)) == ["a", "b"]


class TestInstallingIt:
    def test_it_replaces_the_helper_that_raises(self):
        import opentelemetry.instrumentation.fastapi as instrumentation

        otel_compat.patch_route_details()

        assert instrumentation._get_route_details.__module__ == otel_compat.__name__
        assert instrumentation._flatten_routes is otel_compat.flatten_routes

    def test_patching_twice_does_not_wrap_the_wrapper(self):
        """The lifespan and the import-time test client both instrument, and a
        non-idempotent patch would nest one call per instrumentation."""
        import opentelemetry.instrumentation.fastapi as instrumentation

        otel_compat.patch_route_details()
        first = instrumentation._get_route_details
        otel_compat.patch_route_details()

        assert instrumentation._get_route_details is first


class TestTheRouteObjectThatHasNoPath:
    def test_a_405_still_matches_a_router_that_cannot_name_itself(self):
        """The mechanism, against the real app rather than a description of it.

        If FastAPI stops putting `_IncludedRouter` in `app.routes`, or gives it a
        `.path`, this fails and the shim is no longer load-bearing.
        """
        from starlette.routing import Match

        from app.main import create_app

        app = create_app()
        scope = {
            "type": "http",
            "method": "GET",
            "path": "/api/v1/auth/login",
            "path_params": {},
            "app": app,
            "headers": [],
            "route_root_path": "",
        }

        partial_without_path = [
            route
            for route in app.routes
            if route.matches(scope)[0] == Match.PARTIAL and not hasattr(route, "path")
        ]

        assert partial_without_path, "nothing matches PARTIAL without a path any more"


async def _solve(request: Request | None) -> object:
    """Call the installed `solve_dependencies` the way FastAPI does."""
    async with AsyncExitStack() as stack:
        return await fastapi.routing.solve_dependencies(
            request=request, dependant=Dependant(), async_exit_stack=stack, embed_body_fields=False
        )


class TestLifespanDependenciesSkipLogfire:
    """FastAPI 0.166+ resolves the app's dependencies at startup with no request, and
    Logfire's replacement of `solve_dependencies` read `request.scope` from it - so
    no instrumented app started (#4038)."""

    def _install(self, monkeypatch: pytest.MonkeyPatch) -> tuple[list[object], list[object]]:
        """Patch over a stand-in for Logfire's function, recording who saw each call."""
        logfire_saw: list[object] = []
        fastapi_saw: list[object] = []

        async def logfire_solve(*, request: object, **_kwargs: object) -> str:
            logfire_saw.append(request)
            return "logfire"

        async def fastapi_solve(*, request: object, **_kwargs: object) -> str:
            fastapi_saw.append(request)
            return "fastapi"

        monkeypatch.setattr(fastapi.routing, "solve_dependencies", logfire_solve)
        monkeypatch.setattr(otel_compat, "_fastapi_solve_dependencies", fastapi_solve)
        otel_compat.patch_lifespan_dependencies()
        return logfire_saw, fastapi_saw

    @pytest.mark.anyio
    async def test_the_startup_call_goes_straight_to_fastapi(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        logfire_saw, fastapi_saw = self._install(monkeypatch)

        result = await _solve(None)

        assert result == "fastapi"
        assert fastapi_saw == [None]
        assert logfire_saw == []

    @pytest.mark.anyio
    async def test_a_request_is_still_recorded_by_logfire(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The arguments Logfire records are what `redact_secret_arguments` scrubs."""
        logfire_saw, fastapi_saw = self._install(monkeypatch)
        request = Request({"type": "http"})

        result = await _solve(request)

        assert result == "logfire"
        assert logfire_saw == [request]
        assert fastapi_saw == []

    def test_patching_twice_does_not_wrap_the_wrapper(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._install(monkeypatch)
        first = fastapi.routing.solve_dependencies

        otel_compat.patch_lifespan_dependencies()

        assert fastapi.routing.solve_dependencies is first

    @pytest.mark.anyio
    async def test_logfire_still_reads_the_request_it_is_not_given(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The upstream defect, checked rather than assumed. When a Logfire release
        carries pydantic/logfire#3028 this fails, and the patch goes.

        `__wrapped__` installs a fresh copy of Logfire's patch without touching the
        cached one the rest of the suite runs on; monkeypatch puts both globals back.
        Logfire calls what it wraps before it reads the request, so what it wraps is
        a plain stand-in rather than a coroutine left un-awaited by the failure.
        """
        monkeypatch.setattr(fastapi.routing, "solve_dependencies", lambda **_kwargs: None)
        monkeypatch.setattr(
            fastapi.routing, "run_endpoint_function", fastapi.routing.run_endpoint_function
        )
        patch_fastapi.__wrapped__()

        with pytest.raises(AttributeError, match="scope"):
            await _solve(None)
