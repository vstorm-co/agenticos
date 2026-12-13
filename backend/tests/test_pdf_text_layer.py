"""PyMuPDF's text layer: Symbol fonts, headings, emphasis, colour, bullets and footnotes.

The renderer (`_text_layer`) is driven with hand-built `rawdict` lines, so each
case names the geometry it depends on; the parser cases build their PDFs with
PyMuPDF itself.
"""

import hashlib
from collections.abc import Callable
from pathlib import Path

import pymupdf
import pytest
from markdown_it import MarkdownIt

from app.services.rag import _text_layer
from app.services.rag._blocks import BlockKind, read_blocks
from app.services.rag._links import safe_url
from app.services.rag._structure import Heading
from app.services.rag._text_layer import (
    SYMBOL_ENCODING,
    SYMBOL_TABLE_SHA256,
    Box,
    OutlineEntry,
    PageLink,
    PageMarks,
    RawBlock,
    RawChar,
    RawLine,
    RawSpan,
    WebLink,
    highlight_colour,
    render_blocks,
    symbol_char,
    symbol_text,
    warning_colour,
)
from app.services.rag.documents import PyMuPDFParser

pytestmark = pytest.mark.anyio

BOLD, ITALIC, SUPER = 16, 2, 1
WIDTH = 5.0
SIZE = 10.0


def span(text: str, flags: int = 0, font: str = "Helvetica") -> RawSpan:
    """A span; its characters are placed by `line`."""
    return {
        "font": font,
        "flags": flags,
        "chars": [{"c": c, "bbox": (0, 0, 0, 0), "origin": (0, 0)} for c in text],
    }


def line(*spans: RawSpan | str, x: float = 72.0, top: float = 100.0) -> RawLine:
    """A line at `x`, `top`: every character `WIDTH` wide and `SIZE` high, one baseline."""
    placed: list[RawSpan] = []
    cursor = x
    for item in spans:
        found = span(item) if isinstance(item, str) else item
        for char in found["chars"]:
            char["bbox"] = (cursor, top, cursor + WIDTH, top + SIZE)
            char["origin"] = (cursor, top + 0.8 * SIZE)
            cursor += WIDTH
        placed.append(found)
    return {"bbox": (x, top, max(cursor, x + WIDTH), top + SIZE), "spans": placed}


def block(*lines: RawLine) -> RawBlock:
    boxes = [ln["bbox"] for ln in lines]
    return {
        "bbox": (
            min(b[0] for b in boxes),
            min(b[1] for b in boxes),
            max(b[2] for b in boxes),
            max(b[3] for b in boxes),
        ),
        "lines": list(lines),
    }


def line_box(raw: RawLine) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = raw["bbox"]
    return (x0, y0, x1, y1)


def char_box(raw: RawLine, index: int) -> tuple[float, float, float, float]:
    chars = [char for s in raw["spans"] for char in s["chars"]]
    x0, y0, x1, y1 = chars[index]["bbox"]
    return (x0, y0, x1, y1)


def markdown(*blocks: RawBlock, marks: PageMarks = _text_layer.NO_MARKS) -> list[str]:
    return render_blocks(list(blocks), marks, "markdown")


def text(*blocks: RawBlock, marks: PageMarks = _text_layer.NO_MARKS) -> list[str]:
    return render_blocks(list(blocks), marks, "text")


def kinds(page: str) -> list[BlockKind]:
    return [found.kind for found in read_blocks(page, "markdown")]


def html(page: str) -> str:
    return MarkdownIt("commonmark").render(page)


class TestSymbolFonts:
    def test_the_vendored_table_is_adobes_file_unchanged(self) -> None:
        data = Path(_text_layer.__file__).with_name("symbol.txt").read_bytes()
        assert hashlib.sha256(data).hexdigest() == SYMBOL_TABLE_SHA256

    def test_known_entries(self) -> None:
        assert SYMBOL_ENCODING[0x61] == "\u03b1"
        assert SYMBOL_ENCODING[0x6D] == "\u00b5"
        assert SYMBOL_ENCODING[0xB7] == "•"
        assert SYMBOL_ENCODING[0x57] == "\u03a9"

    def test_symbol_private_use_codes_map_and_unknown_ones_stay(self) -> None:
        assert symbol_char("Symbol", "\uf061") == "\u03b1"
        assert symbol_char("ABCDEF+SymbolMT", "\uf06d") == "µ"
        assert symbol_char("SymbolMT,Bold", "\uf0b7") == "•"
        assert symbol_char("Symbol", "\uf080") == "\uf080"
        assert symbol_char("Symbol", "a") == "a"
        assert symbol_char("Symbol", "fi") == "fi"

    def test_opensymbol_maps_ascii_only(self) -> None:
        assert symbol_text("OpenSymbol", "maW") == "µαΩ"
        assert symbol_text("OpenSymbol", "±°") == "±°"

    def test_other_fonts_are_untouched(self) -> None:
        assert symbol_text("Wingdings", "\uf061m") == "\uf061m"
        assert symbol_text("Helvetica", "m") == "m"

    def test_spans_are_mapped_in_the_rendered_text(self) -> None:
        raw = block(
            line(
                "current in ", span("m", font="OpenSymbol"), "A, ", span("\uf057", font="SymbolMT")
            )
        )
        assert text(raw) == ["current in µA, Ω"]


class TestHeadings:
    def test_an_outline_entry_with_real_like_offsets_heads_its_line(self) -> None:
        heading = line(span("1 Installation", BOLD), top=68.7)
        body = line("Body text.", top=95.6)
        marks = PageMarks(outline=[OutlineEntry(1, "1 Installation", (71.9, 68.74))])
        page = markdown(block(heading), block(body), marks=marks)[0]
        assert page == "# 1 Installation"
        assert kinds(page) == [BlockKind.HEADING]

    def test_a_wrapped_heading_joins_its_lines_and_splits_its_block(self) -> None:
        raw = block(
            line("Before.", top=80),
            line("2 A long heading that ", top=100),
            line("keeps going", top=112),
            line("After.", top=124),
        )
        marks = PageMarks(
            outline=[OutlineEntry(5, "2 A long heading that keeps going", (72.0, 100.0))]
        )
        assert markdown(raw, marks=marks) == [
            "Before.\n\n### 2 A long heading that keeps going\n\nAfter."
        ]

    def test_text_that_does_not_match_the_title_is_no_heading(self) -> None:
        raw = block(line("Introduction", top=100), line("Overview", top=112))
        marks = PageMarks(outline=[OutlineEntry(1, "Introduction to it", (72.0, 100.0))])
        assert markdown(raw, marks=marks) == ["Introduction\nOverview"]

    def test_an_entry_without_a_point_finds_the_one_run_with_its_title(self) -> None:
        raw = block(line("Body.", top=80), line("Scope", top=100))
        marks = PageMarks(outline=[OutlineEntry(2, "scope", None), OutlineEntry(1, "  ", None)])
        assert markdown(raw, marks=marks) == ["Body.\n\n## Scope"]

    def test_a_point_off_the_title_falls_back_to_the_title(self) -> None:
        raw = block(line("Body.", top=80), line("Scope", top=100))
        marks = PageMarks(outline=[OutlineEntry(2, "Scope", (72.0, 80.0))])
        assert markdown(raw, marks=marks) == ["Body.\n\n## Scope"]

    def test_a_title_longer_than_its_block_is_no_heading(self) -> None:
        raw = block(line("Scope of", top=100))
        assert markdown(raw, marks=PageMarks(outline=[OutlineEntry(1, "Scope of work", None)])) == [
            "Scope of"
        ]

    def test_a_title_on_two_runs_is_no_heading(self) -> None:
        raw = block(line("Scope", top=80), line("Scope", top=100))
        assert markdown(raw, marks=PageMarks(outline=[OutlineEntry(1, "Scope", None)])) == [
            "Scope\nScope"
        ]

    def test_no_outline_no_headings_and_text_has_none(self) -> None:
        raw = block(line(span("Big bold line", BOLD)))
        assert markdown(raw) == ["**Big bold line**"]
        marks = PageMarks(outline=[OutlineEntry(1, "Big bold line", None)])
        assert text(raw, marks=marks) == ["Big bold line"]

    def test_a_heading_uses_its_own_text_and_escapes_a_closing_hash(self) -> None:
        raw = block(line("Issue  C#", top=100))
        page = markdown(raw, marks=PageMarks(outline=[OutlineEntry(1, "issue c#", None)]))[0]
        assert page == "# Issue C\\#"
        assert "<h1>Issue C#</h1>" in html(page)

    def test_two_entries_never_claim_the_same_line(self) -> None:
        raw = block(line("Scope", top=100))
        marks = PageMarks(
            outline=[OutlineEntry(1, "Scope", None), OutlineEntry(2, "Scope", (72.0, 100.0))]
        )
        assert markdown(raw, marks=marks) == ["# Scope"]


