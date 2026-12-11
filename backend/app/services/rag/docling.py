"""Docling Serve: the client a document parse and a connection's Test talk through.

Docling Serve is a self-hosted document converter the organization runs and names as
a `document_parser` service connection. Everything it says is untrusted text that may
carry content from a document, so nothing from a response body, the address or the key
is put into a message, a log line or an audit entry here: a failure is reported by its
kind alone.
"""

import base64
import binascii
import hashlib
import json
import logging
import mimetypes
import re
import tempfile
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Protocol, TypedDict
from uuid import UUID, uuid4

import anyio
import httpx

from app.core.config import settings
from app.services.rag._liteparse_pictures import place_refs
from app.services.rag._pictures import picture_token
from app.services.rag.config import DOCLING_PDF_FORMATS
from app.services.rag.documents import BaseDocumentParser, has_indexable_text
from app.services.rag.models import Document, DocumentImage, DocumentPage
from app.services.rag.parser_errors import (
    ANSWER_MAX_BYTES,
    BoundedAnswer,
    ParserRefused,
    ParserUnavailable,
    bounded_request,
    probe_get,
)

logger = logging.getLogger(__name__)

PROBE_TIMEOUT_SECONDS = 10.0
"""How long each of the Test's two calls may take."""

_SAFE_VERSION = re.compile(r"^[0-9A-Za-z.+_-]{1,64}$")

API_KEY_HEADER = "X-Api-Key"
"""The header Docling Serve reads its key from."""

PAGE_BREAK = "<!-- agenticos:page-break -->"
"""Asked of Docling as the markdown page separator, and split on to number pages."""

IMAGE_PLACEHOLDER = "<!-- image -->"
"""What Docling writes where a picture was, with `image_export_mode=placeholder`."""

DOCLING_MAX_WAIT_SECONDS = 3000
"""Docling's own deadline cap, so its refusal fires before the one-hour job timeout."""

POLL_WAIT_SECONDS = 10
POLL_TIMEOUT_SECONDS = 30.0
POLL_FLOOR_SECONDS = 2.0
"""Pause after a poll that came back at once: a server that ignores `wait` is not hammered."""
NAMED_PAGES_MAX = 10
"""Failed pages named in a refusal; a 1,000-page timeout lists one error per page."""
DOCLING_MAX_PICTURES = 500
"""The most pictures taken from one result."""
DOCLING_MAX_IMAGE_BYTES = 16 * 1024 * 1024
"""The most one picture may weigh once decoded."""
_SPOOL_BYTES = 8 * 1024 * 1024
"""A result smaller than this stays in memory; a larger one is spooled to a temporary file."""
TRANSFER_TIMEOUT_SECONDS = 120.0
"""How long one upload or one result download may take."""

_CATEGORY = re.compile(r"[a-z_]{1,32}")
_PROVIDER = {"provider": "docling"}


class DoclingRefused(ParserRefused):
    """Docling's definitive answer: this document will not parse. The queue does not retry."""

    message = "Docling refused the document"
    code = "DOCLING_REFUSED"


class DoclingUnavailable(ParserUnavailable):
    """Docling did not answer well: the queue retries and the next attempt resumes."""

    message = "Docling is unavailable"
    code = "DOCLING_UNAVAILABLE"


class DoclingTaskGone(Exception):
    """Docling no longer knows a stored task (it restarted or forgot it): submit again."""


@dataclass(frozen=True)
class DoclingTarget:
    """Where a Docling Serve is and the key it takes, resolved for one use."""

    connection_id: UUID | None  # None only for the create-time Test
    base_url: str  # no trailing slash
    api_key: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class DoclingProbe:
    """What a Test learned: whether the address is a Docling Serve that accepts the key."""

    outcome: Literal["ok", "key_refused", "key_required", "unreachable", "wrong_server"]
    version: str | None


