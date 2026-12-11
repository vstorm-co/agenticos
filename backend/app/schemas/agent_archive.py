"""What archiving an agent stops, and turning those things back on after a restore."""

from typing import Literal
from uuid import UUID

from pydantic import Field

from app.schemas.base import BaseSchema

ArchiveStopKind = Literal["routine", "watch", "eval_suite", "exposure", "embed", "task"]

ArchiveStopBlock = Literal["creator_only", "owner_at_limit", "not_permitted", "task_cancelled"]
"""Why the viewer cannot turn an item on from the card.

`creator_only`: a routine acting as its creator, which only they resume.
`owner_at_limit`: a watch left archived on restore because its owner already has
as many as allowed. `not_permitted`: the item's own permission (publishing the
agent, for a binding or an embed). `task_cancelled`: a planned task the archive
cancelled, which is scheduled again from its board rather than turned on.
"""


class ArchiveItem(BaseSchema):
    kind: ArchiveStopKind
    id: UUID
    name: str
    table_id: UUID | None = Field(
        default=None, description="For a task, the table of the board it is on; otherwise null"
    )


class ArchiveDelegator(BaseSchema):
    id: UUID
    name: str


class ArchiveImpact(BaseSchema):
    """What archiving this agent would stop, read before somebody confirms."""

    counts: dict[ArchiveStopKind, int] = Field(
        description="How many of each kind is on now and would be turned off"
    )
    items: list[ArchiveItem] = Field(
        description="Each item, except other members' watches, which are only counted"
    )
    others_watches: int = Field(
        description="Other members' watches among them; a watch is its owner's alone"
    )
    hidden_tasks: int = Field(
        default=0,
        description="Planned tasks among them on boards the caller cannot see; counted, never named",
    )
    delegators: list[ArchiveDelegator] = Field(
        default_factory=list,
        description="Live agents whose current or environment-pinned version delegates to this "
        "one; their runs fail while it is archived",
    )
    hidden_delegators: int = Field(
        default=0,
        description="Delegating agents whose configuration the caller cannot read; counted, "
        "never named",
    )


class ArchiveStopRead(ArchiveItem):
    can_enable: bool = Field(description="Whether this caller may turn it on from the card")
    blocked: ArchiveStopBlock | None = Field(
        default=None, description="Why not, when `can_enable` is false"
    )


class ArchiveStopList(BaseSchema):
    items: list[ArchiveStopRead] = Field(
        description="Each item still off, except other members' watches, which are only counted"
    )
    total: int
    others_watches: int = Field(
        description="Other members' watches still off; only their owners turn them on"
    )
    hidden_tasks: int = Field(
        default=0,
        description="Cancelled tasks on boards the caller cannot see; counted, never named",
    )


class ArchiveStopEnable(BaseSchema):
    ids: list[UUID] | None = Field(
        default=None,
        max_length=200,
        description="The items to turn on; null turns on every one the caller may",
    )


class ArchiveStopOutcome(BaseSchema):
    kind: ArchiveStopKind
    id: UUID
    enabled: bool
    reason: str | None = Field(
        default=None, description="Why it was not turned on, in the platform's own words"
    )


class ArchiveStopEnableResult(BaseSchema):
    items: list[ArchiveStopOutcome]
