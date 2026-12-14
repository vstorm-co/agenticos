"""One Activity row per model call and the on-demand, bounded exchange."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import JsonValue

from app.db.models.rag_model_call import RagOperation
from app.schemas.base import BaseSchema


class RagCallRead(BaseSchema):
    id: UUID
    document_name: str | None
    document_id: UUID | None
    knowledge_base_id: UUID | None
    run_id: UUID | None
    started_at: datetime
    duration_ms: int
    operation: RagOperation
    provider: str
    model: str
    input_count: int
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: Decimal | None
    error: str | None
    truncated: bool


class RagCallList(BaseSchema):
    items: list[RagCallRead]
    total: int


class RagExchange(BaseSchema):
    request: JsonValue
    response: JsonValue


class RagCallDetail(RagCallRead, RagExchange):
    pass
