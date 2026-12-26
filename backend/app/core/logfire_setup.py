"""Logfire observability configuration."""

from collections.abc import Generator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Final
from uuid import UUID

import logfire
from opentelemetry.context import Context
from opentelemetry.propagate import set_global_textmap
from opentelemetry.sdk.trace import ReadableSpan, SpanProcessor
from opentelemetry.trace import Span
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from pydantic import BaseModel
from starlette.requests import HTTPConnection

from app import __version__
from app.core.config import settings
from app.core.logging import SECRET_PATH_MARKER, SECRET_QUERY_PARAMS, redact_secret_paths
from app.core.otel_compat import patch_route_details

WORKER_SERVICE_SUFFIX = "-worker"
_trace_person: ContextVar[UUID | None] = ContextVar("trace_person", default=None)


@contextmanager
def tracing_person(person: UUID | None, *, include_content: bool) -> Generator[None]:
    """Keep the caller local to this run, including nested tools and delegates."""
    with _trace_person.set(person if include_content else None):
        yield


class RunPersonProcessor(SpanProcessor):
    """Identify a member on the span without putting the ID in outgoing headers."""

    def on_start(self, span: Span, parent_context: Context | None = None) -> None:
        if (person := _trace_person.get()) is not None:
            span.set_attribute("user.id", str(person))


# HTTPX header capture includes signed member assertions: the MCP identity
# header, a model gateway's default header, and - since a model profile names its
# own header - any compact JWS by its value, whatever header carries it. Logfire
# quotes the matched text in its "Scrubbed due to" note, so the value pattern
# matches the JWS header segment alone (it only names the algorithm), never the
# payload or the signature after it. Logfire runs these over every attribute
# value, some of them a caller's: the value pattern starts only at a token
# boundary - or right after a percent-encoded byte (`Bearer%20eyJ...`) or an
# escaped newline, carriage return or tab (`\\neyJ...` in a serialized string) -
# and its quantifiers are possessive, so a long run is read once (linear, never
# quadratic). A token glued to a letter, digit, underscore or hyphen is not
# caught by its value; the default header is still scrubbed by its name.
SCRUBBING_PATTERNS = (
    r"x[-_]agenticos[-_]identity",
    r"x[-_]agenticos[-_]member[-_]assertion",
    r"(?:(?<![\w-])|(?<=%[0-9a-f]{2})|(?<=\\[nrt]))eyJ[\w-]++(?=\.eyJ[\w-]++\.[\w-])",
)


def setup_logfire(*, service_name: str | None = None) -> None:
    """Configure Logfire instrumentation.

    `service_name` overrides the deployment's own for a process that is not the
    API, so one project can tell them apart.

    `SecretPathRedactionProcessor` goes in as an additional processor because
    Logfire runs those first, ahead of the processor that copies every span into a
    pending one the moment it starts (`logfire/_internal/config.py`,
    `_initialize`). That copy goes to the console and the OTLP exporters, so a
    span has to be clean at start, not just by the time it ends.

    Console spans are opt-in. The console exporter writes one line per SQL and
    Redis call - about forty per request - into a container log that is read by
    `docker compose logs`, where nobody can query them and every real error is
    buried (#2228, #2771). Spans belong in Logfire; `doctor` says when no token sends
    them anywhere. A developer can enable `LOGFIRE_CONSOLE` to inspect spans
    locally, independently of the application logs emitted by `setup_logging`.
    """
    # Keep trace context, but do not send Pydantic AI's agent names in HTTP baggage.
    set_global_textmap(TraceContextTextMapPropagator())
    logfire.configure(
        token=settings.LOGFIRE_TOKEN,
        service_name=service_name or settings.LOGFIRE_SERVICE_NAME,
        environment=settings.LOGFIRE_ENVIRONMENT,
        service_version=__version__,
        send_to_logfire="if-token-present",
        distributed_tracing=False,
        scrubbing=logfire.ScrubbingOptions(extra_patterns=list(SCRUBBING_PATTERNS)),
        additional_span_processors=[SecretPathRedactionProcessor(), RunPersonProcessor()],
        console=None if settings.LOGFIRE_CONSOLE else False,
    )