async def probe(target: DoclingTarget, *, client: httpx.AsyncClient | None = None) -> DoclingProbe:
    """Check that `target` is a Docling Serve and that it accepts the key.

    `GET /version` answers without a key and names the server. A key is then proven
    with a status poll for a task id that cannot exist: an accepted key gets a 404, a
    refused or missing one a 401, and nothing is submitted or stored.
    """
    if client is not None:
        return await _probe(target, client)
    async with httpx.AsyncClient(timeout=PROBE_TIMEOUT_SECONDS, follow_redirects=False) as owned:
        return await _probe(target, owned)


async def _probe(target: DoclingTarget, client: httpx.AsyncClient) -> DoclingProbe:
    try:
        answer = await probe_get(
            client, f"{target.base_url}/version", headers={}, timeout=PROBE_TIMEOUT_SECONDS
        )
    except httpx.HTTPError, TimeoutError:
        return DoclingProbe("unreachable", None)
    if answer.status != 200:
        return DoclingProbe("unreachable", None)
    named = _version_of(answer.json())
    if named is None:
        return DoclingProbe("wrong_server", None)
    # Shown to the operator, so only a plain version string is passed on: the
    # server is untrusted and a body of its choosing must not be echoed.
    version = named if _SAFE_VERSION.fullmatch(named) else None

    headers = {API_KEY_HEADER: target.api_key} if target.api_key else {}
    try:
        poll = await probe_get(
            client,
            f"{target.base_url}/v1/status/poll/{uuid4()}",
            headers=headers,
            timeout=PROBE_TIMEOUT_SECONDS,
        )
    except httpx.HTTPError, TimeoutError:
        return DoclingProbe("unreachable", version)
    if poll.status == 404:
        return DoclingProbe("ok", version)
    if poll.status == 401:
        return DoclingProbe("key_refused" if target.api_key else "key_required", version)
    return DoclingProbe("unreachable", version)


def _version_of(body: object | None) -> str | None:
    """The `docling-serve` version a `/version` body names, or None if it names none."""
    if not isinstance(body, dict):
        return None
    version = body.get("docling-serve")
    return version if isinstance(version, str) else None


@dataclass(frozen=True)
class DoclingOptions:
    """What a collection asks Docling to do with a document."""

    do_ocr: bool
    force_ocr: bool
    ocr_languages: tuple[str, ...]
    ocr_preset: str
    table_mode: str
    max_pages: int
    timeout_seconds: float
    pictures: bool = False
    """Ask for the pictures inside the result, for a collection that describes them."""

    @property
    def wait_seconds(self) -> float:
        return min(self.timeout_seconds, DOCLING_MAX_WAIT_SECONDS)

    def form(self) -> list[tuple[str, str]]:
        """The form fields of a conversion; a name repeats where it takes a list."""
        return [
            ("to_formats", "md"),
            ("to_formats", "json"),
            *(
                [("image_export_mode", "embedded"), ("images_scale", "2")]
                if self.pictures
                else [("image_export_mode", "placeholder")]
            ),
            ("md_page_break_placeholder", PAGE_BREAK),
            ("do_ocr", _flag(self.do_ocr)),
            ("force_ocr", _flag(self.force_ocr)),
            ("ocr_preset", self.ocr_preset),
            *[("ocr_lang", language) for language in self.ocr_languages],
            ("do_table_structure", "true"),
            ("table_mode", self.table_mode),
            ("page_range", "1"),
            ("page_range", str(self.max_pages)),
            ("document_timeout", str(int(self.wait_seconds))),
        ]


def _flag(value: bool) -> str:
    return "true" if value else "false"


def _headers(target: DoclingTarget) -> dict[str, str]:
    return {API_KEY_HEADER: target.api_key} if target.api_key else {}


def _unavailable(event: str, message: str, status: int | None = None) -> DoclingUnavailable:
    logger.warning("docling_%s", event, extra={"status": status})
    return DoclingUnavailable(message, details=dict(_PROVIDER))


def _refused(
    event: str, message: str, status: int | None = None, *, keep_task: bool = False
) -> DoclingRefused:
    logger.warning("docling_%s", event, extra={"status": status})
    details: dict[str, object] = dict(_PROVIDER)
    if keep_task:
        details["keep_task"] = True
    return DoclingRefused(message, details=details)


