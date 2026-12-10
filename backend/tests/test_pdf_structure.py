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
from app.services.rag._structure import DocumentTags, Heading, document_tags, page_tags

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
        found = page_tags(doc[0], tags, _FLAGS)

    assert found.headings is not None
    assert [heading.level for heading in found.headings] == [1, 2]
    assert found.figures == ()


def test_figures_take_the_alt_text_of_the_trees_figures_in_order() -> None:
    with _open("museum-guide") as doc:
        tags = document_tags(doc)
        assert tags is not None
        alts = [figure.alt for page in doc for figure in page_tags(page, tags, _FLAGS).figures]

    assert alts == [
        "Main hall",
        "Sculpture garden",
        "Map room",
        "Visitors per month, January to June",
    ]


def test_an_untagged_document_has_no_tree() -> None:
    with _open("recipe-card-pages") as doc:
        assert document_tags(doc) is None


def test_a_tree_without_headings_leaves_the_outline_on() -> None:
    with _open("recipe-card") as doc:
        tags = page_tags(doc[0], DocumentTags(has_headings=False), _FLAGS)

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
        headings = page_tags(doc[0], tags, _FLAGS).headings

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


def _page_reading(monkeypatch: pytest.MonkeyPatch, read: Any) -> pymupdf.Page:
    """A real page whose structured text read gives `read`, or raises it."""
    page = pymupdf.open().new_page()

    def get_text(*_args: Any, **_kwargs: Any) -> Any:
        if isinstance(read, Exception):
            raise read
        return read

    monkeypatch.setattr(page, "get_text", get_text)
    return page


def test_a_page_whose_structure_cannot_be_read_falls_back_to_the_outline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = _page_reading(monkeypatch, RuntimeError("damaged page"))

    assert page_tags(page, DocumentTags(has_headings=True), _FLAGS) == _structure.PageTags()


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

    tags = page_tags(_page_reading(monkeypatch, read), DocumentTags(has_headings=True), _FLAGS)

    assert tags.headings == (Heading(2, ((10.0, 20.0, 30.0, 40.0),)),)


def test_figures_without_as_many_alts_get_none(monkeypatch: pytest.MonkeyPatch) -> None:
    figure = {"type": 2, "std": "Figure", "bbox": (0.0, 0.0, 5.0, 5.0), "blocks": []}
    page = _page_reading(monkeypatch, {"blocks": [figure, figure]})

    tags = page_tags(page, DocumentTags(alts={page.xref: ["only one"]}), _FLAGS)

    assert [found.alt for found in tags.figures] == [None, None]
