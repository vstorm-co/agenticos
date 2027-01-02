"""The numbers Word draws before paragraphs: `5.2`, `a)`, `IV.`

A document stores no such number, only which list a paragraph belongs to and at which
level. "See clause 5.2" could not be answered from its text, so the reader counts the
lists the way Word does and writes each number where the page shows it.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

_LEVELS = 9
_MAX_LABEL_CHARS = 60
"""The longest number written. The pattern is the file's own, and it is repeated on every item."""

_ROMAN = (
    (1000, "m"),
    (900, "cm"),
    (500, "d"),
    (400, "cd"),
    (100, "c"),
    (90, "xc"),
    (50, "l"),
    (40, "xl"),
    (10, "x"),
    (9, "ix"),
    (5, "v"),
    (4, "iv"),
    (1, "i"),
)
_LATIN = "abcdefghijklmnopqrstuvwxyz"
# Word leaves out the letters no item is numbered with: ё, й, ъ and ь.
_CYRILLIC = "абвгдежзиклмнопрстуфхцчшщыэюя"


def roman(number: int) -> str:
    """`number` in lower-case Roman numerals, in digits where they have no form for it."""
    if not 0 < number < 4000:
        return str(number)
    text = ""
    for value, letters in _ROMAN:
        count, number = divmod(number, value)
        text += letters * count
    return text


def _letters(number: int, alphabet: str) -> str:
    """`number` as Word letters a list: a to z, then aa to zz, then aaa."""
    if not 0 < number <= len(alphabet) * 10:
        return str(number)
    repeats, position = divmod(number - 1, len(alphabet))
    return alphabet[position] * (repeats + 1)


def _formatted(number: int, style: str) -> str:
    match style:
        case "none" | "bullet":
            return ""
        case "decimalZero":
            return f"{number:02d}"
        case "lowerRoman":
            return roman(number)
        case "upperRoman":
            return roman(number).upper()
        case "lowerLetter":
            return _letters(number, _LATIN)
        case "upperLetter":
            return _letters(number, _LATIN).upper()
        case "russianLower":
            return _letters(number, _CYRILLIC)
        case "russianUpper":
            return _letters(number, _CYRILLIC).upper()
    return str(number)


def _value(element: Any, tag: str) -> str | None:
    """What the `tag` child of `element` states, or `None` where there is none."""
    from docx.oxml.ns import qn

    child = None if element is None else element.find(qn(tag))
    return None if child is None else child.get(qn("w:val"))


def _integer(value: str | None) -> int | None:
    return int(value) if value is not None and re.fullmatch(r"[0-9]{1,9}", value) else None


@dataclass(frozen=True)
class _Level:
    start: int
    style: str
    pattern: str
    restart: int | None
    """The level, counted from 1, that starts this one again; 0 for none, `None` for any above."""
    legal: bool
    """Whether every number in the pattern is written in digits, whatever its own level says."""


_NO_LEVEL = _Level(1, "none", "", None, False)


def _level(element: Any) -> _Level:
    from docx.oxml.ns import qn

    start = _integer(_value(element, "w:start"))
    legal = element.find(qn("w:isLgl"))
    return _Level(
        start=0 if start is None else start,
        style=_value(element, "w:numFmt") or "decimal",
        pattern=(_value(element, "w:lvlText") or "")[:_MAX_LABEL_CHARS],
        restart=_integer(_value(element, "w:lvlRestart")),
        legal=legal is not None and legal.get(qn("w:val"), "1") not in ("0", "false", "off"),
    )


@dataclass
class _List:
    """One `w:num`: the levels it draws and the count it shares."""

    counted_as: str
    """The definition it names itself: lists of one definition go on from each other."""
    abstract: str
    """The definition that has its levels, which a list style may name in place of that one."""
    levels: dict[int, _Level]
    restarts: dict[int, int] = field(default_factory=dict)
    """The levels this list starts again when it first uses them, and from what number."""


@dataclass
class _Style:
    based_on: str | None = None
    number: str | None = None
    level: int | None = None
    hidden: bool | None = None


