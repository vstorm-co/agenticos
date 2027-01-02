"""What a Word document shows, for the readers that turn it into text.

python-docx steps over whatever a document wraps in an element of its own: a form
field, a text box, a tracked insertion. A paragraph read that way is short and a
table row is missing a cell, with nothing said about it. `show_final_text` puts
that content where the page has it, and `WordReader` reads the result.

What the document draws rather than writes is put into the text by `office_word_drawn`,
its notes and comments by `office_word_notes`, its paragraph numbers by
`office_word_numbering`.

Its own module so that the ingestion child, which imports only its own handlers
(#2225), can share it with the chat without importing the attachment pipeline.
"""

import math
import re
from collections.abc import Iterator
from typing import Any

from app.services.office_word_drawn import Drawn, is_on, text_run
from app.services.office_word_notes import Notes
from app.services.office_word_numbering import Count, Numbering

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

_MARKERS = (
    "w:bookmarkStart",
    "w:bookmarkEnd",
    "w:commentRangeStart",
    "w:commentRangeEnd",
    "w:moveFromRangeStart",
    "w:moveFromRangeEnd",
    "w:moveToRangeStart",
    "w:moveToRangeEnd",
    "w:permStart",
    "w:permEnd",
    "w:proofErr",
)
"""What may stand between two paragraphs without being anything on the page."""

_ALTERNATE = "{http://schemas.openxmlformats.org/markup-compatibility/2006}AlternateContent"
_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"


def _unwrap(element: Any, content: Any) -> None:
    """Put the children of `content` where `element` stands, and take `element` out."""
    for child in list(content):
        element.addprevious(child)
    element.getparent().remove(element)


