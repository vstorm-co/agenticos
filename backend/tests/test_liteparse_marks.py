"""Web links, warnings and highlights in LiteParse's markdown, from the page's own records.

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
    VectorGraphics,
    VectorShape,
    WordBox,
)

from app.services.rag import _liteparse_marks
from app.services.rag._liteparse_marks import markdown_with_marks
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
    assert markdown._options["extract_vector_graphics"] is True
    assert markdown._options["extract_structure_tree"] is True
    assert markdown._options["extract_text_metadata"] is True
    assert "extract_annotations" not in text._options
    assert "extract_structure_tree" not in text._options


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

    assert markdown_with_marks(page.markdown or "", page) == (
        "see the <u>[map](https://museum.example/map)</u>"
    )


def test_a_block_whose_words_its_text_does_not_hold_is_left_as_is() -> None:
    for text in ("see the \\*map", "see the map today"):
        page = _page(text, [_paragraph(text)], _LINE, [_MAP])

        assert markdown_with_marks(text, page) == text


def test_a_rotated_line_is_left_as_is() -> None:
    items = [_item([("see", 0), ("the", 40), ("map", 80)], 10, rotation=90.0)]
    page = _page("see the map", [_paragraph("see the map")], items, [_MAP])

    assert markdown_with_marks("see the map", page) == "see the map"


def test_an_unbalanced_bracket_keeps_the_words_unlinked() -> None:
    items = [_item([("see", 0), ("the", 40), ("map]", 80)], 10)]
    page = _page("see the map]", [_paragraph("see the map]")], items, [_MAP])

    assert markdown_with_marks("see the map]", page) == "see the map]"


def test_only_web_addresses_are_written() -> None:
    script = _link((78, 5, 30, 20), "javascript:alert(1)")
    note = DocumentAnnotation(subtype="text", rect=_MAP.rect, uri=None)
    page = _page("see the map", [_paragraph("see the map")], _LINE, [script, note])

    assert markdown_with_marks("see the map", page) == "see the map"


def test_tables_code_and_unfound_blocks_are_skipped() -> None:
    blocks = [
        LayoutBlock(kind="table", text_item_indices=[0]),
        _paragraph("see the map", kind="code"),
        _paragraph("not on the page"),
        _paragraph("see the map"),
    ]
    page = _page("see the map", blocks, _LINE, [_MAP])

    assert markdown_with_marks("see the map", page) == "see the [map](https://museum.example/map)"


def test_a_block_is_found_where_a_line_starts_not_inside_an_earlier_table_or_word() -> None:
    markdown = "| 1 | see the map |\n\nroadsee the map\n\n- see the map"
    blocks = [
        LayoutBlock(kind="table", text_item_indices=[0]),
        _paragraph("see the map", kind="list_item"),
    ]
    page = _page(markdown, blocks, _LINE, [_MAP])

    assert markdown_with_marks(markdown, page) == (
        "| 1 | see the map |\n\nroadsee the map\n\n- see the [map](https://museum.example/map)"
    )


def test_a_block_with_no_linked_word_is_unchanged() -> None:
    elsewhere = _link((300, 300, 10, 10), "https://museum.example/map")
    page = _page("see the map", [_paragraph("see the map")], _LINE, [elsewhere])

    assert markdown_with_marks("see the map", page) == "see the map"


def test_two_blocks_with_the_same_text_are_each_rewritten_in_place() -> None:
    items = [*_LINE, _item([("see", 0), ("the", 40), ("map", 80)], 200)]
    blocks = [
        _paragraph("see the map"),
        LayoutBlock(kind="paragraph", text="see the map", text_item_indices=[1]),
    ]
    other = _link((78, 195, 30, 20), "https://museum.example/other")
    page = _page("see the map\n\nsee the map", blocks, items, [_MAP, other])

    assert markdown_with_marks(page.markdown or "", page) == (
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

    assert markdown_with_marks("write to info@ex.org.", page) == (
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

    assert markdown_with_marks("write to info@ex.org.", page) == (
        "write to [info@ex.org.](mailto:info@museum.example)"
    )


def test_a_closing_parenthesis_leaves_the_link_only_when_it_has_no_opening_one() -> None:
    for last, expected in (
        ("map_(2026)", "write to [map_(2026)](mailto:info@museum.example)"),
        ("info@ex.org),", "write to [info@ex.org](mailto:info@museum.example)),"),
    ):
        text = f"write to {last}"
        page = _page(text, [_paragraph(text)], _sentence(last), [_MAIL])

        assert markdown_with_marks(text, page) == expected


def _coloured(item: TextItem, colour: str | None) -> TextItem:
    item.fill_color = colour
    return item


def _fill(
    box: tuple[float, float, float, float], colour: str | None, *, fill: bool = True
) -> VectorShape:
    """A shape at `(x, y, width, height)`, LiteParse's box."""
    return VectorShape(
        bbox=box, stroke=False, stroke_color=None, fill=fill, fill_color=colour, has_curve=False
    )


def _drawn(page: ParsedPage, *shapes: VectorShape) -> ParsedPage:
    page.vector_graphics = VectorGraphics(shapes=list(shapes), lines=[])
    return page


_WHISK = "Whisk it do not leave"


def _whisk(colours: tuple[str | None, str | None]) -> list[TextItem]:
    first = _item([("Whisk", 0), ("it", 50)], 10)
    second = _item([("do", 80), ("not", 105), ("leave", 140)], 10)
    return [_coloured(first, colours[0]), _coloured(second, colours[1])]


def _two_items(text: str) -> LayoutBlock:
    return LayoutBlock(kind="paragraph", text=text, text_item_indices=[0, 1])