def setup_worker_observability() -> None:
    """Configure Logfire in the worker, which never runs the API's lifespan.

    `python -m app.worker` calls this once on start, beside `setup_logging`
    (#440). Without it a deployment-wide `LOGFIRE_TOKEN` traced every run the API
    served and no scheduled one, and a fired run's `logfire_trace_id` was null
    because nothing was tracing for `current_trace_id` to read (#1700).

    The service name carries a suffix so one project can separate them. A slow
    scheduled run and a slow chat turn are different problems, and a dashboard
    that cannot tell them apart is useful for neither.

    An agent with its own `observability` token was never affected here:
    `instrument_agent` configures an instance of its own, per agent, wherever the
    run executes.
    """
    setup_logfire(service_name=f"{settings.LOGFIRE_SERVICE_NAME}{WORKER_SERVICE_SUFFIX}")
    instrument_pydantic_ai()


def instrument_app(app: Any) -> None:
    """Instrument FastAPI app with Logfire.

    The compatibility patch goes on first, before anything captures the helper it
    replaces: without it every wrong-method request to this API answered 500
    instead of 405. `app/core/otel_compat.py` has the whole of why.
    """
    patch_route_details()
    logfire.instrument_fastapi(
        app,
        request_attributes_mapper=redact_secret_arguments,
        server_request_hook=redact_span_addresses,
    )


class SecretPathRedactionProcessor(SpanProcessor):
    """Takes a credential in an address - path segment or query value - out of every span at start.

    The ASGI instrumentation starts the request span with the path, the query and
    the full URL already set (`http.target`, `http.url`, `url.path`, `url.query`,
    `url.full`), and Logfire's
    own scrubber treats those keys as safe and never looks inside them. Logfire
    then copies the span at start into a pending span, which the console exporter
    prints to stdout - past every logging filter - and the OTLP exporter can send
    on its own. Redacting at start is the only point that comes before that copy.
    """

    def on_start(self, span: Span, parent_context: Context | None = None) -> None:
        """Redact the span before the pending-span processor copies it."""
        _redact_span(span)


def redact_span_addresses(span: Span, _scope: dict[str, Any]) -> None:
    """Redact the request span again after the ASGI middleware has set its attributes.

    The middleware starts the span with its attributes, which
    `SecretPathRedactionProcessor` redacts, and then sets each of them again on the
    started span - so the raw address is back on the span that ends and is exported.
    This hook runs after that second write.
    """
    _redact_span(span)


def _redact_span(span: Span) -> None:
    """Replace each credential `redact_secret_paths` finds in the span's name and string attributes.

    Every string attribute is checked rather than a list of keys, because which of
    them exist depends on the semantic-convention mode. The name is the route
    template, or the raw path when no route matched in full; `app/core/otel_compat.py`
    redacts that path for the request span, and this covers any other span.
    """
    if not isinstance(span, ReadableSpan):
        return
    redacted = {
        key: clean
        for key, value in (span.attributes or {}).items()
        if isinstance(value, str) and (clean := redact_secret_paths(value)) != value
    }
    if redacted:
        span.set_attributes(redacted)
    name = redact_secret_paths(span.name)
    if name != span.name:
        span.update_name(name)


