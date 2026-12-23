"""Which files of a document are its older editions. Pure rules, read by search and preview alike."""

import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import NamedTuple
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
    filename: str
    source_path: str | None
    added_at: datetime
    is_duplicate: bool = False


@dataclass(frozen=True)
class KnownDocument:
    """A file with searchable chunks, as somebody may name it: an edition or a file of its own."""

    vector_document_id: str
    filename: str
    added_at: datetime
    source_path: str | None = None
    group_id: UUID | None = None
    group_name: str | None = None
    label: str | None = None
    position: int | None = None
    is_duplicate: bool = False


class CurrentFile(NamedTuple):
    """A file that is the current edition of its document."""

    document_id: str
    filename: str
    label: str


@dataclass(frozen=True)
class OlderEdition:
    """A stored document that a newer edition of the same document replaces in a search.

    `current` are the files searched in its place, which is what ties a result to the
    older editions that were left out for it. `is_copy` is a file another one at its
    own place stands for, so there is no edition of its own to name in it.
    """

    document_id: str
    group_name: str
    label: str
    current: tuple[CurrentFile, ...]
    is_copy: bool = False

    @property
    def current_ids(self) -> tuple[str, ...]:
        return tuple(file.document_id for file in self.current)


def without_copies[File: (GroupedFile, KnownDocument)](files: Iterable[File]) -> list[File]:
    """These files of one edition, without those a later copy of the same file replaces.

    The same file is one of the same name, unless both come from a source and from
    different places in it. A PDF beside its Word original is two files.
    """
    kept: list[File] = []
    for file in sorted(files, key=lambda f: (f.added_at, f.vector_document_id), reverse=True):
        if not any(
            file.filename == other.filename
            and (
                file.source_path is None
                or other.source_path is None
                or file.source_path == other.source_path
            )
            for other in kept
        ):
            kept.append(file)
    return kept


def _standing(files: list[GroupedFile]) -> tuple[str, ...]:
    """The files that stand for one edition: all at its place but the duplicates among them."""
    originals = [file for file in files if not file.is_duplicate]
    standing = without_copies(originals) or without_copies(files)[:1]
    return tuple(file.vector_document_id for file in files if file in standing)


def older_editions(files: Iterable[GroupedFile]) -> tuple[OlderEdition, ...]:
    """Every file below the highest position its group has a searchable file at.

    The one definition of "current". Files sharing the highest place - a PDF and
    a DOCX, two languages - are all current, but of one file added twice only the
    later copy is, and a file somebody called a duplicate only where no other is
    there to be read. Ordered by position within a group.
    """
    groups: dict[UUID, list[GroupedFile]] = defaultdict(list)
    for file in files:
        groups[file.group_id].append(file)
    older: list[OlderEdition] = []
    for members in groups.values():
        last = max(member.position for member in members)
        places: dict[int, list[GroupedFile]] = defaultdict(list)
        for member in members:
            places[member.position].append(member)
        standing = {at: _standing(files) for at, files in places.items()}
        ids = standing[last]
        current = tuple(
            CurrentFile(m.vector_document_id, m.filename, m.label)
            for m in places[last]
            if m.vector_document_id in ids
        )
        older += [
            OlderEdition(
                document_id=m.vector_document_id,
                group_name=m.group_name,
                label=m.label,
                current=current,
                is_copy=m.vector_document_id not in standing[m.position],
            )
            for m in sorted(members, key=lambda member: (member.position, member.label))
            if m.vector_document_id not in ids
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
