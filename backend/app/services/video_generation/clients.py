"""One function per API shape, each turning one request into the bytes of a video.

Gemini answers in the call itself; BytePlus, xAI, Alibaba and Giky each take a
job, are polled until it settles, and hand back an address the clip is downloaded
from. Every address they hand back expires - within a day for most of them - so
the bytes are fetched here, before the call returns, and the platform keeps its
own copy (:mod:`app.agents.capabilities._generated`).

**Time is the binding's.** A job is polled until it settles or the deadline the
caller set passes. Past it, a job the provider can cancel is cancelled - BytePlus
and Giky cancel one still queued - and the call fails as timed out. xAI and Alibaba
document no cancel, so a job there may still finish and be billed; that is said
in the capability's documentation rather than hidden.

The key travels in a header and only there, and never to a download address: a
provider's storage URL is signed already, and a key sent there is a key handed
to a storage host. Of a provider's error only its code is logged
(`provider_error_code.py`); the body is neither logged nor put in the exception.
"""

import asyncio
import base64
import binascii
import logging
import re
import uuid
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass, field
from decimal import Decimal
from http.cookiejar import DefaultCookiePolicy
from typing import Any, Literal, NoReturn

import anyio
import httpx
import httpx2
import logfire

from app.core.pinned_http import PinnedAsyncClient
from app.core.sanitize import UrlRefusedError
from app.services.provider_error_code import error_code, safe_code
from app.services.video_generation.exceptions import VideoFailure, VideoProviderError

logger = logging.getLogger(__name__)

MAX_BYTES = 300 * 1024 * 1024
"""The largest clip downloaded. Thirty seconds of 4K is well under it; a body
past it is a provider answering with something that is not one clip."""

POLL_SECONDS = {
    "byteplus_tasks": 5.0,
    "xai_videos": 5.0,
    "dashscope_tasks": 15.0,
    "giky_tasks": 5.0,
    "gemini_files": 3.0,
    "download": 3.0,
}
"""How long to wait between polls, per API. Alibaba asks for no more than one
poll in fifteen seconds of a long job, Giky for at least five seconds between two;
the others take a status read every few."""

POLL_REQUEST_SECONDS = 30.0
"""The longest one status read, or one wait for a downloaded chunk, may take -
never past the job's own deadline."""

CANCEL_SECONDS = 5.0
"""The longest a best-effort cancel may take. It is sent once the deadline has
passed, so it is bounded on its own rather than by the client's default."""

GIKY_SUBMIT_SECONDS = 30.0
"""The least of the time limit a Giky task is submitted with, after its starting
image has been uploaded. No clip is made in less, so a task submitted with less
left would be abandoned and possibly billed."""


def _until(deadline: float) -> float:
    """A request's timeout: what is left of the job's deadline, never under a second.

    A submission bounded by the client's default could hold a call past a binding's
    time limit shorter than that default.
    """
    return max(deadline - asyncio.get_running_loop().time(), 1.0)


DOWNLOAD_GRACE_SECONDS = 120.0
"""How far past the job's deadline the download of a finished clip may run. A clip
done at the last moment is worth fetching; one trickling in for ever is not."""

MAX_REDIRECTS = 5

_POLICY_MARKERS = (
    "sensitivecontent",
    "policyviolation",
    "datainspection",
    "ipinfringement",
    "moderation",
    "content_rejected",
)
"""Fragments of a provider's error code that mean its content policy refused."""

_QUOTA_MARKERS = ("insufficient_balance", "key_quota_exhausted")
"""Fragments that mean the account's credit or the key's quota is spent. Giky
answers a spent key quota with 403, which by status alone reads as a key to
replace."""

_KEY_MARKERS = ("api_key_invalid", "invalid api key", "invalidapikey")
"""Fragments that mean the key was refused, whatever the status. Gemini answers a
bad key with 400 and `API_KEY_INVALID`, which by status alone reads as a request
the model should try again."""


@dataclass(frozen=True)
class FirstFrame:
    """An image the clip starts from."""

    data: bytes
    mime_type: str

    def data_uri(self) -> str:
        return f"data:{self.mime_type};base64,{base64.b64encode(self.data).decode()}"


@dataclass(frozen=True)
class VideoCall:
    """One clip's worth of request, already within the model's limits."""

    provider: str
    base_url: str
    # A dataclass repr ends up in log lines and traceback frames.
    api_key: str = field(repr=False)
    model: str
    prompt: str
    resolution: str
    aspect_ratio: str
    duration: int | None = None
    """Seconds, or `None` where the model decides its own length."""

    audio: bool | None = None
    """Whether the clip carries sound, or `None` where the model decides."""

    first_frame: FirstFrame | None = None
    reached: Callable[[JobStage], None] = field(default=lambda _stage: None, repr=False)
    """Told when the job is `sent` - the provider may have it, but no answer says
    what became of it: its creation request went unanswered, or a status read was
    refused after the provider took it - when it is `submitted`: the provider has
    it, so it may be billed whatever happens to this call - when it is `made`:
    finished and billed, with only the clip left to fetch - and when it is
    `withdrawn`: the provider confirmed cancelling it before any charge."""

    billed: Callable[[Decimal], None] = field(default=lambda _usd: None, repr=False)
    """Told what the provider's own ledger settled a finished job at, where it says
    so - before the clip is fetched, so the settlement stands if fetching fails.
    Never told leaves the settlement unknown - not free."""


