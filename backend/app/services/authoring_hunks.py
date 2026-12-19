"""Where a proposed change lands in a draft, and whether it still can.

Pure functions over text and specs, so the rules can be read and tested apart
from the database.

**An instructions hunk is anchored by position, not by its text alone.** The
same line can occur twice, and an insertion has no text to find, so a hunk
keeps where its passage sat when it was proposed and the characters around it.
It applies where that anchor still resolves: the same passage with the same
surroundings, or - when the passage has moved - the only place the passage now
occurs. Anything else is *stale*: the passage is gone, changed or ambiguous, and
the hunk is never applied silently or in the wrong place.

**A proposed passage is found as the model copied it.** A model copying a
passage straightens a curly quote, drops the backticks around a name or joins
two lines; the passage is then looked for with those differences evened out on
both sides, and the hunk keeps the draft's own characters. It must still occur
exactly once - evening out never decides between two places.

**Undo is anchored the same way**, on what Accept wrote: a person who edited the
accepted text by hand has made a newer decision, and Undo refuses to reverse it.

**A tool hunk compares the binding with what it read.** The name and
description overrides the proposal was computed against must still be the
draft's, or a newer manual edit would be overwritten. A field hunk does the same
with the value it read, through :mod:`app.services.authoring_fields`.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from app.agents.capabilities import ToolOverride
from app.agents.capabilities.skills import SkillBody
from app.agents.spec import AgentSpec
from app.core.exceptions import BadRequestError
from app.core.redaction import holds_credential
from app.db.models.authoring import HunkKind, HunkStatus, SpecProposalHunk
from app.schemas.authoring import InstructionChange, Rejection
from app.schemas.skill import SkillCreate
from app.services import authoring_fields

CONTEXT_CHARS = 60
"""How much surrounding text an anchor keeps on either side."""

MOVED_MIN_CHARS = 40
"""How long a passage must be to be followed to a new place once its surroundings changed;
a whole line is followed at any length."""

_BREAKS = ("\n", "\r\n")


@dataclass(frozen=True)
class Anchor:
    """Where an instructions passage sat, and what surrounded it.

    An empty `before` means the passage started the text; an empty `after`,
    that it ended it.
    """

    old_text: str
    before: str
    after: str


_SAME = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201a": "'",
        "\u201b": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u201e": '"',
        "\u201f": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u2212": "-",
        "\u00a0": " ",
    }
)
_SPACE = re.compile(r"\s+")


def _evened(text: str) -> tuple[str, list[int]]:
    """`text` as compared loosely, and where each of its characters came from.

    Quotes and dashes become plain, backticks go, and every run of whitespace is
    one space; `positions[i]` is the index in `text` of the evened character `i`.
    """
    characters: list[str] = []
    positions: list[int] = []
    for index, character in enumerate(text.translate(_SAME)):
        if character == "`":
            continue
        if _SPACE.fullmatch(character):
            if characters and characters[-1] == " ":
                continue
            character = " "
        characters.append(character)
        positions.append(index)
    return "".join(characters), positions


def _place(text: str, passage: str) -> tuple[int, int] | Rejection:
    """Where `passage` sits in `text`, as `(start, end)` in `text`'s own characters."""
    exact = _occurrences(text, passage)
    if len(exact) == 1:
        return exact[0], exact[0] + len(passage)
    if exact:
        return Rejection.AMBIGUOUS_ANCHOR
    evened, positions = _evened(text)
    needle, _ = _evened(passage)
    needle = needle.strip()
    found = _occurrences(evened, needle) if needle else []
    if len(found) > 1:
        return Rejection.AMBIGUOUS_ANCHOR
    if not found:
        return Rejection.UNANCHORED
    return positions[found[0]], positions[found[0] + len(needle) - 1] + 1


def evened(text: str) -> str:
    """`text` as `mentions` compares it, for checking many passages against one text."""
    return _evened(text)[0]