def _key_refused(target: DoclingTarget) -> DoclingRefused:
    message = (
        "Docling refused the connection's key. Check it, or replace it on the connection."
        if target.api_key
        else "Docling needs a key and the connection has none. Add one to the connection."
    )
    return _refused("key_refused", message, 401)


async def _send(
    client: httpx.AsyncClient,
    method: str,
    target: DoclingTarget,
    path: str,
    *,
    timeout: float,
    files: dict[str, tuple[str, bytes, str]] | None = None,
    data: dict[str, list[str]] | None = None,
) -> BoundedAnswer:
    """One call, with transport failures and shared statuses turned into our errors.

    A 404 and a 422 are handed back: only the caller knows what they mean. The answer
    is read whole within `timeout` and at most `ANSWER_MAX_BYTES` of it (Codex on #3991);
    the result, which can be large, has `_read_result`.
    """
    try:
        answer = await bounded_request(
            client,
            method,
            f"{target.base_url}{path}",
            headers=_headers(target),
            max_bytes=ANSWER_MAX_BYTES,
            timeout=timeout,
            files=files,
            data=data,
        )
    except TimeoutError:
        raise _unavailable("timeout", "Docling did not answer in time.") from None
    except httpx.HTTPError as exc:
        raise _unavailable(type(exc).__name__.lower(), "Docling could not be reached.") from None
    _check_status(answer.status, target)
    if answer.body is None:
        raise _unavailable("too_large", "Docling's answer was too large to read.")
    return answer


def _check_status(status: int, target: DoclingTarget) -> None:
    """Turn the statuses every call shares into our errors; a 404 and a 422 are the caller's."""
    if status == 401:
        raise _key_refused(target)
    if status == 429 or status >= 500:
        raise _unavailable(
            "server_error", "Docling is busy or failing; it will be retried.", status
        )
    if status not in (404, 422) and status >= 400:
        raise _refused("client_error", f"Docling refused the request (HTTP {status}).", status)


def _json(answer: BoundedAnswer) -> dict[str, object]:
    body = answer.json()
    if not isinstance(body, dict):
        raise _unavailable("bad_body", "Docling answered with something unreadable.")
    return body


async def submit(
    client: httpx.AsyncClient, target: DoclingTarget, filepath: Path, options: DoclingOptions
) -> str:
    """Start converting `filepath` and return the task id Docling gave it."""
    form: dict[str, list[str]] = {}
    for name, value in options.form():
        form.setdefault(name, []).append(value)
    mime = mimetypes.guess_type(filepath.name)[0] or "application/octet-stream"
    response = await _send(
        client,
        "POST",
        target,
        "/v1/convert/file/async",
        timeout=TRANSFER_TIMEOUT_SECONDS,
        files={"files": (filepath.name, filepath.read_bytes(), mime)},
        data=form,
    )
    if response.status == 404:
        raise _refused(
            "no_endpoint", "Docling has no conversion endpoint at this connection's address.", 404
        )
    if response.status == 422:
        raise _refused("bad_option", f"Docling refused the option {_option_named(response)}.", 422)
    task_id = _json(response).get("task_id")
    if not isinstance(task_id, str) or not task_id:
        raise _unavailable("no_task", "Docling accepted the file but gave no task.")
    return task_id


def _option_named(answer: BoundedAnswer) -> str:
    """The field a 422 complains about; only its name, never the server's words."""
    body = answer.json()
    detail = body.get("detail") if isinstance(body, dict) else None
    first = detail[0] if isinstance(detail, list) and detail else None
    where = first.get("loc") if isinstance(first, dict) else None
    loc = where[-1] if isinstance(where, list) and where else None
    return loc if isinstance(loc, str) and re.fullmatch(r"[a-z_]{1,40}", loc) else "it was sent"


