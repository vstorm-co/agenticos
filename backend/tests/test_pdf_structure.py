"""A tagged PDF's structure tree as PyMuPDF reads it: headings and figures' alt text.

The trees are the ones LibreOffice and Chrome wrote into the corpus PDFs
(`fixtures/pdf_corpus`); a broken tree is made by editing one.
"""

import shutil
from pathlib import Path
from typing import Any

import pymupdf
import pytest

from app.services.rag import _structure
from app.services.rag._structure import (
    ALT_TEXT_LIMIT,
    DocumentTags,
    Heading,
    alt_hint,
    document_tags,
    page_tags,
)

_CORPUS = Path(__file__).parent / "fixtures" / "pdf_corpus" / "pdf"
_FLAGS = pymupdf.TEXTFLAGS_BLOCKS


def _open(name: str) -> pymupdf.Document:
    return pymupdf.open(_CORPUS / f"{name}.pdf")


def _struct_root(doc: pymupdf.Document) -> int:
    return int(doc.xref_get_key(doc.pdf_catalog(), "StructTreeRoot")[1].split()[0])


def test_a_tagged_document_names_its_headings_and_each_page_reads_them() -> None:
    with _open("recipe-card") as doc:
        tags = document_tags(doc)
        assert tags is not None and tags.has_headings
        found = page_tags(doc[0], tags, _FLAGS, figures=True)

    assert found.headings is not None
    assert [heading.level for heading in found.headings] == [1, 2]
    assert found.figures == ()


def test_figures_take_the_alt_text_of_the_trees_figures_in_order() -> None:
    with _open("museum-guide") as doc:
        tags = document_tags(doc)
        assert tags is not None
        alts = [
            figure.alt
            for page in doc
            for figure in page_tags(page, tags, _FLAGS, figures=True).figures
        ]

    assert alts == [
        "Main hall",
        "Sculpture garden",
        "Map room",
        "Visitors per month, January to June",
    ]


def test_a_figures_alt_text_is_cut_where_it_is_read() -> None:
    # Hashed into every placement's cache key: a megabyte of it on a figure must
    # not be carried, and hashed, a thousand times over.
    with _open("museum-guide") as doc:
        figure = next(
            xref
            for xref in range(1, doc.xref_length())
            if doc.xref_get_key(xref, "S") == ("name", "/Figure")
        )
        doc.xref_set_key(figure, "Alt", f"({'word   ' * 200_000})")
        tags = document_tags(doc)

    assert tags is not None
    [long] = [alt for alts in tags.alts.values() for alt in alts if alt and alt.startswith("word")]
    assert long == ("word " * ALT_TEXT_LIMIT)[:ALT_TEXT_LIMIT]


def test_an_alt_hint_is_one_line_of_at_most_the_limit() -> None:
    assert alt_hint("  A map\n of  the hall ") == "A map of the hall"
    assert len(alt_hint("x" * 10 * ALT_TEXT_LIMIT)) == ALT_TEXT_LIMIT


def test_an_untagged_document_has_no_tree() -> None:
    with _open("recipe-card-pages") as doc:
        assert document_tags(doc) is None


def test_a_tree_without_headings_leaves_the_outline_on() -> None:
    with _open("recipe-card") as doc:
        tags = page_tags(doc[0], DocumentTags(has_headings=False), _FLAGS, figures=True)

    assert tags.headings is None


def test_a_role_map_is_followed_and_a_cycle_in_it_ends(tmp_path: Path) -> None:
    path = tmp_path / "roles.pdf"
    shutil.copy(_CORPUS / "recipe-card.pdf", path)
    with pymupdf.open(path) as doc:
        root = _struct_root(doc)
        doc.xref_set_key(root, "RoleMap", "<</Chapter /H2 /Loop /Again /Again /Loop>>")
        for xref in range(1, doc.xref_length()):
            if doc.xref_get_key(xref, "S") == ("name", "/H1"):
                doc.xref_set_key(xref, "S", "/Chapter")
            elif doc.xref_get_key(xref, "S") == ("name", "/H2"):
                doc.xref_set_key(xref, "S", "/Loop")
        tags = document_tags(doc)
        assert tags is not None
        headings = page_tags(doc[0], tags, _FLAGS, figures=False).headings

    # MuPDF maps `Chapter` to `H2` itself; `Loop` never reaches a standard type.
    assert headings is not None
    assert [heading.level for heading in headings] == [2]


def test_a_tree_that_cannot_be_read_is_no_tree(monkeypatch: pytest.MonkeyPatch) -> None:
    with _open("recipe-card") as doc:
        real = doc.xref_get_key

        def broken(xref: int, key: str) -> Any:
            if key == "S":
                raise RuntimeError("damaged object")
            return real(xref, key)

        monkeypatch.setattr(doc, "xref_get_key", broken)
        assert document_tags(doc) is None


class _TextPage:
    def __init__(self, xml: str) -> None:
        self.xml = xml

    def extractXML(self) -> str:
        return self.xml


