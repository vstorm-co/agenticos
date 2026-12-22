"""Which files of a document are its older editions. Pure rules, read by search and preview alike."""

import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

MAX_LABEL_LENGTH = 64

_SEPARATORS = re.compile(r"[\s_-]+")
_ENDING = re.compile(r"\.[A-Za-z][A-Za-z0-9]{0,9}$")


@dataclass(frozen=True)
class GroupedFile:
    """A file with searchable chunks that is an edition of a document."""

    vector_document_id: str
    group_id: UUID
    group_name: str
    label: str
    position: int


@dataclass(frozen=True)
class KnownDocument:
    """A file with searchable chunks, as somebody may name it: an edition or a file of its own."""

    vector_document_id: str
    filename: str
    added_at: datetime
    group_id: UUID | None = None
    group_name: str | None = None
    label: str | None = None
    position: int | None = None


@dataclass(frozen=True)
class OlderEdition:
    """A stored document that a newer edition of the same document replaces in a search.

    `current_ids` are the editions searched in its place, which is what ties a
    result to the older editions that were left out for it.
    """

    document_id: str
    group_name: str
    label: str
    current_ids: tuple[str, ...]


def older_editions(files: Iterable[GroupedFile]) -> tuple[OlderEdition, ...]:
    """Every file below the highest position its group has a searchable file at.

    The one definition of "current". Files sharing the highest place - a PDF and
    a DOCX, two languages - are all current. Ordered by position within a group.
    """
    groups: dict[UUID, list[GroupedFile]] = defaultdict(list)
    for file in files:
        groups[file.group_id].append(file)
    older: list[OlderEdition] = []
    for members in groups.values():
        last = max(member.position for member in members)
        current = tuple(m.vector_document_id for m in members if m.position == last)
        older += [
            OlderEdition(
                document_id=m.vector_document_id,
                group_name=m.group_name,
                label=m.label,
                current_ids=current,
            )
            for m in sorted(members, key=lambda member: (member.position, member.label))
            if m.position != last and m.vector_document_id not in current
        ]
    return tuple(older)


def one_line(value: str) -> str:
    """Text somebody typed or a file is called, as one line with nothing unprintable in it."""
    kept = "".join(char for char in value if char.isprintable() or char.isspace())
    return " ".join(kept.split())


def name_key(name: str) -> str:
    """How a document's name is compared: case, spaces, `-` and `_` do not matter."""
    folded = unicodedata.normalize("NFKC", one_line(name)).casefold()
    return _SEPARATORS.sub(" ", folded).strip()


def without_ending(filename: str) -> str:
    """A file's name without its ending: ".10" in "rules 1.10" is not one."""
    return _ENDING.sub("", filename) or filename


def default_label(filename: str) -> str:
    """The label of a file nobody labelled: its name without the ending."""
    name = one_line(filename)
    return (without_ending(name) or "?")[:MAX_LABEL_LENGTH].strip()
