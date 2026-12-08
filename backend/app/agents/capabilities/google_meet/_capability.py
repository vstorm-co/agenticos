"""The Google Meet notetaker, configured once per agent."""

from dataclasses import dataclass

from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.toolsets import FunctionToolset

from app.agents.deps import AgentDeps
from app.schemas.meeting import GoogleMeetConfig

from ._toolset import GoogleMeetTools


@dataclass
class GoogleMeet(AbstractCapability[AgentDeps]):
    config: GoogleMeetConfig

    def get_instructions(self) -> str:
        return (
            "meet_join sends a visible notetaker into a Google Meet call to keep its live captions. "
            "Sent from a private chat by a member who kept a Google sign-in in the agent's web "
            "browser, it joins as their Google account; otherwise it is a guest named "
            f"{self.config.guest_name!r}, and Google refuses most automated guests. "
            "It never speaks, shares or chats, and the host usually has to let it in, "
            "so report that it was sent, not that it joined, until meet_status says in_call. "
            "Join only a meeting the member gave you the link to. The transcript is Meet's captions, "
            "so names and words can be wrong; say so when it matters. Read it with meet_transcript "
            "and call the bot back with meet_leave."
        )

    def get_toolset(self) -> FunctionToolset[AgentDeps]:
        return GoogleMeetTools(self.config).get_toolset()
