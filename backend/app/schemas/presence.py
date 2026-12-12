"""A member's state as the people around them see it (#3902)."""

from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, Field, ValidationInfo, field_validator, model_validator

from app.db.models.user_status import TEXT_LENGTH
from app.schemas.base import BaseSchema
from app.schemas.conversation import ChatPerson

MAX_PEOPLE = 100
"""How many people one `GET /presence` may ask about: a page of faces, not a directory
dump. The ids travel in the query string, and 100 of them (about 4.6 KB) stay inside
the 8 KB request line the shipped nginx accepts; 200 would be answered with a 414."""

PersonState = Literal["available", "focus", "meeting", "away", "offline"]
"""Focus and Away are set by hand and show until they end, online or not. Then
`meeting` while their connected calendar says they are busy, until the block ends.
Otherwise `available` while a console of theirs is open in this organization, and
`offline` five minutes after the last one closed."""

StatusState = Literal["focus", "away"]

STATUS_LASTS_AT_MOST: dict[str, timedelta] = {
    "focus": timedelta(hours=24),
    "away": timedelta(days=30),
}
"""Focus is a block of the working day. Away is a short absence; a longer one is an
away period, which #3899 owns."""


class PersonPresence(BaseSchema):
    user_id: UUID
    state: PersonState
    until: datetime | None = Field(
        default=None, description="When Focus, Away or the meeting ends."
    )
    text: str | None = Field(default=None, description="The line they wrote with it.")


class PersonPresenceList(BaseSchema):
    items: list[PersonPresence]


class StatusUpdate(BaseSchema):
    """Focus or Away, until a moment within the state's bound."""

    state: StatusState
    until: AwareDatetime
    text: str | None = Field(default=None, max_length=TEXT_LENGTH)

    @field_validator("until")
    @classmethod
    def _ends_in_the_future_within_its_bound(
        cls, until: datetime, info: ValidationInfo
    ) -> datetime:
        now = datetime.now(UTC)
        if until <= now:
            raise ValueError("A status must end in the future")
        state = info.data.get("state")
        if state is not None and until - now > STATUS_LASTS_AT_MOST[state]:
            raise ValueError(
                "Focus lasts at most 24 hours" if state == "focus" else "Away lasts at most 30 days"
            )
        return until

    @field_validator("text")
    @classmethod
    def _blank_is_none(cls, text: str | None) -> str | None:
        return text or None


class ViewingFrame(BaseSchema):
    """What a console tab sends on `/ws/events` to say where it is in a table.

    Sent whenever that changes and every `table_viewers.HEARTBEAT_SECONDS` while it
    stays. No `table_id` says the tab left the table it was on. A cell is a cell of a
    record, and a record is a record of the table, so neither comes without the other.
    """

    type: Literal["viewing"]
    table_id: UUID | None = None
    record_id: UUID | None = None
    column_id: UUID | None = None

    @model_validator(mode="after")
    def _nested(self) -> ViewingFrame:
        if self.record_id is not None and self.table_id is None:
            raise ValueError("A record is open only inside its table")
        if self.column_id is not None and self.record_id is None:
            raise ValueError("A cell is edited only inside its record")
        return self


class TableViewer(ChatPerson):
    """Somebody with the table open, and where in it they are."""

    record_id: UUID | None = Field(default=None, description="The record they have open")
    column_id: UUID | None = Field(
        default=None, description="The column of that record whose cell they are editing"
    )


class TableViewerList(BaseSchema):
    """Who has the table open, most recently active first, the caller included."""

    items: list[TableViewer]
