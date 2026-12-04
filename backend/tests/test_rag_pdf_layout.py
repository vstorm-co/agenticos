"""Regression cases for PDF content before it reaches the embedding model."""

import random
from pathlib import Path

import pymupdf
import pytest

from app.services.rag.config import PdfParser, RAGSettings
from app.services.rag.documents import BaseDocumentParser, DocumentProcessor
from app.services.rag.embeddings import _chunk_texts
from app.services.rag.models import Document, DocumentMetadata, DocumentPage
from app.workflows.nodes._documents import pdf_text
from tests.test_pymupdf_images import RecordingDescriber

pytestmark = pytest.mark.anyio


async def test_ruled_table_stays_in_reading_order_without_duplicate_cells(tmp_path: Path) -> None:
    path = tmp_path / "fixtures.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((60, 60), "Upcoming matches")
        page.insert_text((60, 250), "Tickets at the gate")
        for y in (90, 120, 150, 180):
            page.draw_line((60, y), (420, y))
        for x in (60, 180, 300, 420):
            page.draw_line((x, 90), (x, 180))
        for y, row in zip(
            (110, 140, 170),
            (
                ("Date", "Opponent", "Ground"),
                ("20 Apr", "Hill Rovers", "Stadium"),
                ("27 Apr", "Forest", "Park"),
            ),
            strict=True,
        ):
            for x, cell in zip((65, 185, 305), row, strict=True):
                page.insert_text((x, y), cell)
        pdf.save(path)

    document = await DocumentProcessor(RAGSettings()).process_file(path)

    content = document.pages[0].content
    assert "|20 Apr|Hill Rovers|Stadium|" in content
    assert content.count("Hill Rovers") == 1
    assert (
        content.index("Upcoming matches")
        < content.index("Hill Rovers")
        < content.index("Tickets at the gate")
    )


async def test_only_placed_images_are_indexed_or_counted_as_scans(tmp_path: Path) -> None:
    path = tmp_path / "visitor-guide.pdf"
    pixels = random.Random(42).randbytes(48 * 48 * 3)
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, 48, 48, pixels, False)
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_image(pymupdf.Rect(72, 72, 120, 120), stream=pixmap.tobytes("png"))
        resource_ref = pdf.xref_get_key(page.xref, "Resources")[1]
        blank = pdf.new_page()
        pdf.xref_set_key(blank.xref, "Resources", resource_ref)
        pdf.save(path)

    describer = RecordingDescriber("The first shuttle leaves at 07:15.")
    document = await DocumentProcessor(RAGSettings(), describer).process_file(path)

    assert [len(page.images) for page in document.pages] == [1, 0]
    assert "07:15" in document.pages[0].content
    assert document.pages[1].content == ""
    assert len(describer.calls) == 1
    assert pdf_text(path.read_bytes()).scanned_pages == (1,)


async def test_numbered_footers_disappear_without_removing_session_text(tmp_path: Path) -> None:
    path = tmp_path / "programme.pdf"
    with pymupdf.open() as pdf:
        for index in range(1, 5):
            page = pdf.new_page()
            page.insert_text((60, 28), f"Day {index} - {12 + index} May", fontname="hebo")
            page.insert_text((60, 54), "Hall B, doors open 08:30")
            page.insert_text((60, 220), f"Morning session {index}")
            page.insert_text((60, 810), f"Spring Forum 2026 - page {index}", fontsize=9)
        pdf.save(path)

    document = await DocumentProcessor(RAGSettings()).process_file(path)

    for index, page in enumerate(document.pages, 1):
        assert f"Day {index}" in page.content
        assert "Hall B, doors open 08:30" in page.content
        assert "Spring Forum" not in page.content


@pytest.mark.parametrize("method", ["pymupdf", "liteparse"])
@pytest.mark.parametrize("describe", [False, True])
async def test_image_description_is_in_place_and_placeholders_are_never_indexed(
    tmp_path: Path, method: str, describe: bool
) -> None:
    path = tmp_path / "timetable.pdf"
    pixels = random.Random(42).randbytes(64 * 64 * 3)
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, 64, 64, pixels, False)
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((60, 80), "The shuttle leaves from the main square")
        box = pymupdf.Rect(60, 120, 200, 200)
        page.insert_image(box, stream=pixmap.tobytes("png"))
        page.insert_link(
            {"kind": pymupdf.LINK_URI, "from": box, "uri": "https://example.test/timetable"}
        )
        page.insert_text((60, 250), "Tickets at the gate")
        pdf.save(path)

    settings = RAGSettings(chunking_strategy="markdown", pdf_parser=PdfParser(method=method))
    describer = RecordingDescriber("The first shuttle leaves at 07:15.") if describe else None
    document = await DocumentProcessor(settings, describer).process_file(path)

    content = document.pages[0].content
    assert "![](img_" not in content
    assert all("![](img_" not in chunk.chunk_content for chunk in document.chunked_pages or [])
    if describer is None:
        assert "07:15" not in content
    else:
        assert content.index("main square") < content.index("07:15") < content.index("Tickets")
        assert len(describer.calls) == 1
        image = pymupdf.Pixmap(describer.calls[0][0])
        assert (image.width, image.height) == (64, 64)
        assert "https://example.test/timetable" in content
        assert any("07:15" in chunk.chunk_content for chunk in document.chunked_pages or [])


