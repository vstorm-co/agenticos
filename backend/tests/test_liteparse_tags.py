"""A tagged PDF's headings and figure alt text, for a page LiteParse read.

The pages are built from LiteParse's own types; the corpus (`test_pdf_corpus`) reads
real tagged PDFs end to end.
"""

from collections.abc import Sequence

import pytest
from liteparse.types import ParsedPage, StructureTree, StructureTreeElement, TextItem

from app.services.rag import _liteparse_tags
from app.services.rag._liteparse_tags import (
    TaggedHeading,
    figure_alts,
    has_headings,
    markdown_with_headings,
    page_headings,
)
from app.services.rag._structure import ALT_TEXT_LIMIT


def _item(text: str, mcid: int | None) -> TextItem:
    item = TextItem(text=text, x=0.0, y=0.0, width=10.0, height=10.0)
    item.mcid = mcid
    return item


def _page(roots: list[StructureTreeElement] | None, items: Sequence[TextItem] = ()) -> ParsedPage:
    return ParsedPage(
        page_num=1,
        width=600,
        height=800,
        text="",
        text_items=list(items),
        structure_tree=None if roots is None else StructureTree(roots=roots),
    )


def _element(
    kind: str,
    *ids: int,
    children: Sequence[StructureTreeElement] = (),
    alt: str | None = None,
) -> StructureTreeElement:
    return StructureTreeElement(
        type=kind, marked_content_ids=list(ids), children=list(children), alt_text=alt
    )


def test_headings_are_the_words_of_the_items_their_elements_hold() -> None:
    tree = [
        _element(
            "Document",
            children=[
                _element("H1", 0),
                _element("P", 1),
                _element("H2", children=[_element("Span", 2), _element("Span", 3)]),
                _element("H3", 9),
            ],
        )
    ]
    items = [
        _item("Peanut *noodle* salad", 0),
        _item("Serves four.", 1),
        _item("The", 2),
        _item("[method](https://x.org)", 3),
        _item("Untagged", None),
    ]

    assert page_headings(_page(tree, items)) == [
        TaggedHeading(1, "peanut noodle salad"),
        TaggedHeading(2, "the method"),
    ]


def test_a_document_without_heading_elements_keeps_liteparses_headings() -> None:
    pages = [_page(None), _page([_element("P", 0)])]

    assert not has_headings(pages)
    assert has_headings([*pages, _page([_element("Title", 0)])])
    assert page_headings(_page(None)) == []


def test_tree_headings_replace_liteparses_and_the_rest_become_paragraphs() -> None:
    markdown = "\n".join(
        [
            "# Peanut noodle salad **Contains peanuts**",
            "## Contains peanuts",
            "Method",
            "```",
            "# Method",
            "```",
            "| Method |",
            "# Method ##",
            "Serves four.",
            "# C#",
        ]
    )
    headings = [
        TaggedHeading(1, "contains peanuts"),
        TaggedHeading(7, "method"),
        TaggedHeading(2, "c"),
    ]

    assert markdown_with_headings(markdown, headings) == "\n".join(
        [
            "Peanut noodle salad **Contains peanuts**",
            "# Contains peanuts",
            # Two lines say "Method" for one tree heading: the one LiteParse wrote
            # as a heading takes it.
            "Method",
            "```",
            "# Method",
            "```",
            "| Method |",
            "###### Method",
            "Serves four.",
            "## C#",
        ]
    )


def test_figures_alt_text_in_the_trees_order() -> None:
    tree = [
        _element("Figure", alt="  Main\nhall "),
        _element("Sect", children=[_element("Figure"), _element("Figure", alt="   ")]),
        _element("P", alt="not a figure"),
    ]

    assert figure_alts(_page(tree)) == ["Main hall", None, None]
    assert figure_alts(_page(None)) == []


def test_a_deep_tree_is_walked_without_recursion() -> None:
    element = _element("H1", 0)
    for _ in range(5000):
        element = _element("Div", children=[element])

    assert page_headings(_page([element], [_item("Deep", 0)])) == [TaggedHeading(1, "deep")]


