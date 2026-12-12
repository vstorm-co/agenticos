"""PyMuPDF's text layer: Symbol fonts, outline headings, emphasis, bullets and footnotes.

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
from app.services.rag._text_layer import (
    SYMBOL_ENCODING,
    SYMBOL_TABLE_SHA256,
    OutlineEntry,
    PageLink,
    PageMarks,
    RawBlock,
    RawLine,
    RawSpan,
    WebLink,
    render_blocks,
    symbol_char,
    symbol_text,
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
        assert text(raw) == ["•\nx"]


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
        assert _text_layer.safe_url(uri) == written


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
