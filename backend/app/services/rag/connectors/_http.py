"""The retry loop and the capped download that the HTTP-API sync connectors share.

SharePoint and Dropbox both read a provider that throttles with `Retry-After` and
answers a large folder read with a transient 5xx now and then; each connector
keeps its own authentication and response mapping and asks this module for the
loop around them.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

from app.core.exceptions import BadRequestError, ExternalServiceError

logger = logging.getLogger(__name__)

_MIB = 1024 * 1024


@dataclass(frozen=True)
class Retry:
    """A transient answer: try again after `wait` seconds, or `None` for the caller's backoff."""

    wait: float | None


def retry_after_seconds(value: str | None, *, cap: float) -> float | None:
    """A `Retry-After` header in seconds, capped at `cap`; `None` when absent or not seconds."""
    stripped = (value or "").strip()
    return min(float(stripped), cap) if stripped.isdigit() else None


async def with_retries[T](
    attempt: Callable[[], Awaitable[T | Retry]],
    *,
    attempts: int,
    backoff: float,
    service: str,
    what: str,
) -> T:
    """Run `attempt` until it answers, a transient failure `attempts` times at most.

    A transport error, or an attempt that returns `Retry`, waits and tries again: for
    `Retry.wait` seconds when it has one, else for `backoff` doubled on each attempt.

    Raises:
        ExternalServiceError: the last attempt was still transient.
    """
    number = 1
    while True:
        delay = backoff * 2 ** (number - 1)
        try:
            outcome = await attempt()
        except httpx.TransportError as exc:
            if number == attempts:
                raise ExternalServiceError(
                    message=f"{service} could not be reached for {what} ({type(exc).__name__})."
                ) from exc
            wait = delay
        else:
            if not isinstance(outcome, Retry):
                return outcome
            if number == attempts:
                raise ExternalServiceError(
                    message=(
                        f"{service} stayed unavailable or kept throttling {what} after "
                        f"{attempts} attempts."
                    )
                )
            wait = delay if outcome.wait is None else outcome.wait
        logger.info("Retrying %s after a transient failure (attempt %d)", what, number)
        await asyncio.sleep(wait)
        number += 1


async def write_capped(response: httpx.Response, dest: Path, *, what: str, limit: int) -> None:
    """Stream `response` to `dest`, refusing a body larger than `limit` bytes.

    Raises:
        BadRequestError: the body is larger than `limit`.
    """
    written = 0
    with dest.open("wb") as handle:
        async for chunk in response.aiter_bytes():
            written += len(chunk)
            if written > limit:
                raise BadRequestError(
                    message=f"{what} is larger than the {limit // _MIB} MB a synced file may be.",
                    details={"limit_bytes": limit},
                )
            handle.write(chunk)
