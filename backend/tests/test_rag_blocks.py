"""The block reader: where each structural block starts and ends in a page.

Offsets are into the page text; a block's `end` excludes its final newline, so
`text[block.start : block.end]` is exactly the block.
"""

import itertools

import pytest

from app.services.rag._blocks import (
    _MARKDOWN,
    Block,
    BlockKind,
    _is_delimiter_row,
    escape_block_markup,
    read_blocks,
    strip_control_characters,
)


def cut(text: str, span: tuple[int, int] | None) -> str:
    assert span is not None
    return text[span[0] : span[1]]


def body(text: str, block: Block) -> str:
    return text[block.start : block.end]


def kinds(text: str, dialect: str = "markdown") -> list[BlockKind]:
    return [block.kind for block in read_blocks(text, dialect)]


class TestStripControlCharacters:
    def test_nul_and_vertical_tab_are_removed(self):
        assert strip_control_characters("a\x00b\x0bc") == "abc"

    def test_crlf_and_a_lone_cr_become_a_newline(self):
        assert strip_control_characters("a\r\nb\rc\n") == "a\nb\nc\n"

    def test_tab_newline_indentation_and_nbsp_survive(self):
        text = "\tcode\n    indented\N{NO-BREAK SPACE}text\n"
        assert strip_control_characters(text) == text

    def test_private_use_characters_are_kept(self):
        assert strip_control_characters("ab") == "ab"

    def test_the_line_separators_are_kept(self):
        assert (
            strip_control_characters("a\N{LINE SEPARATOR}b\N{PARAGRAPH SEPARATOR}c")
            == "a\N{LINE SEPARATOR}b\N{PARAGRAPH SEPARATOR}c"
        )


