"""A tagged PDF's headings and figure alt text, for a page LiteParse read.

The pages are built from LiteParse's own types; the corpus (`test_pdf_corpus`) reads
real tagged PDFs end to end.
"""

from collections.abc import Sequence

from liteparse.types import ParsedPage, StructureTree, StructureTreeElement, TextItem

from app.services.rag._liteparse_tags import (
    TaggedHeading,
    figure_alts,
    has_headings,
    markdown_with_headings,
    page_headings,
)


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
            "###### Method",
            "```",
            "# Method",
            "```",
            "| Method |",
            "Method",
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

    assert len(headings) == count
    assert headings[0] == TaggedHeading(1, "w0")
    assert headings[-1] == TaggedHeading(6, f"w{count - 1}")
