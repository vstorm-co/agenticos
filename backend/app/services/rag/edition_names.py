"""Reading a document and its edition out of a file's name, by a pattern somebody chose. Pure.

The template is ours to compile and holds no regular expression of the user's, which
could hang a worker. A name that does not fit is not guessed at: it answers nothing.
"""

import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from functools import cached_property
from itertools import pairwise
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator
from pydantic_core import PydanticCustomError

from app.services.rag.editions import MAX_LABEL_LENGTH, name_key, one_line, without_ending

EditionOrder = Literal["letters", "numbers", "dates"]

_FIELD = re.compile(r"\{([^{}]*)\}")
_FIELDS = frozenset({"name", "number", "title", "edition"})
_TEXT = frozenset({"name", "title"})
"""Fields that take any text, so nothing says where one ends without something between."""

# Every repetition is bounded, so that the time a long name takes is too.
_NUMBER = r"[0-9]{1,20}"
_EDITION = {
    "letters": r"[a-z]{1,3}",
    "numbers": r"[0-9]{1,9}(?:\.[0-9]{1,9}){0,4}",
    "dates": r"[0-9]{4}(?:[-_.]?[0-9]{2}){0,2}|[0-9]{1,2}\.[0-9]{1,2}\.[0-9]{4}",
}


def _refused(reason: str) -> PydanticCustomError:
    """Said beside the field as it is, without the "Value error, " a `ValueError` gets."""
    return PydanticCustomError("edition_pattern", "{reason}", {"reason": reason})


@dataclass(frozen=True)
class ParsedName:
    """What a file's name says about it."""

    key: tuple[str, str]
    """Which document: the same for each of its editions."""
    name: str
    """What to call the document: the file without its edition."""
    label: str
    rank: tuple[int, ...]
    """Sorts the editions of one document, the newest last."""


class EditionPattern(BaseModel):
    """How the files of a knowledge base are named, and how their editions are ordered."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    template: Annotated[str, AfterValidator(one_line)] = Field(
        min_length=1,
        max_length=200,
        description=(
            "The file name without its ending, such as `{name} rev {edition}`. `{name}` and "
            "`{number}` say which document it is, `{title}` may change between editions, and "
            "`{edition}` is required. Everything else is matched as written, in any case."
        ),
    )
    order: EditionOrder = Field(
        description=(
            "What `{edition}` is, and so which is newest: `letters` (Z before AA), `numbers` "
            "(1.9 before 1.10) or `dates` (2026, 2026-03, 2026-03-31, 31.03.2026)."
        )
    )
    automatic: bool = Field(
        default=False,
        description="Group new files that fit as they are indexed. Off, they are only proposed.",
    )

    @model_validator(mode="after")
    def _readable_one_way(self) -> EditionPattern:
        parts = self._parts
        fields = [value for is_field, value in parts if is_field]
        if any("{" in value or "}" in value for is_field, value in parts if not is_field):
            raise _refused("A brace is not closed, or stands alone.")
        for name in fields:
            if name not in _FIELDS:
                raise _refused(
                    f"{{{name}}} is not a field. Use {{name}}, {{number}}, {{title}} and {{edition}}."
                )
            if fields.count(name) > 1:
                raise _refused(f"{{{name}}} can be used only once.")
        if "edition" not in fields:
            raise _refused("The pattern needs {edition}.")
        if not {"name", "number"} & set(fields):
            raise _refused("The pattern needs {name} or {number}, to tell documents apart.")
        for (first_is_field, first), (second_is_field, second) in pairwise(parts):
            if first_is_field and second_is_field and self._runs_together(first, second):
                raise _refused(f"Put something between {{{first}}} and {{{second}}}.")
        return self

    def _runs_together(self, first: str, second: str) -> bool:
        both = {first, second}
        if "edition" in both:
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

    def parse(self, filename: str) -> ParsedName | None:
        """What this file's name says, or nothing when it does not fit.

        The whole name has to fit, without its ending. A name whose edition is no
        date, or whose document would have no name, does not.
        """
        found = self._compiled.fullmatch(
            without_ending(unicodedata.normalize("NFKC", one_line(filename)))
        )
        if found is None:
            return None
        values = found.groupdict()
        rank = _rank(values["edition"], self.order)
        key = (name_key(values.get("name") or ""), values.get("number") or "")
        if rank is None or ("name" in values and not key[0]):
            return None
        return ParsedName(
            key=key,
            name=self._without_edition(values),
            label=values["edition"][:MAX_LABEL_LENGTH],
            rank=rank,
        )

    def _without_edition(self, values: dict[str, str]) -> str:
        """The name with the edition, and what sets it apart on both sides, left out."""
        parts = self._parts
        at = parts.index((True, "edition"))
        before = parts[: at - 1 if at and not parts[at - 1][0] else at]
        after = parts[at + 1 :]
        if after and not after[0][0]:
            after = after[1:]
        sides = (
            "".join(values[value] if is_field else value for is_field, value in side).strip()
            for side in (before, after)
        )
        return " ".join(side for side in sides if side)[:255]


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


__all__ = ["EditionOrder", "EditionPattern", "ParsedName"]
