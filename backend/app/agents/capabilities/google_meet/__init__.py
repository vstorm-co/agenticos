"""A listen-only notetaker that joins a Google Meet or Microsoft Teams call and keeps its live captions."""

from app.agents.capabilities._registry import CapabilityBuildContext, CapabilityToolInfo, register
from app.schemas.meeting import GoogleMeetConfig

from ._capability import GoogleMeet

__all__ = ["GoogleMeet"]


@register(
    id="google_meet",
    name="Meeting notetaker",
    category="channels",
    description="Send a visible, listen-only notetaker into a Google Meet or Microsoft Teams call to keep its live captions as a transcript.",
    config_schema=GoogleMeetConfig,
    tools=(
        CapabilityToolInfo(
            id="meet_join",
            description="Send a listen-only notetaker into a Google Meet or Microsoft Teams call to keep its live captions.",
            side_effecting=True,
        ),
        CapabilityToolInfo(
            id="meet_status",
            description="Read where the notetaker is and how much it has captured.",
            read_only=True,
        ),
        CapabilityToolInfo(
            id="meet_transcript",
            description="Read the meeting's transcript: the call's live captions, one settled line per row.",
            read_only=True,
        ),
        CapabilityToolInfo(
            id="meet_leave",
            description="Call the notetaker out of the meeting.",
            # It ends a stay another run may have started, so a reviewed routine asks first.
            side_effecting=True,
        ),
        CapabilityToolInfo(
            id="meet_delete",
            description="Delete a meeting the notetaker has left, with its whole transcript.",
            side_effecting=True,
            # It cannot be undone, and a caption read just before could ask for it.
            always_requires_approval=True,
        ),
    ),
)
def _build(ctx: CapabilityBuildContext) -> GoogleMeet:
    config = ctx.config
    if not isinstance(config, GoogleMeetConfig):
        config = GoogleMeetConfig()
    return GoogleMeet(config=config)