def redact_secret_arguments(request: HTTPConnection, attributes: dict[str, Any]) -> dict[str, Any]:
    """Logfire's record of an endpoint's arguments, without a credential from the address.

    Logfire attaches the parsed arguments to the request span, so the content
    route's `token`, a public link's `public_key`, and a form's, a share's, an
    invitation's or a resume link's `token` arrive there as values, under names its
    scrubber does not consider secret - and so do the widget socket's `visitor` and
    `token` and a sign-in's `invitation_handle`, from the query. A path parameter
    whose value `redact_secret_paths` took out of the path is replaced with the same
    marker; one it left, such as the `workflow_id` before `/webhook-test/<token>` or
    the `run_id` before a resume token, is kept. A query parameter is replaced when
    its name is one of `SECRET_QUERY_PARAMS`, and every other one - `client`, `q`,
    `limit` - is kept. MFA request bodies are removed from the trace. In other
    request bodies, fields named in `SECRET_BODY_FIELDS` are replaced at any
    depth, including validation errors. The mapping is copied, as Logfire
    requires.
    """
    secret = {name for name in request.query_params if name in SECRET_QUERY_PARAMS}
    path = request.url.path
    mfa_body = path.startswith(f"{settings.API_V1_STR}/auth/mfa/")
    if mfa_body:
        secret.add("body")
    redacted = redact_secret_paths(path)
    if redacted != path:
        kept = set(redacted.split("/"))
        secret.update(name for name, value in request.path_params.items() if str(value) not in kept)
    values: dict[str, Any] = {}
    changed = False
    for name, value in attributes["values"].items():
        if name in secret:
            values[name], hit = SECRET_PATH_MARKER, True
        else:
            values[name], hit = _scrub_body(value)
        changed = changed or hit
    errors = attributes.get("errors")
    # A credential that failed validation - a `visitor` too long, say, or a number
    # that is not one - reaches the span as the error's `input` instead of as a value.
    scrubbed_errors = [
        {**error, "input": SECRET_PATH_MARKER}
        if isinstance(error, dict)
        and error.get("loc")
        and (
            error["loc"][-1] in secret
            or any(part in SECRET_BODY_FIELDS for part in error["loc"])
            or _scrub_body(error.get("input"))[1]
            or (mfa_body and error["loc"][0] == "body")
        )
        else error
        for error in errors or []
    ]
    if not changed and not secret and scrubbed_errors == (errors or []):
        return attributes
    redacted_attributes = {**attributes, "values": values}
    if errors:
        redacted_attributes["errors"] = scrubbed_errors
    return redacted_attributes


SECRET_BODY_FIELDS: Final = frozenset({"phone", "auth_fields", "auth_token"})
"""Request body fields whose values never reach a trace."""


def _scrub_body(value: Any) -> tuple[Any, bool]:
    """`value` with every `SECRET_BODY_FIELDS` entry replaced, and whether any was.

    Reads mappings, lists and Pydantic models (dumped first) at any depth; what holds
    none is returned as it came.
    """
    if isinstance(value, BaseModel):
        names = set(type(value).model_fields) | set(value.model_extra or {})
        carries = bool(SECRET_BODY_FIELDS & names) or any(
            _scrub_body(getattr(value, name))[1] for name in type(value).model_fields
        )
        if not carries:
            return value, False
        dumped, hit = _scrub_body(value.model_dump())
        return (dumped, True) if hit else (value, False)
    if isinstance(value, Mapping):
        scrubbed = {
            key: (SECRET_PATH_MARKER, True) if key in SECRET_BODY_FIELDS else _scrub_body(item)
            for key, item in value.items()
        }
        if any(hit for _, hit in scrubbed.values()):
            return {key: item for key, (item, _) in scrubbed.items()}, True
        return value, False
    if isinstance(value, list | tuple):
        scrubbed_items = [_scrub_body(item) for item in value]
        if any(hit for _, hit in scrubbed_items):
            return [item for item, _ in scrubbed_items], True
    return value, False


def instrument_asyncpg() -> None:
    """Instrument asyncpg for PostgreSQL."""
    logfire.instrument_asyncpg()


def instrument_redis() -> None:
    """Instrument Redis."""
    logfire.instrument_redis()


def instrument_httpx() -> None:
    """Instrument HTTPX for outgoing HTTP requests."""
    logfire.instrument_httpx()


def instrument_pydantic_ai() -> None:
    """Instrument PydanticAI for AI agent observability."""
    logfire.instrument_pydantic_ai()
