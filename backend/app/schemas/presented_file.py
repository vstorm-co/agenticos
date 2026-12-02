"""An existing file shown as a card, by where it is kept rather than as a copy (#3686).

A card names the file's origin - the project, or the agent workspace - and its
path there. It grants nothing: opening or downloading it goes through that
origin's own routes, which check the reader's access every time, so a revoked
grant or a deleted file is refused by the same check Files applies.
"""

from typing import Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from app.schemas.base import BaseSchema


class PresentedFileOrigin(BaseSchema):
    """Where the file is kept: one project's files, or one agent workspace."""

    kind: Literal["agent", "project"]
    workspace_id: UUID | None = Field(
        default=None, description="The agent workspace, for an `agent` origin."
    )
    project_id: UUID | None = Field(
        default=None, description="The project, for a `project` origin."
    )

    @model_validator(mode="after")
    def names_its_location(self) -> Self:
        if self.kind == "agent" and (self.workspace_id is None or self.project_id is not None):
            raise ValueError("An agent origin names exactly its workspace")
        if self.kind == "project" and (self.project_id is None or self.workspace_id is not None):
            raise ValueError("A project origin names exactly its project")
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
