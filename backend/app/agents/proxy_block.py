"""Telling a request that a filter in front of the provider refused from a refusal by the provider.

A model provider, and every gateway that speaks its API (LiteLLM, OpenRouter, a
vendor's own), answers an error as JSON. A web application firewall standing in
front of one of them - Cloudflare, Akamai, an enterprise proxy - answers with the
HTML page it shows a browser: "Sorry, you have been blocked". The status is
usually 403, which `pydantic_ai` files under `ModelAuthenticationError`, so the run
used to be reported as a credential problem when the key was fine and the filter
had matched something in the request body - a shell command an agent ran three
turns ago, say.

The difference matters beyond the message. A credential problem fails the same way
on every request, so retrying is pointless; a filtered request fails because of
*what it carries*, so the same conversation can continue once the offending
content stops being sent (see `capabilities/history_shelf`).
"""

import re
from dataclasses import dataclass
from typing import Final

from pydantic_ai.exceptions import ModelHTTPError

__all__ = ["BLOCKING_STATUSES", "ProxyBlock", "proxy_block"]

BLOCKING_STATUSES: Final = frozenset({403, 406})
"""Statuses a content filter answers with. 406 is ModSecurity's default refusal."""

_HTML = re.compile(r"<\s*(?:!doctype\s+html|html)\b", re.IGNORECASE)
_RAY_ID = re.compile(r"Ray ID:\s*(?:<[^>]*>\s*)*([0-9a-f]{16})", re.IGNORECASE)
_HEADER_RAY = re.compile(r"\A([0-9a-f]{16})(?:-[A-Z]{3})?\Z", re.IGNORECASE)
_BODY_SCANNED: Final = 64 * 1024
"""How much of a body is read. A block page is a few kilobytes; a provider's error is less."""


@dataclass(frozen=True)
class ProxyBlock:
    """A refusal by a filter in front of the model provider.

    `ray_id` is the incident reference a Cloudflare page shows, kept because it is
    what the filter's owner needs to look the block up - and safe to store, being
    sixteen hex digits by construction, never a fragment of the page.
    """

    status_code: int
    ray_id: str | None = None


def proxy_block(error: BaseException) -> ProxyBlock | None:
    """The filter's refusal `error` reports, or `None` when the provider itself answered.

    Only an HTML body counts. A JSON 403 is the provider or gateway speaking - a
    key without access to the model, a guardrail - and stays the error it was.
    """
    if not isinstance(error, ModelHTTPError) or error.status_code not in BLOCKING_STATUSES:
        return None
    body = error.body
    if isinstance(body, bytes):
        body = body[:_BODY_SCANNED].decode("utf-8", "replace")
    if not isinstance(body, str):
        return None
    text = body[:_BODY_SCANNED]
    if _HTML.search(text) is None:
        return None
    return ProxyBlock(status_code=error.status_code, ray_id=_ray_id(error, text))


def _ray_id(error: ModelHTTPError, text: str) -> str | None:
    """The Cloudflare incident reference, from the `cf-ray` header or else the page."""
    # `ModelHTTPError` lowercases header names.
    header = (error.headers or {}).get("cf-ray")
    if header is not None and (found := _HEADER_RAY.match(header.strip())) is not None:
        return found.group(1).lower()
    if (found := _RAY_ID.search(text)) is not None:
        return found.group(1).lower()
    return None
