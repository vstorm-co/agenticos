"""Reading a document and its edition out of a file's name, by patterns somebody chose.

A simple template is ours to compile and every repetition in it is bounded. A regular
expression is the user's own and could run for ever, so it is matched under a time
limit. A name that does not fit is not guessed at: it answers nothing.
"""

import re
import time
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date
from functools import cached_property
from itertools import pairwise
from math import prod
from typing import Annotated, Literal

import regex
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator
from pydantic_core import PydanticCustomError

from app.core.field_errors import refused_field
from app.services.rag.editions import MAX_LABEL_LENGTH, name_key, one_line, without_ending

EditionOrder = Literal["letters", "numbers", "dates"]
PatternKind = Literal["simple", "regex"]

_FIELD = re.compile(r"\{([^{}]*)\}")
_FIELDS = frozenset({"name", "number", "any", "version"})
_GROUPS = _FIELDS - {"any"}
"""What a regular expression names; the rest of it matches any text as it is."""
_TEXT = frozenset({"name", "any"})
"""Fields that take any text, so nothing says where one ends without something between."""

# Every repetition is bounded, so that the time a long name takes is too.
_NUMBER = r"[0-9]{1,20}"
_EDITION = {
    "letters": r"[a-z]{1,3}",
    "numbers": r"[0-9]{1,9}(?:\.[0-9]{1,9}){0,4}",
    "dates": r"[0-9]{4}(?:[-_.]?[0-9]{2}){0,2}|[0-9]{1,2}\.[0-9]{1,2}\.[0-9]{4}",
}


_COUNTED = re.compile(r"\{(\d+)")
_MOST_REPEATED = 500
"""How often a regular expression may repeat its parts at least, all counts multiplied.

Compiling writes every required repetition out, nested ones times each other, and no time
limit applies to it: `(a{999}){999}` alone would take the server's memory.
"""
_NAME_SECONDS = 0.1
"""How long a regular expression may take over one name."""
_ALL_SECONDS = 3.0
"""How long the regular expressions of a base may take over all of its names."""


def _refused(reason: str) -> PydanticCustomError:
    """Said beside the field as it is, without the "Value error, " a `ValueError` gets."""
    return PydanticCustomError("edition_pattern", "{reason}", {"reason": reason})


@dataclass(frozen=True)
class ParsedName:
    """What a file's name says about it."""

    key: tuple[str, ...]
    """Which document: the same for each of its editions."""
    name: str
    """What to call the document: the file without its edition."""
    label: str
    rank: tuple[int, ...]
    """Sorts the editions of one document, the newest last."""