def show_final_text(root: Any) -> set[Any]:
    """Rearrange one part of a Word document so that python-docx reads all of its text.

    Changes the parsed tree, which is the reader's own copy. Tracked changes are taken
    as accepted. Content controls and the other wrappers give way to what they hold, or
    a cell inside one would be left out and move the ones after it under the wrong
    heading. A text box follows the paragraph it is anchored to, since the file does not
    say where on the page it ends up. A deleted row keeps its mark for `WordReader.rows`,
    which needs the row to know where a merged cell began.

    Returns the paragraphs that came out of text boxes, whose lists count apart.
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
    for guided in list(root.iter(qn("w:ruby"))):
        # A phonetic guide: the words it is written over are the text.
        _unwrap(guided, guided.iterfind(f"{qn('w:rubyBase')}//{qn('w:t')}"))
    _join_paragraphs(joined)
    return _lift_text_boxes(root)


def _join_paragraphs(paragraphs: list[Any]) -> None:
    """Run each paragraph whose mark was deleted on into the paragraph after it.

    The last first, so that in a run of them every piece of text is moved once. One with
    no paragraph to join and nothing left in it goes, or it would still be a number of
    its list; the last block of a cell only leaves the list, as a cell must have one.
    """
    from docx.oxml.ns import qn

    markers = set(map(qn, _MARKERS))
    for paragraph in reversed(paragraphs):
        after = paragraph.getnext()
        while after is not None and after.tag in markers:
            # Taken out, so that the paragraphs before do not each step over it again.
            after.getparent().remove(after)
            after = paragraph.getnext()
        if after is None or after.tag != qn("w:p"):
            if next(paragraph.iter(qn("w:r"), qn("m:r")), None) is not None:
                continue
            if after is not None:
                paragraph.getparent().remove(paragraph)
            else:
                paragraph.remove(paragraph.find(qn("w:pPr")))
            continue
        content = [child for child in paragraph if child.tag != qn("w:pPr")]
        # The first child alone: `find` would go through all the text joined so far.
        first = next(after.iterchildren(), None)
        start = 1 if first is not None and first.tag == qn("w:pPr") else 0
        for child in reversed(content):
            after.insert(start, child)
        paragraph.getparent().remove(paragraph)


def _lift_text_boxes(root: Any) -> set[Any]:
    """Put what each text box holds after the paragraph the box is anchored to."""
    from docx.oxml.ns import qn

    # Word writes a text box twice, the second time for programs that cannot draw the
    # first. A character such as an emoji has its plain text only in that second version.
    box = qn("w:txbxContent")
    for alternate in list(root.iter(_ALTERNATE)):
        if alternate.getparent() is None:
            continue  # It stood in a version that was just left out.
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
        elif not written and fallback is not None and len(alternate) > 1:
            # Both versions show the same drawing, which is to be named once.
            alternate.remove(fallback)

    depths: dict[Any, int] = {}
    for content in root.iter(box):
        depths[content] = depths.get(next(content.iterancestors(box), None), -1) + 1
    # The outer boxes first, so that a block is moved once however deep it lies. Within
    # a depth from the last to the first, so that boxes sharing an anchor keep their order.
    ordered = list(reversed(depths))
    ordered.sort(key=depths.__getitem__)
    lifted: set[Any] = set()
    for content in ordered:
        anchor = next(content.iterancestors(qn("w:p")), None)
        if anchor is None:
            continue
        lifted.update(content.iter(qn("w:p")))
        for block in reversed(list(content)):
            anchor.addnext(block)
    return lifted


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


def inner_blocks(container: Any) -> Iterator[Any]:
    """The paragraphs and tables right under the body, a cell, a header or a footer.

    As `iter_inner_content` gives them. That and the `text` of a paragraph and of a run
    ask for elements of several kinds with one XPath, which compares every element found
    with every other: a page of 200,000 line breaks took minutes.
    """
    from docx.oxml.ns import qn
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    for element in container._element.iterchildren(qn("w:p"), qn("w:tbl")):
        kind = Paragraph if element.tag == qn("w:p") else Table
        yield kind(element, container)


def paragraph_runs(paragraph: Any) -> Iterator[tuple[Any, Any]]:
    """Each run of a paragraph, with the link it stands in or `None`."""
    from docx.oxml.ns import qn

    for child in paragraph._p.iterchildren(qn("w:r"), qn("w:hyperlink")):
        if child.tag == qn("w:r"):
            yield child, None
        else:
            for run in child.iterchildren(qn("w:r")):
                yield run, child


def run_text(run: Any) -> str:
    """The text of one run, its tabs and line breaks with it."""
    from docx.oxml.ns import qn

    written = {qn("w:tab"): "\t", qn("w:ptab"): "\t", qn("w:noBreakHyphen"): "-", qn("w:cr"): "\n"}
    parts: list[str] = []
    for child in run:
        if child.tag == qn("w:t"):
            parts.append(child.text or "")
        elif child.tag != qn("w:br"):
            parts.append(written.get(child.tag, ""))
        elif child.get(qn("w:type"), "textWrapping") == "textWrapping":
            parts.append("\n")
    return "".join(parts)


def paragraph_text(paragraph: Any) -> str:
    """The text of one paragraph."""
    return "".join(run_text(run) for run, _ in paragraph_runs(paragraph))


def markdown_row(texts: list[str]) -> str:
    """One row of a markdown table."""
    return "| " + " | ".join(text.replace("|", "\\|") for text in texts) + " |"


def _unseen(root: Any) -> set[Any]:
    """The paragraphs of deleted rows and of cells hidden under a merged one."""
    from docx.oxml.ns import qn

    # Each row and cell once, however many times its properties say the same.
    hidden = {
        mark.getparent().getparent()
        for mark in root.iter(qn("w:del"))
        if mark.getparent().tag == qn("w:trPr")
    }
    cells = {merged.getparent().getparent() for merged in root.iter(qn("w:vMerge"))}
    hidden.update(cell for cell in cells if cell.tag == qn("w:tc") and _continues_merge(cell))
    return {paragraph for element in hidden for paragraph in element.iter(qn("w:p"))}


class WordReader:
    """A Word document as text, its tables as markdown tables."""

    def __init__(
        self,
        document: Any,
        *,
        max_cells: float = math.inf,
        repeat_down: bool = False,
        blank_lines: bool = False,
        comments: bool = False,
        bare_pictures: bool = False,
    ) -> None:
        """Read `document`, at most `max_cells` table cells of it.

        `repeat_down` writes a cell merged downwards on every row it covers. A table
        that is cut into chunks between its rows needs that: a row on its own would not
        say which group it belongs to. `blank_lines` keeps the empty paragraphs of the
        body. `comments` reads what reviewers wrote in the margin, which is not part of
        the document: only for a reader the file was handed to, never for an index
        others search. `bare_pictures` marks a picture that has no description.
        """
        self._document = document
        self._cells_left = max_cells
        self._repeat_down = repeat_down
        self._blank_lines = blank_lines
        self._drawn = Drawn(bare_pictures=bare_pictures)
        self._watermarks: dict[str, None] = {}
        self._note_counts: dict[Any, Count] = {}
        body = document.element.body
        self._numbering = self._defined_lists()
        boxed = show_final_text(body)
        unseen = _unseen(body)
        self._drawn.write(body, document.part, unseen=unseen)
        Notes(document.part, self._note_text).write(body, comments=comments, unseen=unseen)
        self._number(body, boxed)
        # Both before the first line is written: a watermark can stand in either.
        self._headers = self._prepared("header")
        self._footers = self._prepared("footer")

    @property
    def capped(self) -> bool:
        """Whether `max_cells` stopped the read."""
        return self._cells_left < 0

    @property
    def watermarks(self) -> list[str]:
        """The words laid over the pages, such as `DRAFT`, each as a line of its own."""
        return [f"[Watermark: {text}]" for text in self._watermarks]

    def lines(self) -> Iterator[str]:
        """The watermarks, the headers, the body in document order, then the footers.

        A blank line stands around each table and between the four.
        """
        started = False
        for story in (
            iter(self.watermarks),
            self._running(self._headers),
            self._blocks(self._document._body, blank_lines=self._blank_lines),
            self._running(self._footers),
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
        return inner_blocks(self._document._body)

    def _note_text(self, note: Any, part: Any) -> str:
        """The text of a footnote, an endnote or a comment on one line, as a table cell's is."""
        from docx.oxml import OxmlElement
        from docx.table import _Cell

        boxed = show_final_text(note)
        self._drawn.write(note, part, unseen=_unseen(note))
        self._number(note, boxed, part)
        cell = OxmlElement("w:tc")
        cell.extend(list(note))
        return self._cell_text(_Cell(cell, self._document))

    def _defined_lists(self) -> Numbering | None:
        """The lists the document defines, or `None` where it has none that can be read."""
        from docx.opc.constants import RELATIONSHIP_TYPE

        lists = self._related(RELATIONSHIP_TYPE.NUMBERING)
        if lists is None:
            return None
        return Numbering(lists, self._related(RELATIONSHIP_TYPE.STYLES))

    def _related(self, kind: str) -> Any:
        """The root of the part the document names as its `kind`, or `None`."""
        root = None
        for relationship in self._document.part.rels.values():
            if relationship.reltype == kind and not relationship.is_external:
                root = getattr(relationship.target_part, "element", None)
        return root

    def _number(self, root: Any, boxed: set[Any], notes: Any = None) -> None:
        """Write before each paragraph of a list the number Word draws there.

        The lists of the text boxes (`boxed`) count apart from those around them, and the
        `notes` of one part count on from note to note.
        """
        from docx.oxml.ns import qn

        if self._numbering is None:
            return
        count, boxes = Count(self._numbering), Count(self._numbering)
        if notes is not None:
            count = self._note_counts.setdefault(notes, count)
        unseen = _unseen(root)
        for paragraph in list(root.iter(qn("w:p"))):
            if paragraph in unseen:
                continue
            label = (boxes if paragraph in boxed else count).label(paragraph)
            if label:
                self._write_label(paragraph, label)

    def _write_label(self, paragraph: Any, label: str) -> None:
        """Put the number of a list before the text of its `paragraph`."""
        from docx.oxml.ns import qn

        written = text_run(f"{label} ")
        properties = paragraph.find(qn("w:pPr"))
        if properties is None:
            paragraph.insert(0, written)
        else:
            properties.addnext(written)

    def _paragraph_text(self, paragraph: Any) -> str:
        """The text of one paragraph, in the body or in a table cell."""
        return paragraph_text(paragraph)

    def _prepared(self, kind: str) -> list[Any]:
        """The header or footer parts that are shown, with everything in them as text."""
        parts = self._running_parts(kind)
        for part in parts:
            boxed = show_final_text(part.element)
            marks = self._drawn.write(
                part.element, part, running=True, unseen=_unseen(part.element)
            )
            self._watermarks |= dict.fromkeys(marks)
            self._number(part.element, boxed)
        return parts

    def _running(self, parts: list[Any]) -> Iterator[str]:
        """The lines of the document's headers or footers, each text once."""
        from docx.blkcntnr import BlockItemContainer

        read: set[tuple[str, ...]] = set()
        for part in parts:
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
        even = settings is not None and is_on(settings.element.find(qn("w:evenAndOddHeaders")))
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
                "first": is_on(section.find(qn("w:titlePg"))),
                "default": True,
                "even": even,
            }
            shown |= dict.fromkeys(
                current[page] for page in pages if pages[page] and page in current
            )
        return list(shown)

    def _blocks(self, container: Any, *, blank_lines: bool = False) -> Iterator[str]:
        """The paragraphs and tables of one container, with a blank line around each table."""
        from docx.table import Table

        after_table: bool | None = None
        for block in inner_blocks(container):
            is_table = isinstance(block, Table)
            lines = self._table_lines(block) if is_table else iter((self._paragraph_text(block),))
            for position, line in enumerate(lines):
                if not (line.strip() or blank_lines):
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
                    name = above.get(column, "")
                    texts.append(name)
                    filled = filled or bool(name)
                    # Begun in a deleted row, it is written here once even if it is long.
                    if not deleted and (not self._repeat_down or len(name) > _REPEATED_MAX_CHARS):
                        above.pop(column, None)
                else:
                    text = self._cell_text(_Cell(tc, table))
                    texts.append(text)
                    filled = filled or bool(text)
                    repeated = self._repeat_down and len(text) <= _REPEATED_MAX_CHARS
                    above[column] = text if repeated or deleted else ""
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
        for block in inner_blocks(cell):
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
                parts.append(" ".join(self._paragraph_text(block).split()))
        return " ".join(filter(None, parts))
