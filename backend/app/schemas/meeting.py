"""Meeting capture: the capability's configuration and what its tools report (#2093)."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.base import BaseSchema


class GoogleMeetConfig(BaseModel):
    """How an agent's notetaker shows up in a Google Meet or Microsoft Teams call and how long it stays."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    guest_name: str = Field(
        default="AgenticOS notetaker",
        min_length=1,
        max_length=100,
        title="Guest name",
        description="The name the bot asks to join with. Everyone in the call sees it; say it is a notetaker.",
    )
    max_duration_minutes: int = Field(
        default=120,
        ge=5,
        le=1440,
        title="Longest stay (minutes)",
        description="The bot leaves after this long even if the call goes on. The deployment's own limit applies when it is lower.",
    )
    lobby_timeout_seconds: int = Field(
        default=300,
        ge=30,
        le=3600,
        title="Waiting-room timeout (seconds)",
        description="How long the bot waits for the host to let it in before it gives up.",
    )
    caption_language: str | None = Field(
        default=None,
        max_length=64,
        title="Caption language",
        description="Google Meet only: the spoken language as Meet's caption settings name it, such as Polish or German. Empty keeps Meet's default, English. Teams captions keep the meeting's own spoken language.",
    )
    record_audio: bool = Field(
        default=True,
        title="Record audio for transcription",
        description="Keep the call's audio for a few days to transcribe it with the organization's speech to text: live when the call shows no captions, and once more after it ends. Off, the transcript is the live captions only.",
    )


class MeetingRead(BaseSchema):
    """One capture as a tool reports it: no sandbox, run or member identifiers."""

    id: UUID
    platform: str
    url: str
    status: str
    guest_name: str
    captions_on: bool
    chat_notice_sent: bool | None
    joined_as_account: bool | None
    caption_language: str | None
    caption_language_applied: bool
    transcript_lines: int
    records_audio: bool
    final_status: str | None
    current_version: int
    leave_reason: str | None
    error: str | None
    created_at: datetime
    joined_at: datetime | None
    last_caption_at: datetime | None
    stop_requested_at: datetime | None
    ended_at: datetime | None
