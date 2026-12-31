"""What a Word document shows, for the readers that turn it into text.

python-docx steps over whatever a document wraps in an element of its own: a form
field, a text box, a tracked insertion. A paragraph read that way is short and a
table row is missing a cell, with nothing said about it. `show_final_text` puts
that content where the page has it, and `WordReader` reads the result.

Its own module so that the ingestion child, which imports only its own handlers
(#2225), can share it with the chat without importing the attachment pipeline.
"""

import math
import re
from collections.abc import Iterator
from typing import Any

_MAX_COLUMNS = 63
"""How wide a table row may be padded for merged cells: the most columns Word allows.

A span is a number the file states, so the empty cells written for it are bounded
for the row as a whole rather than taken on trust.
"""

_REPEATED_MAX_CHARS = 200
"""The longest text of a merged cell that is repeated on the rows below it.

Enough for the name of a group. One long cell merged down a long table would
otherwise be copied onto every row.
"""

_WRAPPERS = ("w:ins", "w:moveTo", "w:smartTag", "w:customXml", "w:fldSimple", "w:bdo", "w:dir")
"""Elements whose children are the document's own text, one level further down."""

_REMOVED = ("w:del", "w:moveFrom")
"""What a tracked change took out. Its text is still in the file, but not in the document."""

_ALTERNATE = "{http://schemas.openxmlformats.org/markup-compatibility/2006}AlternateContent"
_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"


def _is_on(element: Any) -> bool:
    """Whether a Word on/off property is present and not switched off."""
    from docx.oxml.ns import qn

    return element is not None and element.get(qn("w:val"), "1") not in ("0", "false", "off")


def _unwrap(element: Any, content: Any) -> None:
    """Put the children of `content` where `element` stands, and take `element` out."""
    for child in list(content):
        element.addprevious(child)
    element.getparent().remove(element)


def show_final_text(root: Any) -> None:
    """Rearrange one part of a Word document so that python-docx reads all of its text.

    Changes the parsed tree, which is the reader's own copy. Tracked changes are taken
    as accepted. Content controls and the other wrappers give way to what they hold, or
    a cell inside one would be left out and move the ones after it under the wrong
    heading. A text box follows the paragraph it is anchored to, since the file does not
    say where on the page it ends up. A deleted row keeps its mark for `WordReader.rows`,
    which needs the row to know where a merged cell began.
    """
    from docx.oxml.ns import qn

    joined: list[Any] = []
    for removed in list(root.iter(*map(qn, _REMOVED))):
        parent = removed.getparent()
        if parent.tag == qn("w:trPr"):
            continue
        if parent.tag == qn("w:rPr") and parent.getparent().tag == qn("w:pPr"):
            joined.append(parent.getparent().getparent())
        parent.remove(removed)
    for control in list(root.iter(qn("w:sdt"))):
        content = control.find(qn("w:sdtContent"))
        _unwrap(control, () if content is None else content)
    for wrapper in list(root.iter(*map(qn, _WRAPPERS))):
        _unwrap(wrapper, wrapper)
    _join_paragraphs(joined)
    _lift_text_boxes(root)


def _join_paragraphs(paragraphs: list[Any]) -> None:
    """Run each paragraph whose mark was deleted on into the paragraph after it.

    The last first, so that in a run of them every piece of text is moved once.
    """
    from docx.oxml.ns import qn

    for paragraph in reversed(paragraphs):
        after = paragraph.getnext()
        if after is None or after.tag != qn("w:p"):
            continue
        content = [child for child in paragraph if child.tag != qn("w:pPr")]
        # The first child alone: `find` would go through all the text joined so far.
        first = next(after.iterchildren(), None)
        start = 1 if first is not None and first.tag == qn("w:pPr") else 0
        for child in reversed(content):
            after.insert(start, child)
        paragraph.getparent().remove(paragraph)


