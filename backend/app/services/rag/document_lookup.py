"""Finding the document somebody names, and saying which older editions were left out.

Names arrive from a model or an API caller, who may have half of one, an older
edition's file name, or a name that fits two documents. What is found is what a
person would mean by it or nothing: a name that fits several documents, or none,
is answered with names that do work, never with a guess.

Everything here works on the documents a scope already lets the caller read
(`BaseVectorStore.known_documents`), so no name outside it can be found or told.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from difflib import get_close_matches

from app.core.exceptions import BadRequestError
from app.core.field_errors import refused_field
from app.services.rag.editions import (
    CurrentFile,
    GroupedFile,
    KnownDocument,
    OlderEdition,
    name_key,
    older_editions,
    one_line,
    without_copies,
)
from app.services.rag.filters import DocumentSelection
from app.services.rag.models import SearchResult

MAX_NAMES = 10
"""How many names a refusal offers."""

MAX_DOCUMENTS = 5
"""How many documents a result says older editions were left out of."""

MAX_EDITIONS = 10
"""How many older editions it lists of each."""

MAX_FILES = 3
"""How many files it names as the current edition of each."""

_WORD = re.compile(r"[^\W_]+")


class DocumentChoiceError(BadRequestError):
    """The name given fits no document, or several, or the document has no such edition.

    `names` are what would have worked: documents, or the document's editions when
    `editions` is set. Each of them is found when it is sent back.
    """

    code = "DOCUMENT_NOT_FOUND"

    def __init__(
        self,
        message: str,
        *,
        names: Sequence[str],
        code: str | None = None,
        editions: bool = False,
    ) -> None:
        self.names = tuple(names)
        self.editions = editions
        super().__init__(message=message, code=code, details={"names": list(self.names)})


@dataclass
class _Candidate:
    """One document somebody could mean, in every collection that holds it."""

    name: str
    keys: set[str] = field(default_factory=set)
    """Its own name and its files' names, as they are compared."""
    files: dict[str, list[KnownDocument]] = field(default_factory=dict)

    @property
    def grouped(self) -> bool:
        return any(file.group_id is not None for files in self.files.values() for file in files)


@dataclass(frozen=True)
class FoundDocument:
    """The document a name stands for, and what one search of it reads."""

    name: str
    files: Mapping[str, tuple[KnownDocument, ...]]
    """The files to read, by collection; one without any is not searched."""
    older: tuple[OlderEdition, ...]
    """The editions left out because no edition was named."""

    @property
    def only(self) -> dict[str, frozenset[str]]:
        """The ids of the stored documents to read, by collection."""
        return {
            collection: frozenset(file.vector_document_id for file in files)
            for collection, files in self.files.items()
        }


@dataclass(frozen=True)
class Reading:
    """What one search reads, worked out once for however many queries it makes."""

    selections: Mapping[str, DocumentSelection]
    """By collection. The collections to search are its keys."""
    older: tuple[OlderEdition, ...] = ()
    document: str | None = None

    def left_out(self, results: Iterable[SearchResult]) -> LeftOut | None:
        """The older editions worth mentioning beside these results, or `None` for none.

        Those of the documents among the results. With no result, those of the
        document that was asked for; and if none was, only that there were some.
        """
        if not self.older:
            return None
        found = {result.parent_doc_id for result in results}
        editions: dict[str, list[str]] = {}
        current: dict[str, dict[CurrentFile, None]] = {}
        for edition in self.older:
            if edition.is_copy:
                continue
            if not found.isdisjoint(edition.current_ids) if found else self.document is not None:
                labels = editions.setdefault(edition.group_name, [])
                labels += [edition.label] if edition.label not in labels else []
                current.setdefault(edition.group_name, {}).update(dict.fromkeys(edition.current))
        if found and not editions:
            return None
        shown = list(editions.items())[:MAX_DOCUMENTS]
        return LeftOut(
            documents=tuple(
                LeftOutDocument(
                    document=name,
                    current=tuple(current[name]),
                    editions=tuple(labels[-MAX_EDITIONS:]),
                    more=max(0, len(labels) - MAX_EDITIONS),
                )
                for name, labels in shown
            ),
            more=len(editions) - len(shown),
        )

    def older_than(self, result: SearchResult) -> tuple[str, tuple[str, ...]] | None:
        """The document one result comes from and its older editions, the newest first."""
        older = [
            edition
            for edition in reversed(self.older)
            if not edition.is_copy and result.parent_doc_id in edition.current_ids
        ]
        if not older:
            return None
        return older[0].group_name, tuple(dict.fromkeys(edition.label for edition in older))


