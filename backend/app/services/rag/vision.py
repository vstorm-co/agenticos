"""A vision model reads each page: the `openai_vision` document parser.

Document models such as dots.ocr, olmOCR or a Qwen-VL are served behind an
OpenAI-compatible API (vLLM, SGLang, Ollama) and read a page from its picture. That is
what makes them worth having for a scan, a two-column paper or a PDF whose text layer
is broken: they never look at the text layer, so a missing `ToUnicode` map or an old
OCR layer cannot mislead them. So this parser draws every page itself and asks the
model for that page's Markdown, page by page, which also keeps the page numbers a
citation rests on.

What it reads: a PDF, a picture, and a paged office document once LibreOffice has
turned it into a PDF. A spreadsheet has no pages to draw and stays with the other
parsers.

Everything the server answers is untrusted text that may quote the document, so no
response body, address or key goes into a message, a log line or an audit entry: a
failure is reported by its kind and, for a page, by its number.
"""

import base64
import io
import logging
import re
import tempfile
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import anyio
import anyio.abc
import httpx

from app.core.office_convert import OfficeConversionError, OfficeConversionTimeout, convert_to_pdf
from app.services.rag.activity import single_call
from app.services.rag.config import VISION_IMAGE_FORMATS, VISION_PDF_FORMATS
from app.services.rag.documents import BaseDocumentParser
from app.services.rag.models import Document, DocumentPage
from app.services.rag.parser_errors import (
    ANSWER_MAX_BYTES,
    ParserEndpoint,
    ParserRefused,
    ParserUnavailable,
    bounded_request,
    probe_get,
)

logger = logging.getLogger(__name__)

DEFAULT_PROMPT = (
    "Convert this page of a document to Markdown. Keep the reading order of the page, "
    "including across columns. Write headings as Markdown headings, tables as Markdown "
    "tables (HTML tables where cells are merged), formulas as LaTeX between $ signs, and "
    "lists as lists. Leave out running headers, footers and page numbers. Describe a "
    "picture in one short sentence in square brackets. Answer with the Markdown only."
)
"""What the model is asked when the collection or the organization sets no prompt."""

PAGE_CONCURRENCY = 4
"""Pages in flight at once: enough to keep one GPU busy, few enough not to queue it."""
PAGE_TIMEOUT_SECONDS = 300.0
"""The longest one page may take, within the document's own deadline."""
PROBE_TIMEOUT_SECONDS = 10.0
MAX_PAGE_PIXELS = 12_000_000
"""A page drawn larger than this is drawn smaller: a vision model downsamples it anyway."""
MAX_ANSWER_CHARS = 200_000
"""The most text taken from one page's answer."""

MAX_SOURCE_PIXELS = 50_000_000
"""The largest picture decoded at all. Decoding happens before `MAX_PAGE_PIXELS`
scales a page down, and a few kilobytes of PNG can describe a frame whose decoded
copies alone would kill an ingest worker (Codex on #3991)."""
MAX_SOURCE_PIXELS_TOTAL = 200_000_000
"""The most pixels decoded from all of one picture's frames: each frame within
`MAX_SOURCE_PIXELS` still adds up, a page limit's worth of them past what a worker
holds (Codex on #3991)."""

_FENCE = re.compile(r"^\s*```(?:markdown|md)?\s*\n(?P<body>.*?)\n?```\s*$", re.DOTALL)
_PROVIDER = {"provider": "openai_vision"}


@dataclass(frozen=True)
class VisionOptions:
    """How pages are drawn and read, from the collection's (or chat's) configuration."""

    prompt: str = DEFAULT_PROMPT
    dpi: float = 150.0
    max_pages: int = 1000
    timeout_seconds: float = 600.0


@dataclass(frozen=True)
class VisionProbe:
    """What a Test learned: whether the address serves the model and accepts the key."""

    outcome: Literal[
        "ok", "key_refused", "key_required", "unreachable", "wrong_server", "model_missing"
    ]
    version: str | None = None


def _refused(event: str, message: str, status: int | None = None) -> ParserRefused:
    logger.warning("vision_parser_%s", event, extra={"status": status})
    return ParserRefused(message, details=dict(_PROVIDER))


def _unavailable(event: str, message: str, status: int | None = None) -> ParserUnavailable:
    logger.warning("vision_parser_%s", event, extra={"status": status})
    return ParserUnavailable(message, details=dict(_PROVIDER))