def _lift_text_boxes(root: Any) -> None:
    """Put what each text box holds after the paragraph the box is anchored to."""
    from docx.oxml.ns import qn

    # Word writes a text box twice, the second time for programs that cannot draw the
    # first. A character such as an emoji has its plain text only in that second version.
    box = qn("w:txbxContent")
    for alternate in list(root.iter(_ALTERNATE)):
        written = False
        for version in list(alternate):
            if written:
                alternate.remove(version)
            written = written or next(version.iter(box), None) is not None
        fallback = alternate.find(_FALLBACK)
        if (
            not written
            and fallback is not None
            and next(fallback.iter(qn("w:t")), None) is not None
        ):
            _unwrap(alternate, fallback)

    depths: dict[Any, int] = {}
    for content in root.iter(box):
        depths[content] = depths.get(next(content.iterancestors(box), None), -1) + 1
    # The outer boxes first, so that a block is moved once however deep it lies. Within
    # a depth from the last to the first, so that boxes sharing an anchor keep their order.
    ordered = list(reversed(depths))
    ordered.sort(key=depths.__getitem__)
    for content in ordered:
        anchor = next(content.iterancestors(qn("w:p")), None)
        if anchor is None:
            continue
        for block in reversed(list(content)):
            anchor.addnext(block)


def _number(element: Any, path: tuple[str, str], default: int) -> int:
    """The number a table property states, or `default` where it states none.

    Read from the XML because python-docx raises on a value it cannot parse, and one
    malformed span would then cost the whole document rather than one table's columns.
    """
    from docx.oxml.ns import qn

    found = element.find("/".join(qn(tag) for tag in path))
    value = "" if found is None else found.get(qn("w:val"), "")
    return int(value) if re.fullmatch(r"[0-9]{1,9}", value) else default


def _continues_merge(tc: Any) -> bool:
    """Whether a cell is the lower part of one merged downwards.

    Word shows only the first cell of such a merge. Text left in the others is not
    on the page, so it is not read either.
    """
    from docx.oxml.ns import qn

    merge = tc.find(f"{qn('w:tcPr')}/{qn('w:vMerge')}")
    return merge is not None and merge.get(qn("w:val"), "continue") == "continue"


def markdown_row(texts: list[str]) -> str:
    """One row of a markdown table."""
    return "| " + " | ".join(text.replace("|", "\\|") for text in texts) + " |"


