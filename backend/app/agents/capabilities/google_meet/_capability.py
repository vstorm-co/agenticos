"""The meeting notetaker for Google Meet and Microsoft Teams, configured once per agent."""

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
        guest = (
            f"a guest named {self.config.guest_name!r}"
            if self.config.guest_name
            else "a guest with your own name"
        )
        return (
            "meet_join sends a visible notetaker into a Google Meet or Microsoft Teams call to keep "
            f"its live captions. In Teams it always joins as {guest}. Into Google Meet, sent from a "
            "private chat by a member "
            "who kept a Google sign-in in the agent's web browser, it tries to join as their Google account - say it joined as that account "
            f"only once meet_status shows joined_as_account true; otherwise it is {guest}, and "
            "Google refuses most automated guests. "
            "It never speaks or shares its screen"
            + (
                ", and its camera shows your avatar with what it is doing"
                if self.config.show_avatar
                else ""
            )
            + "; once let in, it writes one notice in the "
            "call's chat that the call is transcribed, and meet_status says whether the chat "
            "shows it - when it does not, tell the member to inform the participants. "
            "The host usually has to let it in, "
            "so report that it was sent, not that it joined, until meet_status says in_call. "
            "Join only a meeting the member gave you the link to. The transcript is the call's captions"
            + (
                ", or speech to text on its recorded audio where the call shows none"
                if self.config.record_audio
                else ""
            )
            + ", so names and words can be wrong; say so when it matters. "
            + (
                "While it is in the call, anyone there can mention it in the chat to ask you "
                "something, and it writes your answer there; you answer those in runs of their "
                "own, as the member who sent it, and a step that needs approval waits for them. "
                if self.config.answer_in_chat
                else ""
            )
            + "Read it with meet_transcript "
            "and call the bot back with meet_leave. Delete a meeting with meet_delete only when the "
            "member asks; it cannot be undone."
        )

    def get_toolset(self) -> FunctionToolset[AgentDeps]:
        return GoogleMeetTools(self.config).get_toolset()