@dataclass(frozen=True)
class Clip:
    """A finished video, and how long the provider says it is."""

    data: bytes
    seconds: float | None


JobStage = Literal["sent", "submitted", "made", "withdrawn"]
"""How far a job got: past the first two, a failed or cancelled call may still be
billed; past the third, it was; a withdrawn job was not."""

Client = Callable[[httpx.AsyncClient, VideoCall, float], Awaitable[Clip]]
"""A client takes the HTTP client, the call, and the deadline on the loop's clock."""


async def _pause(seconds: float) -> None:
    """The wait between polls - its own function so a test can make it instant."""
    await asyncio.sleep(seconds)


_TRANSIENT_STATUSES = frozenset({408, 429, 500, 502, 503, 504})
"""Answers that say nothing about the request, only about the moment."""

_TRANSIENT_ERRORS = (
    httpx.TimeoutException,
    httpx.ConnectError,
    httpx.ReadError,
    httpx.RemoteProtocolError,
    httpx.DecodingError,
)
"""Transport failures worth another try. A proxy refusing, or a scheme the client
cannot speak, is not one: retrying it only spends the deadline."""


def _failure_for(status: int, body: str) -> VideoFailure:
    """What kind of failure an answer was, the status first and the body second.

    A rate limit or an outage is that whatever its body says - a 500 that echoes
    "invalid api key" back must not tell the operator to rotate a working key - so
    the reason markers are read only on a 4xx, and the key marker only on a 400,
    which is how Gemini answers a bad key.
    """
    lowered = body.lower()
    if status in (402, 429):
        # 402 is prepaid credit spent - Gemini's `payment_required` - which is the
        # account's quota, not anything wrong with the request.
        return VideoFailure.RATE_LIMITED
    if status == 408 or status >= 500:
        return VideoFailure.UNAVAILABLE
    if status >= 400 and any(marker in lowered for marker in _QUOTA_MARKERS):
        return VideoFailure.RATE_LIMITED
    if status in (401, 403) or (status == 400 and any(m in lowered for m in _KEY_MARKERS)):
        return VideoFailure.CREDENTIALS
    if status >= 400:
        if any(marker in lowered for marker in _POLICY_MARKERS):
            return VideoFailure.POLICY
        return VideoFailure.REJECTED
    return VideoFailure.UNAVAILABLE


def _raise_for(call: VideoCall, response: httpx.Response) -> None:
    """Refuse a non-2xx answer, logging only the provider's error code."""
    if response.is_success:
        return
    # Read as UTF-8, as JSON is written, rather than by the charset the answer
    # names: a charset that cannot decode it, or is no text codec at all, would
    # fail here, before a job the provider may hold is accounted for.
    body = response.content.decode("utf-8", errors="replace")
    logger.warning(
        "Video request to %s for model %s failed (%s): %s",
        call.provider,
        call.model,
        response.status_code,
        error_code(body) or "no error code",
    )
    raise VideoProviderError(
        _failure_for(response.status_code, body),
        provider=call.provider,
        status=response.status_code,
    )


def _dict(call: VideoCall, value: object) -> dict[str, Any]:
    """A nested object of a provider's answer, or a refusal where it is not one."""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise _unusable(call)
    return value


_NOT_SENT = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout, httpx.ProxyError)
"""Transport failures that happen before a request leaves, so no job can exist - a
proxy refusing the tunnel included."""

_PATH_SEGMENT = r"[A-Za-z0-9][A-Za-z0-9._~-]{0,255}"
"""What an id a provider hands back may hold, since it becomes part of a later
URL that carries the key: a `/`, `?`, `#` or dot-segment would point that request
elsewhere on the host, a lone surrogate cannot be encoded at all, and an address
past httpx's 64 KiB cannot be built."""


