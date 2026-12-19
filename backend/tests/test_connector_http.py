"""The retry loop and capped download the sync connectors share."""

from collections.abc import Awaitable, Callable
from pathlib import Path

import httpx
import pytest

from app.core.exceptions import BadRequestError, ExternalServiceError
from app.services.rag.connectors._http import (
    Retry,
    retry_after_seconds,
    with_retries,
    write_capped,
)

pytestmark = pytest.mark.anyio


@pytest.fixture
def slept(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr("app.services.rag.connectors._http.asyncio.sleep", sleep)
    return waits


def _script(*outcomes: str | Retry | Exception) -> Callable[[], Awaitable[str | Retry]]:
    queue = list(outcomes)

    async def attempt() -> str | Retry:
        outcome = queue.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    return attempt


async def _run(attempt: Callable[[], Awaitable[str | Retry]], attempts: int = 4) -> str:
    return await with_retries(attempt, attempts=attempts, backoff=1.0, service="Dropbox", what="x")


class TestRetryAfter:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [("7", 7.0), (" 12 ", 12.0), ("3600", 60.0), (None, None), ("", None), ("soon", None)],
    )
    def test_seconds_are_capped_and_anything_else_is_unknown(
        self, value: str | None, expected: float | None
    ) -> None:
        assert retry_after_seconds(value, cap=60.0) == expected


class TestWithRetries:
    async def test_a_first_answer_is_returned_without_waiting(self, slept: list[float]) -> None:
        assert await _run(_script("ok")) == "ok"
        assert slept == []

    async def test_transient_answers_wait_as_asked_then_back_off(self, slept: list[float]) -> None:
        attempt = _script(Retry(7.0), Retry(None), Retry(None), "ok")
        assert await _run(attempt) == "ok"
        assert slept == [7.0, 2.0, 4.0]

    async def test_a_transport_error_is_retried(self, slept: list[float]) -> None:
        assert await _run(_script(httpx.ConnectError("boom"), "ok")) == "ok"
        assert slept == [1.0]

    async def test_throttling_that_never_ends_is_refused_with_the_attempt_count(
        self, slept: list[float]
    ) -> None:
        with pytest.raises(ExternalServiceError) as caught:
            await _run(_script(Retry(None), Retry(None), Retry(None)), attempts=3)
        assert caught.value.message == (
            "Dropbox stayed unavailable or kept throttling x after 3 attempts."
        )
        assert slept == [1.0, 2.0]

    async def test_an_unreachable_service_names_the_error_type_only(
        self, slept: list[float]
    ) -> None:
        errors = [httpx.ReadTimeout("secret-host-detail")] * 2
        with pytest.raises(ExternalServiceError) as caught:
            await _run(_script(*errors), attempts=2)
        assert caught.value.message == "Dropbox could not be reached for x (ReadTimeout)."


class TestWriteCapped:
    @staticmethod
    def _response(*chunks: bytes) -> httpx.Response:
        async def body():
            for chunk in chunks:
                yield chunk

        return httpx.Response(200, content=body())

    async def test_a_body_within_the_limit_is_written(self, tmp_path: Path) -> None:
        dest = tmp_path / "f"
        await write_capped(self._response(b"ab", b"cd"), dest, what="f", limit=4)
        assert dest.read_bytes() == b"abcd"

    async def test_a_body_past_the_limit_is_refused(self, tmp_path: Path) -> None:
        with pytest.raises(BadRequestError) as caught:
            await write_capped(
                self._response(b"ab", b"cd"), tmp_path / "f", what="big.pdf", limit=3
            )
        assert caught.value.message == "big.pdf is larger than the 0 MB a synced file may be."
        assert caught.value.details == {"limit_bytes": 3}

    async def test_the_limit_is_named_in_megabytes(self, tmp_path: Path) -> None:
        mib = 1024 * 1024
        with pytest.raises(BadRequestError, match="larger than the 2 MB"):
            await write_capped(
                self._response(b"x" * (2 * mib + 1)), tmp_path / "f", what="f", limit=2 * mib
            )