async def wait_until_done(
    client: httpx.AsyncClient,
    target: DoclingTarget,
    task_id: str,
    *,
    deadline: float,
    budget_seconds: float,
    resumable: bool = True,
) -> None:
    """Poll until the task finishes; `deadline` is a `time.monotonic()` instant."""
    while True:
        if time.monotonic() >= deadline:
            minutes = max(1, round(budget_seconds / 60))
            raise _refused(
                "deadline",
                f"Docling did not finish within {minutes} minutes; it may still be queued or running."
                + (
                    " Retry the document to collect it; a longer timeout starts a new conversion."
                    if resumable
                    else ""
                ),
                keep_task=True,
            )
        asked = time.monotonic()
        response = await _send(
            client,
            "GET",
            target,
            f"/v1/status/poll/{task_id}?wait={POLL_WAIT_SECONDS}",
            timeout=POLL_TIMEOUT_SECONDS,
        )
        if response.status == 404:
            raise DoclingTaskGone
        state = _json(response).get("task_status")
        if state == "success":
            return
        if state == "failure":
            raise _refused(
                "task_failed",
                "Docling stopped with an internal error; its server log has the cause. "
                "Check the OCR languages and preset.",
            )
        if state not in ("pending", "started"):
            raise _unavailable("bad_state", "Docling reported a task state it should not.")
        if time.monotonic() - asked < 1.0:
            await anyio.sleep(POLL_FLOOR_SECONDS)


@dataclass(frozen=True)
class DoclingPage:
    """One page of a converted document that has anything to index."""

    number: int
    markdown: str
    pictures: list[DocumentImage] = field(default_factory=list)
    """The pictures whose token the markdown holds, in the order they appear."""
    page_size: tuple[float, float] | None = None
    """In points; read only for a page that has pictures, to measure them against."""


_IMAGE_REF = re.compile(r"!\[([^\]]*)\]\((data:[^)\s]*)\)")
_DATA_URI_HEAD = re.compile(r"data:([\w.+/-]+);base64")


async def _read_result(
    client: httpx.AsyncClient, target: DoclingTarget, task_id: str
) -> dict[str, object]:
    """The finished task's JSON body, read in pieces and refused past `settings.DOCLING_MAX_RESULT_MB`.

    A result that carries pictures is large, so it is never held whole while it is
    still arriving: it goes to a spooled file, the length is checked as it comes and
    again against what the server announced, and it is parsed only once it is all
    there and within bounds.
    """
    try:
        async with client.stream(
            "GET",
            f"{target.base_url}/v1/result/{task_id}",
            headers=_headers(target),
            timeout=TRANSFER_TIMEOUT_SECONDS,
        ) as response:
            _check_status(response.status_code, target)
            if response.status_code == 404:
                raise DoclingTaskGone
            limit = settings.DOCLING_MAX_RESULT_MB * 1024 * 1024
            declared = response.headers.get("content-length", "")
            if declared.isdigit() and int(declared) > limit:
                raise _too_large()
            with tempfile.SpooledTemporaryFile(max_size=_SPOOL_BYTES) as spool:
                size = 0
                async for chunk in response.aiter_bytes():
                    size += len(chunk)
                    if size > limit:
                        raise _too_large()
                    spool.write(chunk)
                spool.seek(0)
                try:
                    body = json.load(spool)
                except ValueError:
                    body = None
    except httpx.HTTPError as exc:
        raise _unavailable(type(exc).__name__.lower(), "Docling could not be reached.") from None
    if not isinstance(body, dict):
        raise _unavailable("bad_body", "Docling answered with something unreadable.")
    return body


def _too_large() -> DoclingRefused:
    return _refused(
        "too_large",
        "Docling's result is larger than this deployment accepts "
        f"(DOCLING_MAX_RESULT_MB = {settings.DOCLING_MAX_RESULT_MB}). Turn image description "
        "off for this collection, or ask the operator to raise the setting.",
    )


@dataclass
class _Candidate:
    """A picture of the result that a markdown reference may name, not yet decoded."""

    payload: str
    mime: str
    bbox: tuple[float, float, float, float] | None
    page: int