async def _create(
    call: VideoCall,
    request: Awaitable[httpx.Response],
    job_id: Callable[[dict[str, Any]], object],
    *,
    uncertain: Collection[int] = (),
) -> str:
    """Send a job's creation request and read the id of the job it made.

    A request lost after it may have left - a read timeout, a dropped connection,
    the run cancelled mid-flight - or an accepted one whose answer names no job,
    or one no URL can carry, is reported `sent`: the provider may have the job and
    bill it, and nothing here can follow it, so a retry could be a second bill. So is a refusal whose status
    is in `uncertain`: one the provider documents as leaving the submission
    undecided.

    Raises:
        VideoProviderError: When the provider refused the request or its answer
            names no job.
    """
    try:
        response = await request
    except _NOT_SENT:
        raise
    except httpx.HTTPError, httpx.InvalidURL, UnicodeError, asyncio.CancelledError:
        call.reached("sent")
        raise
    if response.status_code in uncertain:
        call.reached("sent")
    _raise_for(call, response)
    try:
        found = job_id(_json(call, response))
    except VideoProviderError:
        call.reached("sent")
        raise
    if not isinstance(found, str) or not re.fullmatch(_PATH_SEGMENT, found):
        call.reached("sent")
        raise _unusable(call)
    call.reached("submitted")
    return found


def _dicts(call: VideoCall, value: object) -> list[dict[str, Any]]:
    """A nested list of objects, keeping the objects; a refusal where it is no list."""
    if value is None:
        return []
    if not isinstance(value, list):
        raise _unusable(call)
    return [item for item in value if isinstance(item, dict)]


def _storage_url(call: VideoCall, value: object) -> httpx.URL:
    """A clip's address, which must be https: it came from a provider's answer."""
    if not isinstance(value, str) or not value:
        raise _unusable(call)
    try:
        url = httpx.URL(value)
        # Read here, not after: an IDNA host such as `xn--` parses and only fails
        # once decoded.
        usable = url.scheme == "https" and bool(url.host)
    # A lone surrogate, which JSON can carry, fails to encode rather than to parse.
    except httpx.InvalidURL, UnicodeError:
        raise _unusable(call) from None
    if not usable:
        raise _unusable(call)
    return url


def _job_failure(call: VideoCall, code: object) -> VideoProviderError:
    """A job the provider marked failed, by the error code it gave."""
    logger.warning(
        "Video job at %s for model %s failed: %s",
        call.provider,
        call.model,
        safe_code(code) or "no error code",
    )
    lowered = str(code or "").lower()
    if any(marker in lowered for marker in _POLICY_MARKERS):
        return VideoProviderError(VideoFailure.POLICY, provider=call.provider)
    if any(marker in lowered for marker in _QUOTA_MARKERS):
        return VideoProviderError(VideoFailure.RATE_LIMITED, provider=call.provider)
    if lowered in {"permission_denied", "invalidapikey"}:
        return VideoProviderError(VideoFailure.CREDENTIALS, provider=call.provider)
    if lowered in {"service_unavailable", "internal_error", ""}:
        return VideoProviderError(VideoFailure.UNAVAILABLE, provider=call.provider)
    return VideoProviderError(VideoFailure.REJECTED, provider=call.provider)


def _unusable(call: VideoCall) -> VideoProviderError:
    logger.warning("Video answer from %s for model %s had no video", call.provider, call.model)
    return VideoProviderError(VideoFailure.UNAVAILABLE, provider=call.provider)


async def _download(
    client: httpx.AsyncClient | PinnedAsyncClient,
    call: VideoCall,
    url: httpx.URL,
    deadline: float,
    headers: dict[str, str] | None = None,
) -> bytes:
    """Fetch the finished clip, refusing a body past :data:`MAX_BYTES`.

    Redirects are followed here rather than by httpx, which strips only an
    `Authorization` header on the way to another host: Gemini's key travels as
    `x-goog-api-key`. The key stays while a hop keeps the first address's scheme,
    host and port, and is dropped for good at the first one that does not; every
    hop must be https. A transient failure is tried again, since the clip is
    finished and billed, until a grace period after the job's own deadline.

    The fetch is kept out of tracing: a provider's clip address is signed, and a
    span recording it would let anybody with the traces download the clip while
    the signature lasts.
    """
    origin = (url.scheme, url.host, url.port)
    sent = headers or {}
    loop = asyncio.get_running_loop()
    ends = deadline + DOWNLOAD_GRACE_SECONDS
    redirects = 0
    with logfire.suppress_instrumentation():
        while True:
            if loop.time() > ends:
                raise VideoProviderError(VideoFailure.TIMED_OUT, provider=call.provider)
            try:
                async with client.stream(
                    "GET",
                    str(url),
                    headers=sent,
                    timeout=max(min(POLL_REQUEST_SECONDS, ends - loop.time()), 1.0),
                ) as response:
                    if response.has_redirect_location:
                        redirects += 1
                        if redirects > MAX_REDIRECTS:
                            logger.warning(
                                "Video download from %s redirected too often", call.provider
                            )
                            raise VideoProviderError(
                                VideoFailure.UNAVAILABLE, provider=call.provider
                            )
                        url = _storage_url(call, str(url.join(response.headers["location"])))
                        if (url.scheme, url.host, url.port) != origin:
                            sent = {}
                        continue
                    if response.status_code in _TRANSIENT_STATUSES:
                        logger.warning(
                            "Video download from %s answered %s; trying again",
                            call.provider,
                            response.status_code,
                        )
                    elif not response.is_success:
                        # A signed address that expired or is refused says nothing
                        # about the key: the storage host never saw it.
                        logger.warning(
                            "Video download from %s failed (%s)",
                            call.provider,
                            response.status_code,
                        )
                        raise VideoProviderError(
                            VideoFailure.UNAVAILABLE,
                            provider=call.provider,
                            status=response.status_code,
                        )
                    else:
                        data = bytearray()
                        async for chunk in response.aiter_bytes():
                            data.extend(chunk)
                            if len(data) > MAX_BYTES:
                                raise _unusable(call)
                            if loop.time() > ends:
                                raise VideoProviderError(
                                    VideoFailure.TIMED_OUT, provider=call.provider
                                )
                        if not data:
                            # A storage host answering 200 with nothing - a CDN
                            # still publishing the object - is no clip.
                            raise _unusable(call)
                        return bytes(data)
            except (
                *_TRANSIENT_ERRORS,
                httpx2.TimeoutException,
                httpx2.ConnectError,
                httpx2.ReadError,
                httpx2.RemoteProtocolError,
                httpx2.DecodingError,
            ):
                logger.warning(
                    "Video download from %s failed in transit; trying again", call.provider
                )
            # httpx builds a redirect's address while it answers, so one that
            # cannot be decoded, such as `xn--`, or that grows past its length
            # limit once resolved, fails here rather than below.
            except (
                UnicodeError,
                httpx.InvalidURL,
                httpx2.InvalidURL,
                httpx2.HTTPError,
                UrlRefusedError,
            ):
                raise _unusable(call) from None
            remaining = ends - loop.time()
            if remaining <= 0:
                raise VideoProviderError(VideoFailure.TIMED_OUT, provider=call.provider)
            await _pause(min(POLL_SECONDS["download"], remaining))