def _hidden(properties: Any) -> bool | None:
    """Whether text properties hide the text, or `None` where they do not say."""
    from docx.oxml.ns import qn

    mark = None if properties is None else properties.find(qn("w:vanish"))
    return None if mark is None else mark.get(qn("w:val"), "1") not in ("0", "false", "off")


class Numbering:
    """The lists a document defines, and the styles that put a paragraph in one."""

    def __init__(self, numbering: Any, styles: Any) -> None:
        """Read the lists from the numbering part's root and the styles part's, if it has one."""
        from docx.oxml.ns import qn

        self._styles: dict[str, _Style] = {}
        self._default_style: str | None = None
        for style in () if styles is None else styles.iterchildren(qn("w:style")):
            name = style.get(qn("w:styleId"))
            if name is None:
                continue
            properties = style.find(f"{qn('w:pPr')}/{qn('w:numPr')}")
            self._styles[name] = _Style(
                _value(style, "w:basedOn"),
                _value(properties, "w:numId"),
                _integer(_value(properties, "w:ilvl")),
                _hidden(style.find(qn("w:rPr"))),
            )
            if style.get(qn("w:type")) == "paragraph" and style.get(qn("w:default")) in (
                "1",
                "true",
                "on",
            ):
                self._default_style = name
        self._resolved: dict[str, _Style] = {}
        self._linked: dict[tuple[str, str], int] = {}
        self.lists = dict(self._read(numbering))

    def _read(self, numbering: Any) -> Iterator[tuple[str, _List]]:
        from docx.oxml.ns import qn

        abstracts = {
            element.get(qn("w:abstractNumId")): element
            for element in numbering.iterchildren(qn("w:abstractNum"))
        }
        numbers = {
            element.get(qn("w:numId")): element for element in numbering.iterchildren(qn("w:num"))
        }
        levels: dict[str, dict[int, _Level]] = {}
        for name, abstract in abstracts.items():
            levels[name] = {}
            for element in abstract.iterchildren(qn("w:lvl")):
                position = _integer(element.get(qn("w:ilvl")))
                if position is None or position >= _LEVELS:
                    continue
                levels[name][position] = _level(element)
                if (style := _value(element, "w:pStyle")) is not None:
                    self._linked[name, style] = position
        for name, number in numbers.items():
            named = abstract = _value(number, "w:abstractNumId")
            # A list that takes its levels from a list style names the style, and the
            # style names the list that has them.
            style = _value(abstracts.get(abstract), "w:numStyleLink")
            if style in self._styles:
                target = numbers.get(self._styles[style].number)
                abstract = _value(target, "w:abstractNumId") or abstract
            if named is None or abstract not in levels:
                continue
            own = _List(named, abstract, levels[abstract])
            for override in number.iterchildren(qn("w:lvlOverride")):
                position = _integer(override.get(qn("w:ilvl")))
                if position is None or position >= _LEVELS:
                    continue
                if (element := override.find(qn("w:lvl"))) is not None:
                    own.levels = own.levels | {position: _level(element)}
                if (start := _integer(_value(override, "w:startOverride"))) is not None:
                    own.restarts[position] = start
            yield name, own

    def style(self, name: str) -> _Style:
        """What a style gives its paragraphs, its own settings or the inherited ones."""
        chain: dict[str, None] = {}
        current: str | None = name
        while current in self._styles and current not in self._resolved and current not in chain:
            chain[current] = None
            current = self._styles[current].based_on
        found = self._resolved.get(current or "", _Style())
        # From the oldest ancestor down, so that each style of a chain is resolved once.
        for current in reversed(chain):
            own = self._styles[current]
            level = own.level
            if own.number is not None and (owner := self.lists.get(own.number)) is not None:
                # The level that names the style counts, whatever level the style states.
                level = self._linked.get((owner.abstract, current), level)
            found = _Style(
                None,
                found.number if own.number is None else own.number,
                found.level if level is None else level,
                found.hidden if own.hidden is None else own.hidden,
            )
            self._resolved[current] = found
        return found

    def paragraph_style(self, properties: Any) -> _Style:
        """The resolved style of a paragraph with these properties."""
        return self.style(_value(properties, "w:pStyle") or self._default_style or "")

    def level(self, properties: Any) -> int:
        """How deep in its list a paragraph with these properties stands, 0 for the top."""
        from docx.oxml.ns import qn

        own = None if properties is None else properties.find(qn("w:numPr"))
        level = _integer(_value(own, "w:ilvl"))
        return (self.paragraph_style(properties).level or 0) if level is None else level