class _HandbookParser(BaseDocumentParser):
    async def parse(self, filepath: Path) -> Document:
        return Document(
            metadata=DocumentMetadata(filename=filepath.name, filesize=1, filetype="pdf"),
            pages=[
                DocumentPage(page_num=1, content="# Table of contents\nCheck-out ... 2"),
                DocumentPage(page_num=2, content="# Your stay\n## Check-out\nAsk the front desk."),
                DocumentPage(page_num=3, content="Check-out until 11:00."),
                DocumentPage(page_num=4, content="# Revision history\nUpdated the phone number."),
            ],
        )


async def test_context_crosses_page_breaks_and_keeps_citations_verbatim(tmp_path: Path) -> None:
    path = tmp_path / "Hotel North.pdf"
    processor = DocumentProcessor(
        RAGSettings(
            chunking_strategy="markdown", embed_document_context=True, skip_reference_matter=True
        )
    )
    processor.pdf_parser = _HandbookParser()

    document = await processor.process_file(path)

    assert [page.page_num for page in document.pages] == [2, 3]
    assert document.metadata.deduplicate_text
    assert document.chunked_pages is not None
    assert document.chunked_pages[-1].chunk_content == "Check-out until 11:00."
    assert _chunk_texts(document)[-1] == (
        "Hotel North.pdf > Your stay > Check-out\n\nCheck-out until 11:00."
    )


async def test_furniture_and_context_are_opt_in_where_configured(tmp_path: Path) -> None:
    processor = DocumentProcessor(RAGSettings())
    processor.pdf_parser = _HandbookParser()

    document = await processor.process_file(tmp_path / "Hotel North.pdf")

    assert [page.page_num for page in document.pages] == [1, 2, 3, 4]
    assert not document.metadata.deduplicate_text
    assert _chunk_texts(document)[2] == "Check-out until 11:00."


async def test_liteparse_keeps_two_ruled_tables_and_multiline_code_cells(tmp_path: Path) -> None:
    path = tmp_path / "steps.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((60, 65), "Schedule for this week")
        for left, second_action in ((60, "Ship release"), (320, "Check build")):
            for y in (90, 120, 165, 200):
                page.draw_line((left, y), (left + 200, y))
            for x in (left, left + 50, left + 200):
                page.draw_line((x, 90), (x, 200))
            for y, row in (
                (110, ("Step", "Action")),
                (137, ("1", "SELECT name")),
                (188, ("2", second_action)),
            ):
                for x, val in zip((left + 5, left + 55), row, strict=True):
                    page.insert_text(
                        (x, y), val, fontname="cour" if val.startswith("SELECT") else "helv"
                    )
            page.insert_text((left + 55, 149), "FROM members", fontname="cour")
        pdf.save(path)

    settings = RAGSettings(pdf_parser=PdfParser(method="liteparse"))
    document = await DocumentProcessor(settings).process_file(path)

    content = document.pages[0].content
    assert content.count("|Step|Action|") == 2
    assert content.count("`SELECT name`<br>`FROM members`") == 2
    assert "|2|Ship release|" in content
    assert "|2|Check build|" in content


async def test_floor_plan_is_described_and_labels_are_kept(tmp_path: Path) -> None:
    path = tmp_path / "floor-plan.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.draw_rect(pymupdf.Rect(60, 60, 300, 240))
        page.draw_line((260, 100), (160, 190))
        page.insert_text((70, 90), "Room 205")
        page.insert_text((170, 212), "Fire exit")
        pdf.save(path)

    describer = RecordingDescriber("The fire exit is below Room 205.")
    document = await DocumentProcessor(RAGSettings(), describer).process_file(path)

    assert "The fire exit is below Room 205." in document.pages[0].content
    assert "Fire exit" in document.pages[0].content
    assert len(describer.calls) == 1


