"""Server-owned identity of a call, independent of its model-facing name."""

from dataclasses import dataclass
from typing import Literal

from pydantic_ai.tools import ToolUIVisibility

type PresentationKind = Literal["draft", "generic", "platform"]


@dataclass(frozen=True)
class ToolIdentity:
    """What the server knows about a call that its model-facing name does not say.

    Attributes:
        tool_id: The registry's stable id, for a platform-owned tool.
        presentation_kind: Which renderer a client may pick for it.
        ui_visibility: What the people using the agent see of the call; `None` is public.
    """

    tool_id: str | None = None
    presentation_kind: PresentationKind | None = None
    ui_visibility: ToolUIVisibility | None = None

    def wire(self) -> dict[str, str]:
        return {
            key: value
            for key, value in {
                "tool_id": self.tool_id,
                "presentation_kind": self.presentation_kind,
                "ui_visibility": self.ui_visibility,
            }.items()
            if value is not None
        }


GENERIC_TOOL = ToolIdentity(presentation_kind="generic")
