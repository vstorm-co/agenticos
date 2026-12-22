"""A page's text read in reading order when its file draws it in another (`_stream_order`).

The unit cases hand-build `rawdict` blocks, each character `size / 2` wide; the
parser cases draw their pages with PyMuPDF in the order a design tool or a report
engine would, and read them back through the parser.
"""

import random
from pathlib import Path
from typing import Any

import pymupdf
import pytest

from app.services.rag._stream_order import in_reading_order
from app.services.rag._structure import Heading
from app.services.rag._text_layer import PageMarks, render_blocks
from app.services.rag.documents import PyMuPDFParser

pytestmark = pytest.mark.anyio

SIZE = 10.0


def line(text: str, x: float, baseline: float, *, size: float = SIZE) -> dict[str, Any]:
    width = size / 2
    chars = [
        {
            "c": c,
            "bbox": (x + k * width, baseline - size, x + (k + 1) * width, baseline + 0.2 * size),
            "origin": (x + k * width, baseline),
        }
        for k, c in enumerate(text)
    ]
    span = {"size": size, "font": "Helvetica", "flags": 0, "origin": (x, baseline), "chars": chars}
    box = (x, baseline - size, x + len(text) * width, baseline + 0.2 * size)
    return {"bbox": box, "dir": (1.0, 0.0), "wmode": 0, "spans": [span]}


def block(*lines: dict[str, Any], number: int = 0) -> dict[str, Any]:
    boxes = [ln["bbox"] for ln in lines]
    box = (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )
    return {"type": 0, "number": number, "bbox": box, "lines": list(lines)}


def picture(box: tuple[float, float, float, float], number: int = 9) -> dict[str, Any]:
    return {"type": 1, "number": number, "bbox": box}


def texts(blocks: list[dict[str, Any]]) -> list[str]:
    return [
        "\n".join(
            "".join(c["c"] for span in ln["spans"] for c in span["chars"]) for ln in b["lines"]
        )
        for b in blocks
        if b["type"] == 0
    ]


class TestFragments:
    def test_words_drawn_out_of_order_on_one_baseline_are_one_line(self) -> None:
        # "Open day" then "at the" then "boathouse": each a block, drawn right to left.
        words = [("boathouse", 140.0), ("at the", 105.0), ("Open day", 60.0)]
        blocks = [block(line(w, x, 100), number=k) for k, (w, x) in enumerate(words)]
        assert texts(in_reading_order(blocks)) == ["Open day at the boathouse"]

    def test_a_joined_tagged_heading_is_matched_by_its_pieces(self) -> None:
        # Pieces at 50-70 and 75-95: the joined line's middle, 72.5, lies in neither
        # box the structure tree names; each piece's own middle does.
        first, second = line("Club", 50, 100), line("News", 75, 100)
        joined = in_reading_order([block(second, number=0), block(first, number=1)])
        marks = PageMarks(headings=[Heading(1, (first["bbox"], second["bbox"]))])

        assert render_blocks(joined, marks, "markdown") == ["# Club News"]

    def test_a_fragment_already_ending_in_a_space_gets_no_second_one(self) -> None:
        blocks = [block(line("Open ", 60, 100)), block(line("day", 87, 100))]
        assert texts(in_reading_order(blocks)) == ["Open day"]

    def test_fragments_that_touch_are_one_word(self) -> None:
        # Kerned glyphs drawn one by one: no space between them.
        blocks = [block(line("bo", 60, 100)), block(line("at", 69.5, 100))]
        assert texts(in_reading_order(blocks)) == ["boat"]

    def test_the_joined_line_goes_to_the_block_of_its_leftmost_fragment(self) -> None:
        blocks = [block(line("day", 95, 100), number=4), block(line("Open", 70, 100), number=7)]
        assert [b["number"] for b in in_reading_order(blocks)] == [7]

    def test_a_blocks_own_lines_drawn_right_to_left_are_one_line(self) -> None:
        raw = block(line("month.", 90, 100), line("the", 70, 100))
        assert texts(in_reading_order([raw])) == ["the month."]

    def test_columns_on_one_baseline_stay_apart(self) -> None:
        blocks = [block(line("left column", 60, 100)), block(line("right column", 300, 100))]
        assert texts(in_reading_order(blocks)) == ["left column", "right column"]

    def test_text_of_another_size_on_the_baseline_is_not_the_lines(self) -> None:
        blocks = [block(line("Title", 60, 100, size=20)), block(line("note", 112, 100))]
        assert texts(in_reading_order(blocks)) == ["Title", "note"]

    def test_a_blocks_lines_apart_on_one_baseline_are_left_as_mupdf_made_them(self) -> None:
        raw = block(line("first", 60, 100), line("second", 120, 100))
        assert in_reading_order([raw]) == [raw]

    def test_lines_without_text_or_set_vertically_are_never_fragments(self) -> None:
        empty = line("x", 60, 100) | {"spans": []}
        upright = line("up", 66, 100) | {"dir": (0.0, -1.0)}
        unsized = line("na", 66, 100, size=0.0)
        blocks = [block(empty), block(upright), block(unsized), picture((0, 0, 10, 10))]
        assert in_reading_order(blocks) == blocks

    def test_the_rest_of_a_block_a_fragment_left_stays_in_it(self) -> None:
        blocks = [
            block(line("Open", 60, 100), line("Monday", 60, 200)),
            block(line("day", 85, 100)),
        ]
        assert texts(in_reading_order(blocks)) == ["Open day\nMonday"]