class TestMarkdownBlocks:
    def test_every_kind_is_read_with_its_offsets(self):
        text = (
            "# Title\n\nSome prose.\n\n- one\n- two\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n"
            "```py\nx = 1\n```\n\n<!-- image -->\n\n> quoted\n\n[^1]: a note\n"
        )
        blocks = read_blocks(text, "markdown")

        assert [b.kind for b in blocks] == [
            BlockKind.HEADING,
            BlockKind.PARAGRAPH,
            BlockKind.LIST,
            BlockKind.TABLE,
            BlockKind.CODE,
            BlockKind.HTML,
            BlockKind.QUOTE,
            BlockKind.FOOTNOTE,
        ]
        assert [body(text, b) for b in blocks] == [
            "# Title",
            "Some prose.",
            "- one\n- two",
            "| a | b |\n|---|---|\n| 1 | 2 |",
            "```py\nx = 1\n```",
            "<!-- image -->",
            "> quoted",
            "[^1]: a note",
        ]

    def test_heading_levels_and_setext_headings(self):
        text = "## Two\n\nTotal\n---\n\n#### Four\n"
        blocks = read_blocks(text, "markdown")

        assert [(b.kind, b.level, body(text, b)) for b in blocks] == [
            (BlockKind.HEADING, 2, "## Two"),
            (BlockKind.HEADING, 2, "Total\n---"),
            (BlockKind.HEADING, 4, "#### Four"),
        ]

    def test_an_empty_page_has_no_blocks(self):
        assert read_blocks("", "markdown") == []
        assert read_blocks("\n\n  \n", "markdown") == []
        assert read_blocks("", "text") == []

    def test_a_table_has_header_and_body_rows(self):
        text = "| a | b |\n|---|---|\n| 1 | 2 |\n| 3 | 4 |\n"
        (table,) = read_blocks(text, "markdown")

        assert table.kind is BlockKind.TABLE
        assert cut(text, table.head) == "| a | b |\n|---|---|"
        assert [cut(text, part) for part in table.parts] == ["| 1 | 2 |", "| 3 | 4 |"]

    def test_a_table_with_a_header_only_has_no_parts(self):
        text = "| a | b |\n|---|---|\n"
        (table,) = read_blocks(text, "markdown")

        assert table.kind is BlockKind.TABLE
        assert cut(text, table.head) == "| a | b |\n|---|---|"
        assert table.parts == ()

    def test_a_ragged_table_is_still_a_table(self):
        text = "| a | b |\n|---|---|---|\n| 1 | 2 | 3 |\n| 4 |\n"
        (table,) = read_blocks(text, "markdown")

        assert table.kind is BlockKind.TABLE
        assert cut(text, table.head) == "| a | b |\n|---|---|---|"
        assert [cut(text, part) for part in table.parts] == ["| 1 | 2 | 3 |", "| 4 |"]

    def test_a_pipe_paragraph_without_a_delimiter_row_stays_a_paragraph(self):
        text = "| a | b |\n| 1 | 2 |\n"

        assert kinds(text) == [BlockKind.PARAGRAPH]

    def test_a_pipe_paragraph_with_prose_in_it_stays_a_paragraph(self):
        text = "| a | b |\n|---|---|---|\nprose line\n"

        assert kinds(text) == [BlockKind.PARAGRAPH]

    def test_html_blocks(self):
        text = "<!-- image -->\n\n<table>\n<tr><td>x</td></tr>\n</table>\n"
        blocks = read_blocks(text, "markdown")

        assert [(b.kind, body(text, b)) for b in blocks] == [
            (BlockKind.HTML, "<!-- image -->"),
            (BlockKind.HTML, "<table>\n<tr><td>x</td></tr>\n</table>"),
        ]

    def test_a_fence_with_hashes_is_one_code_block(self):
        text = "```sh\n# not a heading\n\n## nor this\n```\n\nafter\n"
        blocks = read_blocks(text, "markdown")

        assert [b.kind for b in blocks] == [BlockKind.CODE, BlockKind.PARAGRAPH]
        code = blocks[0]
        assert cut(text, code.head) == "```sh"
        assert cut(text, code.tail) == "```"
        assert [cut(text, part) for part in code.parts] == ["# not a heading", "", "## nor this"]

    def test_a_lone_opening_fence_is_an_unclosed_block_without_lines(self):
        text = "```\n"
        (code,) = read_blocks(text, "markdown")

        assert (cut(text, code.head), code.tail, code.parts) == ("```", None, ())

    def test_an_unclosed_fence_has_no_tail(self):
        text = "```py\nx = 1\ny = 2\n"
        (code,) = read_blocks(text, "markdown")

        assert code.kind is BlockKind.CODE
        assert cut(text, code.head) == "```py"
        assert code.tail is None
        assert [cut(text, part) for part in code.parts] == ["x = 1", "y = 2"]

    def test_indented_code_has_lines_but_no_fences(self):
        text = "para\n\n    a = 1\n    b = 2\n\nafter\n"
        blocks = read_blocks(text, "markdown")

        code = blocks[1]
        assert code.kind is BlockKind.CODE
        assert code.head is None
        assert code.tail is None
        assert [cut(text, part) for part in code.parts] == ["    a = 1", "    b = 2"]

    def test_a_nested_list_is_one_block_with_top_level_items(self):
        text = "- a\n  - nested\n  - nested two\n- b\n"
        (block,) = read_blocks(text, "markdown")

        assert block.kind is BlockKind.LIST
        assert [cut(text, part) for part in block.parts] == [
            "- a\n  - nested\n  - nested two",
            "- b",
        ]

    def test_an_ordered_list_is_a_list(self):
        assert kinds("1. a\n2. b\n") == [BlockKind.LIST]

    def test_trailing_blank_lines_are_trimmed_from_a_list_and_its_items(self):
        text = "- a\n\n- b\n\n\nafter\n"
        blocks = read_blocks(text, "markdown")

        assert [b.kind for b in blocks] == [BlockKind.LIST, BlockKind.PARAGRAPH]
        assert body(text, blocks[0]) == "- a\n\n- b"
        assert [cut(text, part) for part in blocks[0].parts] == ["- a", "- b"]

    def test_a_thematic_break_is_a_separator_not_a_block(self):
        text = "one\n\n---\n\ntwo\n"

        assert kinds(text) == [BlockKind.PARAGRAPH, BlockKind.PARAGRAPH]

    def test_a_blockquote_holding_a_list_is_one_quote(self):
        text = "> intro\n> - a\n> - b\n"
        (block,) = read_blocks(text, "markdown")

        assert block.kind is BlockKind.QUOTE
        assert body(text, block) == "> intro\n> - a\n> - b"

    def test_a_footnote_keeps_its_label_in_document_order_and_unreferenced_ones_too(self):
        text = "Cited[^b] here.\n\n[^b]: second letter\n\n[^a]: unreferenced\n    continued\n"
        blocks = read_blocks(text, "markdown")

        footnotes = [b for b in blocks if b.kind is BlockKind.FOOTNOTE]
        assert [(f.label, body(text, f)) for f in footnotes] == [
            ("b", "[^b]: second letter"),
            ("a", "[^a]: unreferenced\n    continued"),
        ]

    def test_reference_definition_lines_are_kept_as_paragraphs(self):
        text = "Text with [a link][r].\n\n[r]: http://example.com/r\n\nEnd.\n"
        blocks = read_blocks(text, "markdown")

        assert [body(text, b) for b in blocks] == [
            "Text with [a link][r].",
            "[r]: http://example.com/r",
            "End.",
        ]

    def test_no_non_blank_line_is_ever_lost(self):
        text = (
            "# H\n[r]: http://x.y\n\npara\n[^1]: n\n\n- a\n\n    code\n\n---\n"
            "| a |\n|---|\n| 1 |\n\n<div>\nx\n</div>\n"
        )
        blocks = read_blocks(text, "markdown")

        covered = {
            line
            for b in blocks
            for line in range(text.count("\n", 0, b.start), text.count("\n", 0, b.end) + 1)
        }
        lines = text.split("\n")
        for number, line in enumerate(lines):
            if line.strip() and line.strip() != "---":
                assert number in covered, line

    def test_blocks_are_in_page_order_and_never_overlap(self):
        text = "# H\n[r]: http://x.y\n\npara\n\n- a\n\n> q\n[r2]: http://z\n"
        blocks = read_blocks(text, "markdown")

        assert blocks == sorted(blocks, key=lambda b: b.start)
        for before, after in itertools.pairwise(blocks):
            assert before.end <= after.start

    def test_the_line_separator_character_does_not_shift_later_offsets(self):
        text = "first\N{LINE SEPARATOR}still first\n\nsecond\n"
        blocks = read_blocks(text, "markdown")

        assert [body(text, b) for b in blocks] == ["first\N{LINE SEPARATOR}still first", "second"]

    def test_tabs_and_indentation_keep_their_offsets(self):
        text = "\tcode with tab\n\n  indented prose\n\n- a\n"
        blocks = read_blocks(text, "markdown")

        assert [body(text, b) for b in blocks] == ["\tcode with tab", "  indented prose", "- a"]