@dataclass(frozen=True)
class LeftOutDocument:
    """A document and its older editions a search did not read, the newest ones when many."""

    document: str
    current: tuple[CurrentFile, ...]
    """The files that were read instead."""
    editions: tuple[str, ...]
    more: int = 0

    def line(self) -> str:
        """Which file is the current edition, and which older ones there are to ask for.

        Nothing in a result says what edition its file is, and the file's name often does
        not either: a model asked about "the 2024 rules" took the current ones for them.
        """
        files = list(dict.fromkeys(one_line(file.filename) for file in self.current))
        labels = dict.fromkeys(one_line(file.label) for file in self.current)
        return (
            f"Note: {', '.join(files[:MAX_FILES])}{_and_more(len(files) - MAX_FILES)} "
            f"{'is' if len(files) == 1 else 'are'} the current edition ({', '.join(labels)}) of "
            f"{one_line(self.document)}. Older editions were left out: "
            f"{', '.join(map(one_line, self.editions))}{_and_more(self.more)}."
        )


@dataclass(frozen=True)
class LeftOut:
    """Which older editions a search left out. No documents: only that there were some."""

    documents: tuple[LeftOutDocument, ...] = ()
    more: int = 0

    def notice(self) -> str:
        """What a reader of the results is told, a line for each document.

        Names are text from outside. None starts or ends a line, so none can pass for
        the source line of a result.
        """
        lines = [document.line() for document in self.documents]
        if not lines:
            lines.append("Older editions were left out.")
        elif self.more:
            lines.append(f"Older editions of {self.more} more documents were left out.")
        return "\n".join(lines)


def _and_more(count: int) -> str:
    return f" and {count} more" if count > 0 else ""


def find_document(
    known: Mapping[str, Sequence[KnownDocument]], document: str, edition: str | None
) -> FoundDocument:
    """The document `document` names, among those known in each collection.

    Case, spaces, `-` and `_` do not matter. The first of these that fits
    anything decides: a document's name; a file's name with its ending, an older
    edition's included; every word, as a whole word; a part of a name.

    Raises:
        DocumentChoiceError: When that fits several documents or none does, or when
            the document has no edition labelled `edition`.
    """
    candidates = _candidates(known)
    found = _fitting(candidates, name_key(document))
    if len(found) > 1:
        raise DocumentChoiceError(
            "Several documents fit that name.",
            names=[candidate.name for candidate in found[:MAX_NAMES]],
            code="DOCUMENT_AMBIGUOUS",
        )
    if not found:
        raise DocumentChoiceError(
            "No document has that name.", names=_closest(candidates, name_key(document))
        )
    return _chosen(found[0], edition)


def _candidates(known: Mapping[str, Sequence[KnownDocument]]) -> list[_Candidate]:
    """The documents by name: each group, and each file in no group.

    Documents of one name are one candidate, whichever collection holds them, so a
    document kept in two bases is searched in both.
    """
    candidates: dict[tuple[bool, str], _Candidate] = {}
    for collection, files in known.items():
        for file in files:
            name = one_line(file.group_name or file.filename)
            candidate = candidates.setdefault(
                (file.group_name is None, name_key(name)), _Candidate(name=name)
            )
            candidate.keys.add(name_key(name))
            candidate.keys.add(name_key(file.filename))
            candidate.files.setdefault(collection, []).append(file)
    return list(candidates.values())


