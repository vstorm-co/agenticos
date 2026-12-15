"""Provider errors and concurrent RAG activity stay separate from billing."""

import asyncio
import json
import zlib
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities.budget import SpendLedger, metered_by, record_ambient_cost
from app.db.models.rag_model_call import RagModelCall
from app.services.rag import activity

pytestmark = pytest.mark.anyio


@pytest.fixture
def saved(monkeypatch: pytest.MonkeyPatch) -> list[RagModelCall]:
    rows: list[RagModelCall] = []

    @asynccontextmanager
    async def session() -> AsyncGenerator[AsyncSession]:
        yield AsyncMock(spec=AsyncSession)

    async def insert(db: AsyncSession, calls: list[RagModelCall]) -> None:
        rows.extend(calls)

    monkeypatch.setattr(activity, "get_independent_db_context", session)
    monkeypatch.setattr(activity.calls, "insert", insert)
    return rows


async def test_parallel_calls_charge_once_and_capture_their_own_receipt(
    saved: list[RagModelCall],
) -> None:
    org = uuid4()
    ledger = SpendLedger(organization_id=org, run_id=uuid4())

    async def call(price: int) -> None:
        async with activity.single_call(
            "query_expansion", "text", "local", {"prompt": str(price)}
        ) as item:
            await asyncio.sleep(0)
            record_ambient_cost("text", Decimal(price))
            await asyncio.sleep(0)
            item.response = str(price)

    with metered_by(ledger):
        await asyncio.gather(call(1), call(2))
    assert len(ledger.entries) == len(saved) == 2
    for row in saved:
        assert row.organization_id == org and row.run_id == ledger.run_id and not row.error
        assert row.cost_usd == Decimal(json.loads(zlib.decompress(row.payload))["response"])
    async with activity.capture_calls("search_embedding"):
        with activity.model_call("text", "local", {}):
            pass
    assert len(saved) == 2


async def test_empty_capture_needs_no_write(monkeypatch: pytest.MonkeyPatch) -> None:
    insert = AsyncMock()
    monkeypatch.setattr(activity.calls, "insert", insert)
    async with activity.capture_calls("search_embedding", organization_id=uuid4()):
        pass
    insert.assert_not_awaited()


async def test_failed_attempt_does_not_save_exception_body(saved: list[RagModelCall]) -> None:
    with pytest.raises(ValueError, match="private"):
        async with activity.single_call(
            "vision", "test", "local", {"prompt": "describe"}, organization_id=uuid4()
        ):
            raise ValueError("private")
    assert saved[0].error == "ValueError" and saved[0].cost_usd is None
    assert b"private" not in zlib.decompress(saved[0].payload)
    with pytest.raises(asyncio.CancelledError):
        async with activity.single_call(
            "embedding_probe", "test", "local", {}, organization_id=uuid4()
        ):
            raise asyncio.CancelledError
    assert saved[1].error == "CancelledError"