class TestAtomicSpans:
    def test_an_inline_link_in_a_paragraph_is_atomic_at_page_offsets(self):
        text = "Intro\n\nSee [the docs](http://example.com/docs) now.\n"
        paragraph = read_blocks(text, "markdown")[1]

        assert [cut(text, span) for span in paragraph.atomic] == [
            "[the docs](http://example.com/docs)"
        ]

    def test_a_link_spanning_lines_is_one_span_and_the_block_stays_a_paragraph(self):
        text = "A [long\nlabel](http://example.com) end.\n"
        (paragraph,) = read_blocks(text, "markdown")

        assert paragraph.kind is BlockKind.PARAGRAPH
        assert [cut(text, span) for span in paragraph.atomic] == [
            "[long\nlabel](http://example.com)"
        ]

    def test_an_image_in_a_paragraph_is_atomic_and_the_kind_stays_a_paragraph(self):
        text = "Before ![a chart\nof sales](img/chart.png) after.\n"
        (paragraph,) = read_blocks(text, "markdown")

        assert paragraph.kind is BlockKind.PARAGRAPH
        assert [cut(text, span) for span in paragraph.atomic] == [
            "![a chart\nof sales](img/chart.png)"
        ]

    def test_an_image_whose_alt_text_holds_a_link_is_one_span(self):
        text = "![alt [in](http://i) more](img.png)\n"
        (paragraph,) = read_blocks(text, "markdown")

        assert [cut(text, span) for span in paragraph.atomic] == [
            "![alt [in](http://i) more](img.png)"
        ]

    def test_an_image_inside_a_link_merges_into_one_span(self):
        text = "[![logo](http://i.png)](http://home)\n"
        (paragraph,) = read_blocks(text, "markdown")

        assert [cut(text, span) for span in paragraph.atomic] == [
            "[![logo](http://i.png)](http://home)"
        ]

    def test_a_reference_style_link_and_an_autolink_are_atomic(self):
        text = "Go [there][r] or <https://example.com/x>.\n\n[r]: http://example.com/r\n"
        paragraph = read_blocks(text, "markdown")[0]

        assert [cut(text, span) for span in paragraph.atomic] == [
            "[there][r]",
            "<https://example.com/x>",
        ]

    def test_links_in_headings_list_items_quotes_and_footnotes_are_atomic(self):
        text = "# [h](http://h)\n\n- [l](http://l)\n\n> [q](http://q)\n\n[^1]: [f](http://f)\n"
        blocks = read_blocks(text, "markdown")

        assert [[cut(text, s) for s in b.atomic] for b in blocks] == [
            ["[h](http://h)"],
            ["[l](http://l)"],
            ["[q](http://q)"],
            ["[f](http://f)"],
        ]

    def test_links_in_table_rows_are_atomic(self):
        text = "| name | url |\n|---|---|\n| a | [x](http://x) |\n"
        (table,) = read_blocks(text, "markdown")

        assert [cut(text, span) for span in table.atomic] == ["[x](http://x)"]

    def test_a_code_block_has_no_atomic_spans(self):
        (code,) = read_blocks("```md\n[a](http://a)\n<b>x</b>\n```\n", "markdown")

        assert code.atomic == ()

    def test_each_tag_of_an_html_block_is_atomic(self):
        text = '<div class="note">\n[b](http://b)\n<img src="http://a/b.png">\n</div>\n'
        (html,) = read_blocks(text, "markdown")

        assert [cut(text, span) for span in html.atomic] == [
            '<div class="note">',
            '<img src="http://a/b.png">',
            "</div>",
        ]

    def test_inline_html_in_a_paragraph_is_atomic(self):
        text = 'See <a href="http://x.y/long/path">the guide</a> here.\n'
        (paragraph,) = read_blocks(text, "markdown")

        assert [cut(text, span) for span in paragraph.atomic] == [
            '<a href="http://x.y/long/path">',
            "</a>",
        ]

    def test_a_link_inside_a_code_span_is_not_atomic(self):
        text = "Use `[a](http://a)` literally.\n"
        (paragraph,) = read_blocks(text, "markdown")

        assert paragraph.atomic == ()

    def test_a_link_after_a_line_separator_character_keeps_its_page_offset(self):
        text = "x\N{LINE SEPARATOR}y [a](http://a)\n\nz [b](http://b)\n"
        blocks = read_blocks(text, "markdown")

        assert [[cut(text, s) for s in b.atomic] for b in blocks] == [
            ["[a](http://a)"],
            ["[b](http://b)"],
        ]