class TestParagraphs:
    def test_one_line_blocks_stacked_as_a_paragraph_are_one_block(self) -> None:
        blocks = [
            block(line("The pontoon", 60, 112)),
            block(line("was delivered", 60, 124)),
            block(line("in March", 60, 136)),
            block(line("Open", 60, 100)),
            block(line("day", 85, 100)),
        ]
        assert texts(in_reading_order(blocks)) == ["Open day\nThe pontoon\nwas delivered\nin March"]

    def test_pictures_and_blocks_of_several_lines_stay_as_they_are(self) -> None:
        table = block(line("North", 300, 100), line("South", 300, 112))
        photo = picture((300, 200, 400, 300))
        blocks = [
            block(line("day", 85, 100)),
            photo,
            table,
            block(line("Open", 60, 100)),
            block(line("all week", 60, 112)),
        ]
        found = in_reading_order(blocks)
        assert photo in found and table in found
        # The table shares no column with the paragraph, so the stream's order stands.
        assert texts(found) == ["North\nSouth", "Open day\nall week"]

    def test_a_wider_gap_starts_another_paragraph(self) -> None:
        blocks = [
            block(line("Open", 60, 100)),
            block(line("day", 85, 100)),
            block(line("Next paragraph", 60, 140)),
        ]
        assert texts(in_reading_order(blocks)) == ["Open day", "Next paragraph"]

    def test_a_line_starting_elsewhere_is_not_the_paragraphs(self) -> None:
        blocks = [
            block(line("Open", 60, 100)),
            block(line("day", 85, 100)),
            block(line("indented far", 160, 112)),
        ]
        assert texts(in_reading_order(blocks)) == ["Open day", "indented far"]

    def test_a_page_drawn_in_order_keeps_its_one_line_blocks(self) -> None:
        blocks = [block(line("Heading", 60, 100)), block(line("Body text", 60, 112))]
        assert texts(in_reading_order(blocks)) == ["Heading", "Body text"]


class TestLinesUpward:
    def test_a_blocks_lines_drawn_bottom_first_are_read_top_first(self) -> None:
        raw = block(line("third", 60, 124), line("second", 60, 112), line("first", 60, 100))
        assert texts(in_reading_order([raw])) == ["first\nsecond\nthird"]

    def test_lines_in_order_are_left_alone(self) -> None:
        raw = block(line("first", 60, 100), line("second", 60, 112))
        assert in_reading_order([raw])[0] is raw

    def test_lines_set_another_way_are_left_alone(self) -> None:
        raw = block(line("lower", 60, 124), line("upper", 60, 100) | {"dir": (0.0, 1.0)})
        assert in_reading_order([raw])[0] is raw

    def test_a_line_above_in_another_column_is_not_upward(self) -> None:
        # MuPDF's own block of two columns, read column by column.
        raw = block(line("left two", 60, 112), line("right one", 300, 100))
        assert in_reading_order([raw])[0] is raw

    def test_a_column_drawn_upward_keeps_the_column_beside_it_apart(self) -> None:
        # Two columns in one block, the left one drawn bottom first: it is put top
        # first, and the right one still follows it whole.
        raw = block(
            line("left lower", 60, 112),
            line("left upper", 60, 100),
            line("right upper", 300, 100),
            line("right lower", 300, 112),
        )
        assert texts(in_reading_order([raw])) == [
            "left upper\nleft lower\nright upper\nright lower"
        ]