def _candidates(json_content: object) -> dict[str, list[_Candidate]]:
    """The pictures that carry their image inline, by the data URI a reference repeats.

    Counted and sized here, before anything is decoded: a result with more pictures
    than `DOCLING_MAX_PICTURES`, or one that would decode past
    `DOCLING_MAX_IMAGE_BYTES`, is refused whole.
    """
    if not isinstance(json_content, dict):
        return {}
    sizes = _page_sizes(json_content)
    by_uri: dict[str, list[_Candidate]] = {}
    count = 0
    for item in _list(json_content.get("pictures")):
        image = item.get("image") if isinstance(item, dict) else None
        uri = image.get("uri") if isinstance(image, dict) else None
        if not isinstance(image, dict) or not isinstance(uri, str) or not uri.startswith("data:"):
            continue
        head, _, payload = uri.partition(",")
        named = _DATA_URI_HEAD.fullmatch(head)
        if named is None:
            continue
        count += 1
        if count > DOCLING_MAX_PICTURES:
            raise _refused(
                "too_many_pictures",
                "Docling found more pictures than this deployment describes.",
            )
        if len(payload.rstrip("=")) * 3 // 4 > DOCLING_MAX_IMAGE_BYTES:
            raise _refused(
                "picture_too_large",
                "A picture in Docling's result is larger than this deployment accepts.",
            )
        mime = image.get("mimetype")
        page, box = _placement(item, sizes)
        by_uri.setdefault(uri, []).append(
            _Candidate(payload, mime if isinstance(mime, str) else named.group(1), box, page)
        )
    return by_uri


def _number(value: object) -> float | None:
    """`value` as a float if it is a real number (a JSON boolean is not one)."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _placement(
    item: object, sizes: dict[int, tuple[float, float]]
) -> tuple[int, tuple[float, float, float, float] | None]:
    """The page a picture is on and its box from the page's top left, in points.

    A document with no pages of its own (Word, HTML, a sheet) gives no provenance:
    that is page 1 and no box.
    """
    provenance = _list(item.get("prov")) if isinstance(item, dict) else []
    first = provenance[0] if provenance and isinstance(provenance[0], dict) else {}
    page = _number(first.get("page_no"))
    number = int(page) if page is not None else 1
    box = first.get("bbox")
    if not isinstance(box, dict):
        return number, None
    left, top, right, bottom = (_number(box.get(name)) for name in ("l", "t", "r", "b"))
    if left is None or top is None or right is None or bottom is None:
        return number, None
    if box.get("coord_origin") == "BOTTOMLEFT":
        if number not in sizes:
            return number, None
        height = sizes[number][1]
        top, bottom = height - top, height - bottom
    return number, (min(left, right), min(top, bottom), max(left, right), max(top, bottom))


def _page_sizes(json_content: dict[str, object]) -> dict[int, tuple[float, float]]:
    """Each page's width and height in points, by page number."""
    pages = json_content.get("pages")
    sizes: dict[int, tuple[float, float]] = {}
    for key, page in pages.items() if isinstance(pages, dict) else []:
        size = page.get("size") if isinstance(page, dict) else None
        if not isinstance(size, dict):
            continue
        width, height = _number(size.get("width")), _number(size.get("height"))
        if key.isdigit() and width is not None and height is not None:
            sizes[int(key)] = (width, height)
    return sizes


def _with_tokens(markdown: str, json_content: object) -> tuple[str, dict[str, DocumentImage]]:
    """The markdown with every inline picture swapped for a token, and the pictures by token id.

    A reference repeats its picture's data URI exactly, so it is matched by that and
    not by position. A picture is decoded only when a reference names it; one the
    markdown does not show (a header logo on a furniture layer) is left out. A
    reference nothing matches, or whose data is not base64, keeps its alt text and
    never its data.
    """
    candidates = _candidates(json_content)
    taken: dict[str, DocumentImage] = {}

    def resolve(match: re.Match[str]) -> str | None:
        queue = candidates.get(match.group(2))
        if not queue:
            return None
        candidate = queue.pop(0)
        try:
            data = base64.b64decode(candidate.payload, validate=True)
        except binascii.Error, ValueError:
            return None
        image = DocumentImage(
            page_num=candidate.page,
            image_bytes=data,
            mime_type=candidate.mime,
            bbox=candidate.bbox,
        )
        taken[image.image_id] = image
        return picture_token(image.image_id)

    return place_refs(markdown, _IMAGE_REF, resolve), taken