class EditionPattern(BaseModel):
    """How the files of a knowledge base are named, and how their editions are ordered."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: PatternKind = Field(
        default="simple",
        description="Whether `template` is a simple pattern or a regular expression.",
    )
    template: Annotated[str, AfterValidator(one_line)] = Field(
        min_length=1,
        max_length=500,
        description=(
            "The whole file name without its ending, in any case. Simple: such as "
            "`{name} rev {version}`, where `{name}` and `{number}` say which document it is, "
            "`{any}` is text that may differ between editions, `{version}` is required and everything "
            "else is matched as written. A regular expression says the same with named "
            "groups: `(?P<name>.+) v(?P<version>\\d+)`."
        ),
    )
    order: EditionOrder = Field(
        description=(
            "What the version is, and so which is newest: `letters` (Z before AA), `numbers` "
            "(1.9 before 1.10) or `dates` (2026, 2026-03, 2026-03-31, 31.03.2026)."
        )
    )
    automatic: bool = Field(
        default=False,
        description="Group new files that fit as they are indexed. Off, they are only proposed.",
    )

    @model_validator(mode="after")
    def _readable_one_way(self) -> EditionPattern:
        if self.kind == "regex":
            return self._readable_expression()
        parts = self._parts
        fields = [value for is_field, value in parts if is_field]
        if any("{" in value or "}" in value for is_field, value in parts if not is_field):
            raise _refused("A brace is not closed, or stands alone.")
        for name in fields:
            if name not in _FIELDS:
                raise _refused(
                    f"{{{name}}} is not a field. Use {{name}}, {{number}}, {{any}} and {{version}}."
                )
            if fields.count(name) > 1:
                raise _refused(f"{{{name}}} can be used only once.")
        if "version" not in fields:
            raise _refused("The pattern needs {version}.")
        if not {"name", "number"} & set(fields):
            raise _refused("The pattern needs {name} or {number}, to tell documents apart.")
        for (first_is_field, first), (second_is_field, second) in pairwise(parts):
            if first_is_field and second_is_field and self._runs_together(first, second):
                raise _refused(f"Put something between {{{first}}} and {{{second}}}.")
        return self

    def _readable_expression(self) -> EditionPattern:
        # Without its spaces, which a verbose expression may put inside a count.
        counts = _COUNTED.findall("".join(self.template.split()))
        if prod(max(1, int(count)) for count in counts) > _MOST_REPEATED:
            raise _refused("The expression repeats something too often. Use smaller counts.")
        try:
            groups = set(self._expression.groupindex)
        except regex.error as error:
            raise _refused(f"This is not a valid regular expression: {error.msg}.") from error
        if unknown := sorted(groups - _GROUPS):
            raise _refused(f"'{unknown[0]}' is not a group. Use name, number and version.")
        if "version" not in groups:
            raise _refused("The expression needs a group (?P<version>...).")
        if not {"name", "number"} & groups:
            raise _refused(
                "The expression needs a group (?P<name>...) or (?P<number>...), to tell "
                "documents apart."
            )
        return self

    def _runs_together(self, first: str, second: str) -> bool:
        both = {first, second}
        if "version" in both:
            return bool(both & _TEXT) or self.order != "letters"
        return both == _TEXT

    @cached_property
    def _parts(self) -> list[tuple[bool, str]]:
        """The template in order, as `(is a field, its name or the text)`."""
        pieces = _FIELD.split(without_ending(unicodedata.normalize("NFKC", self.template)))
        return [(at % 2 == 1, piece) for at, piece in enumerate(pieces) if piece or at % 2 == 1]

    @cached_property
    def _compiled(self) -> re.Pattern[str]:
        def written(is_field: bool, value: str) -> str:
            if not is_field:
                return re.escape(value)
            if value in _TEXT:
                return f"(?P<{value}>.+?)"
            return f"(?P<{value}>{_NUMBER if value == 'number' else _EDITION[self.order]})"

        return re.compile("".join(written(*part) for part in self._parts), re.IGNORECASE)

    @cached_property
    def _expression(self) -> regex.Pattern[str]:  # ty: ignore[invalid-type-form]  # its stub names the class by a call
        return regex.compile(self.template, regex.IGNORECASE)

    def parse(self, filename: str) -> ParsedName | None:
        """What this file's name says, or nothing when it does not fit.

        The whole name has to fit, without its ending. A name whose edition is not of
        the pattern's order, or whose document would have no name, does not.

        Raises:
            TimeoutError: A regular expression took too long over it.
        """
        name = without_ending(unicodedata.normalize("NFKC", one_line(filename)))
        values: dict[str, str]
        if self.kind == "regex":
            matched = self._expression.fullmatch(name, timeout=_NAME_SECONDS)
            if matched is None:
                return None
            # A group in a branch that was not taken holds nothing.
            values = {field: value or "" for field, value in matched.groupdict().items()}
            if not re.fullmatch(_EDITION[self.order], values["version"], re.IGNORECASE):
                return None
        else:
            found = self._compiled.fullmatch(name)
            if found is None:
                return None
            values = found.groupdict()
        rank = _rank(values["version"], self.order)
        key = (name_key(values.get("name", "")), name_key(values.get("number", "")))
        # A simple pattern's `{name}` is always there, so an empty one is no name. An
        # expression may leave its name out where the number says which document it is.
        nameless = self.kind == "simple" and "name" in values and not key[0]
        if rank is None or nameless or not any(key):
            return None
        return ParsedName(
            key=key,
            name=self._without_edition(values),
            label=values["version"][:MAX_LABEL_LENGTH],
            rank=rank,
        )

    def _without_edition(self, values: dict[str, str]) -> str:
        """The name with the edition, and what sets it apart on both sides, left out."""
        if self.kind == "regex":
            said = (one_line(values.get(field, "")) for field in ("name", "number"))
            return " ".join(value for value in said if value)[:255]
        parts = self._parts
        at = parts.index((True, "version"))
        before = parts[: at - 1 if at and not parts[at - 1][0] else at]
        after = parts[at + 1 :]
        if after and not after[0][0]:
            after = after[1:]
        sides = (
            "".join(values[value] if is_field else value for is_field, value in side).strip()
            for side in (before, after)
        )
        return " ".join(side for side in sides if side)[:255]


class PatternReader:
    """A base's patterns, asked in order: the first a name fits decides what it says.

    Two patterns never share a document, whatever its name: their editions are not
    ordered alike.
    """

    def __init__(self, patterns: Sequence[EditionPattern]) -> None:
        self._patterns = patterns
        self._read: dict[str, tuple[EditionPattern, ParsedName] | None] = {}
        self._spent = 0.0

    def parse(self, filename: str) -> ParsedName | None:
        """What the first pattern that fits says of this name."""
        read = self._first(filename)
        return None if read is None else read[1]

    def automatic(self, filename: str) -> bool:
        """Whether the pattern this name fits groups files by itself."""
        read = self._first(filename)
        return read is not None and read[0].automatic

    def _first(self, filename: str) -> tuple[EditionPattern, ParsedName] | None:
        if filename not in self._read:
            self._read[filename] = next(
                (
                    (pattern, replace(parsed, key=(str(at), *parsed.key)))
                    for at, pattern in enumerate(self._patterns)
                    if (parsed := self._timed(at, pattern, filename)) is not None
                ),
                None,
            )
        return self._read[filename]

    def _timed(self, at: int, pattern: EditionPattern, filename: str) -> ParsedName | None:
        """Read one name, refusing a regular expression that would hold everybody up.

        Raises:
            BadRequestError: On the pattern, if it is too slow.
        """
        if pattern.kind == "simple":
            return pattern.parse(filename)
        started = time.monotonic()
        try:
            parsed = pattern.parse(filename)
        except TimeoutError:
            self._spent = _ALL_SECONDS
            parsed = None
        self._spent += time.monotonic() - started
        if self._spent >= _ALL_SECONDS:
            raise refused_field(
                f"patterns.{at}",
                "This regular expression takes too long. Make it simpler, for example "
                "without a repetition inside a repetition.",
            )
        return parsed


def _rank(edition: str, order: EditionOrder) -> tuple[int, ...] | None:
    if order == "letters":
        upper = edition.upper()
        return (len(upper), *map(ord, upper))
    if order == "dates":
        return _date_rank(edition)
    numbers = [int(part) for part in edition.split(".")]
    while len(numbers) > 1 and numbers[-1] == 0:
        # 2 and 2.0 are one edition.
        numbers.pop()
    return tuple(numbers)


def _date_rank(edition: str) -> tuple[int, ...] | None:
    """Year, month and day as far as they are given; nothing for what is no date."""
    parts = re.split(r"[-_.]", edition)
    if len(parts) == 3 and len(parts[2]) == 4:
        parts.reverse()
    elif len(parts) == 1:
        parts = [part for part in (edition[:4], edition[4:6], edition[6:]) if part]
    numbers = [int(part) for part in parts]
    try:
        date(*[*numbers, 1, 1][:3])
    except ValueError:
        return None
    return tuple(numbers) if 1900 <= numbers[0] <= 2199 else None


__all__ = ["EditionOrder", "EditionPattern", "ParsedName", "PatternKind", "PatternReader"]