async def _poll(
    client: httpx.AsyncClient,
    call: VideoCall,
    deadline: float,
    *,
    url: str,
    headers: dict[str, str],
    every: float,
    settled: Callable[[dict[str, Any]], bool],
    cancel: Callable[[], Awaitable[None]] | None = None,
) -> dict[str, Any]:
    """Read a job's status until it settles, or cancel it once the deadline passes -
    or once the call itself is cancelled, which leaves a queued job billing for
    nobody.

    A read that fails for the moment - a transient transport error, a 408, 429 or
    5xx gateway status, or a 2xx that is not JSON - says nothing about the job,
    which is still running and billed: it is read again until the deadline rather
    than abandoned, which would tell the model to start a second, billed job. Any
    other refusal ends the poll at once.
    """
    try:
        return await _read_until_settled(
            client,
            call,
            deadline,
            url=url,
            headers=headers,
            every=every,
            settled=settled,
            cancel=cancel,
        )
    except asyncio.CancelledError:
        if cancel is not None:
            # Shielded, or the cancellation that brought us here cancels it too.
            with anyio.CancelScope(shield=True):
                await cancel()
        raise


async def _read_until_settled(
    client: httpx.AsyncClient,
    call: VideoCall,
    deadline: float,
    *,
    url: str,
    headers: dict[str, str],
    every: float,
    settled: Callable[[dict[str, Any]], bool],
    cancel: Callable[[], Awaitable[None]] | None,
) -> dict[str, Any]:
    loop = asyncio.get_running_loop()

    async def give_up(cause: str) -> NoReturn:
        logger.warning("Video job at %s ran past its deadline (%s)", call.provider, cause)
        if cancel is not None:
            await cancel()
        raise VideoProviderError(VideoFailure.TIMED_OUT, provider=call.provider)

    if cancel is not None and loop.time() >= deadline:
        # Accepted only after the deadline: a status read first would give the
        # provider time to claim a task the cancel could still withdraw. Without a
        # cancel the read is still owed - Gemini's clip is already made and billed.
        await give_up("accepted after it")
    while True:
        remaining = deadline - loop.time()
        try:
            response = await client.get(
                url, headers=headers, timeout=max(min(POLL_REQUEST_SECONDS, remaining), 1.0)
            )
        except _TRANSIENT_ERRORS as failed:
            cause = type(failed).__name__
            logger.warning("Status read at %s failed (%s); reading again", call.provider, cause)
        except httpx.HTTPError, httpx.InvalidURL, UnicodeError:
            _lost(call)
            raise
        else:
            if response.status_code in _TRANSIENT_STATUSES:
                cause = str(response.status_code)
                logger.warning("Status read at %s answered %s; reading again", call.provider, cause)
            else:
                try:
                    _raise_for(call, response)
                except VideoProviderError:
                    _lost(call)
                    raise
                try:
                    payload = response.json()
                # Nested past the parser's recursion limit is as unreadable.
                except ValueError, RecursionError:
                    cause = "not JSON"
                    logger.warning("Status read at %s was not JSON; reading again", call.provider)
                else:
                    if not isinstance(payload, dict):
                        _lost(call)
                        raise _unusable(call)
                    if settled(payload):
                        return payload
                    cause = "still running"
        remaining = deadline - loop.time()
        if remaining <= 0:
            await give_up(cause)
        # A pause that runs to the deadline is still followed by a read: a job
        # that finished during it is collected, not cancelled - for BytePlus a
        # cancel would delete a paid clip's record.
        await _pause(min(every, remaining))