async def fetch_pages(
    client: httpx.AsyncClient, target: DoclingTarget, task_id: str, *, pictures: bool = False
) -> list[DoclingPage]:
    """The pages that have anything to index.

    Args:
        client: The HTTP client.
        target: Where Docling is.
        task_id: The finished task.
        pictures: The result carries its pictures inline (it was asked for with
            `DoclingOptions.pictures`): each becomes a token in the markdown and a
            picture on its page.

    Raises:
        DoclingRefused: The conversion failed or was partial, the result is too large
            or holds too many or too large pictures, or no page has anything to index.
        DoclingUnavailable: The answer could not be read; the queue retries.
        DoclingTaskGone: Docling no longer knows the task.
    """
    body = await _read_result(client, target, task_id)
    status = body.get("status")
    errors = [e for e in _list(body.get("errors")) if isinstance(e, dict)]
    if status == "partial_success":
        raise _refused("partial", _partial_message(errors))
    if status != "success":
        raise _refused(
            "failed",
            f"Docling could not read this file ({_categories(errors) or 'no reason given'}).",
        )
    document = body.get("document")
    document = document if isinstance(document, dict) else {}
    markdown = document.get("md_content")
    if not isinstance(markdown, str):
        raise _unavailable("no_markdown", "Docling answered without any text.")
    json_content = document.get("json_content")
    placed: dict[str, DocumentImage] = {}
    if pictures:
        markdown, placed = _with_tokens(markdown, json_content)
    parts = markdown.split(PAGE_BREAK)
    numbers = _page_numbers(json_content)
    if not numbers:
        pages = [(1, markdown)]
    elif len(parts) == len(numbers):
        pages = list(zip(numbers, parts, strict=True))
    else:
        raise _refused(
            "page_mismatch",
            f"Docling returned {len(parts)} blocks of text for {len(numbers)} pages.",
        )
    sizes = _page_sizes(json_content) if pictures and isinstance(json_content, dict) else {}
    readable = [
        DoclingPage(
            number,
            text,
            held := [image for name, image in placed.items() if picture_token(name) in text],
            sizes.get(number) if held else None,
        )
        for number, raw in pages
        if has_indexable_text(text := raw.replace(IMAGE_PLACEHOLDER, ""))
    ]
    if not readable:
        # Raised here, as our own refusal, rather than left to `process_file`'s
        # generic no-text error: that one is a bare ValueError, which the queue
        # retries - a second full conversion - and the row would show only its type.
        raise _refused(
            "no_text",
            "Docling found no text in this file. If it is a scan, turn OCR on for this collection.",
        )
    return readable


def _list(value: object) -> list[object]:
    return value if isinstance(value, list) else []


def _page_numbers(json_content: object) -> list[int]:
    """Sorted distinct pages that carry an item, the pages the markdown has parts for."""
    if not isinstance(json_content, dict):
        return []
    found: set[int] = set()
    for kind in ("texts", "tables", "pictures"):
        for item in _list(json_content.get(kind)):
            for prov in _list(item.get("prov")) if isinstance(item, dict) else []:
                number = prov.get("page_no") if isinstance(prov, dict) else None
                if isinstance(number, int) and not isinstance(number, bool):
                    found.add(number)
    return sorted(found)


def _categories(errors: list[dict[str, object]]) -> str:
    """Docling's error categories, as a sorted list of words; its message text is dropped."""
    words = {
        c for e in errors if isinstance(c := e.get("category"), str) and _CATEGORY.fullmatch(c)
    }
    return ", ".join(sorted(words)) or ""


