"""An existing file shown as a card, by where it is kept rather than as a copy (#3686).

A card names the file's origin - the project, the agent workspace, or the App
task that keeps it (#3712) - and its path there. It grants nothing: opening or downloading it goes through that
origin's own routes, which check the reader's access every time, so a revoked
grant or a deleted file is refused by the same check Files applies.
"""

from typing import Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from app.schemas.base import BaseSchema


class PresentedFileOrigin(BaseSchema):
    """Where the file is kept: one project's files, one agent workspace, or one App task."""

    kind: Literal["agent", "project", "task"]
    workspace_id: UUID | None = Field(
        default=None, description="The agent workspace, for an `agent` origin."
    )
    project_id: UUID | None = Field(
        default=None, description="The project, for a `project` origin."
    )
    task_id: UUID | None = Field(
        default=None,
        description="The App task, for a `task` origin: a personal task's own files, whose "
        "path is `<file id>/<name>`.",
    )

    @model_validator(mode="after")
    def names_its_location(self) -> Self:
        named = {
            "agent": self.workspace_id,
            "project": self.project_id,
            "task": self.task_id,
        }
        if named[self.kind] is None or any(
            value is not None for kind, value in named.items() if kind != self.kind
        ):
            raise ValueError(f"A {self.kind} origin names exactly its own location")
        return self


class PresentedFile(BaseSchema):
    """One existing file, as a card refers to it."""

    origin: PresentedFileOrigin
    path: str = Field(min_length=1, max_length=4096, description="The path inside its origin.")
    name: str = Field(min_length=1, max_length=512)
    size: int | None = Field(default=None, ge=0)


class PresentedFileResult(BaseSchema):
    """What `present_file` answers: the reference the console draws, and the model's note."""

    presented_file: PresentedFile
    note: str