def mentioned(evened_text: str, passage: str) -> bool:
    """Whether `passage` occurs in a text already put through :func:`evened`."""
    needle = _evened(passage)[0].strip()
    return bool(needle) and needle in evened_text


def mentions(text: str, passage: str) -> bool:
    """Whether `passage` occurs in `text`, compared as loosely as an anchor is."""
    return mentioned(evened(text), passage)


COPY_SPAN = 200
"""How many characters an agent's text may share with one of its skills before it is a copy."""


def copies(text: str, source: str, *, already: str = "") -> bool:
    """Whether `text` repeats a :data:`COPY_SPAN` stretch of `source` that `already` lacks.

    Compared as loosely as an anchor is, and without case. `already` is what the
    text replaces or joins, so a passage that was there before is not counted.
    """
    copied, held = evened(text).casefold(), evened(already).casefold()
    body = evened(source).casefold()
    return any(
        (span := copied[start : start + COPY_SPAN]) in body and span not in held
        for start in range(len(copied) - COPY_SPAN + 1)
    )


def _occurrences(text: str, needle: str) -> list[int]:
    found: list[int] = []
    start = text.find(needle)
    while start != -1:
        found.append(start)
        start = text.find(needle, start + 1)
    return found


def anchor_change(base: str, change: InstructionChange) -> dict[str, Any] | Rejection:
    """The hunk columns for a change to `base`, or why it cannot be anchored.

    A replaced passage must occur exactly once; an insertion follows a passage
    that occurs exactly once, or ends the text. A change that changes nothing
    is not a change. The hunk holds the passage as `base` has it, so applying it
    later finds the draft's own characters.
    """
    if change.old_text == change.new_text:
        return Rejection.NO_CHANGE
    if change.old_text:
        placed = _place(base, change.old_text)
        if isinstance(placed, Rejection):
            return placed
        start, end = placed
    elif change.after:
        placed = _place(base, change.after)
        if isinstance(placed, Rejection):
            return placed
        start = end = placed[1]
    else:
        start = end = len(base)
    if base[start:end] == change.new_text:
        return Rejection.NO_CHANGE
    return {
        "base_start": start,
        "base_end": end,
        "context_before": base[max(0, start - CONTEXT_CHARS) : start],
        "context_after": base[end : end + CONTEXT_CHARS],
        "old_text": base[start:end],
        "new_text": change.new_text,
    }


def locate(text: str, anchor: Anchor) -> int | None:
    """Where `anchor`'s passage starts in `text`, or `None` when it does not resolve."""
    if anchor.old_text:
        positions = _occurrences(text, anchor.old_text)
        exact = [position for position in positions if all(_sides(text, position, anchor))]
        if len(exact) == 1:
            return exact[0]
        if len(positions) == 1 and _moved(text, positions[0], anchor):
            return positions[0]
        return None
    candidates = (
        [p + len(anchor.before) for p in _occurrences(text, anchor.before)]
        if anchor.before
        else [0]
    )
    exact = [position for position in candidates if all(_sides(text, position, anchor))]
    return exact[0] if len(exact) == 1 else None


def _sides(text: str, position: int, anchor: Anchor) -> tuple[bool, bool]:
    """Whether the text before and the text after `anchor`'s passage at `position` are
    still what surrounded it."""
    end = position + len(anchor.old_text)
    before = text[:position].endswith(anchor.before) if anchor.before else position == 0
    after = text[end:].startswith(anchor.after) if anchor.after else end == len(text)
    return before, after