class TestTextDialect:
    def test_paragraphs_are_split_on_blank_lines(self):
        text = "first line\nsecond line\n\n   \nthird\n"
        blocks = read_blocks(text, "text")

        assert [(b.kind, body(text, b)) for b in blocks] == [
            (BlockKind.PARAGRAPH, "first line\nsecond line"),
            (BlockKind.PARAGRAPH, "third"),
        ]

    def test_markdown_syntax_is_not_interpreted(self):
        text = "# not a heading\n- not a list\n\nTotal\n---\n\n    indented\n"
        blocks = read_blocks(text, "text")

        assert [b.kind for b in blocks] == [BlockKind.PARAGRAPH] * 3
        assert [body(text, b) for b in blocks] == [
            "# not a heading\n- not a list",
            "Total\n---",
            "    indented",
        ]


_AWKWARD_TEXT = [
    "plain sentence",
    "a | b\n--- | ---",
    "a | b\n--- | ---\n1 | 2",
    "para\n[^1]: note",
    "[foo]: http://x",
    "[foo]: http://x\n\n[foo]",
    "x\n-",
    "x\n--",
    "x\n===",
    "x\n***",
    "x\n_ _ _",
    "x\n* * *",
    "a\n   \n    indented after a blank line",
    "a\n\t\n\tTabbed after a blank line",
    "    indented first line",
    "1. item",
    "1) item",
    "1.",
    "2024. Revenue grew",
    "123456789) nine digits",
    "# 3",
    "#",
    "###### six",
    "> q",
    ">",
    "<div>",
    "<span>inline</span> start",
    "<!-- comment",
    "```",
    "```python\ncode",
    "~~~\ncode",
    "- bullet",
    "* bullet",
    "+ bullet",
    "-",
    "|a|b|",
    "| a",
    "[x] checkbox",
    "  # indented heading",
    "line one\n  # line two",
    "one\n- two\n- three",
    "Table 1:\n| a | b |\n|---|---|",
    "---",
    "- - -",
    ":--- | ---:",
]

_UNCHANGED_TEXT = [
    "plain sentence",
    "#hashtag",
    "3.14 is pi",
    "1234567890. ten digits",
    "a - b",
    "price > 5",
    "end of line #",
    "tilde ~~~ mid",
    "x1.",
]


