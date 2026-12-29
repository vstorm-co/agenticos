"""Milestones emitted by the document indexing pipeline."""

from typing import Literal, Protocol, TypedDict

type IngestionProgressStage = Literal[
    "waiting", "parsing", "reading_pages", "describing_pictures", "indexing"
]


class IngestionProgressReporter(Protocol):
    async def __call__(
        self,
        stage: IngestionProgressStage,
        /,
        completed: int | None = None,
        total: int | None = None,
    ) -> None: ...


class IngestionProgressSnapshot(TypedDict):
    stage: IngestionProgressStage
    completed: int | None
    total: int | None
    milestone_at: str
    dispatch_attempt: int
    queue_attempt: int