def _lost(call: VideoCall) -> None:
    """The provider took the job and this call lost track of it.

    A refused status read - a rotated key, a restriction that hides the task, a
    task gone from the API - or one that failed in a way not worth retrying, such
    as a proxy refusing, or an answer about the job this call cannot read, says
    nothing about the job itself, which may still be made and billed. Reported as `sent`, so the caller books it and answers rather
    than starting a second, billed job.
    """
    call.reached("sent")


def _status(call: VideoCall, value: object) -> str:
    """A settled job's status, which must be a string.

    A missing or malformed one says nothing about the job, which may still be made
    and billed, so it is lost rather than failed.
    """
    if not isinstance(value, str):
        _lost(call)
        raise _unusable(call)
    return value


def _json(call: VideoCall, response: httpx.Response) -> dict[str, Any]:
    try:
        payload = response.json()
    # Nested past the parser's recursion limit is as unreadable.
    except ValueError, RecursionError:
        raise _unusable(call) from None
    if not isinstance(payload, dict):
        raise _unusable(call)
    return payload


async def gemini_interactions(client: httpx.AsyncClient, call: VideoCall, deadline: float) -> Clip:
    """`POST /interactions` with a video response, delivered as a Files API file.

    Asked for by address rather than inline because a clip over 4 MB must be: the
    file is polled until it is ready, then downloaded with the key, which the
    Files API - unlike a storage host - needs. Omni decides the length itself, so
    none is sent; its sound is always on.

    Delivery by address requires a stored interaction - `store: false` with it is
    refused with a 400 - so Google is asked to keep the request, which
    `docs/data-protection.md` states.
    """
    headers = {"x-goog-api-key": call.api_key}
    prompt: object = call.prompt
    if call.first_frame is not None:
        prompt = [
            {
                "type": "image",
                "data": base64.b64encode(call.first_frame.data).decode(),
                "mime_type": call.first_frame.mime_type,
            },
            # Untagged, the model decides how to use the image and may treat it as
            # a reference; the tag binds it to the opening frame the tool promises.
            {"type": "text", "text": f"<FIRST_FRAME> {call.prompt}"},
        ]
    # The job runs inside this request, so it may be billed once it is sent.
    call.reached("submitted")
    response = await client.post(
        f"{call.base_url}/interactions",
        headers=headers,
        json={
            "model": call.model,
            "input": prompt,
            "response_format": {
                "type": "video",
                "aspect_ratio": call.aspect_ratio,
                "resolution": call.resolution,
                "delivery": "uri",
            },
            "background": False,
            "store": True,
            "stream": False,
        },
        timeout=_until(deadline),
    )
    _raise_for(call, response)
    video = next(
        (
            content
            for step in _dicts(call, _json(call, response).get("steps"))
            if step.get("type") == "model_output"
            for content in _dicts(call, step.get("content"))
            if content.get("type") == "video"
        ),
        None,
    )
    if video is None:
        raise _unusable(call)
    call.reached("made")
    if isinstance(video.get("data"), str):
        # Bounded before it is decoded, as a download is while it streams.
        if len(video["data"]) * 3 // 4 > MAX_BYTES:
            raise _unusable(call)
        try:
            return Clip(data=base64.b64decode(video["data"], validate=True), seconds=None)
        except binascii.Error:
            raise _unusable(call) from None
    # The first `/files/` segment names the file, up to `:download` or a query; a
    # later one is never searched for in its place.
    found = re.search(r"/files/([^/]*)", str(video.get("uri") or ""))
    name = re.split(r"[:?]", found.group(1), maxsplit=1)[0] if found else ""
    if not re.fullmatch(_PATH_SEGMENT, name):
        raise _unusable(call)
    file_url = f"{call.base_url}/files/{name}"
    ready = await _poll(
        client,
        call,
        deadline,
        url=file_url,
        headers=headers,
        every=POLL_SECONDS["gemini_files"],
        settled=lambda file: file.get("state") in ("ACTIVE", "FAILED"),
    )
    if ready.get("state") == "FAILED":
        raise _job_failure(call, "")
    return Clip(
        data=await _download(
            client, call, _storage_url(call, f"{file_url}:download?alt=media"), deadline, headers
        ),
        seconds=None,
    )