def _moved(text: str, position: int, anchor: Anchor) -> bool:
    """Whether the one occurrence of a passage whose surroundings changed is that passage.

    A short phrase, such as an amount, can stand in another sentence that only holds
    the same characters. A passage at least `MOVED_MIN_CHARS` long is taken to be the
    one that moved, and so is a whole line found as a whole line. A passage that still
    has one side of its surroundings is where a neighbouring change, accepted before
    it, left it.
    """
    passage = anchor.old_text
    if len(passage) >= MOVED_MIN_CHARS or any(_sides(text, position, anchor)):
        return True
    end = position + len(passage)
    was_line = _whole_lines(
        passage,
        starts_line=not anchor.before or anchor.before.endswith("\n"),
        ends_line=not anchor.after or anchor.after.startswith(_BREAKS),
    )
    is_line = _whole_lines(
        passage,
        starts_line=position == 0 or text[position - 1] == "\n",
        ends_line=end == len(text) or text.startswith(_BREAKS, end),
    )
    return was_line and is_line


def _whole_lines(passage: str, *, starts_line: bool, ends_line: bool) -> bool:
    return (
        bool(passage.strip())
        and (starts_line or passage.startswith(_BREAKS))
        and (ends_line or passage.endswith("\n"))
    )


def _proposed(hunk: SpecProposalHunk) -> Anchor:
    return Anchor(hunk.old_text, hunk.context_before, hunk.context_after)


def _accepted(hunk: SpecProposalHunk) -> Anchor:
    return Anchor(hunk.accepted_text or "", hunk.context_before, hunk.context_after)


def apply_text(text: str, hunk: SpecProposalHunk, replacement: str) -> str | None:
    """`text` with the hunk's passage replaced by `replacement`, or `None` when stale."""
    position = locate(text, _proposed(hunk))
    if position is None:
        return None
    return text[:position] + replacement + text[position + len(hunk.old_text) :]


def undo_text(text: str, hunk: SpecProposalHunk) -> str | None:
    """`text` with what Accept wrote put back as it was, or `None` when that no longer stands."""
    accepted = _accepted(hunk)
    position = locate(text, accepted)
    if position is None:
        return None
    return text[:position] + hunk.old_text + text[position + len(accepted.old_text) :]


def current_override(
    spec: AgentSpec, capability_id: str, tool_id: str
) -> tuple[int | None, str | None, str | None]:
    """Where the capability is bound, and the tool's name and description overrides.

    The index is `None` when the draft does not bind the capability at all.
    """
    for index, binding in enumerate(spec.capabilities):
        if binding.id == capability_id:
            override = binding.tool_overrides.get(tool_id)
            if override is None:
                return index, None, None
            return index, override.name, override.description
    return None, None, None


def _with_override(
    spec: AgentSpec, index: int, tool_id: str, name: str | None, description: str | None
) -> tuple[AgentSpec, ToolOverride]:
    """`spec` with the tool's name and description set, and the override it now holds.

    A proposal changes prompt surface only, so whatever else the override holds -
    who sees the tool's calls - is kept as the author set it.
    """
    binding = spec.capabilities[index]
    overrides = dict(binding.tool_overrides)
    override = overrides.get(tool_id, ToolOverride()).model_copy(
        update={"name": name, "description": description}
    )
    if override == ToolOverride():
        overrides.pop(tool_id, None)
    else:
        overrides[tool_id] = override
    capabilities = list(spec.capabilities)
    capabilities[index] = binding.model_copy(update={"tool_overrides": overrides})
    return spec.model_copy(update={"capabilities": capabilities}), override


def apply_tool(spec: AgentSpec, hunk: SpecProposalHunk) -> tuple[AgentSpec, dict[str, str]] | None:
    """`spec` with the hunk's override written, and that override - or `None` when stale."""
    tool_id = hunk.tool_id or ""
    index, name, description = current_override(spec, hunk.capability_id or "", tool_id)
    if index is None or (name, description) != (hunk.base_name, hunk.base_description):
        return None
    changed, override = _with_override(
        spec,
        index,
        tool_id,
        hunk.new_name if hunk.new_name is not None else name,
        hunk.new_description if hunk.new_description is not None else description,
    )
    return changed, {
        key: value
        for key, value in override.model_dump(exclude_none=True).items()
        if key in ("name", "description")
    }


