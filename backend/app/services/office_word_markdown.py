"""A Word document as the Markdown an App's document editor works on.

`WordReader` reads what the page shows as plain text, for a model. A person goes on
editing what is imported into an App, so this keeps the structure Markdown has a form
for: headings, quotations, lists, emphasis and links. All text is escaped, or a line
of the file could become a heading, a link or an executable visual of the App.
"""

import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import groupby
from operator import itemgetter
from typing import Any

from app.services.office_word import WordReader, inner_blocks, paragraph_runs, run_text
from app.services.office_word_drawn import is_on

_ESCAPE = re.compile(r"([\\`*_[\]{}<>()#+.!|>&~=-])")
_SIMPLE_NUMBER = re.compile(r"(0|[1-9][0-9]{0,8})([.)])")
"""A number Markdown can give a list item. `1.1.`, `01.`, `a)` and `Art. 1` stay text."""
_LINK = re.compile(r"(?i)(?:https?://|mailto:)[^\s<>\\]+")
_LIST_STYLE = re.compile(r"list (?:bullet|number) ([2-5])")


def _escaped(text: str) -> str:
    return _ESCAPE.sub(r"\\\1", text)


def _stands_apart(character: str) -> bool:
    """Whether emphasis may begin or end beside this character whatever is inside it."""
    return not character or character.isspace() or unicodedata.category(character)[0] == "P"


def _emphasized(marker: str, text: str, before: str, after: str) -> str:
    """`text` in its emphasis, which stands between the characters `before` and `after`."""
    inner = text.strip()
    if not inner:
        return text
    lead = text[: len(text) - len(text.lstrip())]
    tail = text[len(text.rstrip()) :]
    # Markdown does not read `**Price:**100` as bold, but would show the asterisks.
    opens = inner[0].isalnum() or _stands_apart(lead[-1:] or before)
    closes = inner[-1].isalnum() or _stands_apart(tail[:1] or after)
    if not (opens and closes):
        marker = ""
    return f"{lead}{marker}{_escaped(inner)}{marker}{tail}"


def _with_emphasis(pieces: list[tuple[str, str]]) -> str:
    """Texts that follow each other, each in the emphasis written before it."""
    return "".join(
        _emphasized(
            marker,
            text,
            pieces[position - 1][1][-1:] if position else "",
            pieces[position + 1][1][:1] if position + 1 < len(pieces) else "",
        )
        for position, (marker, text) in enumerate(pieces)
    )


@dataclass(frozen=True)
class _Item:
    """The last item of a list that is still open."""

    level: int
    indent: int
    text_indent: int
    number: int | None
    delimiter: str


