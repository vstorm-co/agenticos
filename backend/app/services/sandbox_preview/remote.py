"""sandboxd's preview routes, as AgenticOS calls them (#3184).

The routes live under `/sessions/{session_id}/previews` and take the
connection's `X-Sandbox-Token`, as every other sandboxd call does. A service
that predates them answers 404 or 405 to a registration, which is reported as
"this sandbox service cannot show previews" rather than as a failure.

sandboxd marks a refusal of its own on a relayed request with
`X-Sandbox-Preview-Error`, so a 404 the app answered is not mistaken for a
preview that is gone.
"""

import asyncio
import logging
from dataclasses import dataclass, field
from http.cookiejar import CookieJar, DefaultCookiePolicy
from typing import Annotated, Literal
from urllib.parse import quote

import httpx
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError

from app.core.exceptions import BadRequestError, ExternalServiceError
from app.services.sandbox_connection import ResolvedConnection

RemoteState = Literal["starting", "ready", "stopped", "expired", "error"]
PREVIEW_ERROR_HEADER = "x-sandbox-preview-error"

_CONTROL_TIMEOUT = httpx.Timeout(15.0)
# A dev server streams (server-sent events, slow first compiles), so a relayed
# response has no read deadline; the socket's lifetime is sandboxd's limit.
_RELAY_TIMEOUT = httpx.Timeout(connect=10.0, read=None, write=60.0, pool=10.0)
# Shared by every organization's previews. The proxy admits at most
# `PREVIEW_CONNECTIONS` requests per preview to it, so one busy preview takes a
# share of these rather than all of them.
_RELAY_LIMITS = httpx.Limits(max_connections=512, max_keepalive_connections=64)


class PreviewsUnsupportedError(BadRequestError):
    """The sandbox service has no preview routes, or refuses them for this sandbox."""

    code = "SANDBOX_PREVIEWS_UNSUPPORTED"


_REASON_LIMIT = 1000


def _shortened(reason: str | None) -> str | None:
    return (
        reason
        if reason is None or len(reason) <= _REASON_LIMIT
        else reason[: _REASON_LIMIT - 1] + "…"
    )


class RemotePreview(BaseModel):
    """What sandboxd reports about one registration."""

    model_config = ConfigDict(extra="ignore")

    # The row's `remote_id` and `reason` columns: an id past it is not one this
    # deployment can record, while a long reason is build output worth its start.
    id: str = Field(min_length=1, max_length=128)
    state: RemoteState
    reason: Annotated[str | None, AfterValidator(_shortened)] = None


class RemoteCapabilities(BaseModel):
    """What sandboxd can preview for one session: whether at all, and on which ports."""

    model_config = ConfigDict(extra="ignore")

    supported: bool
    reason: str | None = None
    allowed_ports: tuple[int, ...] = ()


@dataclass(frozen=True)
class PreviewUpstream:
    """Where one preview's traffic goes, with the credential to send it."""

    base_url: str
    token: str = field(repr=False)
    session_id: str
    remote_id: str

    @classmethod
    def of(
        cls, connection: ResolvedConnection, *, session_id: str, remote_id: str
    ) -> PreviewUpstream:
        return cls(
            base_url=(connection.row.base_url or "").rstrip("/"),
            token=connection.token,
            session_id=session_id,
            remote_id=remote_id,
        )

    @property
    def _prefix(self) -> str:
        return (
            f"{self.base_url}/sessions/{quote(self.session_id, safe='')}"
            f"/previews/{quote(self.remote_id, safe='')}"
        )

    @property
    def headers(self) -> dict[str, str]:
        return {"X-Sandbox-Token": self.token}

    def http_url(self, raw_path: str, query: str) -> str:
        """The relay address for a request path as the browser sent it (still encoded)."""
        return f"{self._prefix}/http{raw_path}" + (f"?{query}" if query else "")

    def ws_url(self, raw_path: str, query: str) -> str:
        url = f"{self._prefix}/ws{raw_path}" + (f"?{query}" if query else "")
        if url.startswith("https://"):
            return "wss://" + url.removeprefix("https://")
        return "ws://" + url.removeprefix("http://")

    def within(self, url: str) -> bool:
        """Whether a relay address, as a client would send it, stays in this preview.

        Parsed the way httpx sends it, dot segments resolved, so a path that climbs
        out to another sandboxd route is caught before the token goes with it.
        """
        sent, own = httpx.URL(url), httpx.URL(self._prefix)
        path = sent.raw_path.partition(b"?")[0]
        return (sent.host, sent.port) == (own.host, own.port) and path.startswith(
            (own.raw_path + b"/http/", own.raw_path + b"/ws/")
        )


logger = logging.getLogger(__name__)

_relay_client: httpx.AsyncClient | None = None
_relay_loop: asyncio.AbstractEventLoop | None = None


def relay_client() -> httpx.AsyncClient:
    """The client relayed preview requests share, rebuilt when the loop changes.

    Its connections belong to the loop that opened them, as `_sandboxd_http` in
    `sandbox_workspace` explains; a dev server's first load is hundreds of
    module requests, which a client per request would each pay a connect for.
    """
    global _relay_client, _relay_loop
    loop = asyncio.get_running_loop()
    if _relay_client is None or _relay_client.is_closed or _relay_loop is not loop:
        _relay_client = httpx.AsyncClient(
            timeout=_RELAY_TIMEOUT,
            limits=_RELAY_LIMITS,
            follow_redirects=False,
            # Shared by every preview, so it must keep no cookie: httpx stores a
            # response's cookies in the client and sends them on the next request,
            # whichever preview or organization that is for.
            cookies=CookieJar(policy=DefaultCookiePolicy(allowed_domains=[])),
        )
        _relay_loop = loop
    return _relay_client