class TestEmphasis:
    def test_runs_merge_across_lines_and_whitespace_stays_outside(self) -> None:
        raw = block(
            line("The sensor draws ", span("at most ", BOLD), top=100),
            line(
                span("20 mA", BOLD),
                " at ",
                span("nominal", ITALIC),
                " and ",
                span("both", BOLD | ITALIC),
                top=112,
            ),
        )
        page = markdown(raw)[0]
        assert page == "The sensor draws **at most\n20 mA** at *nominal* and ***both***"
        rendered = html(page)
        assert "<strong>at most\n20 mA</strong>" in rendered
        assert "<em>nominal</em>" in rendered

    def test_markup_characters_inside_a_run_are_escaped(self) -> None:
        page = markdown(block(line("see ", span("a*b_c`d", BOLD), " x")))[0]
        assert page == "see **a\\*b\\_c\\`d** x"
        assert "<strong>a*b_c`d</strong>" in html(page)

    def test_a_backslash_ending_a_bold_run(self) -> None:
        page = markdown(block(line("path ", span("C:\\", BOLD), " here")))[0]
        assert page == "path **C:\\\\** here"
        assert "<strong>C:\\</strong>" in html(page)

    def test_markers_that_would_not_flank_are_left_out(self) -> None:
        page = markdown(block(line("see ", span("(a)", BOLD), "b")))[0]
        assert page == "see (a)b"

    def test_a_run_next_to_an_asterisk_or_a_backslash_is_left_unmarked(self) -> None:
        assert markdown(block(line("x*", span("y", BOLD))))[0] == "x*y"
        assert markdown(block(line("x\\", span("y", BOLD))))[0] == "x\\y"
        assert markdown(block(line(span("y", BOLD), "*x")))[0] == "y*x"

    def test_abutting_runs_keep_only_the_first_marked(self) -> None:
        page = markdown(block(line(span("bold", BOLD), span("ital", ITALIC))))[0]
        assert page == "**bold**ital"

    def test_punctuation_only_runs_are_not_marked(self) -> None:
        assert markdown(block(line("a", span(" - ", BOLD), "b")))[0] == "a - b"

    def test_a_highlight_annotation_marks_the_characters_it_covers(self) -> None:
        raw = line("keep ", "this", " out")
        first, last = char_box(raw, 5), char_box(raw, 8)
        marks = PageMarks(highlights=[(first[0], first[1], last[2], last[3])])
        assert markdown(block(raw), marks=marks) == ["keep ==this== out"]
        assert text(block(raw), marks=marks) == ["keep this out"]

    def test_a_line_starting_like_a_list_is_escaped(self) -> None:
        page = markdown(block(line("1. Not a list", top=100), line(span("bold", BOLD), top=112)))[0]
        assert page == "1\\. Not a list\n**bold**"
        assert kinds(page) == [BlockKind.PARAGRAPH]

    def test_a_continuation_inside_a_run_is_escaped_too(self) -> None:
        page = markdown(
            block(line(span("one", BOLD), top=100), line(span("- two", BOLD), top=112))
        )[0]
        assert page == "**one\n\\- two**"
        assert kinds(page) == [BlockKind.PARAGRAPH]


def bullet(glyph: str, item: str, top: float, *, left: float = 90.0) -> list[RawLine]:
    return [line(glyph, x=75.0, top=top), line(item, x=left, top=top)]


class TestBullets:
    def test_glyph_lines_become_one_list_and_the_paragraph_after_it_is_apart(self) -> None:
        raw = block(
            line("Before:", x=72, top=88),
            *bullet("•", "Switch off the supply.", 100),
            *bullet("\uf0b7", "1. Check the cable along its ", 112),
            line("whole length.", x=90, top=124),
            line("Never open the housing.", x=72, top=136),
        )
        raw["lines"][3]["spans"][0]["font"] = "Symbol"
        page = markdown(raw)[0]
        assert page == (
            "Before:\n\n- Switch off the supply.\n- 1\\. Check the cable along its\n  whole length.\n\n"
            "Never open the housing."
        )
        assert kinds(page) == [BlockKind.PARAGRAPH, BlockKind.LIST, BlockKind.PARAGRAPH]
        assert text(raw)[0] == (
            "Before:\n\n• Switch off the supply.\n• 1. Check the cable along its\nwhole length.\n\n"
            "Never open the housing."
        )

    @pytest.mark.parametrize("glyph", ["*", "†", "§", "-"])
    def test_footnote_marks_and_hyphens_are_not_bullets(self, glyph: str) -> None:
        raw = block(*bullet(glyph, "A note.", 100))
        assert text(raw) == [f"{glyph}\nA note."]

    def test_a_glyph_without_its_item_on_the_baseline_is_text(self) -> None:
        raw = block(
            line("•", x=75, top=100), line("Below.", x=90, top=120), line("•", x=75, top=140)
        )
        assert text(raw) == ["•\nBelow.\n•"]

    def test_text_left_of_the_glyph_is_not_its_item(self) -> None:
        raw = block(line("•", x=75, top=100), line("x", x=60, top=100))
        # One baseline reads left to right, so the text comes first and no item follows it.
        assert text(raw) == ["x\n•"]


