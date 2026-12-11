"""Text drawn twice over itself is read once; the same text elsewhere on the page stays.

Some tools fake bold, or a shadow, by drawing a line twice a fraction of a point
apart, and MuPDF reads each copy as a block of its own. Found by the parsing
benchmark (`evals/parsing`, case `overprinted`).
"""

from pathlib import Path

import pymupdf
import pytest

from app.services.rag._pymupdf_page import without_overprint
from app.services.rag.documents import PyMuPDFParser

pytestmark = pytest.mark.anyio

_PARAGRAPH = "The boathouse opens at seven every weekday morning."


def _pdf(tmp_path: Path, offsets: tuple[float, ...]) -> Path:
    doc = pymupdf.open()
    page = doc.new_page()
    for dx in offsets:
        page.insert_text((72 + dx, 100), _PARAGRAPH, fontsize=11)
    page.insert_text((72, 300), "Total", fontsize=11)
    page.insert_text((72, 500), "Total", fontsize=11)
    path = tmp_path / "overprinted.pdf"
    doc.save(path)
    doc.close()
    return path


@pytest.mark.parametrize("output_format", ["markdown", "text"])
async def test_a_block_drawn_again_over_itself_is_read_once(
    tmp_path: Path, output_format: str
) -> None:
    document = await PyMuPDFParser(output_format=output_format).parse(
        _pdf(tmp_path, (0.0, 0.3, 1.5))
    )
    text = document.pages[0].content

    assert text.count(_PARAGRAPH) == 1
    assert text.count("Total") == 2


async def test_a_copy_further_off_than_the_tolerance_is_its_own_text(tmp_path: Path) -> None:
    document = await PyMuPDFParser().parse(_pdf(tmp_path, (0.0, 40.0)))

    assert document.pages[0].content.count(_PARAGRAPH) == 2


async def test_a_whole_block_drawn_again_goes_and_a_picture_beside_it_stays(
    tmp_path: Path,
) -> None:
    doc = pymupdf.open()
    page = doc.new_page()
    for dx in (0.0, 0.3):
        page.insert_textbox(
            pymupdf.Rect(72 + dx, 72, 400 + dx, 200), f"{_PARAGRAPH}\n{_PARAGRAPH[:19]}"
        )
    picture = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 40), False)
    picture.clear_with(200)
    page.insert_image(pymupdf.Rect(72, 300, 272, 500), pixmap=picture)
    path = tmp_path / "shadowed.pdf"
    doc.save(path)
    doc.close()

    blocks = PyMuPDFParser()._page_blocks(pymupdf.open(path)[0], {0: "A picture."})

    assert [block.text for block in blocks if block.type == 0] == [
        f"{_PARAGRAPH}\n{_PARAGRAPH[:19]}\n"
    ]
    assert [block.type for block in blocks].count(1) == 1


def test_a_block_that_is_only_a_copy_goes_whole() -> None:
    def block(number: int, x: float, text: str) -> dict[str, object]:
        line = {
            "bbox": (x, 100.0, x + 200.0, 112.0),
            "spans": [{"chars": [{"c": c} for c in text]}],
        }
        return {"type": 0, "number": number, "bbox": line["bbox"], "lines": [line]}

    image = {"type": 1, "number": 2, "bbox": (0.0, 0.0, 10.0, 10.0)}
    blocks = [block(0, 72.0, "Total due"), block(1, 72.4, "Total due"), image]

    assert [b["number"] for b in without_overprint(blocks)] == [0, 2]


def _line_block(number: int, x: float, y: float, text: str) -> dict[str, object]:
    line = {
        "bbox": (x, y, x + 200.0, y + 12.0),
        "spans": [{"chars": [{"c": c} for c in text]}],
    }
    return {"type": 0, "number": number, "bbox": line["bbox"], "lines": [line]}


def test_a_copy_across_a_cell_edge_is_still_a_copy() -> None:
    # 1.9 and 3.8 fall in cells 0 and 1 of 2 pt; 1.9 apart is within `_OVERPRINT`.
    blocks = [_line_block(0, 1.9, 100.0, "Total due"), _line_block(1, 3.8, 101.9, "Total due")]

    assert [b["number"] for b in without_overprint(blocks)] == [0]


def test_a_copy_just_past_the_reach_is_kept() -> None:
    blocks = [_line_block(0, 72.0, 100.0, "Total due"), _line_block(1, 74.1, 100.0, "Total due")]

    assert [b["number"] for b in without_overprint(blocks)] == [0, 1]


def test_one_word_repeated_across_the_page_is_kept_everywhere() -> None:
    # A copy is looked for in the cells around a line, never among every line with
    # its text: ten thousand repeats cost ten thousand lookups.
    blocks = [_line_block(k, 20.0 * (k % 25), 3.0 * (k // 25), "x") for k in range(10_000)]

    assert len(without_overprint(blocks)) == 10_000
