"""Web links in LiteParse's markdown, placed from the page's link annotations.

The PDFs are made here; PyMuPDF only authors them, LiteParse reads them.
"""

from pathlib import Path

import pymupdf
import pytest
from liteparse.types import (
    AnnotationRect,
    DocumentAnnotation,
    LayoutBlock,
    ParsedPage,
    TextItem,
    WordBox,
)

from app.services.rag._liteparse_links import markdown_with_links
from app.services.rag.documents import LiteParseParser

pytestmark = pytest.mark.anyio


def _linked_pdf(path: Path, lines: list[str], links: list[tuple[int, str, str]]) -> Path:
    """A one-page PDF with `lines` of text and a link over `(line, words, uri)` each."""
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        for n, line in enumerate(lines):
            page.insert_text((72, 100 + 14 * n), line, fontsize=11)
        for n, words, uri in links:
            area = page.search_for(words, clip=(0, 88 + 14 * n, 600, 104 + 14 * n))[0]
            page.insert_link({"kind": pymupdf.LINK_URI, "from": area, "uri": uri})
        pdf.save(path)
    return path


async def _markdown(path: Path, *, output_format: str = "markdown") -> str:
    document = await LiteParseParser(enable_ocr=False, output_format=output_format).parse(path)
    return "\n\n".join(page.content for page in document.pages)


async def test_a_link_is_written_on_the_words_it_covers(tmp_path: Path) -> None:
    path = _linked_pdf(
        tmp_path / "packing.pdf",
        ["Remember the train times: see the timetable. Bring a coat."],
        [(0, "see the timetable.", "https://example.org/timetable")],
    )

    assert "times: [see the timetable.](https://example.org/timetable) Bring" in await _markdown(
        path
    )


async def test_a_link_wrapped_over_two_lines_is_one_link(tmp_path: Path) -> None:
    uri = "https://museum.example/visit/groups"
    path = _linked_pdf(
        tmp_path / "visit.pdf",
        ["Please read the conditions for group", "bookings on our website before you arrive."],
        [(0, "conditions for group", uri), (1, "bookings on our website", uri)],
    )

    markdown = await _markdown(path)

    assert f"the [conditions for group bookings on our website]({uri}) before" in markdown
    assert markdown.count("](") == 1


async def test_text_output_keeps_the_words_alone(tmp_path: Path) -> None:
    path = _linked_pdf(
        tmp_path / "packing.pdf",
        ["Remember the train times: see the timetable."],
        [(0, "see the timetable.", "https://example.org/timetable")],
    )

    text = await _markdown(path, output_format="text")

    assert "see the timetable." in text
    assert "example.org" not in text


def test_liteparse_links_are_off_and_annotations_on_for_markdown_alone() -> None:
    markdown = LiteParseParser(enable_ocr=False, output_format="markdown")
    text = LiteParseParser(enable_ocr=False, output_format="text")

    assert markdown._options["extract_links"] is False
    assert markdown._options["extract_annotations"] is True
    assert "extract_annotations" not in text._options


def _item(words: list[tuple[str, float]], y: float, *, rotation: float = 0.0) -> TextItem:
    """A line of `(word, x)` words, each 8 points wide per character."""
    boxes = [WordBox(text=w, x=x, y=y, width=8.0 * len(w), height=10.0) for w, x in words]
    return TextItem(
        text=" ".join(w for w, _ in words),
        x=boxes[0].x,
        y=y,
        width=100.0,
        height=10.0,
        rotation=rotation,
        words=boxes,
    )


def _link(box: tuple[float, float, float, float], uri: str) -> DocumentAnnotation:
    rect = AnnotationRect(x=box[0], y=box[1], width=box[2], height=box[3])
    return DocumentAnnotation(subtype="link", rect=rect, uri=uri)


def _page(
    markdown: str,
    blocks: list[LayoutBlock],
    items: list[TextItem],
    annotations: list[DocumentAnnotation],
) -> ParsedPage:
    return ParsedPage(
        page_num=1,
        width=600,
        height=800,
        text="",
        markdown=markdown,
        text_items=items,
        blocks=blocks,
        annotations=annotations,
    )


_LINE = [_item([("see", 0), ("the", 40), ("map", 80)], 10)]
_MAP = _link((78, 5, 30, 20), "https://museum.example/map")


def _paragraph(text: str, kind: str = "paragraph") -> LayoutBlock:
    return LayoutBlock(kind=kind, text=text, text_item_indices=[0])


def test_inline_tags_around_the_words_stay_outside_the_label() -> None:
    page = _page("see the <u>map</u>", [_paragraph("see the <u>map</u>")], _LINE, [_MAP])

    assert markdown_with_links(page.markdown or "", page) == (
        "see the <u>[map](https://museum.example/map)</u>"
    )