class TestNestedLists:
    def test_a_deeper_glyph_is_a_nested_item_and_a_shallower_one_returns(self) -> None:
        raw = block(
            line("•", x=75, top=100),
            line("Clothing", x=90, top=100),
            line(span("o", font="CourierNewPSMT"), x=95, top=112),
            line("Rain jacket", x=110, top=112),
            line("\uf0a7", x=115, top=124),
            line("Copy of the booking", x=130, top=124),
            line("•", x=75, top=136),
            line("Water bottle", x=90, top=136),
        )
        raw["lines"][4]["spans"][0]["font"] = "Wingdings"
        assert markdown(raw) == [
            "- Clothing\n  - Rain jacket\n    - Copy of the booking\n- Water bottle"
        ]
        assert text(raw) == [
            "• Clothing\n  • Rain jacket\n    • Copy of the booking\n• Water bottle"
        ]

    def test_a_list_in_the_next_column_is_not_nested_in_this_one(self) -> None:
        # Two columns' lists on the same baselines, each its own block: the right
        # one is further right, but beside the left one, not under it.
        left = block(line("\u2022 Oars", x=75, top=100), line("\u2022 Buoys", x=75, top=112))
        right = block(line("\u2022 Radios", x=325, top=100), line("\u2022 Flags", x=325, top=112))
        assert markdown(left, right) == ["- Oars\n- Buoys", "- Radios\n- Flags"]

    def test_lists_in_separate_blocks_keep_their_levels(self) -> None:
        first = block(line("•", x=75, top=100), line("Clothing", x=90, top=100))
        second = block(
            line(span("o", font="Courier"), x=95, top=112), line("Rain jacket", x=110, top=112)
        )
        assert markdown(first, second) == ["- Clothing", "  - Rain jacket"]

    def test_text_between_lists_starts_the_levels_again(self) -> None:
        first = block(line("•", x=95, top=100), line("Indented", x=110, top=100))
        prose = block(line("Some text.", x=72, top=112))
        second = block(line("•", x=115, top=124), line("Deeper", x=130, top=124))
        assert markdown(first, prose, second) == ["- Indented", "Some text.", "- Deeper"]

    def test_an_o_in_a_text_font_or_a_dingbat_in_a_text_font_is_text(self) -> None:
        assert text(block(*bullet("o", "Rain jacket", 100))) == ["o\nRain jacket"]
        assert text(block(*bullet("\uf0a7", "Copy", 100))) == ["\uf0a7\nCopy"]


def disc(x: float, top: float, *, size: float = 3.0, gap: float = 8.0) -> Box:
    """A drawn bullet `gap` left of a line starting at `x`, on the middle of its `top` line."""
    middle = top + SIZE / 2
    return (x - gap - size, middle - size / 2, x - gap, middle + size / 2)


class TestDrawnBullets:
    def test_a_shape_beside_the_line_is_its_bullet(self) -> None:
        raw = block(line("Book the launch", x=90, top=100), line("Fill the tank", x=90, top=112))
        marks = PageMarks(bullets=[disc(90, 100), disc(90, 112)])
        assert markdown(raw, marks=marks) == ["- Book the launch\n- Fill the tank"]
        assert text(raw, marks=marks) == ["• Book the launch\n• Fill the tank"]

    def test_a_shape_further_right_nests_its_item(self) -> None:
        raw = block(line("Launch", x=90, top=100), line("Driver", x=120, top=112))
        marks = PageMarks(bullets=[disc(90, 100), disc(120, 112)])
        assert markdown(raw, marks=marks) == ["- Launch\n  - Driver"]

    def test_an_items_next_line_starting_under_its_text_continues_it(self) -> None:
        raw = block(line("Order the lunch", x=90, top=100), line("for every crew", x=90, top=112))
        marks = PageMarks(bullets=[disc(90, 100)])
        assert markdown(raw, marks=marks) == ["- Order the lunch\n  for every crew"]

    @pytest.mark.parametrize(
        "mark",
        [
            disc(90, 100, size=7.0),  # taller than most of the line: a picture, a box
            disc(90, 100, gap=40.0),  # far from where the line starts
            (79.0, 100.0, 82.0, 103.0),  # level with the line's top, not its middle
            (95.0, 103.5, 98.0, 106.5),  # inside the line, not before it
        ],
    )
    def test_a_shape_elsewhere_is_no_bullet(self, mark: Box) -> None:
        raw = block(line("Book the launch", x=90, top=100))
        assert markdown(raw, marks=PageMarks(bullets=[mark])) == ["Book the launch"]


class TestNumberedLists:
    def test_lines_numbered_in_order_are_an_ordered_list(self) -> None:
        raw = block(line("1. Open the boathouse", top=100), line("2. Brief the marshals", top=112))
        assert markdown(raw) == ["1. Open the boathouse\n2. Brief the marshals"]
        assert text(raw) == ["1. Open the boathouse\n2. Brief the marshals"]

    def test_a_list_numbered_with_parentheses_keeps_them(self) -> None:
        raw = block(line("1) Open", top=100), line("2) Brief", top=112))
        assert markdown(raw) == ["1) Open\n2) Brief"]

    def test_a_nested_ordered_list_is_indented_under_its_parents_text(self) -> None:
        raw = block(
            line("1. Open", x=72, top=100),
            line("2. Brief", x=72, top=112),
            line("1. Radios", x=100, top=124),
            line("2. Signals", x=100, top=136),
            line("3. Start", x=72, top=148),
        )
        assert markdown(raw) == ["1. Open\n2. Brief\n   1. Radios\n   2. Signals\n3. Start"]
        assert text(raw) == ["1. Open\n2. Brief\n  1. Radios\n  2. Signals\n3. Start"]

    def test_bullets_under_a_numbered_item_take_its_width(self) -> None:
        raw = block(
            line("9. Ninth", x=72, top=100),
            line("10. Tenth", x=72, top=112),
            line("•", x=95, top=124),
            line("Detail", x=110, top=124),
        )
        assert markdown(raw) == ["9. Ninth\n10. Tenth\n    - Detail"]

    def test_a_hanging_line_continues_its_item_and_a_line_under_the_number_does_not(
        self,
    ) -> None:
        raw = block(
            line("1. Order the lunch", x=72, top=100),
            line("for every crew", x=87, top=112),
            line("2. Fill the tank", x=72, top=124),
            line("Then the race starts.", x=72, top=136),
        )
        assert markdown(raw) == [
            "1. Order the lunch\n   for every crew\n2. Fill the tank\n\nThen the race starts."
        ]

    def test_one_line_that_starts_with_a_number_stays_text(self) -> None:
        assert markdown(block(line("12. The next meeting is in May."))) == [
            "12\\. The next meeting is in May."
        ]

    def test_numbers_in_other_columns_do_not_continue_each_other(self) -> None:
        raw = block(line("1. Left", x=72, top=100), line("2. Right", x=300, top=112))
        assert markdown(raw) == ["1\\. Left\n2\\. Right"]

    def test_a_number_set_apart_from_its_text_is_the_items_marker(self) -> None:
        raw = block(
            line("1.", x=75, top=100),
            line("Open the boathouse", x=90, top=100),
            line("2.", x=75, top=112),
            line("Brief the marshals", x=90, top=112),
        )
        assert markdown(raw) == ["1. Open the boathouse\n2. Brief the marshals"]

    def test_a_wrapped_line_stays_in_an_item_whose_number_is_set_apart(self) -> None:
        # The item's text starts at 90, past its number: a line wrapped under that
        # text is the item's, as one wrapped under an inline number's text is.
        raw = block(
            line("1.", x=75, top=100),
            line("Open the boathouse at", x=90, top=100),
            line("seven.", x=90, top=112),
            line("2.", x=75, top=124),
            line("Brief the marshals", x=90, top=124),
        )
        assert markdown(raw) == ["1. Open the boathouse at\n   seven.\n2. Brief the marshals"]

    def test_a_number_set_apart_without_a_neighbour_is_text(self) -> None:
        raw = block(line("4.", x=75, top=100), line("Introduction", x=90, top=100))
        assert markdown(raw) == ["4\\.\nIntroduction"]


