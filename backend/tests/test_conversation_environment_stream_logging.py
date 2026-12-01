"""Provider failures cannot forge multiline environment diagnostics."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import anyio
import httpx
import pytest

from app.services import conversation_environment_stream as stream
from tests.test_conversation_environment_stream import case as case
from tests.test_conversation_environment_stream import run

pytestmark = [pytest.mark.anyio, pytest.mark.security]


async def test_provider_failure_metadata_cannot_inject_log_lines(
    case: SimpleNamespace, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    failure_type = type(
        "ReadTimeout" + chr(13) + chr(10) + "forged-entry", (httpx.ReadTimeout,), {}
    )
    monkeypatch.setattr(
        stream.runtime, "picture", AsyncMock(side_effect=failure_type("private-provider-token"))
    )

    async def receive() -> None:
        await anyio.sleep_forever()

    case.socket.receive_text.side_effect = receive
    with anyio.fail_after(3):
        await run(case)

    [record] = [
        record for record in caplog.records if record.message == "environment_stream_unavailable"
    ]
    assert record.__dict__["environment_id"] == str(case.identity)
    assert record.__dict__["error_type"] == "ReadTimeoutforged-entry"
    assert record.__dict__["close_code"] == 1013
    assert "private-provider-token" not in str(record.__dict__)
    assert "private-provider-token" not in str(case.socket.close.await_args)
    assert case.socket.close.await_args.kwargs["code"] == 1013
    assert case.closed == [True]
