"""Making OpenTelemetry's FastAPI instrumentation survive a 405.

Every request to an existing path with a method it does not declare answered
**500** instead of 405, on every route in this API, and the cause is one
unguarded attribute in a dependency:

```python
# opentelemetry/instrumentation/fastapi/__init__.py, _get_route_details
if match == Match.FULL:
    try:
        route = starlette_route.path
    except AttributeError:
        route = scope.get("path")     # guarded
    break
if match == Match.PARTIAL:
    route = starlette_route.path      # not guarded
```

`Match.PARTIAL` is precisely "the path matches and the method does not", which is
what a 405 is. FastAPI 0.141 puts `_IncludedRouter` objects in `app.routes` - one
per `include_router` call - and they carry no `.path`, so on any wrong-method
request the span-name helper raised before a response was written. The exception
escapes in the ASGI middleware *above* this app, so the caller got Starlette's
plain `Internal Server Error` rather than this API's error envelope, and the
server logged a traceback for a request that was simply malformed.

Not fixed upstream as of 0.65b0, the latest published version, so a bump is not
the answer; it is checked rather than assumed, and this module goes away when it
is.

**A wrapper, not a fork.** It calls upstream and supplies, for the branch they
missed, the same fallback they already use in the branch they guarded. Copying
their loop would leave us owning route-matching logic that changes underneath us;
this owns one `except`.

**The route list, flattened once.** The same helper runs on every request, and it
starts by flattening `app.routes` through FastAPI's `iter_route_contexts`, which
rebuilds each included router's dependants - `inspect.signature` on every
endpoint, 524 of them - to produce a list that is the same every time. On prod it
was the largest single cost of serving a request (#2226). The flattened list is
kept per route list, and a list that grows (a test adding a route) is flattened
again.

**Lifespan dependencies, past Logfire.** Since 0.166 FastAPI resolves the app's
dependencies once at startup, calling `solve_dependencies` with `request=None`.
Logfire replaces that function to record each request's arguments, and its
replacement reads `request.scope` unguarded, so every instrumented app failed to
start (#4038, pydantic/logfire#3027). `solve_lifespan_dependencies` sends the
startup call, which has no request to record, straight to FastAPI and leaves every
request to Logfire. The fix upstream is pydantic/logfire#3028; when a release
carries it, `tests/test_otel_route_details.py` says so and this part goes.
"""

import logging
from collections.abc import Iterable
from typing import Any

import fastapi.routing
from fastapi.dependencies.utils import SolvedDependency
from fastapi.dependencies.utils import solve_dependencies as _fastapi_solve_dependencies
from opentelemetry.instrumentation.fastapi import (
    _flatten_routes as _upstream_flatten_routes,
)
from opentelemetry.instrumentation.fastapi import (
    _get_route_details as _upstream_route_details,
)
from starlette.requests import Request
from starlette.websockets import WebSocket

from app.core.logging import redact_secret_paths

logger = logging.getLogger(__name__)

_flattened: dict[tuple[int, int], list[Any]] = {}


def flatten_routes(routes: list[Any]) -> Iterable[Any]:
    """Upstream's flattened routes, built once per route list rather than per request.

    Keyed by the list's identity and length: the app's list is the same object
    for the life of the process, and the only way it changes is by growing.
    """
    key = (id(routes), len(routes))
    if key not in _flattened:
        _flattened[key] = list(_upstream_flatten_routes(routes))
    return _flattened[key]


def route_details(scope: dict[str, Any]) -> Any:
    """Upstream's answer, or the request's own path when it cannot produce one.

    `AttributeError` is what upstream's own guarded branch catches, and
    `scope["path"]` is what it falls back to - so this widens their handling to the
    branch they missed rather than inventing a policy. The one difference: an
    artifact's credential segment is redacted (`redact_secret_paths`), because the
    path becomes the span's name. Anything else propagates: a span name is not
    worth swallowing an unrelated failure for.
    """
    try:
        return _upstream_route_details(scope)
    except AttributeError:
        path = scope.get("path")
        # The span is named after it, and an artifact's address is a credential.
        return redact_secret_paths(path) if isinstance(path, str) else path


def patch_route_details() -> None:
    """Install `route_details` in place of the helper that raises, and
    `flatten_routes` in place of the one rebuilt on every request.

    Patched on the module rather than passed as an argument because there is no
    argument: `FastAPIInstrumentor.instrument_app` hardcodes
    `_get_default_span_details`, which reads `_get_route_details` as a module
    global - so replacing that global before instrumenting is the whole of it.

    Idempotent, because the lifespan and the import-time test client both
    instrument.
    """
    import opentelemetry.instrumentation.fastapi as instrumentation

    if getattr(instrumentation._get_route_details, "__module__", None) == __name__:
        return
    # Read as a module global by upstream's `_get_route_details`, the same way.
    instrumentation._flatten_routes = flatten_routes  # ty: ignore[invalid-assignment]
    # Upstream types the global as its own `def _get_route_details(scope)`, and
    # replacing it is the whole point - there is no argument to pass a replacement in
    # through. `route_details` above takes and returns what that one does.
    instrumentation._get_route_details = route_details  # ty: ignore[invalid-assignment]
    logger.debug("otel_route_details_patched")


def patch_lifespan_dependencies() -> None:
    """Route FastAPI's request-less startup resolution around Logfire's patch.

    Runs after `logfire.instrument_fastapi`, which is what replaces
    `fastapi.routing.solve_dependencies`; FastAPI reads that module global on every
    call, so wrapping it is the whole of it. `fastapi.dependencies.utils` keeps the
    unpatched original. Idempotent for the same reason as `patch_route_details`.
    """
    instrumented = fastapi.routing.solve_dependencies
    if getattr(instrumented, "__module__", None) == __name__:
        return

    async def solve_lifespan_dependencies(
        *, request: Request | WebSocket | None, **kwargs: Any
    ) -> SolvedDependency:
        if request is None:
            return await _fastapi_solve_dependencies(request=None, **kwargs)
        return await instrumented(request=request, **kwargs)

    # FastAPI types the global as its own full keyword signature; this forwards the
    # same keywords untouched rather than restating a private signature that moves
    # between releases.
    fastapi.routing.solve_dependencies = solve_lifespan_dependencies  # ty: ignore[invalid-assignment]
    logger.debug("logfire_lifespan_dependencies_patched")