class Count:
    """How far the lists have counted in one story: the body, a header, the text boxes."""

    def __init__(self, numbering: Numbering) -> None:
        self._numbering = numbering
        self._counts: dict[str, list[int | None]] = {}
        self._starts: dict[str, dict[int, int]] = {}
        """Where a level starts again, as the list said that made it start again."""
        self._used: set[tuple[str, int]] = set()

    def label(self, paragraph: Any) -> str:
        """The number Word draws before `paragraph`, or an empty text. Counts the paragraph.

        To be called for the paragraphs in document order, once for each.
        """
        from docx.oxml.ns import qn

        properties = paragraph.find(qn("w:pPr"))
        own = None if properties is None else properties.find(qn("w:numPr"))
        style = self._numbering.paragraph_style(properties)
        number = _value(own, "w:numId") or style.number
        # Number 0 is how a paragraph leaves the list its style puts it in.
        if number is None or (current := self._numbering.lists.get(number)) is None:
            return ""
        level = self._numbering.level(properties)
        if level >= _LEVELS or not self._is_drawn(paragraph, properties, style):
            return ""
        return self._advance(number, current, level)

    def _is_drawn(self, paragraph: Any, properties: Any, style: _Style) -> bool:
        """Whether the paragraph has a line of its own, and so a number.

        A hidden one has none, nor has an empty one that only ends a section.
        """
        from docx.oxml.ns import qn

        texts = [text for text in paragraph.iter(qn("w:t")) if text.text]
        if properties is None:
            return not (style.hidden and texts)
        if not texts and properties.find(qn("w:sectPr")) is not None:
            return False
        mark = _hidden(properties.find(qn("w:rPr")))
        if not (style.hidden if mark is None else mark):
            return True
        for text in texts:
            run = _hidden(text.getparent().find(qn("w:rPr")))
            if not (style.hidden if run is None else run):
                return True
        return False

    def _advance(self, number: str, current: _List, level: int) -> str:
        counts = self._counts.setdefault(current.counted_as, [None] * _LEVELS)
        starts = self._starts.setdefault(current.counted_as, {})
        if (number, level) not in self._used:
            self._used.add((number, level))
            if level in current.restarts:
                counts[level] = None
                starts[level] = current.restarts[level]
        definition = current.levels.get(level, _NO_LEVEL)

        def start(position: int) -> int:
            default = current.levels.get(position, _NO_LEVEL).start
            return current.restarts.get(position, default)

        for position in range(level + 1):
            count = counts[position]
            if count is None:
                # A level passed over counts as begun: after 1.1.1 comes 1.2, not 1.1.
                counts[position] = starts.get(position, start(position))
            elif position == level:
                counts[position] = count + 1
        for deeper in range(level + 1, _LEVELS):
            restart = current.levels.get(deeper, _NO_LEVEL).restart
            if restart is None or level < restart:
                counts[deeper] = None
                starts[deeper] = start(deeper)
        if definition.style == "bullet":
            # A bullet is a character of a symbol font, but it can be a word: `Note:`.
            words = len(definition.pattern) > 1 and any(map(str.isalnum, definition.pattern))
            return definition.pattern if words else "-"

        def shown(match: re.Match[str]) -> str:
            position = int(match[1]) - 1
            value = counts[position]
            style = current.levels.get(position, _NO_LEVEL).style
            if definition.legal and style not in ("none", "decimalZero"):
                style = "decimal"
            return _formatted(start(position) if value is None else value, style)

        return re.sub(r"%([1-9])", shown, definition.pattern).strip()[:_MAX_LABEL_CHARS]