def _headers(endpoint: ParserEndpoint) -> dict[str, str]:
    return {"Authorization": f"Bearer {endpoint.api_key}"} if endpoint.api_key else {}


def _cut_short(body: object) -> bool:
    """Whether a chat completion ended at its token limit (`finish_reason: length`)."""
    if not isinstance(body, dict):
        return False
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return False
    return choices[0].get("finish_reason") == "length"


def _answer_text(body: object) -> str | None:
    """The page's Markdown from a chat completion, or None when there is none to read.

    `content` is a string on most servers and a list of text parts on some.
    """
    if not isinstance(body, dict):
        return None
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return None
    message = choices[0].get("message")
    if not isinstance(message, dict):
        return None
    content = message.get("content")
    if isinstance(content, str):
        text = content
    elif isinstance(content, list):
        text = "".join(
            part["text"]
            for part in content
            if isinstance(part, dict) and isinstance(part.get("text"), str)
        )
    else:
        return None
    fenced = _FENCE.match(text)
    if fenced is not None:
        text = fenced.group("body")
    return text.strip()[:MAX_ANSWER_CHARS]


def _png(image: bytes, limit: int, deadline: float) -> list[bytes]:
    """A picture's first `limit` frames as PNG, one per page: a multi-page TIFF is
    several pages. Frames past the limit are never decoded, nor past the document's
    `deadline` or `MAX_SOURCE_PIXELS_TOTAL`."""
    from itertools import islice

    from PIL import Image, ImageSequence

    frames: list[bytes] = []
    decoded = 0
    with Image.open(io.BytesIO(image)) as picture:
        for number, frame in enumerate(islice(ImageSequence.Iterator(picture), limit), 1):
            if time.monotonic() > deadline:
                raise _unavailable("deadline", "The vision model did not read every page in time.")
            if frame.width * frame.height > MAX_SOURCE_PIXELS:
                raise _refused(
                    "picture_too_large",
                    f"Page {number} is {frame.width} by {frame.height} pixels, more than the "
                    f"vision reader decodes ({MAX_SOURCE_PIXELS:,} pixels).",
                )
            decoded += frame.width * frame.height
            if decoded > MAX_SOURCE_PIXELS_TOTAL:
                raise _refused(
                    "picture_too_large",
                    f"The picture's first {number} pages are more pixels in all than the "
                    f"vision reader decodes ({MAX_SOURCE_PIXELS_TOTAL:,} pixels).",
                )
            # Onto white, as a page is: dropping the alpha turns black text on a
            # transparent background into one black square.
            rgba = frame.convert("RGBA")
            rgb = Image.new("RGB", rgba.size, "white")
            rgb.paste(rgba, mask=rgba.getchannel("A"))
            pixels = rgb.width * rgb.height
            if pixels > MAX_PAGE_PIXELS:
                scale = (MAX_PAGE_PIXELS / pixels) ** 0.5
                rgb = rgb.resize((max(1, int(rgb.width * scale)), max(1, int(rgb.height * scale))))
            out = io.BytesIO()
            rgb.save(out, format="PNG")
            frames.append(out.getvalue())
    return frames


def _pdf_page_count(path: Path) -> int:
    import pymupdf

    with pymupdf.open(path) as doc:
        return len(doc)


def _pdf_page_png(path: Path, index: int, dpi: float) -> tuple[bytes, tuple[float, float]]:
    """Page `index` (from 0) drawn as PNG at `dpi`, smaller when it would be too large."""
    import pymupdf

    with pymupdf.open(path) as doc:
        page = doc[index]
        width, height = page.rect.width, page.rect.height
        zoom = min(dpi / 72.0, (MAX_PAGE_PIXELS / max(width * height, 1.0)) ** 0.5)
        pixmap = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        return pixmap.tobytes("png"), (width, height)


@asynccontextmanager
async def _pages() -> AsyncGenerator[anyio.abc.TaskGroup]:
    """A task group whose first page failure is raised as itself, not as a group.

    The queue tells a refusal from an outage by its class, and a task group wraps
    whatever its tasks raise. A refusal wins over an outage: a page the model will
    never read makes retrying the others pointless.
    """
    try:
        async with anyio.create_task_group() as group:
            yield group
    except BaseExceptionGroup as failed:
        refused = failed.subgroup(ParserRefused)
        if refused is not None:
            raise _first(refused) from None
        unavailable = failed.subgroup(ParserUnavailable)
        if unavailable is not None:
            raise _first(unavailable) from None
        raise


