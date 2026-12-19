"""PyMuPDF drops running headers and footers after their first page, unless told not to.

The rule itself is tested in `test_running_text.py`; these pin PyMuPDF's side of it.
"""

from pathlib import Path

import pymupdf
import pytest

from app.services.rag.config import PdfParser, RAGSettings
from app.services.rag.documents import PdfParserFactory, PyMuPDFParser

pytestmark = pytest.mark.anyio


def _manual(tmp_path: Path, pages: int = 3) -> Path:
    """A body paragraph per page and a footer naming the page."""
    path = tmp_path / "manual.pdf"
    with pymupdf.open() as doc:
        for index in range(pages):
            page = doc.new_page()
            page.insert_text((72, 300), f"Section {index + 1} body.")
            page.insert_text((72, 800), f"Application Note 5218D - page {index + 1}")
        doc.save(path)
    return path


async def test_a_footer_carrying_the_page_number_is_kept_on_its_first_page_only(
    tmp_path: Path,
) -> None:
    document = await PyMuPDFParser().parse(_manual(tmp_path))

    assert [page.content for page in document.pages] == [
        "Section 1 body.\n\nApplication Note 5218D - page 1",
        "Section 2 body.",
        "Section 3 body.",
    ]


async def test_switched_off_every_line_stays(tmp_path: Path) -> None:
    document = await PyMuPDFParser(remove_headers_footers=False).parse(_manual(tmp_path))

    assert document.pages[0].content == "Section 1 body.\n\nApplication Note 5218D - page 1"


@pytest.mark.parametrize("output_format", ["markdown", "text"])
async def test_a_page_number_alone_in_the_body_is_not_the_footer(
    tmp_path: Path, output_format: str
) -> None:
    """Margin text alone is matched: a body block equal to the footer's shape stays."""
    path = tmp_path / "numbers.pdf"
    with pymupdf.open() as doc:
        for index in range(3):
            page = doc.new_page()
            page.insert_text((72, 300), f"{index + 7}")
            page.insert_text((290, 820), f"{index + 1}")
        doc.save(path)

    document = await PyMuPDFParser(output_format=output_format).parse(path)

    assert [page.content for page in document.pages] == ["7", "8", "9"]


async def test_two_pages_have_no_running_text(tmp_path: Path) -> None:
    document = await PyMuPDFParser().parse(_manual(tmp_path, pages=2))

    assert "Application Note 5218D - page 1" in document.pages[0].content


def test_the_factory_hands_the_setting_to_the_parser() -> None:
    def built(settings: RAGSettings | None) -> PyMuPDFParser:
        parser = PdfParserFactory.create("pymupdf", settings)
        assert isinstance(parser, PyMuPDFParser)
        return parser

    off = RAGSettings(pdf_parser=PdfParser(pymupdf_remove_headers_footers=False))

    assert built(off).remove_headers_footers is False
    assert built(RAGSettings()).remove_headers_footers is True
    assert built(None).remove_headers_footers is True


async def test_a_section_line_under_a_changing_heading_stays_and_the_footer_goes(
    tmp_path: Path,
) -> None:
    """The conference programme from #3751: "Hall B" repeats, but below each page's own day."""
    path = tmp_path / "programme.pdf"
    days = ["Monday", "Tuesday", "Wednesday"]
    with pymupdf.open() as doc:
        for index, day in enumerate(days):
            page = doc.new_page()
            page.insert_text((72, 50), f"Day {index + 1} - {day}, {13 + index} May")
            page.insert_text((72, 80), "Hall B, doors open 08:30")
            page.insert_text((72, 300), f"Talk {index + 1}")
            page.insert_text((72, 800), f"Spring Forum 2026 - page {index + 1}")
        doc.save(path)

    document = await PyMuPDFParser().parse(path)

    assert document.pages[1].content == (
        "Day 2 - Tuesday, 14 May\n\nHall B, doors open 08:30\n\nTalk 2"
    )


async def test_a_running_header_above_the_body_is_kept_once(tmp_path: Path) -> None:
    path = tmp_path / "header.pdf"
    with pymupdf.open() as doc:
        for index in range(3):
            page = doc.new_page()
            page.insert_text((72, 50), "Annual report")
            page.insert_text((72, 300), f"Chapter {index + 1} text.")
        doc.save(path)

    document = await PyMuPDFParser().parse(path)

    assert [page.content for page in document.pages] == [
        "Annual report\n\nChapter 1 text.",
        "Chapter 2 text.",
        "Chapter 3 text.",
    ]