def test_a_block_whose_words_its_text_does_not_hold_is_left_as_is() -> None:
    for text in ("see the \\*map", "see the map today"):
        page = _page(text, [_paragraph(text)], _LINE, [_MAP])

        assert markdown_with_links(text, page) == text


def test_a_rotated_line_is_left_as_is() -> None:
    items = [_item([("see", 0), ("the", 40), ("map", 80)], 10, rotation=90.0)]
    page = _page("see the map", [_paragraph("see the map")], items, [_MAP])

    assert markdown_with_links("see the map", page) == "see the map"


def test_an_unbalanced_bracket_keeps_the_words_unlinked() -> None:
    items = [_item([("see", 0), ("the", 40), ("map]", 80)], 10)]
    page = _page("see the map]", [_paragraph("see the map]")], items, [_MAP])

    assert markdown_with_links("see the map]", page) == "see the map]"


def test_only_web_addresses_are_written() -> None:
    script = _link((78, 5, 30, 20), "javascript:alert(1)")
    note = DocumentAnnotation(subtype="text", rect=_MAP.rect, uri=None)
    page = _page("see the map", [_paragraph("see the map")], _LINE, [script, note])

    assert markdown_with_links("see the map", page) == "see the map"


def test_tables_code_and_unfound_blocks_are_skipped() -> None:
    blocks = [
        LayoutBlock(kind="table", text_item_indices=[0]),
        _paragraph("see the map", kind="code"),
        _paragraph("not on the page"),
        _paragraph("see the map"),
    ]
    page = _page("see the map", blocks, _LINE, [_MAP])

    assert markdown_with_links("see the map", page) == "see the [map](https://museum.example/map)"


def test_a_block_is_found_where_a_line_starts_not_inside_an_earlier_table_or_word() -> None:
    markdown = "| 1 | see the map |\n\nroadsee the map\n\n- see the map"
    blocks = [
        LayoutBlock(kind="table", text_item_indices=[0]),
        _paragraph("see the map", kind="list_item"),
    ]
    page = _page(markdown, blocks, _LINE, [_MAP])

    assert markdown_with_links(markdown, page) == (
        "| 1 | see the map |\n\nroadsee the map\n\n- see the [map](https://museum.example/map)"
    )


def test_a_block_with_no_linked_word_is_unchanged() -> None:
    elsewhere = _link((300, 300, 10, 10), "https://museum.example/map")
    page = _page("see the map", [_paragraph("see the map")], _LINE, [elsewhere])

    assert markdown_with_links("see the map", page) == "see the map"


def test_two_blocks_with_the_same_text_are_each_rewritten_in_place() -> None:
    items = [*_LINE, _item([("see", 0), ("the", 40), ("map", 80)], 200)]
    blocks = [
        _paragraph("see the map"),
        LayoutBlock(kind="paragraph", text="see the map", text_item_indices=[1]),
    ]
    other = _link((78, 195, 30, 20), "https://museum.example/other")
    page = _page("see the map\n\nsee the map", blocks, items, [_MAP, other])

    assert markdown_with_links(page.markdown or "", page) == (
        "see the [map](https://museum.example/map)\n\nsee the [map](https://museum.example/other)"
    )


def _sentence(last: str) -> list[TextItem]:
    return [_item([("write", 0), ("to", 50), (last, 80)], 10)]


_MAIL = _link((78, 5, 64, 20), "mailto:info@museum.example")


def test_punctuation_past_the_links_box_ends_the_sentence_not_the_link() -> None:
    page = _page(
        "write to info@ex.org.",
        [_paragraph("write to info@ex.org.")],
        _sentence("info@ex.org."),
        [_MAIL],
    )

    assert markdown_with_links("write to info@ex.org.", page) == (
        "write to [info@ex.org](mailto:info@museum.example)."
    )


def test_punctuation_inside_the_links_box_stays_in_the_link() -> None:
    wide = _link((78, 5, 200, 20), "mailto:info@museum.example")
    page = _page(
        "write to info@ex.org.",
        [_paragraph("write to info@ex.org.")],
        _sentence("info@ex.org."),
        [wide],
    )

    assert markdown_with_links("write to info@ex.org.", page) == (
        "write to [info@ex.org.](mailto:info@museum.example)"
    )


def test_a_closing_parenthesis_leaves_the_link_only_when_it_has_no_opening_one() -> None:
    for last, expected in (
        ("map_(2026)", "write to [map_(2026)](mailto:info@museum.example)"),
        ("info@ex.org),", "write to [info@ex.org](mailto:info@museum.example)),"),
    ):
        text = f"write to {last}"
        page = _page(text, [_paragraph(text)], _sentence(last), [_MAIL])

        assert markdown_with_links(text, page) == expected