def test_an_item_in_a_warning_colour_is_bold_and_signed() -> None:
    page = _page(_WHISK, [_two_items(_WHISK)], _whisk(("ff000000", "ffff0000")), [])

    assert markdown_with_marks(_WHISK, page) == "Whisk it **⚠ do not leave**"


def test_a_bold_block_keeps_its_own_emphasis_and_gains_the_sign() -> None:
    page = _page(f"**{_WHISK}**", [_two_items(_WHISK)], _whisk(("ffd00000", "ffd00000")), [])

    assert markdown_with_marks(f"**{_WHISK}**", page) == f"**⚠ {_WHISK}**"


@pytest.mark.parametrize("colour", ["ff2f5496", None, "red", "ffzzzzzz", "00ff0000"])
def test_other_colours_and_unreadable_ones_are_text(colour: str | None) -> None:
    page = _page(_WHISK, [_two_items(_WHISK)], _whisk((colour, colour)), [])

    assert markdown_with_marks(_WHISK, page) == _WHISK


@pytest.mark.parametrize("colour", ["ffffff00", "80ffff00"], ids=["opaque", "translucent"])
def test_words_on_a_highlighters_fill_are_highlighted(colour: str) -> None:
    page = _drawn(
        _page(_WHISK, [_two_items(_WHISK)], _whisk((None, None)), []),
        _fill((78, 8, 52, 14), colour),
    )

    assert markdown_with_marks(_WHISK, page) == "Whisk it ==do not== leave"


@pytest.mark.parametrize(
    "shape",
    [
        _fill((78, 8, 52, 14), "fff2f2f2"),
        _fill((78, 8, 52, 14), "ffffff00", fill=False),
        _fill((78, 0, 52, 40), "ffffff00"),
        _fill((78, 8, 52, 14), None),
        _fill((78, 8, 52, 14), "00ffff00"),
    ],
    ids=["grey", "stroke-only", "taller-than-two-lines", "no-colour", "transparent"],
)
def test_a_fill_that_is_no_highlight_marks_nothing(shape: VectorShape) -> None:
    page = _drawn(_page(_WHISK, [_two_items(_WHISK)], _whisk((None, None)), []), shape)

    assert markdown_with_marks(_WHISK, page) == _WHISK


def test_a_highlighted_warning_link_carries_all_three() -> None:
    link = _link((78, 5, 30, 20), "https://example.org/pan")
    page = _drawn(
        _page(_WHISK, [_two_items(_WHISK)], _whisk((None, "ffff0000")), [link]),
        _fill((78, 8, 20, 14), "ffffff00"),
    )

    assert markdown_with_marks(_WHISK, page) == (
        "Whisk it ==**⚠ [do](https://example.org/pan)**== **not leave**"
    )


class TestPageWork:
    """Matching a page's words to its marks and finding its blocks are bounded."""

    def test_links_past_the_pages_work_are_not_written(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        page = _page("see the map", [_paragraph("see the map")], _LINE, [_MAP])
        assert "](https://museum.example/map)" in markdown_with_marks("see the map", page)

        # Three words against one link cost three comparisons.
        monkeypatch.setattr(_liteparse_marks, "PAGE_WORK", 2)
        assert markdown_with_marks("see the map", page) == "see the map"

    def test_an_unmarked_block_still_moves_the_search_on(self) -> None:
        # Two paragraphs alike, the link only over the second's "map": the first is
        # found and passed, so the link lands on the second.
        items = [*_LINE, _item([("see", 0), ("the", 40), ("map", 80)], 40)]
        blocks = [
            _paragraph("see the map"),
            LayoutBlock(kind="paragraph", text="see the map", text_item_indices=[1]),
        ]
        page = _page(
            "see the map\n\nsee the map",
            blocks,
            items,
            [_link((78, 35, 30, 20), "https://museum.example/map")],
        )

        assert markdown_with_marks("see the map\n\nsee the map", page) == (
            "see the map\n\nsee the [map](https://museum.example/map)"
        )

    def test_the_search_stops_once_it_has_read_its_share(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        markdown = "see the map\n\nsee the map"
        page = _page(
            markdown, [_paragraph("see the map"), _paragraph("see the map")], _LINE, [_MAP]
        )
        linked = "see the [map](https://museum.example/map)"
        assert markdown_with_marks(markdown, page) == f"{linked}\n\n{linked}"

        # The first search reads all 24 characters; the second would take it past 30.
        monkeypatch.setattr(_liteparse_marks, "_SEARCH_WORK", 30)
        assert markdown_with_marks(markdown, page) == f"{linked}\n\nsee the map"

    def test_thousands_of_missing_blocks_cost_one_bounded_search(self) -> None:
        # Blocks whose text the markdown does not hold, each marked: before the
        # bound each read the rest of a 375 KB page, 2,000 of them in 3.7 s.
        markdown = "\n\n".join(f"Paragraph number {k} with a few words in it." for k in range(8000))
        missing = [_paragraph("see the map") for _ in range(2000)]
        page = _page(markdown, missing, _LINE, [_MAP])

        assert markdown_with_marks(markdown, page) == markdown


@pytest.mark.parametrize(
    ("label", "trailing"),
    [
        ("example.org/a_(b)", 0),
        ("example.org/a_(b)).", 2),
        ("(example.org/a))", 1),
        ("example.org" + ")" * 100_000, 100_000),
    ],
    ids=["balanced", "closing-and-stop", "opened-before", "many-closing"],
)
def test_the_punctuation_after_a_link_is_counted_once(label: str, trailing: int) -> None:
    # A hundred thousand closing parentheses are read in one pass, not recounted.
    assert _liteparse_marks._trailing(label) == trailing