def _first(group: BaseExceptionGroup[BaseException]) -> BaseException:
    first = group.exceptions[0]
    return _first(first) if isinstance(first, BaseExceptionGroup) else first


class VisionParser(BaseDocumentParser):
    """Reads each page with a vision model behind an OpenAI-compatible chat API."""

    allowed = sorted(VISION_PDF_FORMATS)

    def __init__(
        self,
        endpoint: ParserEndpoint,
        options: VisionOptions,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if not endpoint.model:
            raise ValueError("A vision parser needs the model its connection names")
        self.endpoint = endpoint
        self.options = options
        self._client = client

    async def parse(self, filepath: Path) -> Document:
        if not self.is_extension_allowed(filepath):
            raise ValueError(f"Extension {filepath.suffix} not supported by the vision parser")
        meta = self.get_document_metadata(filepath)
        deadline = time.monotonic() + self.options.timeout_seconds
        async with self._session() as client:
            suffix = filepath.suffix.lower()
            if suffix in VISION_IMAGE_FORMATS:
                frames = await anyio.to_thread.run_sync(
                    _png, filepath.read_bytes(), self.options.max_pages, deadline
                )
                pages = await self._read_images(client, frames, deadline)
            elif suffix == ".pdf":
                pages = await self._read_pdf(client, filepath, deadline)
            else:
                pages = await self._read_office(client, filepath, deadline)
        return Document(pages=pages, metadata=meta)

    @asynccontextmanager
    async def _session(self) -> AsyncGenerator[httpx.AsyncClient]:
        if self._client is not None:
            yield self._client
            return
        async with httpx.AsyncClient(follow_redirects=False) as client:
            yield client

    async def _read_office(
        self, client: httpx.AsyncClient, filepath: Path, deadline: float
    ) -> list[DocumentPage]:
        with tempfile.TemporaryDirectory(prefix="vision-office-") as tmp:
            try:
                pdf = await convert_to_pdf(
                    filepath, Path(tmp), timeout_seconds=max(1.0, deadline - time.monotonic())
                )
            except OfficeConversionTimeout:
                raise _unavailable(
                    "office_timeout", "Converting the document to PDF took too long."
                ) from None
            except OfficeConversionError:
                raise _refused(
                    "office_refused", "The document could not be converted to PDF to be read."
                ) from None
            return await self._read_pdf(client, pdf, deadline)

    async def _read_pdf(
        self, client: httpx.AsyncClient, path: Path, deadline: float
    ) -> list[DocumentPage]:
        try:
            count = await anyio.to_thread.run_sync(_pdf_page_count, path)
        except Exception:
            logger.warning("vision_parser_pdf_unreadable", exc_info=True)
            raise _refused("pdf_unreadable", "The PDF could not be opened.") from None
        count = min(count, self.options.max_pages)
        results: dict[int, DocumentPage] = {}
        # PyMuPDF documents are not shared between threads, so pages are drawn one
        # at a time; the model calls they feed run `PAGE_CONCURRENCY` at once.
        draw_lock = anyio.Lock()
        limiter = anyio.CapacityLimiter(PAGE_CONCURRENCY)

        async def read(index: int) -> None:
            async with limiter:
                async with draw_lock:
                    try:
                        image, size = await anyio.to_thread.run_sync(
                            _pdf_page_png, path, index, self.options.dpi
                        )
                    except Exception:
                        logger.warning("vision_parser_page_draw_failed", exc_info=True)
                        raise _refused(
                            "page_draw_failed", f"Page {index + 1} could not be drawn."
                        ) from None
                text = await self._read_page(client, image, index + 1, deadline)
                results[index] = DocumentPage(page_num=index + 1, content=text, page_size=size)

        async with _pages() as group:
            for index in range(count):
                group.start_soon(read, index)
        return [results[index] for index in range(count)]

    async def _read_images(
        self, client: httpx.AsyncClient, frames: list[bytes], deadline: float
    ) -> list[DocumentPage]:
        results: dict[int, DocumentPage] = {}
        limiter = anyio.CapacityLimiter(PAGE_CONCURRENCY)

        async def read(index: int, frame: bytes) -> None:
            async with limiter:
                text = await self._read_page(client, frame, index + 1, deadline)
                results[index] = DocumentPage(page_num=index + 1, content=text)

        async with _pages() as group:
            for index, frame in enumerate(frames):
                group.start_soon(read, index, frame)
        return [results[index] for index in range(len(frames))]

    async def _read_page(
        self, client: httpx.AsyncClient, image: bytes, number: int, deadline: float
    ) -> str:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise _unavailable("deadline", "The vision model did not read every page in time.")
        encoded = base64.b64encode(image).decode("ascii")
        body = {
            "model": self.endpoint.model,
            "temperature": 0,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/png;base64,{encoded}"},
                        },
                        {"type": "text", "text": self.options.prompt},
                    ],
                }
            ],
        }
        async with single_call(
            "vision",
            self.endpoint.model or "",
            "openai_vision",
            {
                "prompt": self.options.prompt,
                "temperature": 0,
                "page": number,
                "image": f"data:image/png;base64,{encoded}",
            },
        ) as call:
            try:
                answer = await bounded_request(
                    client,
                    "POST",
                    f"{self.endpoint.base_url}/chat/completions",
                    headers=_headers(self.endpoint),
                    json_body=body,
                    max_bytes=ANSWER_MAX_BYTES,
                    timeout=min(remaining, PAGE_TIMEOUT_SECONDS),
                )
            except TimeoutError:
                raise _unavailable(
                    "timeout", f"The vision model did not answer page {number} in time."
                ) from None
            except httpx.HTTPError as exc:
                raise _unavailable(
                    type(exc).__name__.lower(), "The vision model could not be reached."
                ) from None
            status = answer.status
            if status in (401, 403):
                message = (
                    "The vision model refused the connection's key. Check it, or replace it on the connection."
                    if self.endpoint.api_key
                    else "The vision model needs a key and the connection has none. Add one to the connection."
                )
                raise _refused("key_refused", message, status)
            if status == 404:
                raise _refused(
                    "not_found",
                    "The vision server does not serve the connection's model at this address.",
                    status,
                )
            if status == 429 or status >= 500:
                raise _unavailable(
                    "server_error",
                    "The vision model is busy or failing; it will be retried.",
                    status,
                )
            if status >= 400:
                raise _refused(
                    "page_refused",
                    f"The vision model refused page {number} (HTTP {status}).",
                    status,
                )
            if answer.body is None:
                raise _refused(
                    "too_large",
                    f"The vision model's answer for page {number} was too large to read.",
                )
            body = answer.json()
            if isinstance(body, dict) and isinstance(usage := body.get("usage"), dict):
                if isinstance(tokens := usage.get("prompt_tokens"), int) and 0 <= tokens < 2**31:
                    call.input_tokens = tokens
                if (
                    isinstance(output := usage.get("completion_tokens"), int)
                    and 0 <= output < 2**31
                ):
                    call.output_tokens = output
            text = _answer_text(body)
            call.response = text
            if _cut_short(body):
                # A page longer than the server's output limit is the same length on a
                # retry: refused rather than stored with its end missing (Codex on #3991).
                raise _refused(
                    "page_cut_short",
                    f"The vision model stopped page {number} at its output limit, so its "
                    "text would be incomplete. Raise the model server's output token limit.",
                )
            if text is None:
                raise _unavailable(
                    "bad_body", f"The vision model's answer for page {number} was unreadable."
                )
        return text