def test_a_heading_nested_in_a_heading_holds_its_own_words_once() -> None:
    inner = _element("H2", 1, children=[_element("Span", 2)])
    tree = [_element("H1", 0, children=[_element("Span", 3), inner])]
    items = [_item("Outer", 0), _item("Inner", 1), _item("words", 2), _item("title", 3)]

    assert page_headings(_page(tree, items)) == [
        TaggedHeading(1, "outer title"),
        TaggedHeading(2, "inner words"),
    ]


def test_a_chain_of_nested_headings_is_read_in_linear_time() -> None:
    count = 20_000
    element = _element("H6", count - 1)
    for mcid in range(count - 2, -1, -1):
        element = _element("H1", mcid, children=[element])
    items = [_item(f"w{mcid}", mcid) for mcid in range(count)]

    headings = page_headings(_page([element], items))

    assert headings is not None
    assert len(headings) == count
    assert headings[0] == TaggedHeading(1, "w0")
    assert headings[-1] == TaggedHeading(6, f"w{count - 1}")


def test_headings_naming_one_long_run_past_the_pages_work_keep_liteparses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Every heading names the one run drawn as three items: each costs three.
    items = [_item(word, 0) for word in ("One", "long", "run")]
    tree = [_element("H2", 0) for _ in range(4)]
    assert page_headings(_page(tree, items)) == [TaggedHeading(2, "one long run")] * 4

    monkeypatch.setattr(_liteparse_tags, "PAGE_WORK", 11)

    assert page_headings(_page(tree, items)) is None


def _pictures_with_alts(
    boxes: Sequence[tuple[float, float]], alts: Sequence[str]
) -> list[str | None]:
    """The alt text `_describe_by_tags` gives pictures at `boxes`, the tree's figures `alts`."""
    from types import SimpleNamespace

    from app.services.rag.documents import _describe_by_tags
    from app.services.rag.models import DocumentImage

    page = _page([_element("Figure", alt=alt) for alt in alts])
    pictures = [
        SimpleNamespace(bbox=SimpleNamespace(x=x, y=y, width=100.0, height=80.0)) for x, y in boxes
    ]
    images = [DocumentImage(page_num=1, image_bytes=b"x", mime_type="image/png") for _ in boxes]
    _describe_by_tags(page, pictures, pictures, images)
    return [image.alt_text for image in images]


def test_pictures_in_one_stack_take_the_figures_alt_text_top_down() -> None:
    # Listed out of order, as a file may draw them: the top one is second.
    assert _pictures_with_alts([(50, 400), (50, 100)], ["Top", "Bottom"]) == ["Bottom", "Top"]


def test_pictures_in_one_row_take_the_figures_alt_text_left_to_right() -> None:
    assert _pictures_with_alts([(300, 100), (50, 100)], ["Left", "Right"]) == ["Right", "Left"]


def test_pictures_in_two_columns_get_no_alt_text_the_order_could_swap() -> None:
    # The tree may be read row by row or column by column; either guess hands two
    # of the four pictures each other's description.
    grid = [(50, 100), (300, 100), (50, 400), (300, 400)]

    assert _pictures_with_alts(grid, ["A", "B", "C", "D"]) == [None] * 4


def test_a_figures_alt_text_is_cut_where_it_is_read() -> None:
    # Hashed into every placement's cache key, so cut once, here.
    [alt] = figure_alts(_page([_element("Figure", alt="word   " * 200_000)]))

    assert alt == ("word " * ALT_TEXT_LIMIT)[:ALT_TEXT_LIMIT]


def test_a_paragraph_repeating_a_headings_words_leaves_the_heading_to_its_line() -> None:
    headings = [TaggedHeading(1, "summary")]

    assert markdown_with_headings("Summary\n\n# Summary", headings) == "Summary\n\n# Summary"
    # With no line written as a heading, the first one is still the heading.
    assert markdown_with_headings("Summary\n\nSummary", headings) == "# Summary\n\nSummary"
