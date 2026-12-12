"""What came of a run, reported after it ended (#3959)."""

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import Field, field_validator

from app.schemas.base import BaseSchema

OutcomeVerdict = Literal["good", "bad", "neutral"]


class RunOutcomeCreate(BaseSchema):
    """One outcome to attach to a run. Reporting a label again replaces it."""

    label: str = Field(
        min_length=1,
        max_length=60,
        description="What the outcome is about, such as `reply_received` or `deal_won`; "
        "stored lower case with underscores",
    )
    verdict: OutcomeVerdict = Field(
        description="`bad` counts against the run as a down-rating does, `good` for it"
    )
    value: Decimal | None = Field(
        default=None, description="A measured amount, such as the deal's size or minutes saved"
    )
    note: str | None = Field(
        default=None, max_length=1000, description="What happened, in a sentence or two"
    )
    observed_at: datetime | None = Field(
        default=None, description="When it happened; defaults to now"
    )

    @field_validator("label")
    @classmethod
    def _slug(cls, label: str) -> str:
        slug = "_".join("".join(c if c.isalnum() else " " for c in label.lower()).split())
        if not slug:
            raise ValueError("A label needs at least one letter or digit")
        return slug


class RunOutcomeRead(BaseSchema):
    id: UUID
    run_id: UUID
    agent_id: UUID
    label: str
    verdict: OutcomeVerdict
    value: Decimal | None
    note: str | None
    source: Literal["api", "tool"]
    reported_by_user_id: UUID | None
    observed_at: datetime
    created_at: datetime


class RunOutcomeList(BaseSchema):
    items: list[RunOutcomeRead]
    total: int