async def close_relay_client() -> None:
    """Close the shared relay client at shutdown, like `close_sandboxd_client`.

    A client whose loop has already gone has nothing left to release, and
    `aclose` says so by raising; dropping the reference is the close then.
    """
    global _relay_client, _relay_loop
    if _relay_client is not None and not _relay_client.is_closed:
        try:
            await _relay_client.aclose()
        except RuntimeError:
            logger.debug("preview relay client outlived its event loop; dropping it unclosed")
    _relay_client = None
    _relay_loop = None


def _sessions_url(connection: ResolvedConnection, session_id: str) -> str:
    base = (connection.row.base_url or "").rstrip("/")
    return f"{base}/sessions/{quote(session_id, safe='')}/previews"


def _detail(response: httpx.Response) -> str | None:
    try:
        body = response.json()
    except ValueError:
        return None
    detail = body.get("detail") if isinstance(body, dict) else None
    return detail if isinstance(detail, str) and detail else None


async def _call(
    connection: ResolvedConnection, method: str, url: str, *, json: dict[str, int] | None = None
) -> httpx.Response:
    try:
        async with httpx.AsyncClient(timeout=_CONTROL_TIMEOUT) as client:
            response = await client.request(
                method, url, json=json, headers={"X-Sandbox-Token": connection.token}
            )
    except httpx.HTTPError as exc:
        raise ExternalServiceError(
            message="The sandbox service did not answer.",
            details={"connection_id": str(connection.row.id)},
        ) from exc
    if response.status_code == 401:
        raise BadRequestError(
            message="The sandbox service refused this connection's credential.",
            details={"connection_id": str(connection.row.id)},
        )
    return response


def _parsed(response: httpx.Response, connection: ResolvedConnection) -> RemotePreview:
    try:
        return RemotePreview.model_validate(response.json())
    except (ValueError, ValidationError) as exc:
        raise ExternalServiceError(
            message="The sandbox service answered a preview it could not describe.",
            details={"connection_id": str(connection.row.id)},
        ) from exc


async def capabilities(
    connection: ResolvedConnection, *, session_id: str
) -> RemoteCapabilities | None:
    """The ports sandboxd previews for this session; `None` when it does not say.

    Read before registering, so a port it would refuse is reported with the ports
    it takes, and the preview already open is left as it is.

    Raises:
        ExternalServiceError: It did not answer.
    """
    response = await _call(
        connection, "GET", f"{_sessions_url(connection, session_id)}/capabilities"
    )
    if response.status_code != 200:
        return None
    try:
        return RemoteCapabilities.model_validate(response.json())
    except ValueError, ValidationError:
        return None


async def register(connection: ResolvedConnection, *, session_id: str, port: int) -> RemotePreview:
    """Ask sandboxd to serve one port of this session's container.

    A registration the session already has is replaced, so one this deployment
    lost track of - a cancelled run, a close sandboxd never heard - cannot block
    the next.

    Raises:
        PreviewsUnsupportedError: The service has no preview routes (404, 405), or
            refuses this sandbox or port (400, 403, 409, 422) with its reason.
        ExternalServiceError: It did not answer, or answered something else.
    """
    response = await _call(
        connection, "POST", _sessions_url(connection, session_id), json={"port": port}
    )
    if response.status_code in (404, 405):
        raise PreviewsUnsupportedError(
            message=(
                "This sandbox service cannot show live previews yet. An operator "
                "needs a sandboxd release with preview support."
            ),
            details={"connection_id": str(connection.row.id)},
        )
    if response.status_code in (400, 403, 409, 422):
        raise PreviewsUnsupportedError(
            message=_detail(response) or "The sandbox service refused to preview this port.",
            details={"connection_id": str(connection.row.id), "port": port},
        )
    if response.status_code not in (200, 201):
        raise ExternalServiceError(
            message=f"The sandbox service answered {response.status_code} to a preview.",
            details={"connection_id": str(connection.row.id)},
        )
    return _parsed(response, connection)


async def inspect(
    connection: ResolvedConnection, *, session_id: str, remote_id: str
) -> RemotePreview | None:
    """The registration's state after sandboxd's bounded readiness probe; `None` once gone."""
    url = f"{_sessions_url(connection, session_id)}/{quote(remote_id, safe='')}"
    response = await _call(connection, "GET", url)
    if response.status_code == 404:
        return None
    if response.status_code != 200:
        raise ExternalServiceError(
            message=f"The sandbox service answered {response.status_code} about a preview.",
            details={"connection_id": str(connection.row.id)},
        )
    return _parsed(response, connection)


async def close(connection: ResolvedConnection, *, session_id: str, remote_id: str) -> None:
    """Revoke the registration and every relay open on it. Gone already is closed."""
    url = f"{_sessions_url(connection, session_id)}/{quote(remote_id, safe='')}"
    response = await _call(connection, "DELETE", url)
    if response.status_code not in (200, 202, 204, 404):
        raise ExternalServiceError(
            message=f"The sandbox service answered {response.status_code} closing a preview.",
            details={"connection_id": str(connection.row.id)},
        )