class WordReader:
    """A Word document as text, its tables as markdown tables."""

    def __init__(
        self, document: Any, *, max_cells: float = math.inf, repeat_down: bool = False
    ) -> None:
        """Read `document`, at most `max_cells` table cells of it.

        `repeat_down` writes a cell merged downwards on every row it covers. A table
        that is cut into chunks between its rows needs that: a row on its own would not
        say which group it belongs to.
        """
        self._document = document
        self._cells_left = max_cells
        self._repeat_down = repeat_down
        show_final_text(document.element.body)

    @property
    def capped(self) -> bool:
        """Whether `max_cells` stopped the read."""
        return self._cells_left < 0

    def lines(self) -> Iterator[str]:
        """The headers, the body in document order, then the footers.

        A blank line stands around each table and between the three.
        """
        started = False
        for story in (
            self._running("header"),
            self._blocks(self._document),
            self._running("footer"),
        ):
            opened = False
            for line in story:
                if started and not opened:
                    yield ""
                started = opened = True
                yield line
            if self.capped:
                return

    def blocks(self) -> Iterator[Any]:
        """The paragraphs and tables of the body, in document order."""
        return self._document.iter_inner_content()

    def _running(self, kind: str) -> Iterator[str]:
        """The lines of the document's headers or footers, each text once."""
        from docx.blkcntnr import BlockItemContainer

        read: set[tuple[str, ...]] = set()
        for part in self._running_parts(kind):
            show_final_text(part.element)
            lines = tuple(self._blocks(BlockItemContainer(part.element, part)))
            if lines not in read:
                read.add(lines)
                yield from lines
            if self.capped:
                return

    def _running_parts(self, kind: str) -> list[Any]:
        """The header or footer parts some section shows, in order, each of them once.

        A section without a header of its own has the one before it, whether or not that
        section shows it. One for first or for even pages stays in the file after the
        option is turned off, and Word does not show it then.
        """
        from docx.oxml.ns import qn
        from docx.parts.settings import SettingsPart

        related = self._document.part.related_parts
        settings = next((part for part in related.values() if isinstance(part, SettingsPart)), None)
        even = settings is not None and _is_on(settings.element.find(qn("w:evenAndOddHeaders")))
        current: dict[str, Any] = {}
        # By part: a file can name one part under any number of ids.
        shown: dict[Any, None] = {}
        for section in self._document.element.body.iter(qn("w:sectPr")):
            # The section as it was before a tracked change.
            if section.getparent().tag == qn("w:sectPrChange"):
                continue
            for reference in section.iterchildren(qn(f"w:{kind}Reference")):
                part = related.get(reference.get(qn("r:id")))
                if getattr(getattr(part, "element", None), "tag", None) in (
                    qn("w:hdr"),
                    qn("w:ftr"),
                ):
                    current[reference.get(qn("w:type"), "default")] = part
            pages = {
                "first": _is_on(section.find(qn("w:titlePg"))),
                "default": True,
                "even": even,
            }
            shown |= dict.fromkeys(
                current[page] for page in pages if pages[page] and page in current
            )
        return list(shown)

    def _blocks(self, container: Any) -> Iterator[str]:
        """The paragraphs and tables of one container, with a blank line around each table."""
        from docx.table import Table

        after_table: bool | None = None
        for block in container.iter_inner_content():
            is_table = isinstance(block, Table)
            lines = self._table_lines(block) if is_table else iter((block.text,))
            for position, line in enumerate(lines):
                if not line.strip():
                    continue
                if position == 0 and after_table is not None and (is_table or after_table):
                    yield ""
                yield line
                after_table = is_table
            if self.capped:
                return

    def _table_lines(self, table: Any) -> Iterator[str]:
        """A table as the lines of a markdown table, its first row as the header.

        A line is built only when it is asked for, so a long table stops at the
        reader's character budget.
        """
        headed = False
        for texts in self.rows(table):
            yield markdown_row(texts)
            if not headed:
                yield "|" + "---|" * len(texts)
                headed = True

    def rows(self, table: Any) -> Iterator[list[str]]:
        """The rows of a table that hold any text, one text for each column.

        A merged cell is written once, in its first position, with the others it spans
        left empty, so the columns still line up. Cells are taken as the file stores
        them: `row.cells` repeats a merged cell in every position it spans and builds a
        list as long as the span the file claims.
        A table costs one cell of the budget and a row at least one, since a file can
        hold tables of no rows and rows of no cells. A row in which the budget runs out
        ends at the cell that spent it.
        A row deleted with Track Changes is not written, but a merged cell it began goes
        on below it, with whatever text the deletion left. Without that the rows under
        it would carry the name of the group before theirs.
        """
        from docx.oxml.ns import qn
        from docx.table import _Cell

        self._cells_left -= 1
        above: dict[int, str] = {}
        for row in table.rows:
            cells = row._tr.tc_lst
            self._cells_left -= max(len(cells), 1)
            if self.capped:
                return
            before = _number(row._tr, ("w:trPr", "w:gridBefore"), 0)
            after = _number(row._tr, ("w:trPr", "w:gridAfter"), 0)
            deleted = row._tr.find(f"{qn('w:trPr')}/{qn('w:del')}") is not None
            texts = [""] * min(before, _MAX_COLUMNS)
            filled = False
            for tc in cells:
                column = len(texts)
                if _continues_merge(tc):
                    texts.append(above.get(column, ""))
                    if not (self._repeat_down or deleted):
                        above.pop(column, None)
                else:
                    text = self._cell_text(_Cell(tc, table))
                    texts.append(text)
                    filled = filled or bool(text)
                    carried = self._repeat_down or deleted
                    above[column] = text if carried and len(text) <= _REPEATED_MAX_CHARS else ""
                if self.capped:
                    break
                span = _number(tc, ("w:tcPr", "w:gridSpan"), 1)
                texts += [""] * min(span - 1, _MAX_COLUMNS - len(texts))
            texts += [""] * min(after, _MAX_COLUMNS - len(texts))
            if filled and not deleted:
                yield texts

    def _cell_text(self, cell: Any) -> str:
        """Everything one table cell holds: its paragraphs, and any table inside it.

        A markdown cell cannot hold a table, so a nested one is written inline, its
        cells joined with " / " and its rows with "; ". A blank cell keeps its place
        between the others, or the values after it would read under the wrong heading.
        Line breaks and runs of spaces go paragraph by paragraph rather than over the
        whole cell, which would go through a deeply nested text again at every level.
        """
        from docx.table import Table

        parts: list[str] = []
        for block in cell.iter_inner_content():
            if isinstance(block, Table):
                rows: list[str] = []
                for texts in self.rows(block):
                    while not texts[-1]:
                        texts.pop()
                    rows.append(" / ".join(texts))
                parts.append("; ".join(rows))
                if self.capped:
                    break
            else:
                parts.append(" ".join(block.text.split()))
        return " ".join(filter(None, parts))
