"""The public API's OpenAPI document, written once when the image is built.

Building it walks every route and schema the app has: about seven seconds of CPU on
a laptop and 127 MB the process never gives back. Done on the first request that
asked, that cost landed on the event loop of an API worker, for anyone who asked.
The image build runs `python -m app.api.public_document` instead. A process with no
such file - a development checkout - builds the document itself, on a thread.
"""

import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi

from app.api.public_api import public_openapi, public_operations
from app.core.config import settings

STORED = Path(__file__).parent / "_public_openapi.json"
"""Inside the package, so a bind mount of the source hides the image's copy with it."""


def build(app: FastAPI) -> dict[str, Any]:
    """The document from the live routes. Slow, and it blocks: never on the event loop."""
    full = get_openapi(
        title=_title(app),
        version=app.version,
        routes=app.routes,
        separate_input_output_schemas=app.separate_input_output_schemas,
    )
    return public_openapi(full, public_operations(app.routes))


def render(app: FastAPI) -> bytes:
    """The document as served: the stored one if it describes this app, else a new one.

    The title is the deployment's, which the image build could not know.
    """
    document = _stored(app.version) or build(app)
    document["info"]["title"] = _title(app)
    return _encode(document)


def store(app: FastAPI) -> None:
    STORED.write_bytes(_encode({"prefix": settings.API_V1_STR, "document": build(app)}))


def _title(app: FastAPI) -> str:
    return f"{app.title} public API"


def _stored(version: str) -> dict[str, Any] | None:
    """The stored document, unless another version or another `API_V1_STR` wrote it.

    The prefix is part of every path, and a deployment may set its own at runtime.
    """
    if not STORED.is_file():
        return None
    stored: dict[str, Any] = json.loads(STORED.read_bytes())
    document: dict[str, Any] = stored["document"]
    matches = stored["prefix"] == settings.API_V1_STR and document["info"]["version"] == version
    return document if matches else None


def _encode(document: dict[str, Any]) -> bytes:
    return json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode()


if __name__ == "__main__":  # pragma: no cover - the image build's entry point
    from app.main import app as application

    store(application)