async def byteplus_tasks(client: httpx.AsyncClient, call: VideoCall, deadline: float) -> Clip:
    """`POST /contents/generations/tasks`, polled, then the clip downloaded.

    Parameters go as JSON fields - the strict form BytePlus recommends - never as
    `--flags` in the prompt. Seedance 2.5 starts from an image only at its
    `adaptive` ratio, which follows the image's own shape.
    """
    headers = {"Authorization": f"Bearer {call.api_key}"}
    content: list[dict[str, object]] = [{"type": "text", "text": call.prompt}]
    ratio = call.aspect_ratio
    if call.first_frame is not None:
        content.append(
            {
                "type": "image_url",
                "image_url": {"url": call.first_frame.data_uri()},
                "role": "first_frame",
            }
        )
        if "seedance-2-5" in call.model:
            ratio = "adaptive"
    body: dict[str, object] = {
        "model": call.model,
        "content": content,
        "resolution": call.resolution,
        "ratio": ratio,
        "watermark": False,
    }
    if call.duration is not None:
        body["duration"] = call.duration
    if call.audio is not None:
        body["generate_audio"] = call.audio
    task_id = await _create(
        call,
        client.post(
            f"{call.base_url}/contents/generations/tasks",
            headers=headers,
            json=body,
            timeout=_until(deadline),
        ),
        lambda answer: answer.get("id"),
    )
    task_url = f"{call.base_url}/contents/generations/tasks/{task_id}"

    async def cancel() -> None:
        # Only a queued task can be cancelled; on a running one this is refused,
        # and either way the timeout is what the caller hears about.
        try:
            await client.delete(task_url, headers=headers, timeout=CANCEL_SECONDS)
        except httpx.HTTPError, httpx.InvalidURL, UnicodeError:
            logger.info("Cancelling video task at %s failed", call.provider, exc_info=True)

    task = await _poll(
        client,
        call,
        deadline,
        url=task_url,
        headers=headers,
        every=POLL_SECONDS["byteplus_tasks"],
        settled=lambda job: job.get("status") not in ("queued", "running"),
        cancel=cancel,
    )
    if _status(call, task.get("status")) != "succeeded":
        error = task.get("error")
        raise _job_failure(call, error.get("code") if isinstance(error, dict) else "")
    call.reached("made")
    url = _storage_url(call, _dict(call, task.get("content")).get("video_url"))
    duration = task.get("duration")
    return Clip(
        data=await _download(client, call, url, deadline),
        seconds=_seconds(duration),
    )


def _seconds(value: object) -> float | None:
    """A clip's length as the provider states it, or None where it states none usable."""
    if not isinstance(value, int | float):
        return None
    try:
        return float(value)
    except OverflowError:
        # JSON holds integers of any size, and one past a float's range would
        # fail the call after the clip was made and paid for.
        return None


async def xai_videos(client: httpx.AsyncClient, call: VideoCall, deadline: float) -> Clip:
    """`POST /videos/generations`, polled at `GET /videos/{request_id}`.

    xAI ignores an aspect ratio when it starts from an image - the image sets the
    shape - so none is sent then. Its clips carry sound unless `generate_audio` is
    false, and a finished job whose `respect_moderation` is false was withheld by
    its moderation: the address it may still carry is not to be used.
    """
    headers = {"Authorization": f"Bearer {call.api_key}"}
    body: dict[str, object] = {
        "model": call.model,
        "prompt": call.prompt,
        "resolution": call.resolution,
    }
    if call.duration is not None:
        body["duration"] = call.duration
    if call.audio is not None:
        body["generate_audio"] = call.audio
    if call.first_frame is not None:
        body["image"] = {"url": call.first_frame.data_uri()}
    else:
        body["aspect_ratio"] = call.aspect_ratio
    request_id = await _create(
        call,
        client.post(
            f"{call.base_url}/videos/generations",
            headers=headers,
            json=body,
            timeout=_until(deadline),
        ),
        lambda answer: answer.get("request_id"),
    )
    job = await _poll(
        client,
        call,
        deadline,
        url=f"{call.base_url}/videos/{request_id}",
        headers=headers,
        every=POLL_SECONDS["xai_videos"],
        settled=lambda job: job.get("status") != "pending",
    )
    if _status(call, job.get("status")) != "done":
        error = job.get("error")
        raise _job_failure(call, error.get("code") if isinstance(error, dict) else "")
    video = job.get("video")
    if not isinstance(video, dict):
        # Done, so possibly billed: an answer about it that cannot be read loses
        # track of the job rather than reading as one that made nothing.
        _lost(call)
        raise _unusable(call)
    if video.get("respect_moderation") is False or ("url" in video and not video["url"]):
        # Withheld by xAI's own moderation, which its documentation says to check
        # before using the address - and which an empty address also means. An
        # answer with no address field at all is malformed, not moderated.
        raise VideoProviderError(VideoFailure.POLICY, provider=call.provider)
    call.reached("made")
    url = _storage_url(call, video.get("url"))
    duration = video.get("duration")
    return Clip(
        data=await _download(client, call, url, deadline),
        seconds=_seconds(duration),
    )


