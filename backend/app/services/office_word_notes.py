"""The footnotes, endnotes and comments of a Word document, put beside what they are about.

Each stands in a file of its own inside the document, with only a mark in the text, and
the terms of an offer are often in one. A note goes after the paragraph that cites it as
`[^1]: ...`, the form a footnote of a PDF has, so that a chunk of the document keeps it.
"""

from collections.abc import Callable, Set
from typing import Any

from app.services.office_word_drawn import is_on, say, text_paragraph
from app.services.office_word_numbering import roman

_MAX_MARK_CHARS = 10

_RELATIONSHIPS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"


def _own_mark(reference: Any) -> str:
    """Take the mark an author typed for a note, such as `*`, out of the text and return it."""
    from docx.oxml.ns import qn

    # It stands right after the reference. The run can hold words before it, and other notes.
    typed: list[Any] = []
    mark = ""
    following = reference.getnext()
    while following is not None and following.tag == qn("w:t"):
        typed.append(following)
        mark += following.text or ""
        if len(mark) > _MAX_MARK_CHARS or len(typed) > _MAX_MARK_CHARS:
            return "*"
        following = following.getnext()
    if not (mark := mark.strip()):
        return "*"
    for text in typed:
        text.getparent().remove(text)
    return mark


class Notes:
    """Writes the notes of one document into its body."""

    def __init__(self, document_part: Any, read: Callable[[Any, Any], str]) -> None:
        """`read` turns one note, an element of the given part, into text."""
        self._part = document_part
        self._read = read

    def _stored(self, kind: str) -> tuple[Any, dict[str, Any]]:
        """The part that holds the notes of one kind, and its notes by their id."""
        from docx.oxml import parse_xml
        from docx.oxml.ns import qn

        for relationship in self._part.rels.values():
            if relationship.is_external or relationship.reltype != _RELATIONSHIPS + kind:
                continue
            part = relationship.target_part
            try:
                root = part.element if hasattr(part, "element") else parse_xml(part.blob)
            except SyntaxError:  # What lxml raises for XML it cannot parse.
                break
            return part, {
                note.get(qn("w:id")): note for note in root.iterchildren(qn(f"w:{kind[:-1]}"))
            }
        return None, {}

    def write(self, body: Any, *, comments: bool, unseen: Set[Any]) -> None:
        """Write each note where the body first refers to it, and `comments` too if asked.

        A note that only `unseen` paragraphs cite is not in the document any more.
        """
        from docx.oxml.ns import qn

        last: dict[Any, Any] = {}
        """The last note put after each block, so that notes of one block keep their order."""
        for kind, label in (("footnotes", str), ("endnotes", roman)):
            cited = [
                reference
                for reference in body.iter(qn(f"w:{kind[:-1]}Reference"))
                if next(reference.iterancestors(qn("w:p")), None) not in unseen
            ]
            if not cited:
                continue  # Their part can be large, and nothing in it is shown.
            part, notes = self._stored(kind)
            labels: dict[str | None, str] = {}
            number = 0
            for reference in cited:
                name = reference.get(qn("w:id"))
                known = name in labels
                if not known and is_on(reference, "w:customMarkFollows", default="0"):
                    labels[name] = _own_mark(reference)
                elif not known:
                    number += 1
                    labels[name] = label(number)
                say(reference, f"[^{labels[name]}]")
                if known or name not in notes or not (text := self._read(notes[name], part)):
                    continue
                block = reference
                while block.getparent() is not body:
                    block = block.getparent()
                note = text_paragraph(f"[^{labels[name]}]: {text}")
                last.get(block, block).addnext(note)
                last[block] = note
        if comments:
            self._write_comments(body)

    def _write_comments(self, body: Any) -> None:
        from docx.oxml.ns import qn

        cited = list(body.iter(qn("w:commentReference")))
        if not cited:
            return
        part, notes = self._stored("comments")
        for reference in cited:
            # Once each: a file can refer to one comment any number of times.
            note = notes.pop(reference.get(qn("w:id")), None)
            if note is None or not (text := self._read(note, part)):
                continue
            author = " ".join(note.get(qn("w:author"), "").split())
            say(reference, f" [Comment by {author}: {text}]" if author else f" [Comment: {text}]")
