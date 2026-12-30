"""What an assistant turn contained, in the order it happened.

A turn is a sequence: the model reasons, writes, calls a tool, writes again. The
message row records the pieces - `content`, `thinking`, `tool_calls` - and until
this existed it recorded no order, so a client replaying a conversation had to
invent one. The only order it could invent was reasoning, then every tool, then
the answer, which is not what a multi-step turn looks like: an introduction
written before the tools ran had nowhere to live in a single `content` column and
was dropped, and the summary written after them reappeared above the work it
described.

So the order is collected here, as the events are streamed, and stored beside the
text. The sequence the client watched is the sequence the client reloads. This is
also why it accumulates the text itself rather than sitting beside a second pair
of lists doing the same thing: two collectors over one stream are two things to
keep in step, and the ordering is only true if there is one.
"""

from dataclasses import dataclass, field
from uuid import UUID

from app.schemas.conversation import MessageFileSource, MessagePart


@dataclass(frozen=True, slots=True)
class TimelineMark:
    """A point in a turn's timeline: how many parts, the last one's length, the seal."""

    parts: int
    last_text: int | None
    sealed: bool


@dataclass
class TurnTimeline:
    """The turn's parts as they arrive, and the text they add up to.

    Consecutive deltas of the same kind are one part. A model streams a sentence
    as a dozen `text_delta` frames, and a part per frame would be a dozen bubbles
    where the client showed one - so a part is opened by a change of kind, not by
    a frame.
    """

    parts: list[MessagePart] = field(default_factory=list)
    file_source: MessageFileSource | None = None
    _sealed: bool = field(default=False, repr=False)
    """Whether the open part ended with the model response that wrote it."""

    def add_text(self, delta: str) -> None:
        """Extend the open text part, or open one."""
        self._append("text", delta)

    def next_response(self) -> None:
        """Close the open part: the model is writing a new response.

        Two responses used to meet only across a tool call, whose part kept their
        text apart. A tool run in the background (#2108) answers as a message
        instead, so the text written while it ran and the text written once it
        returned arrived back to back and ran together mid-sentence.
        """
        self._sealed = True

    def add_thinking(self, delta: str) -> None:
        """Extend the reasoning exactly as streamed; deltas may split a word.

        `next_response` seals distinct model responses. Their separate parts are
        joined for the flat trace by `thinking`, never between individual deltas.
        """
        self._append("thinking", delta)

    def add_tool(self, tool_call_id: str) -> None:
        """Record a tool call at this point in the turn.

        The id only. The arguments and the result are a `tool_calls` row, and a
        copy of them here is a copy that disagrees the first time one is re-run.
        """
        self.parts.append(MessagePart(type="tool", tool_call_id=tool_call_id))

    def add_ask_user(self, question: str, answer: str, asked_by: str | None = None) -> None:
        """Record a question put to the person and the answer it acted on.

        Its own entry, never coalesced, because it carries a payload with no other
        home: text lands in `content`, reasoning in `thinking`, a tool call in its
        `tool_calls` row, but a mid-turn question and its answer would vanish on
        reload without this (#502).

        Args:
            question: What was asked.
            answer: What the person answered, as it was rendered back to the agent.
            asked_by: The delegate that asked, or `None` where the main agent
                asked it itself. A replayed transcript reads differently for the
                two, and until #1042 there was no way to tell them apart (#1042).
        """
        self.parts.append(
            MessagePart(type="ask_user", question=question, answer=answer, asked_by=asked_by)
        )

    def add_steer(self, text: str, *, author: UUID, name: str | None = None) -> None:
        """Record what a person added mid-run, where it reached the model (#2087).

        Never coalesced: two corrections are two moments in the turn.

        Args:
            text: Their words.
            author: Who wrote them.
            name: What the model was told to call them, for somebody else in the room.
        """
        self.parts.append(
            MessagePart(type="steer", text=text, author_user_id=author, author_name=name)
        )

    def mark(self) -> TimelineMark:
        """Where the turn stands now, for `rewind` to return to."""
        last = self.parts[-1].text if self.parts else None
        return TimelineMark(len(self.parts), None if last is None else len(last), self._sealed)

    def rewind(self, mark: TimelineMark) -> None:
        """Drop what was recorded after `mark`: a model response that another replaced.

        The part open at the mark is cut back to the length it had, so a response
        that extended the previous one's reasoning loses only what it added. A
        correction recorded since stays: it reached the model whichever response
        stands.
        """
        steers = [part for part in self.parts[mark.parts :] if part.type == "steer"]
        del self.parts[mark.parts :]
        if self.parts and mark.last_text is not None:
            last = self.parts[-1]
            last.text = (last.text or "")[: mark.last_text]
        self.parts.extend(steers)
        self._sealed = mark.sealed

    def _append(self, kind: str, delta: str) -> None:
        open_part = self.parts[-1] if self.parts else None
        sealed, self._sealed = self._sealed, False
        if open_part is not None and open_part.type == kind and not sealed:
            open_part.text = (open_part.text or "") + delta
            return
        self.parts.append(MessagePart(type=kind, text=delta))  # ty: ignore[invalid-argument-type]

    @property
    def text(self) -> str:
        """Everything the model wrote, in order, with the tools between removed.

        What the client was shown as `text_delta`, which is what a turn that never
        finished is written down as - there is no result to write instead.
        """
        return "".join(part.text or "" for part in self.parts if part.type == "text")

    @property
    def thinking(self) -> str | None:
        """The reasoning trace, or None when the model produced none.

        None rather than an empty string: the column means "this model does not
        reason" or "it did not this time", and an empty string renders as an
        empty pane somebody can open.
        """
        joined = " ".join(part.text for part in self.parts if part.type == "thinking" and part.text)
        return joined or None

    def stored(self) -> list[MessagePart] | None:
        """The timeline to persist, or None when there is no order worth recording.

        A turn of one part has no sequence to preserve - the row's own columns say
        everything it contained - and writing one would put a JSONB array on every
        plain question-and-answer in the deployment to record that the answer came
        after the question.

        The exception is a lone `ask_user` part: it is the one kind with no column
        to fall back to, so dropping it as "a turn of one part" would lose the
        question and the answer outright (#502).
        """
        # Tool output can carry file links even when no prose followed it.
        if self.file_source is not None and any(part.type == "tool" for part in self.parts):
            self.parts[0].file_source = self.file_source
            return self.parts
        if len(self.parts) > 1:
            return self.parts
        if self.parts and self.parts[0].type in ("ask_user", "steer"):
            return self.parts
        return None