def undo_tool(spec: AgentSpec, hunk: SpecProposalHunk) -> AgentSpec | None:
    """`spec` with the tool's override as the proposal found it, or `None` when it moved since."""
    tool_id = hunk.tool_id or ""
    index, name, description = current_override(spec, hunk.capability_id or "", tool_id)
    accepted = hunk.accepted_override or {}
    if index is None or (name, description) != (accepted.get("name"), accepted.get("description")):
        return None
    return _with_override(spec, index, tool_id, hunk.base_name, hunk.base_description)[0]


def apply_field(spec: AgentSpec, hunk: SpecProposalHunk, value: Any) -> AgentSpec | None:
    """`spec` with a field hunk's change made with `value`, or `None` when it is stale."""
    path, op = hunk.path or "", hunk.op or ""
    accepted = authoring_fields.as_accepted(path, op, value)
    return authoring_fields.apply(spec, path, op, hunk.base_value, accepted)


def undo_field(spec: AgentSpec, hunk: SpecProposalHunk) -> AgentSpec | None:
    """`spec` with an accepted field hunk reversed, or `None` when it was edited since."""
    return authoring_fields.undo(
        spec, hunk.path or "", hunk.op or "", hunk.base_value, hunk.accepted_value
    )


def apply(spec: AgentSpec, hunk: SpecProposalHunk, *, text: str | None = None) -> AgentSpec | None:
    """`spec` with one pending hunk applied, or `None` when it is stale.

    `text` replaces an instructions hunk's proposed text - the person's edit of it
    on accepting; without it, an edit made before the hunk was checked applies.
    """
    if hunk.kind == HunkKind.CREATE_SKILL.value:
        key = skill_projection_id(hunk)
        if key in spec.skill_ids:
            return None
        return spec.model_copy(update={"skill_ids": [*spec.skill_ids, key]})
    if hunk.kind == HunkKind.SPEC_FIELD.value:
        refused = authoring_fields.standing_refusal(
            hunk.path or "", hunk.op or "", hunk.base_value, hunk.new_value
        )
        return None if refused is not None else apply_field(spec, hunk, hunk.new_value)
    if hunk.kind == HunkKind.TOOL_OVERRIDE.value:
        applied = apply_tool(spec, hunk)
        return None if applied is None else applied[0]
    replacement = text if text is not None else hunk.edited_text or hunk.new_text
    instructions = apply_text(spec.instructions, hunk, replacement)
    return None if instructions is None else spec.model_copy(update={"instructions": instructions})


def skill_projection_id(hunk: SpecProposalHunk) -> UUID:
    """Stable across repeated identical proposals, so loop detection remains meaningful."""
    data = SkillCreate.model_validate(hunk.new_value)
    return uuid5(
        NAMESPACE_URL, f"agenticos:proposed-skill:{data.name}:{data.description}:{data.content}"
    )


def projected_skills(hunks: Sequence[SpecProposalHunk]) -> dict[UUID, SkillBody]:
    """Bodies of pending new skills, keyed by their proposal identity, without a write."""
    bodies: dict[UUID, SkillBody] = {}
    for hunk in hunks:
        if hunk.kind == HunkKind.CREATE_SKILL and hunk.status == HunkStatus.PENDING:
            skill = SkillCreate.model_validate(hunk.new_value)
            bodies[skill_projection_id(hunk)] = SkillBody(
                name=skill.name, description=skill.description, content=skill.content
            )
    return bodies