def _fitting(candidates: list[_Candidate], asked: str) -> list[_Candidate]:
    """The candidates the first rule that fits any of them fits."""
    if not asked:
        return []
    if named := [c for c in candidates if c.grouped and name_key(c.name) == asked]:
        return named
    if filed := [c for c in candidates if asked in c.keys]:
        # A file of its own is only ever called this; a document has a name besides.
        return [c for c in filed if not c.grouped] or filed
    words = set(_WORD.findall(asked))
    if words and (
        worded := [c for c in candidates if any(words <= set(_WORD.findall(k)) for k in c.keys)]
    ):
        return worded
    # Never a part of a number: "Menu 12" is not the beginning of "Menu 120".
    part = re.compile(
        (r"(?<!\d)" if asked[0].isdigit() else "")
        + re.escape(asked)
        + (r"(?!\d)" if asked[-1].isdigit() else "")
    )
    return [c for c in candidates if any(part.search(key) for key in c.keys)]


def _closest(candidates: list[_Candidate], asked: str) -> list[str]:
    names = {name_key(candidate.name): candidate.name for candidate in candidates}
    return [names[key] for key in get_close_matches(asked, names, n=MAX_NAMES, cutoff=0.4)]


def _chosen(candidate: _Candidate, edition: str | None) -> FoundDocument:
    if edition is not None:
        asked = name_key(edition)
        labelled = {
            collection: _one_each(
                file for file in files if file.label is not None and name_key(file.label) == asked
            )
            for collection, files in candidate.files.items()
        }
        labelled = {collection: files for collection, files in labelled.items() if files}
        if not labelled:
            raise _no_such_edition(candidate)
        return FoundDocument(name=candidate.name, files=labelled, older=())
    left_out = {
        collection: older_editions(
            GroupedFile(
                vector_document_id=file.vector_document_id,
                group_id=file.group_id,
                group_name=candidate.name,
                label=file.label or "",
                position=file.position or 0,
                filename=file.filename,
                source_path=file.source_path,
                added_at=file.added_at,
                is_duplicate=file.is_duplicate,
            )
            for file in files
            if file.group_id is not None
        )
        for collection, files in candidate.files.items()
    }
    older = tuple(edition for editions in left_out.values() for edition in editions)
    skipped = {edition.document_id for edition in older}
    return FoundDocument(
        name=candidate.name,
        files={
            collection: tuple(file for file in files if file.vector_document_id not in skipped)
            for collection, files in candidate.files.items()
        },
        older=older,
    )


def _one_each(files: Iterable[KnownDocument]) -> tuple[KnownDocument, ...]:
    """These files of one edition without the duplicates among them."""
    held = list(files)
    originals = [file for file in held if not file.is_duplicate]
    return tuple(without_copies(originals) or without_copies(held)[:1])


def _no_such_edition(candidate: _Candidate) -> DocumentChoiceError:
    """The editions there are, the newest first: the end of a long list is what is asked for."""
    placed = sorted(
        (file for files in candidate.files.values() for file in files if file.label is not None),
        key=lambda file: file.position or 0,
        reverse=True,
    )
    labels = list(dict.fromkeys(one_line(file.label or "") for file in placed))
    if not labels:
        return DocumentChoiceError(
            "That document has no editions. Ask for it without one.",
            names=(),
            editions=True,
        )
    return DocumentChoiceError(
        "That document has no such edition.", names=labels[:MAX_NAMES], editions=True
    )


def require_document_for(edition: str | None, document: str | None) -> None:
    """Refuse an edition of nothing in particular."""
    if edition is not None and document is None:
        raise refused_field("edition", "Name the document this is an edition of.")


__all__ = [
    "DocumentChoiceError",
    "FoundDocument",
    "LeftOut",
    "LeftOutDocument",
    "Reading",
    "find_document",
    "require_document_for",
]