async def test_pdf_annotations_and_red_warning_remain_in_chunk_text(tmp_path: Path) -> None:
    path = tmp_path / "menu.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((60, 80), "Contains peanuts", color=(1, 0, 0))
        page.insert_text((60, 120), "See the menu", color=(0, 0, 1))
        page.insert_link(
            {
                "kind": pymupdf.LINK_URI,
                "from": page.search_for("See the menu")[0],
                "uri": "https://example.test/menu",
            }
        )
        page.insert_text((60, 158), "Refrigerate after opening")
        page.add_highlight_annot(page.search_for("Refrigerate after opening"))
        pdf.save(path)

    document = await DocumentProcessor(RAGSettings()).process_file(path)

    content = document.pages[0].content
    assert "**Warning:** Contains peanuts" in content
    assert "[See the menu](<https://example.test/menu>)" in content
    assert "**Refrigerate after opening**" in content


async def test_liteparse_splits_borderless_tables_with_distinct_titles(tmp_path: Path) -> None:
    path = tmp_path / "matches.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        schedule = (
            (65, "Home games", ["Hill Rovers", "Forest", "Spartans", "City"]),
            (330, "Away games", ["Wanderers", "Park", "United", "Albion"]),
        )
        for left, title, teams in schedule:
            page.insert_text((left, 65), title, fontsize=15, fontname="hebo")
            page.insert_text((left, 105), "Date")
            page.insert_text((left + 90, 105), "Opponent")
            for index, team in enumerate(teams):
                page.insert_text((left, 125 + 20 * index), f"{20 + index} Apr")
                page.insert_text((left + 90, 125 + 20 * index), team)
        pdf.save(path)

    settings = RAGSettings(pdf_parser=PdfParser(method="liteparse"))
    document = await DocumentProcessor(settings).process_file(path)

    text = document.pages[0].content
    assert "**Home games**\n\n|Date|Opponent|" in text
    assert "**Away games**\n\n|Date|Opponent|" in text
    assert text.index("Hill Rovers") < text.index("Away games") < text.index("Wanderers")


async def test_symbol_font_private_codes_are_mapped_before_chunking(tmp_path: Path) -> None:
    path = tmp_path / "units.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((60, 100), "ma", fontname="symb")
        font = page.get_fonts()[0][0]
        cmap = pdf.get_new_xref()
        pdf.update_object(cmap, "<<>>")
        pdf.update_stream(
            cmap,
            b"begincmap\n1 begincodespacerange\n<00> <ff>\nendcodespacerange\n"
            b"2 beginbfchar\n<6d> <f06d>\n<61> <f061>\nendbfchar\nendcmap\n",
        )
        pdf.xref_set_key(font, "ToUnicode", f"{cmap} 0 R")
        pdf.save(path)

    document = await DocumentProcessor(RAGSettings(chunking_strategy="markdown")).process_file(path)

    assert document.pages[0].content == "µα"
    assert _chunk_texts(document) == ["µα"]


async def test_numbered_footnote_stays_with_its_superscript_reference(tmp_path: Path) -> None:
    path = tmp_path / "tickets.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((60, 65), "Tickets valid until 17:00")
        page.insert_text((179, 61), "1", fontsize=6)
        page.insert_text((60, 350), "Bring your ticket to the main gate.")
        page.insert_text((60, 770), "1. Applies Monday to Friday.", fontsize=8)
        pdf.save(path)

    document = await DocumentProcessor(RAGSettings(chunk_size=80, chunk_overlap=0)).process_file(
        path
    )

    texts = _chunk_texts(document)
    assert any("Tickets valid" in text and "Applies Monday to Friday." in text for text in texts)
    assert document.pages[0].content.count("Applies Monday to Friday.") == 1


async def test_pdf_bullets_are_joined_and_nested_by_indentation(tmp_path: Path) -> None:
    path = tmp_path / "packing.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        for x, y, marker, item in ((60, 90, "•", "Clothing"), (85, 130, "o", "Rain jacket")):
            page.insert_text((x, y), marker, fontname="cour" if marker == "o" else "helv")
            page.insert_text((x + 25, y), item)
        pdf.save(path)

    document = await DocumentProcessor(RAGSettings(chunking_strategy="markdown")).process_file(path)

    assert document.pages[0].content == "- Clothing\n    - Rain jacket"
    assert _chunk_texts(document) == ["- Clothing\n    - Rain jacket"]