class MarkdownReader(WordReader):
    """Reads a Word document as the blocks of a Markdown document."""

    def __init__(
        self, document: Any, *, max_cells: int, max_table_cells: int, max_link_chars: int
    ) -> None:
        """Read at most `max_cells` cells, and no table of more than `max_table_cells`.

        A file states an address once and can link to it any number of times, so the
        addresses written may have `max_link_chars` characters together.
        """
        self._max_table_cells = max_table_cells
        self._link_chars_left = max_link_chars
        self._labels: dict[Any, str] = {}
        self._kinds: dict[str | None, tuple[str, int]] = {}
        self._literal = False
        super().__init__(document, max_cells=max_cells, bare_pictures=True)
        self._styles = self._style_names()

    @property
    def watermarks(self) -> list[str]:
        return [_escaped(text) for text in super().watermarks]

    def _note_text(self, note: Any, part: Any) -> str:
        # Put into the body as text, and escaped there with the rest of the paragraph.
        self._literal = True
        try:
            return super()._note_text(note, part)
        finally:
            self._literal = False

    def _write_label(self, paragraph: Any, label: str) -> None:
        if self._literal:
            super()._write_label(paragraph, label)
        else:
            self._labels[paragraph] = label

    def _paragraph_text(self, paragraph: Any) -> str:
        if self._literal:
            return super()._paragraph_text(paragraph)
        text = self._inline(paragraph)
        label = self._labels.get(paragraph._p)
        return f"{_escaped(label)} {text}" if label else text

    def _blocks(self, container: Any, *, blank_lines: bool = False) -> Iterator[str]:
        """Each paragraph, list item and table of `container` as one Markdown block."""
        from docx.table import Table

        items: list[_Item] = []
        for block in inner_blocks(container):
            if isinstance(block, Table):
                items.clear()
                text = self._markdown_table(block)
            else:
                text = self._markdown_paragraph(block, items)
            if text:
                yield text
            if self.capped:
                return

    def rows(self, table: Any) -> Iterator[list[str]]:
        """The rows of a table, inside a cell as well, that has no more cells than allowed."""
        width = 0
        for count, texts in enumerate(super().rows(table), start=1):
            width = max(width, len(texts))
            if width * count > self._max_table_cells:
                raise ValueError("A table of the Word document has too many cells")
            yield texts

    def _markdown_table(self, table: Any) -> str:
        rows = list(self.rows(table))
        if not rows:
            return ""
        width = max(map(len, rows))
        rows.insert(1, ["---"] * width)
        return "\n".join("| " + " | ".join(row + [""] * (width - len(row))) + " |" for row in rows)

    def _markdown_paragraph(self, paragraph: Any, items: list[_Item]) -> str:
        from docx.oxml.ns import qn

        properties = paragraph._p.find(qn("w:pPr"))
        prefix, style_level = self._kind(properties)
        text = self._inline(paragraph)
        if not text:
            return ""
        label = self._labels.get(paragraph._p, "")
        if self._numbering is None and properties is not None:
            label = "-" if properties.find(qn("w:numPr")) is not None else ""
        if not prefix and (label == "-" or _SIMPLE_NUMBER.fullmatch(label)):
            level = 0 if self._numbering is None else self._numbering.level(properties)
            return _list_item(label, text, level or style_level, items)
        items.clear()
        if label:
            text = f"{_escaped(label)} {text}"
        # A heading is one line.
        return prefix + (text.replace("  \n", " ") if prefix.startswith("#") else text)

    def _inline(self, paragraph: Any) -> str:
        """The text of a paragraph with its emphasis and links, each line without spaces around it."""
        # Word can split a single word into runs. Adjacent Markdown delimiters
        # would leave literal asterisks in the middle of the word.
        written = ""
        for link, runs in groupby(self._runs(paragraph), key=itemgetter(0)):
            text = _with_emphasis(
                [
                    (marker, "".join(text for _, _, text in group))
                    for marker, group in groupby(runs, key=itemgetter(1))
                ]
            )
            written += f"[{text}]({link})" if link else text
        return "  \n".join(filter(None, map(str.strip, written.split("\n"))))

    def _runs(self, paragraph: Any) -> Iterator[tuple[str, str, str]]:
        """The link, the emphasis and the text of each run that has any text."""
        from docx.oxml.ns import qn

        before = ""
        for hyperlink, runs in groupby(paragraph_runs(paragraph), key=itemgetter(1)):
            texts = [(run, text) for run, _ in runs if (text := run_text(run).replace("\t", " "))]
            if not texts:
                continue
            link = "" if hyperlink is None else self._address(hyperlink, paragraph.part)
            if link != before:
                self._link_chars_left -= len(link)
                if self._link_chars_left < 0:
                    raise ValueError("The links of the Word document are too long")
            before = link
            for run, text in texts:
                flags = run.find(qn("w:rPr"))
                marker = "".join(
                    mark
                    for name, mark in (("w:i", "*"), ("w:b", "**"))
                    if flags is not None and is_on(flags.find(qn(name)))
                )
                yield link, marker, text

    def _address(self, hyperlink: Any, part: Any) -> str:
        """Where a link leads, or nothing unless it is a page on the web or an e-mail address."""
        from docx.oxml.ns import qn

        relationship = part.rels.get(hyperlink.get(qn("r:id")))
        if relationship is None or not relationship.is_external:
            return ""
        address = relationship.target_ref
        if anchor := hyperlink.get(qn("w:anchor")):
            address = f"{address}#{anchor}"
        if not _LINK.fullmatch(address):
            return ""
        for character in "()|*_`[]":
            address = address.replace(character, f"%{ord(character):02X}")
        # Markdown would read `&copy;` in an address as the character it names.
        return address.replace("&", "&amp;")

    def _style_names(self) -> dict[str | None, tuple[str, str | None]]:
        """The name of each style and the style it is based on, by its id."""
        from docx.opc.constants import RELATIONSHIP_TYPE
        from docx.oxml.ns import qn

        styles = self._related(RELATIONSHIP_TYPE.STYLES)
        names: dict[str | None, tuple[str, str | None]] = {}
        for style in () if styles is None else styles.iterchildren(qn("w:style")):
            name, parent = style.find(qn("w:name")), style.find(qn("w:basedOn"))
            names[style.get(qn("w:styleId"))] = (
                "" if name is None else name.get(qn("w:val"), "").lower(),
                None if parent is None else parent.get(qn("w:val")),
            )
        return names

    def _kind(self, properties: Any) -> tuple[str, int]:
        """What Markdown writes before a paragraph of this style, and how deep a list it is.

        Told by the name of the style or of one it is based on. Word translates the id of
        a style, `1` for the first heading in some languages, and never the name it stores.
        """
        from docx.oxml.ns import qn

        style = None if properties is None else properties.find(qn("w:pStyle"))
        current = None if style is None else style.get(qn("w:val"))
        chain: dict[str | None, None] = {}
        found = ("", 0)
        while current in self._styles and current not in chain:
            if current in self._kinds:
                found = self._kinds[current]
                break
            chain[current] = None
            name, current = self._styles[current]
            if heading := re.fullmatch(r"heading ([1-9])", name):
                found = ("#" * min(int(heading[1]), 6) + " ", 0)
            elif name == "title":
                found = ("# ", 0)
            elif name in ("quote", "intense quote"):
                found = ("> ", 0)
            elif deeper := _LIST_STYLE.fullmatch(name):
                found = ("", int(deeper[1]) - 1)
            else:
                continue
            break
        self._kinds |= dict.fromkeys(chain, found)
        return found


def _list_item(label: str, text: str, level: int, items: list[_Item]) -> str:
    """One item of a list, under the item of the list around it. Keeps `items` up to date."""
    while items and items[-1].level > level:
        items.pop()
    beside = items.pop() if items and items[-1].level == level else None
    indent = beside.indent if beside else items[-1].text_indent if items else 0
    number, delimiter = None, ""
    if simple := _SIMPLE_NUMBER.fullmatch(label):
        number, delimiter = int(simple[1]), simple[2]
        if beside and beside.number is not None:
            # Markdown counts an item on from the one before it, whatever number it has.
            # Only another delimiter begins a new list.
            delimiter = beside.delimiter
            if number != beside.number + 1:
                delimiter = ")" if delimiter == "." else "."
    marker = "-" if number is None else f"{number}{delimiter}"
    text_indent = indent + len(marker) + 1
    items.append(_Item(level, indent, text_indent, number, delimiter))
    return f"{' ' * indent}{marker} " + text.replace("\n", "\n" + " " * text_indent)