class TestBlocksUpward:
    def test_paragraphs_drawn_bottom_first_are_read_top_first(self) -> None:
        blocks = [block(line(f"paragraph {k}", 60, 100 + 40 * k)) for k in (3, 2, 1)]
        assert texts(in_reading_order(blocks)) == ["paragraph 1", "paragraph 2", "paragraph 3"]

    def test_one_block_drawn_last_leaves_the_page_as_it_is(self) -> None:
        blocks = [
            block(line("body one", 60, 140)),
            block(line("body two", 60, 180)),
            block(line("Title", 60, 100)),
        ]
        assert in_reading_order(blocks) == blocks

    def test_two_upward_pairs_among_many_leave_the_page_as_it_is(self) -> None:
        down = [block(line(f"line {k}", 60, 100 + 20 * k)) for k in range(12)]
        blocks = [down[1], down[0], *down[2:6], down[7], down[6], *down[8:]]
        assert in_reading_order(blocks) == blocks

    def test_columns_keep_their_order_while_each_is_put_top_first(self) -> None:
        blocks = [
            block(line("left lower", 60, 160)),
            block(line("left upper", 60, 100)),
            block(line("right lower", 300, 160)),
            block(line("right upper", 300, 100)),
        ]
        assert texts(in_reading_order(blocks)) == [
            "left upper",
            "left lower",
            "right upper",
            "right lower",
        ]

    def test_a_picture_takes_its_place_in_its_column(self) -> None:
        blocks = [
            block(line("below", 60, 300)),
            picture((60, 150, 200, 250)),
            block(line("above", 60, 100)),
        ]
        assert [b["type"] for b in in_reading_order(blocks)] == [0, 1, 0]
        assert texts(in_reading_order(blocks)) == ["above", "below"]

    def test_a_page_of_too_many_blocks_keeps_mupdfs_order(self) -> None:
        blocks = [block(line("x", 60, 2000 - 2 * k)) for k in range(1001)]
        assert in_reading_order(blocks) == blocks

    def test_boxes_without_width_share_no_column(self) -> None:
        blocks = [
            {"type": 0, "number": 0, "bbox": (60, 140, 60, 150), "lines": []},
            {"type": 0, "number": 1, "bbox": (60, 120, 60, 130), "lines": []},
            {"type": 0, "number": 2, "bbox": (60, 100, 60, 110), "lines": []},
        ]
        assert in_reading_order(blocks) == blocks


_PARAGRAPHS = [
    "The rowing club opens its boathouse at seven every weekday morning.",
    "Our warehouse in the harbour district handles four hundred pallets a week.",
    "The finance team closes the accounts on the fifth working day of the month.",
]


def _shuffled(tmp_path: Path) -> Path:
    doc = pymupdf.open()
    page = doc.new_page()
    words: list[tuple[float, float, str]] = []
    for k, sentence in enumerate(_PARAGRAPHS):
        x = 56.0
        for word in sentence.split():
            words.append((x, 80.0 + 40 * k, word))
            x += pymupdf.get_text_length(word + " ", fontname="helv", fontsize=11)
    random.Random(5).shuffle(words)
    for x, y, word in words:
        page.insert_text((x, y), word, fontsize=11)
    path = tmp_path / "shuffled.pdf"
    doc.save(path)
    return path


def _bottom_first(tmp_path: Path) -> Path:
    doc = pymupdf.open()
    page = doc.new_page()
    for k in reversed(range(len(_PARAGRAPHS))):
        page.insert_text((56, 80 + 40 * k), _PARAGRAPHS[k], fontsize=11)
    path = tmp_path / "bottom-first.pdf"
    doc.save(path)
    return path


class TestParser:
    @pytest.mark.parametrize("draw", [_shuffled, _bottom_first])
    @pytest.mark.parametrize("output_format", ["markdown", "text"])
    async def test_the_page_reads_in_order(
        self, tmp_path: Path, draw: Any, output_format: str
    ) -> None:
        parser = PyMuPDFParser(output_format=output_format)
        document = await parser.parse(draw(tmp_path))
        assert document.pages[0].content.split("\n\n") == _PARAGRAPHS


def _header_in_pieces(tmp_path: Path) -> Path:
    """A running header drawn right half first on every page, as design tools write it.

    The halves are as wide as each other and 5 pt apart, so the middle of the line
    they join into lies between them, in neither half's box.
    """
    doc = pymupdf.open()
    width = pymupdf.get_text_length("Rowing", fontname="helv", fontsize=10)
    for k in range(4):
        page = doc.new_page()
        page.insert_text((56 + width + 5, 40), "Results", fontsize=10)
        page.insert_text((56, 40), "Rowing", fontsize=10)
        page.insert_text((56, 120), f"Page {k + 1} lists {_PARAGRAPHS[k % 3]}", fontsize=11)
    path = tmp_path / "header-in-pieces.pdf"
    doc.save(path)
    return path


class TestRunningText:
    async def test_a_running_header_drawn_in_pieces_still_leaves_every_page(
        self, tmp_path: Path
    ) -> None:
        document = await PyMuPDFParser().parse(_header_in_pieces(tmp_path))
        pages = [page.content for page in document.pages]
        # The first page a running line is on keeps it, once.
        assert pages[0].startswith("Rowing Results\n\n")
        assert not [page for page in pages[1:] if "Rowing" in page or "Results" in page]
        assert all(_PARAGRAPHS[k % 3] in page for k, page in enumerate(pages))
