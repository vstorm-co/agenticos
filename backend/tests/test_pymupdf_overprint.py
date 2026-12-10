"""Text drawn twice over itself is read once; the same text elsewhere on the page stays.

Some tools fake bold, or a shadow, by drawing a line twice a fraction of a point
apart, and MuPDF reads each copy as a block of its own. Found by the parsing
benchmark (`evals/parsing`, case `overprinted`).
"""

from pathlib import Path

import pymupdf
import pytest

from app.services.rag.documents import PyMuPDFParser, _without_overprint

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

    assert [b["number"] for b in _without_overprint(blocks)] == [0, 2]