def _normalised(text: str) -> str:
    """What escaping starts from: control characters gone, indentation stripped per line."""
    return "\n".join(line.lstrip(" \t") for line in strip_control_characters(text).split("\n"))


def _only_backslashes_added(escaped: str, original: str) -> bool:
    """Every escaped line is its original with at most one backslash inserted."""
    pairs = list(zip(escaped.split("\n"), original.split("\n"), strict=True))
    return all(
        got == want
        or any(got[:i] + got[i + 1 :] == want for i, char in enumerate(got) if char == "\\")
        for got, want in pairs
    )


class TestTableDelimiterRow:
    @pytest.mark.parametrize(
        ("line", "delimiter"),
        [
            ("|---|:-:|", True),
            ("--- | ---", True),
            (" :-- | --:", True),
            ("| x |", False),
            ("    |---|", False),
        ],
    )
    def test_a_delimiter_row_is_recognised(self, line, delimiter):
        assert _is_delimiter_row(line) is delimiter

    def test_a_delimiter_cell_followed_by_a_long_space_run_is_read_quickly(self):
        import time

        text = "| a |\n|-" + " " * 60_000 + "!\n"

        started = time.perf_counter()
        escape_block_markup(text)
        read_blocks(text, "markdown")

        assert time.perf_counter() - started < 1.0


class TestEscapingBlockMarkup:
    @pytest.mark.parametrize("text", _AWKWARD_TEXT)
    def test_escaped_text_is_read_as_paragraphs_and_nothing_else(self, text):
        escaped = escape_block_markup(text)

        assert {block.kind for block in read_blocks(escaped, "markdown")} <= {BlockKind.PARAGRAPH}

    @pytest.mark.parametrize("text", _AWKWARD_TEXT)
    def test_the_parser_opens_no_other_structure(self, text):
        escaped = escape_block_markup(text)
        env: dict = {}

        tokens = _MARKDOWN.parse(escaped, env)

        assert {token.type for token in tokens if token.level == 0} <= {
            "paragraph_open",
            "inline",
            "paragraph_close",
        }
        assert not env.get("references")
        assert not env.get("footnotes", {}).get("refs")
        assert not env.get("footnotes", {}).get("list")

    @pytest.mark.parametrize("text", _AWKWARD_TEXT)
    def test_removing_the_added_backslashes_gives_the_text_back(self, text):
        escaped = escape_block_markup(text)

        assert _only_backslashes_added(escaped, _normalised(text))

    @pytest.mark.parametrize("text", [t for t in _AWKWARD_TEXT if "<span>" not in t])
    def test_the_escaped_text_renders_as_the_same_characters(self, text):
        """Those lines carry no inline markup, so the rendered text is the input."""
        escaped = escape_block_markup(text)
        paragraphs = [
            "".join(
                child.content if child.type == "text" else "\n" for child in token.children or []
            )
            for token in _MARKDOWN.parse(escaped, {})
            if token.type == "inline"
        ]

        assert "\n".join(paragraphs) == "\n".join(
            line for line in _normalised(text).split("\n") if line
        )

    @pytest.mark.parametrize("text", _UNCHANGED_TEXT)
    def test_text_that_needs_nothing_is_left_alone(self, text):
        assert escape_block_markup(text) == text

    @pytest.mark.parametrize(
        ("text", "escaped"),
        [
            ("# 3", "\\# 3"),
            ("> q", "\\> q"),
            ("<div>", "\\<div>"),
            ("1. item", "1\\. item"),
            ("1) item", "1\\) item"),
            ("- item", "\\- item"),
            ("[foo]: http://x", "\\[foo]: http://x"),
            ("```", "\\```"),
            ("~~~", "\\~~~"),
            ("x\n-", "x\n\\-"),
            ("a | b\n--- | ---", "a | b\n\\--- | ---"),
            ("a\n  \n    b", "a\n\nb"),
        ],
    )
    def test_where_the_backslash_goes(self, text, escaped):
        assert escape_block_markup(text) == escaped

    def test_control_characters_and_line_endings_are_normalised_first(self):
        assert escape_block_markup("a\x00b\r\n# c\r") == "ab\n\\# c\n"

    def test_no_break_spaces_and_private_use_characters_are_kept(self):
        text = "5\u00a0\uf06dL"

        assert escape_block_markup(text) == text