async def dashscope_tasks(client: httpx.AsyncClient, call: VideoCall, deadline: float) -> Clip:
    """DashScope's asynchronous video synthesis, polled at `GET /tasks/{task_id}`.

    The resolution is upper case on this API (`720P`), and a first frame is one
    entry in `input.media`, which a text-only request leaves out.
    """
    headers = {"Authorization": f"Bearer {call.api_key}"}
    request_input: dict[str, object] = {"prompt": call.prompt}
    if call.first_frame is not None:
        request_input["media"] = [{"type": "first_frame", "url": call.first_frame.data_uri()}]
    parameters: dict[str, object] = {
        "resolution": call.resolution.upper(),
        "ratio": call.aspect_ratio,
        "watermark": False,
    }
    if call.duration is not None:
        parameters["duration"] = call.duration
    if call.audio is not None:
        parameters["audio"] = call.audio
    task_id = await _create(
        call,
        client.post(
            f"{call.base_url}/services/aigc/video-generation/video-synthesis",
            headers={**headers, "X-DashScope-Async": "enable"},
            json={"model": call.model, "input": request_input, "parameters": parameters},
            timeout=_until(deadline),
        ),
        lambda answer: _dict(call, answer.get("output")).get("task_id"),
    )
    task = await _poll(
        client,
        call,
        deadline,
        url=f"{call.base_url}/tasks/{task_id}",
        headers=headers,
        every=POLL_SECONDS["dashscope_tasks"],
        # An `output` that is no object settles the poll, to be read below.
        settled=lambda job: (
            not isinstance(job.get("output"), dict)
            or job["output"].get("task_status") not in ("PENDING", "RUNNING")
        ),
    )
    output = task.get("output")
    if not isinstance(output, dict):
        _lost(call)
        raise _unusable(call)
    if _status(call, output.get("task_status")) != "SUCCEEDED":
        raise _job_failure(call, output.get("code"))
    call.reached("made")
    url = _storage_url(call, output.get("video_url"))
    seconds = _dict(call, task.get("usage")).get("output_video_duration")
    return Clip(
        data=await _download(client, call, url, deadline),
        seconds=_seconds(seconds),
    )


_GIKY_SETTLED = ("succeeded", "failed")
"""The Giky task statuses that settle a task; every other one is polled again.
`needs_review` is a task under reconciliation whose outcome - made, failed,
refunded - is still open, and a status this client does not know says no more: it
is held like a running one rather than read as a failure, which would invite a
second, billed job. A tuple, so a status that is no string is compared rather than
hashed."""

_GIKY_UNCERTAIN = range(500, 600)
"""Answers to a Giky submission after which the task may exist: its contract says
a 503 leaves the submission uncertain, and any other 5xx, a gateway's included,
says no more."""


def _giky_cancelled(response: httpx.Response, task_id: str) -> bool:
    """Whether a cancel's answer is Giky's receipt for this task.

    Anything else - an intermediary's 200, a receipt for another task, one that
    cannot be read - leaves the task possibly running, and so booked.
    """
    try:
        receipt = response.json()
    except ValueError, RecursionError:
        return False
    return (
        isinstance(receipt, dict)
        and receipt.get("id") == task_id
        and receipt.get("status") == "failed"
        and receipt.get("error_code") == "cancelled_before_submit"
    )


_BILLED = re.compile(r"[0-9]+\.[0-9]{6}")


def _billed_usd(value: object) -> Decimal | None:
    """A settlement in Giky's format - six decimal places, never negative - or `None`.

    Anything else is no settlement, so the clip keeps the price it was asked for.
    """
    if not isinstance(value, str) or _BILLED.fullmatch(value) is None:
        return None
    return Decimal(value)


async def _giky_upload(
    client: httpx.AsyncClient,
    call: VideoCall,
    frame: FirstFrame,
    headers: dict[str, str],
    deadline: float,
) -> str:
    """Upload a starting image to Giky's temporary storage and return its address.

    A task takes an image only as an `https://` address, and its body is capped at
    128 KiB, so the image goes first to `POST /uploads`, as a multipart file rather
    than base64 that would grow it by a third. An upload is no generation and is
    not billed: one that fails ends the call before any task exists. The address
    is signed, so it is neither logged nor put in an exception.
    """
    subtype = frame.mime_type.removeprefix("image/")
    response = await client.post(
        f"{call.base_url}/uploads",
        headers=headers,
        files={"file": (f"first-frame.{subtype}", frame.data, frame.mime_type)},
        timeout=_until(deadline),
    )
    _raise_for(call, response)
    return str(_storage_url(call, _json(call, response).get("url")))


_UUID = r"[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}"
"""A UUID as written, which `uuid.UUID` is too lenient to check: it also takes
braces, a URN prefix and the underscores `int` allows between digits."""


def _giky_task_id(call: VideoCall, value: object) -> object:
    """The task's id, which must be a UUID: it becomes part of the next URL.

    Kept as Giky wrote it rather than rewritten in canonical form, which a path
    matched case-sensitively would not find.
    """
    if not isinstance(value, str) or not re.fullmatch(_UUID, value):
        raise _unusable(call)
    return value