async def probe(
    endpoint: ParserEndpoint, *, client: httpx.AsyncClient | None = None
) -> VisionProbe:
    """Check that `endpoint` is an OpenAI-compatible server that serves its model.

    `GET /models` lists what the server serves and proves the key in one call,
    sending no document and storing nothing.
    """
    if client is not None:
        return await _probe(endpoint, client)
    async with httpx.AsyncClient(timeout=PROBE_TIMEOUT_SECONDS, follow_redirects=False) as owned:
        return await _probe(endpoint, owned)


async def _probe(endpoint: ParserEndpoint, client: httpx.AsyncClient) -> VisionProbe:
    try:
        answer = await probe_get(
            client,
            f"{endpoint.base_url}/models",
            headers=_headers(endpoint),
            timeout=PROBE_TIMEOUT_SECONDS,
        )
    except httpx.HTTPError, TimeoutError:
        return VisionProbe(outcome="unreachable")
    if answer.status in (401, 403):
        return VisionProbe(outcome="key_refused" if endpoint.api_key else "key_required")
    if answer.status != 200:
        return VisionProbe(outcome="wrong_server")
    body = answer.json()
    data = body.get("data") if isinstance(body, dict) else None
    if not isinstance(data, list):
        return VisionProbe(outcome="wrong_server")
    served = {item.get("id") for item in data if isinstance(item, dict)}
    return VisionProbe(outcome="ok" if endpoint.model in served else "model_missing")