def as_measured(
    spec: AgentSpec, hunks: Sequence[SpecProposalHunk]
) -> tuple[AgentSpec, dict[UUID, SkillBody]]:
    """An accepted draft named the way its measured candidate was.

    Accept creates each proposed skill as a resource of its own; its check ran it
    under the proposal's identity, with the body it was proposed with. Put back,
    the draft fingerprints like the candidate exactly when it still is one.
    """
    skill_ids = list(spec.skill_ids)
    bodies: dict[UUID, SkillBody] = {}
    for hunk in hunks:
        if hunk.kind != HunkKind.CREATE_SKILL or hunk.status != HunkStatus.ACCEPTED:
            continue
        value = hunk.accepted_value
        created = UUID(value["skill_id"]) if isinstance(value, dict) else None
        if created is None or created not in skill_ids:
            continue
        key = skill_projection_id(hunk)
        skill_ids[skill_ids.index(created)] = key
        skill = SkillCreate.model_validate(hunk.new_value)
        bodies[key] = SkillBody(
            name=skill.name, description=skill.description, content=skill.content
        )
    return spec.model_copy(update={"skill_ids": skill_ids}), bodies


def undo_created_skill(spec: AgentSpec, hunk: SpecProposalHunk) -> AgentSpec | None:
    """Unbind the skill Accept created; keep the independent resource for its owner."""
    value = hunk.accepted_value
    if not isinstance(value, dict) or not isinstance(value.get("skill_id"), str):
        return None
    skill_id = UUID(value["skill_id"])
    if skill_id not in spec.skill_ids:
        return None
    return spec.model_copy(update={"skill_ids": [key for key in spec.skill_ids if key != skill_id]})


def applies(spec: AgentSpec, hunk: SpecProposalHunk) -> bool:
    """Whether a pending hunk still applies, or an accepted one can still be undone."""
    if hunk.status == HunkStatus.ACCEPTED.value:
        if hunk.kind == HunkKind.CREATE_SKILL.value:
            return undo_created_skill(spec, hunk) is not None
        if hunk.kind == HunkKind.SPEC_FIELD.value:
            return undo_field(spec, hunk) is not None
        if hunk.kind == HunkKind.TOOL_OVERRIDE.value:
            return undo_tool(spec, hunk) is not None
        return undo_text(spec.instructions, hunk) is not None
    if hunk.status == HunkStatus.PENDING.value:
        return apply(spec, hunk) is not None
    return False


QUOTES_CREDENTIAL = "This change quotes a credential; reject it or edit the text"


def hunk_quotes_credential(hunk: SpecProposalHunk) -> bool:
    """Whether anything the hunk would write, or wrote, quotes a credential: its text as a
    person left it or accepted it, a tool's new name or description, a field's value as
    proposed or accepted, or a new skill."""
    return holds_credential(
        [
            hunk.edited_text or hunk.new_text,
            hunk.accepted_text,
            hunk.new_name,
            hunk.new_description,
            hunk.new_value,
            hunk.accepted_value,
        ]
    )


def refuse_quoted_credentials(hunks: Sequence[SpecProposalHunk]) -> None:
    """Refuse to measure or apply changes when one of them quotes a credential: a check would
    run, keep and send its spec to a model with the credential in it.

    Raises:
        BadRequestError: Some of `hunks` quote a credential; `hunk_ids` names them.
    """
    quoting = [hunk.id for hunk in hunks if hunk_quotes_credential(hunk)]
    if quoting:
        raise BadRequestError(message=QUOTES_CREDENTIAL, details={"hunk_ids": quoting})


def projection(
    spec: AgentSpec, hunks: Sequence[SpecProposalHunk]
) -> tuple[AgentSpec, list[SpecProposalHunk]]:
    """The draft as it would be with every pending hunk accepted, and the hunks left out.

    Hunks apply in order, each to the result of the last; one that no longer
    resolves - stale on the draft, or overlapping one applied before it - is
    left out rather than guessed at.
    """
    projected = spec
    skipped: list[SpecProposalHunk] = []
    for hunk in hunks:
        if hunk.status != HunkStatus.PENDING.value:
            continue
        applied = apply(projected, hunk)
        if applied is None:
            skipped.append(hunk)
            continue
        projected = applied
    return projected, skipped
