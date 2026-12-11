"""LiteParse reads a turned page as it is shown, and writes no underline.

LiteParse reads a page as stored: one with `/Rotate 180` came out with its lines
in reverse, one turned a quarter with its words in columns. The parser tells it
each page's turn. It also wrote text over a table's ruling as `<u>`, which the
parser removes, as PyMuPDF writes no underline either.
"""

import time
from pathlib import Path

import pymupdf
import pytest

from app.services.rag import documents
from app.services.rag.documents import LiteParseParser, turned_pages, without_underline

pytestmark = pytest.mark.anyio

_LINES = [
    "The rowing club opens its boathouse at seven every weekday morning.",
    "The new pontoon was delivered in March and installed by volunteers.",
    "The quarterly report compares spending against the January budget.",
]


def _turned(tmp_path: Path, rotations: list[int]) -> Path:
    doc = pymupdf.open()
    for rotation in rotations:
        page = doc.new_page()
        for k, text in enumerate(_LINES):
            page.insert_text((56, 80 + 16 * k), text, fontsize=11)
        page.set_rotation(rotation)
    path = tmp_path / "turned.pdf"
    doc.save(path)
    return path


class TestTurnedPages:
    def test_each_turned_page_is_named_from_one_with_its_turn(self, tmp_path: Path) -> None:
        assert turned_pages(_turned(tmp_path, [0, 90, 180, 270]), 1000) == [
            (2, 90),
            (3, 180),
            (4, 270),
        ]

    def test_only_the_pages_liteparse_reads_are_looked_at(self, tmp_path: Path) -> None:
        assert turned_pages(_turned(tmp_path, [90, 90, 90]), 2) == [(1, 90), (2, 90)]

    async def test_the_scan_spends_the_parses_deadline(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def slow(path: Path, max_pages: int) -> list[tuple[int, int]]:
            time.sleep(0.5)
            return []

        monkeypatch.setattr(documents, "turned_pages", slow)
        parser = LiteParseParser(enable_ocr=False, timeout_seconds=0.05)

        with pytest.raises(RuntimeError, match="timed out"):
            await parser.parse(_turned(tmp_path, [90]))

    def test_a_pdf_shown_as_stored_has_none(self, tmp_path: Path) -> None:
        assert turned_pages(_turned(tmp_path, [0, 0]), 1000) == []

    def test_an_image_has_none(self, tmp_path: Path) -> None:
        path = tmp_path / "scan.png"
        pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 8, 8), False).save(path)
        assert turned_pages(path, 1000) == []

    def test_a_locked_pdf_has_none(self, tmp_path: Path) -> None:
        doc = pymupdf.open(_turned(tmp_path, [90]))
        locked = tmp_path / "locked.pdf"
        doc.save(locked, encryption=pymupdf.mupdf.PDF_ENCRYPT_AES_256, user_pw="u", owner_pw="o")
        assert turned_pages(locked, 1000) == []

    def test_a_file_that_is_no_document_has_none(self, tmp_path: Path) -> None:
        path = tmp_path / "broken.pdf"
        path.write_bytes(b"\x00\x01 not a document")
        assert turned_pages(path, 1000) == []


class TestReading:
    @pytest.mark.parametrize("rotation", [90, 180, 270])
    async def test_a_turned_page_reads_top_to_bottom(self, tmp_path: Path, rotation: int) -> None:
        parser = LiteParseParser(enable_ocr=False, output_format="text")
        document = await parser.parse(_turned(tmp_path, [rotation]))
        assert " ".join(document.pages[0].content.split()) == " ".join(_LINES)


class TestUnderline:
    def test_the_tags_go_and_their_text_stays(self) -> None:
        assert without_underline("| <u>Region</u> | <u>Boats</u> |") == "| Region | Boats |"

    def test_a_tag_left_open_on_its_line_stays(self) -> None:
        assert without_underline("<u>starts here\nends here</u>") == "<u>starts here\nends here</u>"

    async def test_a_cell_rule_as_wide_as_its_text_writes_no_underline(
        self, tmp_path: Path
    ) -> None:
        # A narrow cell's bottom border is as wide as its text: LiteParse read it as
        # an underline and wrote `<u>Region</u>`.
        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_text((56, 80), "Boats by region", fontsize=11)
        for x, cell in ((56, "Region"), (140, "Boats")):
            page.insert_text((x, 100), cell, fontsize=10)
            width = pymupdf.get_text_length(cell, fontname="helv", fontsize=10)
            page.draw_line((x, 102), (x + width, 102), width=0.8)
        page.insert_text((56, 120), "North", fontsize=10)
        path = tmp_path / "ruled.pdf"
        doc.save(path)
        content = (await LiteParseParser(enable_ocr=False).parse(path)).pages[0].content
        assert "<u>" not in content
        assert "Region" in content