class TestInlineBullets:
    def test_a_line_starting_with_a_bullet_is_an_item(self) -> None:
        raw = block(
            line("\u2022  Book the launch", top=100), line("\u25cb  Driver", x=100, top=112)
        )
        assert markdown(raw) == ["- Book the launch\n  - Driver"]
        assert text(raw) == ["• Book the launch\n  • Driver"]

    def test_a_line_starting_with_a_dash_stays_text(self) -> None:
        raw = block(line("the result"), line("\u2013 as expected \u2013 held", top=112))
        assert text(raw) == ["the result\n\u2013 as expected \u2013 held"]


def _coloured(item: str, rgb: int) -> RawSpan:
    found = span(item)
    found["color"] = rgb
    return found


class TestColour:
    @pytest.mark.parametrize(
        ("rgb", "warns"),
        [
            *((rgb, True) for rgb in (0xFF0000, 0xC00000, 0xED7D31, 0xFF4500)),
            *((rgb, False) for rgb in (0x2F5496, 0x000000, 0x7F7F7F, 0xFFD7D7, 0x00B050, 0x3C0000)),
        ],
    )
    def test_strong_red_and_orange_warn_and_other_colours_do_not(
        self, rgb: int, warns: bool
    ) -> None:
        assert warning_colour(rgb) is warns

    @pytest.mark.parametrize(
        ("rgb", "lit"),
        [
            (0xFFFF00, True),
            (0x00FF00, True),
            (0xFFF200, True),
            (0xF2F2F2, False),
            (0x404000, False),
        ],
    )
    def test_a_highlighter_is_light_and_coloured(self, rgb: int, lit: bool) -> None:
        assert highlight_colour(rgb) is lit

    def test_warning_text_is_bold_and_signed_once(self) -> None:
        raw = block(
            line("Whisk it. ", _coloured("Do not leave", 0xFF0000), x=72, top=100),
            line(_coloured("the pan.", 0xFF0000), " Done.", x=72, top=112),
        )
        assert markdown(raw) == ["Whisk it. **⚠ Do not leave\nthe pan.** Done."]
        assert text(raw) == ["Whisk it. Do not leave\nthe pan. Done."]

    def test_a_coloured_space_alone_is_not_a_warning(self) -> None:
        assert markdown(block(line("a", _coloured(" ", 0xFF0000), "b"))) == ["a b"]

    def test_a_fill_behind_text_is_a_highlight(self) -> None:
        raw = line("Store it for one day.")
        marks = PageMarks(highlights=[area(raw, 13, 20)])
        assert markdown(block(raw), marks=marks) == ["Store it for ==one day==."]


class TestTaggedHeadings:
    def test_the_trees_headings_replace_the_outline(self) -> None:
        title = line("Recipe", top=88)
        wrapped = [line("Method for", top=112), line("the dressing", top=124)]
        raw = block(title, line("Serves four.", top=100), *wrapped)
        marks = PageMarks(
            outline=[OutlineEntry(1, "Serves four.", None)],
            headings=[
                Heading(1, (line_box(title),)),
                Heading(9, tuple(line_box(ln) for ln in wrapped)),
            ],
        )
        assert markdown(raw, marks=marks) == [
            "# Recipe\n\nServes four.\n\n###### Method for the dressing"
        ]

    def test_two_headings_in_one_block_stay_two(self) -> None:
        first, second = line("One", top=100), line("Two", top=124)
        marks = PageMarks(
            headings=[Heading(2, (line_box(first),)), Heading(2, (line_box(second),))]
        )
        assert markdown(block(first, second), marks=marks) == ["## One\n\n## Two"]

    def test_a_heading_hyphenated_over_two_lines_is_still_the_trees(self) -> None:
        # Joined, the two lines' box is 100 to 125 and its centre, 112.5, lies in
        # neither of the boxes the tree names; each line's own centre does.
        first, second = line("Neigh\u2010", top=100), line("bourhood watch", top=115)
        marks = PageMarks(headings=[Heading(2, (line_box(first), line_box(second)))])

        assert markdown(block(first, second), marks=marks) == ["## Neighbourhood watch"]

    def test_a_link_in_a_tagged_heading_keeps_its_address(self) -> None:
        raw = line("Online manual")
        marks = PageMarks(
            headings=[Heading(2, (line_box(raw),))],
            web_links=[WebLink(area(raw, 7, 13), MANUAL)],
            highlights=[line_box(raw)],
        )
        # The link is kept; the highlight's emphasis is not, a heading being set apart.
        assert markdown(block(raw), marks=marks) == [f"## Online [manual]({MANUAL})"]

    def test_an_empty_tree_turns_the_outline_off(self) -> None:
        raw = line("Serves four.")
        marks = PageMarks(outline=[OutlineEntry(1, "Serves four.", None)], headings=[])
        assert markdown(block(raw), marks=marks) == ["Serves four."]