def _page_reading(
    monkeypatch: pytest.MonkeyPatch, read: Any = None, xml: str | Exception | None = None
) -> pymupdf.Page:
    """A real page whose structured read gives `read` and whose XML is `xml`, or raises them.

    A read that is not given fails the test when it is made.
    """
    page = pymupdf.open().new_page()

    def get_text(*_args: Any, **_kwargs: Any) -> Any:
        assert read is not None, "the structured text was read"
        if isinstance(read, Exception):
            raise read
        return read

    def get_textpage(*_args: Any, **_kwargs: Any) -> _TextPage:
        assert xml is not None, "the page's XML was read"
        if isinstance(xml, Exception):
            raise xml
        return _TextPage(xml)

    monkeypatch.setattr(page, "get_text", get_text)
    monkeypatch.setattr(page, "get_textpage", get_textpage)
    return page


def _figure(box: str = "0 0 5 5", raw: str = "Figure") -> str:
    return f'<struct idx="0" bbox="{box}" raw="{raw}" std="Figure">\n<image bbox="{box}" />\n'


@pytest.mark.parametrize(
    "read", [RuntimeError("damaged page"), {"blocks": [{"type": 2, "std": "H1"}]}]
)
def test_a_page_whose_structure_cannot_be_read_falls_back_to_the_outline(
    monkeypatch: pytest.MonkeyPatch, read: Any
) -> None:
    page = _page_reading(monkeypatch, read, xml=RuntimeError("damaged page"))
    tags = DocumentTags(has_headings=True, alts={page.xref: ["A map"]})

    assert page_tags(page, tags, _FLAGS, figures=True) == _structure.PageTags()


def test_a_heading_with_no_text_and_blocks_other_than_text_are_skipped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    line = {"bbox": (10.0, 20.0, 30.0, 40.0)}
    read = {
        "blocks": [
            {"type": 2, "std": "H1", "blocks": [{"type": 1}]},
            {"type": 2, "std": "H2", "blocks": [{"type": 1}, {"type": 0, "lines": [line]}]},
            {"type": 0, "lines": [line]},
        ]
    }

    tags = page_tags(
        _page_reading(monkeypatch, read), DocumentTags(has_headings=True), _FLAGS, figures=True
    )

    assert tags.headings == (Heading(2, ((10.0, 20.0, 30.0, 40.0),)),)


def test_a_heading_nested_in_a_heading_keeps_its_own_level(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def text(y: float) -> dict[str, Any]:
        return {"type": 0, "lines": [{"bbox": (10.0, y, 30.0, y + 10)}]}

    inner = {"type": 2, "std": "H2", "blocks": [{"type": 2, "std": "Span", "blocks": [text(40)]}]}
    read = {"blocks": [{"type": 2, "std": "H1", "blocks": [text(20), inner]}]}

    tags = page_tags(
        _page_reading(monkeypatch, read), DocumentTags(has_headings=True), _FLAGS, figures=False
    )

    assert tags.headings == (
        Heading(1, ((10.0, 20.0, 30.0, 30.0),)),
        Heading(2, ((10.0, 40.0, 30.0, 50.0),)),
    )


def test_a_tree_nested_deeper_than_pythons_recursion_is_walked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    node: dict[str, Any] = {
        "type": 2,
        "std": "H3",
        "blocks": [{"type": 0, "lines": [{"bbox": (1.0, 2.0, 3.0, 4.0)}]}],
    }
    for _ in range(5000):
        node = {"type": 2, "std": "Div", "blocks": [node]}

    tags = page_tags(
        _page_reading(monkeypatch, {"blocks": [node]}),
        DocumentTags(has_headings=True),
        _FLAGS,
        figures=False,
    )

    assert tags.headings == (Heading(3, ((1.0, 2.0, 3.0, 4.0),)),)


def test_figures_are_found_in_the_pages_xml_by_their_box(monkeypatch: pytest.MonkeyPatch) -> None:
    xml = '<struct idx="0" bbox="0 0 600 800" raw="Document" std="Document">\n'
    xml += _figure("82.5 70.5 529.5 350.25", raw="Bild") + _figure("1e+01 2 3 4") + "</struct>\n"
    page = _page_reading(monkeypatch, xml=xml)

    tags = page_tags(page, DocumentTags(alts={page.xref: ["Hall", None]}), _FLAGS, figures=True)

    assert tags.headings is None
    assert tags.figures == (
        _structure.Figure((82.5, 70.5, 529.5, 350.25), "Hall"),
        _structure.Figure((10.0, 2.0, 3.0, 4.0), None),
    )


def test_figures_without_as_many_alts_get_none(monkeypatch: pytest.MonkeyPatch) -> None:
    page = _page_reading(monkeypatch, xml=_figure() + _figure())

    tags = page_tags(page, DocumentTags(alts={page.xref: ["only one"]}), _FLAGS, figures=True)

    assert [found.alt for found in tags.figures] == [None, None]


@pytest.mark.parametrize(("alts", "figures"), [(["A map"], False), ([None, None], True)])
def test_figures_are_not_read_unless_a_picture_is_described_with_alt_text(
    monkeypatch: pytest.MonkeyPatch, alts: list[str | None], figures: bool
) -> None:
    # The page refuses both reads: neither is needed without headings and alt text.
    page = _page_reading(monkeypatch)

    tags = page_tags(page, DocumentTags(alts={page.xref: alts}), _FLAGS, figures=figures)

    assert tags == _structure.PageTags()
