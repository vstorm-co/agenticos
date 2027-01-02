"""One Activity row per model call and the on-demand, bounded exchange."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, JsonValue

from app.db.models.rag_model_call import RagOperation
from app.schemas.agent_run import AgentRunRead, RunsLeftOutRead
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


class ActivityRun(BaseSchema):
    kind: Literal["run"] = "run"
    run: AgentRunRead


class ActivityCall(BaseSchema):
    kind: Literal["call"] = "call"
    call: RagCallRead


class ActivityFeed(BaseSchema):
    """Agent runs and model calls in one order."""

    items: list[Annotated[ActivityRun | ActivityCall, Field(discriminator="kind")]]
    total: int
    background_left_out: RunsLeftOutRead | None = Field(
        default=None,
        description=(
            "What `include_background=false` leaves out of the runs. "
            "Null when the list was not asked to leave it out"
        ),
    )


class RagExchange(BaseSchema):
    request: JsonValue
    response: JsonValue


class RagCallDetail(RagCallRead, RagExchange):
    pass