async def test_sink_error_preserves_primary_failure(
    monkeypatch: pytest.MonkeyPatch, saved: list[RagModelCall], caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(activity.calls, "insert", AsyncMock(side_effect=OSError("private payload")))
    with pytest.raises(ValueError, match="provider"):
        async with activity.single_call("vision", "test", "local", {}, organization_id=uuid4()):
            raise ValueError("provider")
    assert not saved
    assert "private payload" not in caplog.text and "rag_activity_write_failed" in caplog.text


@pytest.mark.parametrize(
    ("request_value", "response", "kept"),
    [
        ("a", "b" * 100, ["a", None]),
        ("a" * 100, "b", [None, "b"]),
        ("a" * 100, "b" * 100, [None, None]),
    ],
)
async def test_ceiling_never_splits_a_payload(
    monkeypatch: pytest.MonkeyPatch, request_value: str, response: str, kept: list[str | None]
) -> None:
    monkeypatch.setattr(activity, "MAX_EXCHANGE_BYTES", 50)
    raw, truncated = activity._payload(request_value, response)
    assert truncated and list(json.loads(zlib.decompress(raw)).values()) == kept


async def test_unserializable_setting_never_replaces_the_model_result(
    saved: list[RagModelCall],
) -> None:
    async with activity.single_call(
        "query_expansion", "text", "local", {"setting": object()}, organization_id=uuid4()
    ) as item:
        item.response = "answer"
    assert item.response == "answer" and saved[0].truncated


@pytest.mark.parametrize(
    ("usage", "expected"),
    [
        ({"prompt_tokens": 9, "completion_tokens": 3}, (9, 3)),
        ({"prompt_tokens": -42, "completion_tokens": "not reported"}, (None, None)),
    ],
)
async def test_vision_receipt_omits_headers_and_keeps_page_and_usage(
    saved: list[RagModelCall], usage: dict[str, object], expected: tuple[int | None, int | None]
) -> None:
    import time

    import httpx

    from app.services.rag.parser_errors import ParserEndpoint
    from app.services.rag.vision import VisionOptions, VisionParser

    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"usage": usage, "choices": [{"message": {"content": "Test page"}}]}
        )

    endpoint = ParserEndpoint(
        connection_id=None, base_url="http://vision.test/v1", api_key="private", model="vision"
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
        parser = VisionParser(endpoint, VisionOptions(prompt="Read."), client=client)
        with activity.document_source(uuid4(), uuid4()):
            await parser._read_page(client, b"png", 2, time.monotonic() + 10)
    row = saved[0]
    assert (row.input_tokens, row.output_tokens) == expected
    raw = zlib.decompress(row.payload)
    assert b"private" not in raw
    assert json.loads(raw)["request"]["page"] == 2
    assert json.loads(raw)["response"] == "Test page"


async def test_context_summary_records_only_metered_work_once(saved: list[RagModelCall]) -> None:
    from dataclasses import dataclass

    from pydantic_ai.capabilities import AbstractCapability, CompactionRequest, CompactionResult
    from pydantic_ai.messages import CompactionPart, ModelRequest
    from pydantic_ai.tools import RunContext
    from pydantic_ai.usage import RequestUsage

    from app.agents.capabilities.budget import record_ambient_usage
    from app.agents.capabilities.compaction._capability import MeteredCompaction
    from tests.test_compaction_capability import _compaction, _run_context

    @dataclass
    class Spender(AbstractCapability[object]):
        """A strategy whose summary is booked as the summariser books it."""

        input_tokens: int
        raises: bool = False

        async def compact_history(
            self, ctx: RunContext[object], request: CompactionRequest
        ) -> CompactionResult | None:
            if self.input_tokens:
                record_ambient_usage("test", RequestUsage(input_tokens=self.input_tokens))
            if self.raises:
                raise RuntimeError
            part = CompactionPart(content="summary")
            return CompactionResult(
                messages=[ModelRequest(parts=[part])], part=part, handler="summary"
            )

    ledger = SpendLedger(organization_id=uuid4(), run_id=uuid4())
    with metered_by(ledger):
        for tokens in (0, 40):
            await MeteredCompaction(wrapped=Spender(input_tokens=tokens)).compact_history(
                _run_context(), _compaction([])
            )
        with pytest.raises(RuntimeError):
            await MeteredCompaction(wrapped=Spender(input_tokens=10, raises=True)).compact_history(
                _run_context(), _compaction([])
            )
    assert ledger.input_tokens == 50
    summary, failed = saved
    assert summary.operation == "context_summary" and summary.run_id == ledger.run_id
    assert summary.input_tokens == 40 and failed.input_tokens == 10
    assert failed.error == "RuntimeError"
    assert json.loads(zlib.decompress(summary.payload)) == {
        "request": {"messages_before": 0},
        "response": {"messages_after": 1},
    }