async def giky_tasks(client: httpx.AsyncClient, call: VideoCall, deadline: float) -> Clip:
    """`POST /tasks` with an `Idempotency-Key`, polled at `GET /tasks/{id}`.

    A clip with a first frame is the `image-to-video` operation, its image uploaded
    first (:func:`_giky_upload`) and named in `image_urls`; one without is
    `text-to-video`. Giky checks `input` against its catalog's schema for the
    operation and refuses a field it does not list, so only what the model takes is
    sent. The key is made here, once, before the one creation request, and is never
    reused: there is no resubmission in this call, so it only marks the operation as
    one on Giky's side. A 202 is acceptance, not completion.

    Only `succeeded` delivers, and only then are `outputs` read; `failed` is
    refused by its `error_code`, and every other status - `needs_review` included
    - is polled until the deadline. Past it, a task still queued and not yet
    claimed is cancelled, and Giky's confirmation reported as `withdrawn`; one
    already submitted may still be made and billed.

    `billed_usd`, where the settlement is in, is told to `call.billed`; it is null
    until then, which leaves the bill unknown. `duration_ms` is how long the task
    took, not how long the clip runs, so it is not read.
    """
    headers = {"Authorization": f"Bearer {call.api_key}"}
    task_input: dict[str, object] = {
        "prompt": call.prompt,
        "resolution": call.resolution,
        "aspect_ratio": call.aspect_ratio,
    }
    if call.duration is not None:
        task_input["duration_seconds"] = call.duration
    if call.audio is not None:
        task_input["generate_audio"] = call.audio
    operation = "text-to-video"
    if call.first_frame is not None:
        operation = "image-to-video"
        task_input["image_urls"] = [
            await _giky_upload(client, call, call.first_frame, headers, deadline)
        ]
        # A slow upload can use up the time limit. A task submitted with too
        # little of it left cannot be finished in time, and once claimed it is
        # billed for a call that has already given up.
        if deadline - asyncio.get_running_loop().time() < GIKY_SUBMIT_SECONDS:
            logger.warning(
                "Video job at %s for model %s left too little time after its upload",
                call.provider,
                call.model,
            )
            raise VideoProviderError(VideoFailure.TIMED_OUT, provider=call.provider)
    task_id = await _create(
        call,
        client.post(
            f"{call.base_url}/tasks",
            headers={**headers, "Idempotency-Key": f"agenticos-{uuid.uuid4().hex}"},
            json={"model": call.model, "operation": operation, "input": task_input},
            timeout=_until(deadline),
        ),
        lambda answer: _giky_task_id(call, answer.get("id")),
        uncertain=_GIKY_UNCERTAIN,
    )
    task_url = f"{call.base_url}/tasks/{task_id}"

    async def cancel() -> None:
        # Only a task not yet claimed can be cancelled, and a 200 carrying the
        # task's own cancel receipt says it was, with no financial operation;
        # any other is refused with a 409. Either way the timeout is what the
        # caller hears about.
        try:
            response = await client.post(
                f"{task_url}/cancel", headers=headers, json={}, timeout=CANCEL_SECONDS
            )
        except httpx.HTTPError, httpx.InvalidURL, UnicodeError:
            logger.info("Cancelling video task at %s failed", call.provider, exc_info=True)
        else:
            if response.status_code == 200 and _giky_cancelled(response, task_id):
                call.reached("withdrawn")

    task = await _poll(
        client,
        call,
        deadline,
        url=task_url,
        headers=headers,
        every=POLL_SECONDS["giky_tasks"],
        settled=lambda job: job.get("status") in _GIKY_SETTLED,
        cancel=cancel,
    )
    if task.get("status") != "succeeded":
        raise _job_failure(call, task.get("error_code"))
    billed = _billed_usd(task.get("billed_usd"))
    if billed is not None:
        call.billed(billed)
    call.reached("made")
    outputs = task.get("outputs")
    if not isinstance(outputs, list) or not outputs:
        raise _unusable(call)
    url = _storage_url(call, outputs[0])
    # Giky chooses the storage host. Validate and pin it and each redirect
    # independently of the fixed, authenticated task endpoint.
    async with PinnedAsyncClient(timeout=httpx2.Timeout(POLL_REQUEST_SECONDS)) as storage:
        storage.cookies.jar.set_policy(DefaultCookiePolicy(allowed_domains=[]))
        return Clip(data=await _download(storage, call, url, deadline), seconds=None)


CLIENTS: dict[str, Client] = {
    "gemini_interactions": gemini_interactions,
    "byteplus_tasks": byteplus_tasks,
    "xai_videos": xai_videos,
    "dashscope_tasks": dashscope_tasks,
    "giky_tasks": giky_tasks,
}
"""The client for each API shape the catalog may name."""