def _partial_message(errors: list[dict[str, object]]) -> str:
    numbers = sorted(
        {n for e in errors if isinstance(n := e.get("page_no"), int) and not isinstance(n, bool)}
    )
    named = ", ".join(map(str, numbers[:NAMED_PAGES_MAX]))
    more = len(numbers) - NAMED_PAGES_MAX
    where = (
        (f"pages {named}" + (f" and {more} more" if more > 0 else "")) if numbers else "some pages"
    )
    categories = _categories(errors)
    return f"Docling could not read {where}" + (f" ({categories})" if categories else "") + "."


class ParserTask(TypedDict):
    """The conversion a document is waiting on, kept so a retry collects it."""

    provider: str
    task_id: str
    fingerprint: str
    submitted_at: str


class ParserTaskStore(Protocol):
    """Where a parse keeps its task between attempts. A write returning False was fenced out."""

    async def load(self) -> ParserTask | None:
        """The task this document waits on, or None."""

    async def save(self, task: ParserTask) -> bool:
        """Keep `task` for this attempt; False when a newer attempt fenced it out."""

    async def clear(self) -> bool:
        """Forget the task for this attempt; False when a newer attempt fenced it out."""


class DoclingParser(BaseDocumentParser):
    """Parses through the organization's Docling Serve, resuming a task it already started."""

    allowed = sorted(DOCLING_PDF_FORMATS)

    def __init__(
        self,
        target: DoclingTarget,
        options: DoclingOptions,
        task_store: ParserTaskStore | None = None,
        client: httpx.AsyncClient | None = None,
    ):
        self.target = target
        self.options = options
        self.task_store = task_store
        self._client = client

    def _fingerprint(self, content_hash: str | None) -> str:
        """What a stored task must match to be collected; never the key."""
        identity = {
            "connection_id": str(self.target.connection_id),
            "base_url": self.target.base_url,
            "form": self.options.form(),
            "content": content_hash,
        }
        return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()

    async def parse(self, filepath: Path) -> Document:
        if not self.is_extension_allowed(filepath):
            raise ValueError(f"Extension {filepath.suffix} not supported by Docling")
        if self._client is not None:
            return await self._parse(self._client, filepath)
        async with httpx.AsyncClient(follow_redirects=False) as client:
            return await self._parse(client, filepath)

    async def _parse(self, client: httpx.AsyncClient, filepath: Path) -> Document:
        meta = self.get_document_metadata(filepath)
        fingerprint = self._fingerprint(meta.content_hash)
        store = self.task_store
        wait = self.options.wait_seconds
        deadline = time.monotonic() + wait
        stored = await store.load() if store else None
        task_id = stored["task_id"] if stored and stored["fingerprint"] == fingerprint else None
        for _ in range(2):
            if task_id is None:
                task_id = await submit(client, self.target, filepath, self.options)
                if store:
                    await store.save(
                        {
                            "provider": "docling",
                            "task_id": task_id,
                            "fingerprint": fingerprint,
                            "submitted_at": datetime.now(UTC).isoformat(),
                        }
                    )
            try:
                await wait_until_done(
                    client,
                    self.target,
                    task_id,
                    deadline=deadline,
                    budget_seconds=wait,
                    resumable=store is not None,
                )
                pages = await fetch_pages(
                    client, self.target, task_id, pictures=self.options.pictures
                )
            except DoclingTaskGone:
                task_id = None
                continue
            except DoclingRefused as exc:
                if store and not (exc.details or {}).get("keep_task"):
                    await store.clear()
                raise
            if store:
                await store.clear()
            return Document(
                pages=[
                    DocumentPage(
                        page_num=p.number,
                        content=p.markdown,
                        images=p.pictures,
                        page_size=p.page_size,
                    )
                    for p in pages
                ],
                metadata=meta,
            )
        raise _unavailable("task_gone", "Docling lost the task twice; it will be retried.")
