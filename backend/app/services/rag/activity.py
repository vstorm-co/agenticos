"""Capture the exchanges behind Activity without changing the billing path.

Sync embedding providers run in a thread with a copied context. They append to
their own operation's buffer. Only the owning async task opens a DB session.
A vision page has its own buffer so a long scan never holds every page in RAM.
"""

import asyncio
import logging
import time
import zlib
from collections.abc import AsyncGenerator, Generator
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from pydantic_core import PydanticSerializationError, to_json
from sqlalchemy.exc import SQLAlchemyError

from app.agents.capabilities.budget import ambient_run, observe_spend
from app.db.models.rag_model_call import RagModelCall, RagOperation
from app.db.session import get_independent_db_context
from app.repositories import rag_model_call as calls

logger = logging.getLogger(__name__)
# A 64-input batch can return hundreds of thousands of float components.
# Keep the limit per exchange and mark omissions, never split a base64 image.
MAX_EXCHANGE_BYTES = 16 * 1024 * 1024


@dataclass
class Exchange:
    response: object = None
    input_tokens: int | None = None
    output_tokens: int | None = None


@dataclass
class _Batch:
    organization_id: UUID
    document_id: UUID | None
    knowledge_base_id: UUID | None
    run_id: UUID | None
    operation: RagOperation
    rows: list[RagModelCall] = field(default_factory=list)


_document: ContextVar[tuple[UUID | None, UUID | None]] = ContextVar(
    "rag_document", default=(None, None)
)
_current: ContextVar[_Batch | None] = ContextVar("rag_calls", default=None)


@contextmanager
def document_source(organization_id: UUID | None, document_id: UUID) -> Generator[None]:
    """Bind the tracked file before parsing, including concurrently described pages."""
    token = _document.set((organization_id, document_id))
    try:
        yield
    finally:
        _document.reset(token)


@asynccontextmanager
async def capture_calls(
    operation: RagOperation,
    *,
    organization_id: UUID | None = None,
    knowledge_base_id: UUID | None = None,
) -> AsyncGenerator[None]:
    """Keep attempts on provider failure or rollback, even outside a chat run."""
    run_org, run_id = ambient_run()
    document_org, document_id = _document.get()
    owner = document_org or run_org or organization_id
    if owner is None:
        yield
        return
    batch = _Batch(owner, document_id, knowledge_base_id, run_id, operation)
    token = _current.set(batch)
    try:
        yield
    finally:
        _current.reset(token)
        if operation == "context_summary":
            # The compaction hook also runs on requests that need no summary.
            batch.rows = [row for row in batch.rows if row.input_tokens is not None]
        if batch.rows:
            try:
                async with asyncio.timeout(5), get_independent_db_context() as db:
                    await calls.insert(db, batch.rows)
            except (SQLAlchemyError, OSError, TimeoutError) as error:
                # A DB exception can contain the bound parameters, including file contents.
                logger.warning(
                    "rag_activity_write_failed type=%s count=%d",
                    type(error).__name__,
                    len(batch.rows),
                )


def _payload(request: object, response: object) -> tuple[bytes, bool]:
    raw = to_json({"request": request, "response": response})
    truncated = len(raw) > MAX_EXCHANGE_BYTES
    if truncated:
        raw = to_json({"request": request, "response": None})
        if len(raw) > MAX_EXCHANGE_BYTES:
            raw = to_json({"request": None, "response": response})
            if len(raw) > MAX_EXCHANGE_BYTES:
                raw = b'{"request":null,"response":null}'
    return zlib.compress(raw, 1), truncated


@contextmanager
def model_call(
    model: str, provider: str, request: object, *, count: int = 1
) -> Generator[Exchange]:
    """Record only model inputs and results, never SDK objects, headers or exception bodies."""
    batch = _current.get()
    exchange = Exchange()
    if batch is None:
        yield exchange
        return
    started_at = datetime.now(UTC)
    start = time.monotonic()
    failure = None
    with observe_spend() as entries:
        try:
            yield exchange
        except BaseException as exc:
            failure = type(exc).__name__
            raise
        finally:
            elapsed = round((time.monotonic() - start) * 1000)
            try:
                payload, truncated = _payload(request, exchange.response)
            except PydanticSerializationError, UnicodeDecodeError:
                # SDK-only settings may not be JSON. Never stringify credentials or lose the model result.
                logger.warning("rag_activity_unserializable_exchange")
                payload, truncated = _payload(None, None)[0], True
            known = entries and all(entry.priced for entry in entries)
            batch.rows.append(
                RagModelCall(
                    organization_id=batch.organization_id,
                    document_id=batch.document_id,
                    knowledge_base_id=batch.knowledge_base_id,
                    run_id=batch.run_id,
                    operation=batch.operation,
                    provider=provider,
                    model=model,
                    input_count=count,
                    started_at=started_at,
                    duration_ms=elapsed,
                    error=failure,
                    input_tokens=sum(e.input_tokens for e in entries)
                    if entries
                    else exchange.input_tokens,
                    output_tokens=sum(e.output_tokens for e in entries)
                    if entries
                    else exchange.output_tokens,
                    cost_usd=sum((e.cost_usd for e in entries), Decimal(0)) if known else None,
                    payload=payload,
                    truncated=truncated,
                )
            )


@asynccontextmanager
async def single_call(
    operation: RagOperation,
    model: str,
    provider: str,
    request: object,
    *,
    organization_id: UUID | None = None,
    knowledge_base_id: UUID | None = None,
) -> AsyncGenerator[Exchange]:
    async with capture_calls(
        operation, organization_id=organization_id, knowledge_base_id=knowledge_base_id
    ):
        with model_call(model, provider, request) as exchange:
            yield exchange