class TestPageWork:
    """A page's mark matching is bounded (`PAGE_WORK`); a pass past it is skipped."""

    def test_headings_are_matched_until_the_pages_work_runs_out(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Each heading costs the page's 100 lines; 1000 comparisons match ten of them.
        monkeypatch.setattr(_text_layer, "PAGE_WORK", 1000)
        lines = [line(f"Part {k}", top=100 + 12 * k) for k in range(100)]
        marks = PageMarks(headings=[Heading(2, (line_box(ln),)) for ln in lines])

        rendered = markdown(*(block(ln) for ln in lines), marks=marks)

        assert rendered[:10] == [f"## Part {k}" for k in range(10)]
        assert rendered[10:] == [f"Part {k}" for k in range(10, 100)]

    def test_an_outline_entry_past_the_pages_work_is_left_unmatched(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        raw = block(line("Recipe", top=88), line("Serves four.", top=100))
        marks = PageMarks(outline=[OutlineEntry(1, "Recipe", None)])
        assert markdown(raw, marks=marks) == ["# Recipe\n\nServes four."]

        # Two lines, a one-word title: the anchor and the search cost two each.
        monkeypatch.setattr(_text_layer, "PAGE_WORK", 3)
        assert markdown(raw, marks=marks) == ["Recipe\nServes four."]

    def test_notes_past_the_pages_work_stay_where_they_are(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        blocks, marks = footnote_page()
        monkeypatch.setattr(_text_layer, "PAGE_WORK", 20)

        assert markdown(*blocks, marks=marks) == markdown(*blocks)

    def test_numbers_past_the_pages_work_are_no_list(self, monkeypatch: pytest.MonkeyPatch) -> None:
        raw = block(line("1. Open", top=100), line("2. Brief", top=112))
        monkeypatch.setattr(_text_layer, "PAGE_WORK", 3)

        assert markdown(raw) == ["1\\. Open\n2\\. Brief"]

    def test_marks_past_the_pages_work_leave_the_text_plain(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        raw = line("Read the manual")
        link = WebLink(line_box(raw), "https://example.com/manual")
        marks = PageMarks(highlights=[line_box(raw)], web_links=[link])
        assert markdown(block(raw), marks=marks) != ["Read the manual"]

        monkeypatch.setattr(_text_layer, "PAGE_WORK", 1)
        assert markdown(block(raw), marks=marks) == ["Read the manual"]

    def test_drawn_bullets_past_the_pages_work_are_not_looked_for(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        first, second = line("Oars", x=84, top=100), line("Life jackets", x=84, top=112)
        discs = [(76.0, 103.0, 80.0, 107.0), (76.0, 115.0, 80.0, 119.0)]
        raw = block(first, second)
        assert markdown(raw, marks=PageMarks(bullets=discs)) == ["- Oars\n- Life jackets"]

        monkeypatch.setattr(_text_layer, "PAGE_WORK", 3)
        assert markdown(raw, marks=PageMarks(bullets=discs)) == ["Oars\nLife jackets"]


class TestReadingOrder:
    def test_lines_on_one_baseline_read_left_to_right(self) -> None:
        assert text(block(line("right", x=200), line("left", x=72))) == ["left\nright"]

    def test_lines_drawn_at_180_degrees_keep_the_order_they_were_drawn_in(self) -> None:
        # Codex on #3959: upside-down text reads from the higher x to the lower, so
        # sorting its fragments by where they start would reverse them.
        first, second = line("first", x=200), line("second", x=72)
        first["dir"] = second["dir"] = (-1.0, 0.0)
        assert text(block(first, second)) == ["first\nsecond"]

    def test_an_object_placeholder_is_dropped(self) -> None:
        assert text(block(line("see\ufffc the map"))) == ["see the map"]


def tracked(text: str, *, gap: float, word_gap: float, size: float = SIZE) -> RawLine:
    """`text` set with letter spacing: each letter `WIDTH` wide, `gap` after it, `word_gap`
    where the text has a space; MuPDF's spaces fill the gaps, as it writes them."""
    chars: list[RawChar] = []
    cursor = 72.0
    for k, char in enumerate(text):
        if char == " ":
            continue
        if chars:
            space = word_gap if text[k - 1] == " " else gap
            chars.append(
                {"c": " ", "bbox": (cursor, 100, cursor + space, 110), "origin": (cursor, 108)}
            )
            cursor += space
        chars.append(
            {"c": char, "bbox": (cursor, 100, cursor + WIDTH, 110), "origin": (cursor, 108)}
        )
        cursor += WIDTH
    raw: RawSpan = {"font": "Helvetica", "flags": 0, "size": size, "chars": chars}
    return {"bbox": (72, 100, cursor, 110), "spans": [raw]}


class TestInvisibleCharacters:
    def test_zero_width_spaces_joiners_and_byte_order_marks_are_dropped(self) -> None:
        assert text(block(line("pass\u200bword num\u2060ber \ufeffinvoice"))) == [
            "password number invoice"
        ]

    def test_a_space_that_does_not_move_the_pen_is_no_word_break(self) -> None:
        # PyMuPDF's HTML writer draws a zero-width space as a space with no advance.
        raw = line("pass word now")
        raw["spans"][0]["size"] = SIZE
        chars = raw["spans"][0]["chars"]
        for char in chars[5:]:
            x, y = char["origin"]
            char["origin"] = (x - WIDTH, y)
        assert text(block(raw)) == ["password now"]

    def test_a_soft_hyphen_inside_a_line_is_dropped(self) -> None:
        assert text(block(line("boat\u00adhouse"))) == ["boathouse"]

    def test_zero_width_non_joiners_and_joiners_stay(self) -> None:
        # Persian spells words with the non-joiner, and emoji sequences use the joiner.
        assert text(
            block(
                line("\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645 \U0001f469\u200d\U0001f692")
            )
        ) == ["\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645 \U0001f469\u200d\U0001f692"]

    def test_a_superscript_after_a_dropped_character_keeps_its_characters(self) -> None:
        found = _text_layer._line(line("boat\u00adhouse mc", span("2", SUPER), "."), (), ())
        assert found is not None
        assert [found.text[a:b] for a, b, _ in found.superscripts] == ["2"]

    def test_a_line_of_invisible_characters_alone_ends_the_paragraph_as_a_picture_does(
        self,
    ) -> None:
        raw = block(line("Above"), line("\u200b\ufeff", top=112), line("below", top=124))
        assert text(raw) == ["Above\n\nbelow"]


class TestHyphenation:
    def test_a_word_broken_by_a_hyphen_at_the_line_end_is_whole(self) -> None:
        raw = block(line("every neigh\u2010"), line("bouring club", top=112))
        assert text(raw) == ["every neighbouring club"]
        assert markdown(raw) == ["every neighbouring club"]

    def test_a_soft_hyphen_ending_a_line_breaks_the_word_there(self) -> None:
        raw = block(line("the boat\u00ad"), line("house opens", top=112))
        assert text(raw) == ["the boathouse opens"]

    def test_three_lines_broken_in_a_row_are_one(self) -> None:
        raw = block(line("un\u2010"), line("char\u2010", top=112), line("acteristic", top=124))
        assert text(raw) == ["uncharacteristic"]

    def test_an_ascii_hyphen_is_a_compound_and_stays(self) -> None:
        raw = block(line("a self-"), line("service desk", top=112))
        assert text(raw) == ["a self-\nservice desk"]

    def test_a_capital_after_the_hyphen_is_a_new_word(self) -> None:
        raw = block(line("north\u2010"), line("East wing", top=112))
        assert text(raw) == ["north\u2010\nEast wing"]

    def test_a_hyphen_alone_or_after_a_digit_is_not_a_break(self) -> None:
        assert text(block(line("\u2010"), line("item", top=112))) == ["\u2010\nitem"]
        assert text(block(line("pages 10\u2010"), line("twelve", top=112))) == [
            "pages 10\u2010\ntwelve"
        ]

    def test_the_next_lines_superscript_moves_with_it(self) -> None:
        raw = block(line("the foot\u2010"), line("note", span("1", SUPER), " here", top=112))
        joined = _text_layer._dehyphenated([_text_layer._line(ln, (), ()) for ln in raw["lines"]])
        assert len(joined) == 1 and joined[0] is not None
        assert joined[0].text == "the footnote1 here"
        start, end, _ = joined[0].superscripts[0]
        assert joined[0].text[start:end] == "1"

    def test_the_line_before_keeps_its_own_superscript(self) -> None:
        raw = block(line("see", span("2", SUPER), " the foot\u2010"), line("note", top=112))
        joined = _text_layer._dehyphenated([_text_layer._line(ln, (), ()) for ln in raw["lines"]])
        assert joined[0] is not None
        assert [joined[0].text[a:b] for a, b, _ in joined[0].superscripts] == ["2"]

    def test_a_missing_line_is_never_joined(self) -> None:
        assert _text_layer._dehyphenated([None, None]) == [None, None]


class TestLetterSpacing:
    def test_spaced_out_capitals_are_one_word(self) -> None:
        assert text(block(tracked("QUARTERLY", gap=4.0, word_gap=4.0))) == ["QUARTERLY"]

    def test_a_wider_gap_parts_two_spaced_out_words(self) -> None:
        assert text(block(tracked("FLEET OVERVIEW", gap=4.0, word_gap=12.0))) == ["FLEET OVERVIEW"]

    def test_three_single_letters_are_not_a_spaced_out_word(self) -> None:
        assert text(block(tracked("ABC", gap=4.0, word_gap=4.0))) == ["A B C"]

    def test_letters_a_table_sets_apart_stay_apart(self) -> None:
        # Gaps past `_TRACKED` of the font's size: columns, not letter spacing.
        assert text(block(tracked("ABCDE", gap=8.0, word_gap=8.0))) == ["A B C D E"]

    def test_a_span_without_a_size_is_never_letter_spaced(self) -> None:
        assert text(block(tracked("ABCDE", gap=0.5, word_gap=0.5, size=0.0))) == ["A B C D E"]

    def test_single_letters_in_a_sentence_stay_words(self) -> None:
        assert text(block(line("I am a b c"))) == ["I am a b c"]

    def test_single_letters_as_close_to_a_word_as_to_each_other_stay_words(self) -> None:
        # Plain spaces throughout: `Vitamins` sits as close to `A` as `A` to `B`.
        assert text(block(line("Vitamins A B C D E"))) == ["Vitamins A B C D E"]
        assert text(block(line("A B C D E vitamins"))) == ["A B C D E vitamins"]

    def test_a_spaced_out_word_in_a_sentence_is_one_word(self) -> None:
        # Letter spacing widens the space before and after the word as well.
        word = tracked("QUARTERLY", gap=2.0, word_gap=2.0)
        chars = [
            {"c": c, "bbox": (40 + 5 * k, 100, 45 + 5 * k, 110), "origin": (40 + 5 * k, 108)}
            for k, c in enumerate("the")
        ]
        chars.append({"c": " ", "bbox": (55, 100, 72, 110), "origin": (55, 108)})
        word["spans"][0]["chars"] = chars + word["spans"][0]["chars"]
        word["bbox"] = (40, 100, word["bbox"][2], 110)
        assert text(block(word)) == ["the QUARTERLY"]

    def test_digits_are_not_spaced_out_letters(self) -> None:
        assert text(block(line("1 2 3 4 5"))) == ["1 2 3 4 5"]


def footnote_page(
    *, label: str = "1", note_target: tuple[float, float] | None = None
) -> tuple[list[RawBlock], PageMarks]:
    """A paragraph citing note `label` and a notes block: number line, then note text."""
    body = line("Draws 20 mA", span(label, SUPER), ". Keep it short.", top=100)
    sup = char_box(body, len("Draws 20 mA"))
    number = line(label, x=56.8, top=760)
    note = line("Measured at 25 °C.", x=73.8, top=760)
    other_number = line("9", x=56.8, top=772)
    other = line("Unreferenced note.", x=73.8, top=772)
    target = note_target or (73.7, 759.96)
    links = [
        PageLink((sup[0], sup[1], sup[2], sup[3]), target),
        PageLink((56.7, 760.0, 73.7, 771.6), (sup[0] + 0.01, sup[1])),
    ]
    return [block(body), block(number, note, other_number, other)], PageMarks(links=links)


class TestFootnotes:
    def test_a_note_moves_after_its_reference_and_reads_as_a_footnote(self) -> None:
        blocks, marks = footnote_page()
        rendered = markdown(*blocks, marks=marks)
        assert rendered == [
            "Draws 20 mA[^1]. Keep it short.\n\n[^1]: Measured at 25 °C.",
            "9\nUnreferenced note.",
        ]
        assert kinds(rendered[0]) == [BlockKind.PARAGRAPH, BlockKind.FOOTNOTE]
        assert text(*blocks, marks=marks) == [
            "Draws 20 mA[1]. Keep it short.\n\n[1] Measured at 25 °C.",
            "9\nUnreferenced note.",
        ]

    def test_a_star_mark_is_a_reference_not_a_bullet(self) -> None:
        blocks, marks = footnote_page(label="*")
        assert (
            markdown(*blocks, marks=marks)[0]
            == "Draws 20 mA[^*]. Keep it short.\n\n[^*]: Measured at 25 °C."
        )

    def test_a_reference_ending_a_line_keeps_the_next_line_apart(self) -> None:
        blocks, marks = footnote_page()
        cited = line("Draws", span("1", SUPER), top=100)
        sup = char_box(cited, 5)
        links = [PageLink(sup, marks.links[0].target)]
        page = markdown(
            block(cited, line("- more", top=112)), blocks[1], marks=PageMarks(links=links)
        )[0]
        assert page == "Draws[^1]\n\\- more\n\n[^1]: Measured at 25 °C."

    def test_a_note_referenced_twice_moves_once(self) -> None:
        blocks, marks = footnote_page()
        again = line("See also", span("1", SUPER), top=200)
        sup = char_box(again, len("See also"))
        links = [*marks.links, PageLink(sup, marks.links[0].target)]
        rendered = markdown(*blocks, block(again), marks=PageMarks(links=links))
        assert rendered[0].endswith("[^1]: Measured at 25 °C.")
        assert rendered[2] == "See also[^1]"
        assert sum(page.count("Measured") for page in rendered) == 1

    def test_a_note_elsewhere_stays_and_its_reference_reads_n(self) -> None:
        blocks, marks = footnote_page()
        away = PageMarks(links=[PageLink(marks.links[0].source, None)])
        assert markdown(*blocks, marks=away) == [
            "Draws 20 mA[1]. Keep it short.",
            "1\nMeasured at 25 °C.\n9\nUnreferenced note.",
        ]

    def test_a_note_the_given_blocks_do_not_hold_stays_put(self) -> None:
        """A reference in a table cell is not rendered here, so its note is never moved."""
        blocks, marks = footnote_page()
        assert markdown(blocks[1], marks=marks) == ["1\nMeasured at 25 °C.\n9\nUnreferenced note."]

    def test_a_superscript_without_a_link_stays_text(self) -> None:
        blocks, _ = footnote_page()
        assert markdown(*blocks)[0] == "Draws 20 mA1. Keep it short."

    def test_an_unusable_label_or_a_link_to_the_reference_itself_is_ignored(self) -> None:
        blocks, marks = footnote_page(label="[1]")
        assert markdown(*blocks, marks=marks)[0] == "Draws 20 mA[1]. Keep it short."
        blocks, marks = footnote_page(note_target=(80.0, 100.0))
        assert markdown(*blocks, marks=marks)[0] == "Draws 20 mA[1]. Keep it short."

    def test_a_link_to_the_note_number_ends_the_note_at_the_next_number(self) -> None:
        blocks, marks = footnote_page(note_target=(56.8, 760.0))
        assert markdown(*blocks, marks=marks) == [
            "Draws 20 mA[^1]. Keep it short.\n\n[^1]: Measured at 25 °C.",
            "9\nUnreferenced note.",
        ]

    def test_a_note_number_linking_back_to_its_reference_stays_the_notes_label(self) -> None:
        """A note set on one line with its superscript number, which links back to the mark."""
        cited = line("Draws 20 mA", span("1", SUPER), ". Keep it short.", top=100)
        sup = char_box(cited, len("Draws 20 mA"))
        note = line(span("1", SUPER), " Measured at 25 °C.", x=56.8, top=760)
        number = char_box(note, 0)
        links = [
            PageLink(sup, (number[0] + 0.5, number[1] + 0.5)),
            PageLink(number, (sup[0] + 0.01, sup[1])),
        ]
        assert markdown(block(cited), block(note), marks=PageMarks(links=links)) == [
            "Draws 20 mA[^1]. Keep it short.\n\n[^1]: Measured at 25 °C.",
            "",
        ]

    def test_a_note_in_a_heading_is_not_moved(self) -> None:
        blocks, marks = footnote_page()
        outline = [OutlineEntry(1, "Measured at 25 °C.", None)]
        rendered = markdown(*blocks, marks=PageMarks(outline=outline, links=marks.links))
        assert rendered[0] == "Draws 20 mA[1]. Keep it short."

    def test_a_note_carrying_its_own_number_loses_it(self) -> None:
        body = line("Cited", span("2", SUPER), top=100)
        sup = char_box(body, 5)
        notes = block(
            line("2 Opening voids it", x=56.8, top=760), line("and more.", x=56.8, top=772)
        )
        marks = PageMarks(links=[PageLink(sup, (56.7, 760.0))])
        assert markdown(block(body), notes, marks=marks) == [
            "Cited[^2]\n\n[^2]: Opening voids it\n    and more.",
            "",
        ]

    def test_markdown_parses_back_into_headings_lists_and_footnotes(self) -> None:
        heading = line("Setup", top=60)
        blocks, marks = footnote_page()
        listed = block(*bullet("•", "One.", 300), *bullet("•", "Two.", 312))
        all_marks = PageMarks(outline=[OutlineEntry(1, "Setup", (71.9, 60.04))], links=marks.links)
        page = "\n\n".join(markdown(block(heading), *blocks, listed, marks=all_marks))
        assert kinds(page) == [
            BlockKind.HEADING,
            BlockKind.PARAGRAPH,
            BlockKind.FOOTNOTE,
            BlockKind.PARAGRAPH,
            BlockKind.LIST,
        ]

    def test_an_empty_line_is_skipped(self) -> None:
        raw = block(line("Kept."), {"bbox": (72, 120, 80, 130), "spans": [span("")]})
        assert text(raw) == ["Kept."]


def area(raw: RawLine, start: int, end: int) -> tuple[float, float, float, float]:
    """The box over characters `start` to `end` (exclusive) of `raw`, as a link's area."""
    first, last = char_box(raw, start), char_box(raw, end - 1)
    return (first[0], first[1], last[2], last[3])


MANUAL = "https://example.com/manual"


class TestWebLinks:
    def test_a_link_on_one_line_is_written_with_its_address(self) -> None:
        raw = line("Read the manual now.")
        marks = PageMarks(web_links=[WebLink(area(raw, 9, 15), MANUAL)])
        assert markdown(block(raw), marks=marks) == [f"Read the [manual]({MANUAL}) now."]
        assert text(block(raw), marks=marks) == ["Read the manual now."]

    def test_a_link_wrapped_over_two_lines_is_one_link(self) -> None:
        first = line("See the user", top=100)
        second = line("guide for setup.", top=112)
        marks = PageMarks(
            web_links=[WebLink(area(first, 8, 12), MANUAL), WebLink(area(second, 0, 5), MANUAL)]
        )
        page = markdown(block(first, second), marks=marks)[0]
        assert page == f"See the [user\nguide]({MANUAL}) for setup."
        assert f'<a href="{MANUAL}">user\nguide</a>' in html(page)
        assert text(block(first, second), marks=marks) == ["See the user\nguide for setup."]

    def test_a_bold_label_keeps_its_emphasis_and_escapes_its_brackets(self) -> None:
        raw = line("Open ", span("item [2]", BOLD), " first.")
        marks = PageMarks(web_links=[WebLink(area(raw, 5, 13), MANUAL)])
        page = markdown(block(raw), marks=marks)[0]
        assert page == f"Open [**item \\[2\\]**]({MANUAL}) first."
        assert f'<a href="{MANUAL}"><strong>item [2]</strong></a>' in html(page)

    def test_a_highlight_around_a_link_stays_outside_its_brackets(self) -> None:
        raw = line("Read the manual now.")
        marks = PageMarks(
            highlights=[area(raw, 5, 16)], web_links=[WebLink(area(raw, 9, 15), MANUAL)]
        )
        assert markdown(block(raw), marks=marks) == [f"Read ==the [manual]({MANUAL})== now."]

    def test_a_highlight_on_the_label_alone_stays_inside_its_brackets(self) -> None:
        raw = line("Read the manual now.")
        marks = PageMarks(
            highlights=[area(raw, 9, 15)], web_links=[WebLink(area(raw, 9, 15), MANUAL)]
        )
        assert markdown(block(raw), marks=marks) == [f"Read the [==manual==]({MANUAL}) now."]

    def test_a_link_closes_before_a_footnote_reference(self) -> None:
        raw = line("See the manual", span("1", SUPER), ".")
        marks = PageMarks(
            links=[PageLink(char_box(raw, 14), None)],
            web_links=[WebLink(area(raw, 8, 15), MANUAL)],
        )
        assert markdown(block(raw), marks=marks) == [f"See the [manual]({MANUAL})[1]."]

    def test_a_link_ending_the_paragraph_is_closed(self) -> None:
        raw = line("Write to support")
        marks = PageMarks(web_links=[WebLink(area(raw, 9, 16), "mailto:support@example.com")])
        assert markdown(block(raw), marks=marks) == [
            "Write to [support](mailto:support@example.com)"
        ]

    def test_an_unsafe_address_keeps_the_label_alone(self) -> None:
        raw = line("Click here to start.")
        links = [WebLink(area(raw, 6, 10), "javascript:alert(1)")]
        assert markdown(block(raw), marks=PageMarks(web_links=links)) == ["Click here to start."]

    @pytest.mark.parametrize(
        ("uri", "written"),
        [
            ("https://example.com/a b(1)<x>", "https://example.com/a%20b%281%29%3Cx%3E"),
            ("mailto:help@example.com\n", "mailto:help@example.com"),
            ("HTTP://EXAMPLE.COM", "HTTP://EXAMPLE.COM"),
            ("https://example.com/" + "a" * 2048, None),
            ("file:///etc/passwd", None),
            ("manual.html", None),
        ],
    )
    def test_only_web_and_mail_addresses_are_written(self, uri: str, written: str | None) -> None:
        assert safe_url(uri) == written


def _save(tmp_path: Path, build: Callable[[pymupdf.Document], None]) -> Path:
    path = tmp_path / "doc.pdf"
    with pymupdf.open() as doc:
        build(doc)
        doc.save(path)
    return path


async def _parse(path: Path, output: str = "markdown") -> str:
    document = await PyMuPDFParser(output_format=output).parse(path)
    return document.pages[0].content


def _line_box(page: pymupdf.Page, needle: str) -> pymupdf.Rect:
    for found in page.get_text("dict")["blocks"]:
        for ln in found.get("lines", []):
            if needle in "".join(s["text"] for s in ln["spans"]):
                return pymupdf.Rect(ln["bbox"])
    raise AssertionError(needle)


def _span_box(page: pymupdf.Page, needle: str, flags: int) -> pymupdf.Rect:
    for found in page.get_text("dict")["blocks"]:
        for ln in found.get("lines", []):
            for s in ln["spans"]:
                if s["text"] == needle and s["flags"] & flags:
                    return pymupdf.Rect(s["bbox"])
    raise AssertionError(needle)


def _document(rotation: int) -> Callable[[pymupdf.Document], None]:
    def build(doc: pymupdf.Document) -> None:
        page = doc.new_page()
        page.insert_htmlbox(pymupdf.Rect(72, 72, 500, 100), "<p><b>Setup</b></p>")
        page.insert_htmlbox(
            pymupdf.Rect(72, 110, 500, 160),
            "<p>Draws <b>at most</b> 20 mA<sup>1</sup>. Keep it short.</p>",
        )
        page.insert_htmlbox(pymupdf.Rect(72, 700, 500, 730), "<p>Measured at 25 °C.</p>")
        heading = _line_box(page, "Setup")
        note = _line_box(page, "Measured")
        sup = _span_box(page, "1", SUPER)
        page.set_rotation(rotation)
        shown = page.rotation_matrix
        page.insert_link(
            {
                "kind": pymupdf.LINK_GOTO,
                "from": sup,
                "page": 0,
                "to": pymupdf.Point(note.x0 - 0.1, note.y0 + 0.04),
            }
        )
        page.add_highlight_annot(_line_box(page, "Draws"))
        doc.set_toc(
            [
                [
                    1,
                    "Setup",
                    1,
                    {
                        "kind": pymupdf.LINK_GOTO,
                        "page": 0,
                        "to": pymupdf.Point(heading.x0 - 0.1, heading.y0 + 0.04) * shown,
                    },
                ]
            ]
        )

    return build


class TestParser:
    async def test_a_generated_pdf_reads_headings_emphasis_and_footnotes(
        self, tmp_path: Path
    ) -> None:
        page = await _parse(_save(tmp_path, _document(0)))
        assert page.startswith("# Setup\n\n")
        assert "**at most**" in page
        assert "20 mA[^1]. Keep it short.==\n\n[^1]: Measured at 25 °C." in page
        assert kinds(page)[0] == BlockKind.HEADING
        assert BlockKind.FOOTNOTE in kinds(page)

    async def test_a_list_whose_bullets_are_drawn_reads_as_a_list(self, tmp_path: Path) -> None:
        # Chrome prints a list's discs, circles and squares as paths.
        def build(doc: pymupdf.Document) -> None:
            page = doc.new_page()
            rows = [(90, "Book the launch", "disc"), (120, "Confirm the driver", "circle")]
            rows.append((150, "Check the spare can", "square"))
            for k, (x, item, shape) in enumerate(rows):
                baseline = 100 + 14 * k
                page.insert_text((x, baseline), item, fontsize=10.5)
                centre = pymupdf.Point(x - 9.5, baseline - 3.5)
                if shape == "square":
                    square = (centre.x - 1.5, centre.y - 1.5, centre.x + 1.5, centre.y + 1.5)
                    page.draw_rect(pymupdf.Rect(square), fill=(0, 0, 0))
                else:
                    page.draw_circle(centre, 1.5, fill=(0, 0, 0) if shape == "disc" else None)
            page.insert_text((72, 160), "Parking is limited to members.", fontsize=10.5)
            page.draw_rect(pymupdf.Rect(300, 300, 400, 380), fill=(0.8, 0.8, 0.8))

        page = await _parse(_save(tmp_path, build))
        # Each item is a block of its own, so the list is a loose one.
        assert page == (
            "- Book the launch\n\n  - Confirm the driver\n\n    - Check the spare can"
            "\n\nParking is limited to members."
        )

    async def test_a_rotated_page_derotates_its_marks(self, tmp_path: Path) -> None:
        assert await _parse(_save(tmp_path, _document(90))) == await _parse(
            _save(tmp_path, _document(0))
        )

    @pytest.mark.parametrize("rotation", [0, 90])
    async def test_a_web_link_keeps_its_address(self, tmp_path: Path, rotation: int) -> None:
        def build(doc: pymupdf.Document) -> None:
            page = doc.new_page()
            page.insert_htmlbox(pymupdf.Rect(72, 72, 500, 100), "<p>Read the manual now.</p>")
            word = page.search_for("manual")[0]
            page.set_rotation(rotation)
            page.insert_link({"kind": pymupdf.LINK_URI, "from": word, "uri": MANUAL})

        path = _save(tmp_path, build)
        assert await _parse(path) == f"Read the [manual]({MANUAL}) now."
        assert await _parse(path, "text") == "Read the manual now."

    async def test_text_output_has_no_markup(self, tmp_path: Path) -> None:
        page = await _parse(_save(tmp_path, _document(0)), "text")
        assert page == "Setup\n\nDraws at most 20 mA[1]. Keep it short.\n\n[1] Measured at 25 °C."

    async def test_a_reference_in_a_table_cell_leaves_its_note_in_place(
        self, tmp_path: Path
    ) -> None:
        def build(doc: pymupdf.Document) -> None:
            page = doc.new_page()
            _grid(page, [["Part", "Value"], ["Cable", "3 m<sup>1</sup>"]])
            page.insert_htmlbox(pymupdf.Rect(72, 700, 500, 730), "<p>Measured on site.</p>")
            sup = _span_box(page, "1", SUPER)
            note = _line_box(page, "Measured")
            page.insert_link({"kind": pymupdf.LINK_GOTO, "from": sup, "page": 0, "to": note.tl})

        page = await _parse(_save(tmp_path, build))
        assert "| Cable | 3 m1 |" in page
        assert page.endswith("Measured on site.")
        assert "[^1]" not in page

    async def test_symbol_glyphs_in_a_table_cell_and_beside_it_are_mapped(
        self, tmp_path: Path
    ) -> None:
        def build(doc: pymupdf.Document) -> None:
            page = doc.new_page()
            _grid(page, [["Name", "Unit"], ["Current", "mA"]])

        original = pymupdf.Page.get_text

        def as_open_symbol(
            self: pymupdf.Page, option: str = "text", *args: object, **kwargs: object
        ) -> object:
            found = original(self, option, *args, **kwargs)  # type: ignore[arg-type]
            for raw in found["blocks"] if option in ("rawdict", "dict") else []:  # type: ignore[index]
                for ln in raw.get("lines", []):
                    for s in ln["spans"]:
                        if s.get("text", "".join(c["c"] for c in s.get("chars", []))) == "mA":
                            s["font"] = "OpenSymbol"
            return found

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(pymupdf.Page, "get_text", as_open_symbol)
            page = await _parse(_save(tmp_path, build))
        assert "| Current | µΑ |" in page


def _grid(page: pymupdf.Page, rows: list[list[str]]) -> None:
    """A ruled table at (72, 72), two 120 pt columns and 30 pt rows, each cell's text set as HTML."""
    for r in range(len(rows) + 1):
        page.draw_line((72, 72 + 30 * r), (312, 72 + 30 * r))
    for c in range(3):
        page.draw_line((72 + 120 * c, 72), (72 + 120 * c, 72 + 30 * len(rows)))
    for r, row in enumerate(rows):
        for c, cell in enumerate(row):
            x, y = 72 + 120 * c, 72 + 30 * r
            page.insert_htmlbox(pymupdf.Rect(x + 4, y + 4, x + 116, y + 28), f"<p>{cell}</p>")


@pytest.mark.parametrize("output", ["markdown", "text"])
async def test_a_ligature_reads_as_its_letters(tmp_path: Path, output: str) -> None:
    """A typeset `ﬂ` reads as `fl`, so the text matches a search for `floor`."""

    def build(doc: pymupdf.Document) -> None:
        page = doc.new_page()
        page.insert_htmlbox(pymupdf.Rect(72, 72, 400, 200), "<p>Lifts on every floor.</p>")

    path = _save(tmp_path, build)
    with pymupdf.open(path) as doc:
        assert "ﬂ" in doc[0].get_text()

    text = await _parse(path, output)

    assert "floor" in text
    assert "ﬂ" not in text


async def test_a_ligature_in_a_table_cell_reads_as_its_letters(tmp_path: Path) -> None:
    path = _save(
        tmp_path, lambda doc: _grid(doc.new_page(), [["Day", "Room"], ["Monday", "Office floor"]])
    )

    text = await _parse(path)

    assert "| Monday | Office floor |" in text
