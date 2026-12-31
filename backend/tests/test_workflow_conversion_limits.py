"""File conversion limits reject expansion before a full output is materialized."""

from unittest.mock import MagicMock

import pytest

from app.workflows.nodes import _documents, _files


def test_csv_column_discovery_stops_a_sparse_quadratic_expansion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(_files, "MAX_CSV_CELLS", 100)
    with pytest.raises(_files.ParseError, match="columns or cells"):
        _files.csv_text([{f"column_{i}": i} for i in range(11)])


def test_csv_byte_limit_counts_encoded_unicode_and_keeps_the_exact_boundary() -> None:
    assert _files.csv_text([{"é": "é"}], max_bytes=6) == "é\né\n"
    with pytest.raises(_files.ParseError, match="byte limit"):
        _files.csv_text([{"é": "é"}], max_bytes=5)


def test_csv_refuses_excess_rows_before_reading_them(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_files, "MAX_CSV_ROWS", 1)
    with pytest.raises(_files.ParseError, match="rows"):
        _files.csv_text([{"x": 1}, {"x": 2}])


def test_pdf_page_limit_is_checked_before_text_is_extracted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = MagicMock(page_count=_documents.MAX_PDF_PAGES + 1)
    monkeypatch.setattr(_documents, "_open_pdf", lambda _: document)
    with pytest.raises(_documents.DocumentTooLarge, match="pages"):
        _documents.pdf_text(b"document", max_chars=10)
    document.__getitem__.assert_not_called()
    document.close.assert_called_once()


@pytest.mark.security
def test_pdf_stops_reading_pages_as_soon_as_the_character_budget_is_spent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = MagicMock(page_count=3)
    document.__getitem__.return_value.get_text.return_value = "12345"
    monkeypatch.setattr(_documents, "_open_pdf", lambda _: document)
    with pytest.raises(_documents.DocumentTextTooLong):
        _documents.pdf_text(b"document", max_chars=4)
    document.__getitem__.assert_called_once_with(0)
    document.close.assert_called_once()


def test_csv_reader_refuses_excess_columns_before_materializing_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(_files, "MAX_CSV_COLUMNS", 2)
    with pytest.raises(_files.ParseError, match="columns"):
        _files.csv_rows("a,b,c\n1,2,3\n")


def test_csv_reader_refuses_excess_cells_before_materializing_the_next_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(_files, "MAX_CSV_CELLS", 3)
    with pytest.raises(_files.ParseError, match="rows or cells"):
        _files.csv_rows("a,b\n1,2\n3,4\n")


def test_csv_reader_refuses_a_quote_left_open_to_the_end() -> None:
    with pytest.raises(_files.ParseError):
        _files.csv_rows('name\n"Ada\nBob\n')
    with pytest.raises(_files.ParseError):
        _files.csv_rows('name\n"x"y\n')
    assert _files.csv_rows('name\n"Ada\nBob"\nCy\n') == ({"name": "Ada\nBob"}, {"name": "Cy"})


def test_csv_to_json_refuses_output_expansion_before_a_file_is_stored() -> None:
    from app.workflows.nodes.convert_csv_to_json._handler import _convert

    with pytest.raises(_files.ParseError, match="byte limit"):
        _convert(b"long-column-name\n1\n2\n", 20)


def test_large_file_sniffing_never_parses_the_complete_json(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.workflows import files

    monkeypatch.setattr(files.json, "loads", lambda _: pytest.fail("parsed the large file"))
    assert files.sniff(b"[0," + b"0," * 10_000 + b"0]") == "application/json"
    assert files.sniff(b"a" * 10_000) == "text/plain"
    assert (
        files.sniff(b"a" * (files._SNIFF_BYTES - 1) + "é".encode() + b"a" * 1_000) == "text/plain"
    )


def test_url_filenames_cannot_carry_a_nul_to_the_database() -> None:
    from app.workflows.nodes.http_download._handler import _filename_from

    assert _filename_from("https://example.com/report%00.txt") == "report.txt"
    assert _filename_from("https://example.com/%00") is None


@pytest.mark.security
def test_pdf_image_sizes_reject_an_excessive_page_tree_before_enumeration(monkeypatch):
    document = MagicMock(page_count=_documents.MAX_PDF_PAGES + 1)
    monkeypatch.setattr(_documents, "_open_pdf", lambda _: document)
    with pytest.raises(_documents.DocumentTooLarge, match="pages"):
        _documents.pdf_page_sizes(b"compact huge page tree")
    document.__getitem__.assert_not_called()
    document.close.assert_called_once()


@pytest.mark.anyio
@pytest.mark.security
async def test_pdf_image_conversion_maps_the_page_limit_to_a_controlled_refusal(monkeypatch):
    from unittest.mock import AsyncMock
    from uuid import uuid4

    from app.workflows import files
    from app.workflows.contracts.io import FileRef
    from app.workflows.contracts.results import Failed
    from app.workflows.nodes.convert_csv_to_json._handler import ConvertFileInput
    from app.workflows.nodes.convert_pdf_to_png import _handler

    monkeypatch.setattr(
        files,
        "load",
        AsyncMock(
            return_value=files.StoredFile(
                data=b"pdf", content_type="application/pdf", filename="many.pdf"
            )
        ),
    )
    saved = AsyncMock()
    monkeypatch.setattr(files, "save", saved)

    def too_many_pages(_data: bytes) -> tuple[tuple[float, float], ...]:
        raise _documents.DocumentTooLarge()

    monkeypatch.setattr(_documents, "pdf_page_sizes", too_many_pages)

    result = await _handler.handle(
        _handler.ConvertPdfToPngConfig(),
        ConvertFileInput(
            file=FileRef(file_id=uuid4(), content_type="application/pdf", byte_size=3)
        ),
    )
    assert isinstance(result, Failed) and result.error.code == "DOCUMENT_TOO_LARGE"
    saved.assert_not_called()


@pytest.mark.anyio
@pytest.mark.security
async def test_text_extraction_reports_a_pdf_character_limit_without_losing_its_reason(monkeypatch):
    from unittest.mock import AsyncMock
    from uuid import uuid4

    from app.workflows import files
    from app.workflows.contracts.io import FileRef
    from app.workflows.contracts.results import Failed
    from app.workflows.nodes.text_extract import _handler

    monkeypatch.setattr(
        files,
        "load",
        AsyncMock(
            return_value=files.StoredFile(
                data=b"pdf", content_type="application/pdf", filename="long.pdf"
            )
        ),
    )

    def too_long(_data, _source, _max_chars):
        raise _documents.DocumentTextTooLong()

    monkeypatch.setattr(_handler, "_extract", too_long)
    result = await _handler.handle(
        _handler.TextExtractConfig(max_chars=10),
        _handler.TextExtractInput(
            file=FileRef(file_id=uuid4(), content_type="application/pdf", byte_size=3)
        ),
    )
    assert isinstance(result, Failed) and result.error.code == "TEXT_TOO_LONG"
    assert result.error.details["max_chars"] == 10


def test_a_csv_field_larger_than_pythons_default_parser_ceiling_is_supported():
    import json

    from app.workflows.nodes.convert_csv_to_json._handler import _convert

    value = "x" * 150_000
    data, count = _convert(("field\n" + value + "\n").encode(), 200_000)
    assert count == 1 and json.loads(data) == [{"field": value}]


def test_csv_parser_errors_are_typed_refusals(monkeypatch):
    def broken(*_args, **_kwargs):
        raise _files.csv.Error("parser refused")

    monkeypatch.setattr(_files.csv, "reader", broken)
    with pytest.raises(_files.ParseError, match="parser could not"):
        _files.csv_rows("field\nvalue\n")


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        (None, None),
        (".txt", ".txt"),
        ("stem." + "x" * 40, "stem." + "x" * 40),
        ("path/name\x00.txt", "name.txt"),
        ("\x00", "file"),
        ("a" * 255 + ".json", "a" * 250 + ".json"),
        ("a" * 260, "a" * 255),
        ("name\ud800.txt", "name?.txt"),
    ],
)
def test_every_workflow_file_name_fits_the_database(name, expected):
    from app.workflows.files import normalized_filename

    assert normalized_filename(name) == expected


def _word_package(xml: bytes) -> bytes:
    import io
    import zipfile

    result = io.BytesIO()
    with zipfile.ZipFile(result, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            "</Types>",
        )
        archive.writestr(
            "_rels/.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
            "</Relationships>",
        )
        archive.writestr("word/document.xml", xml)
    return result.getvalue()


def _word_body(body: str) -> bytes:
    return (
        f'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>{body}</w:body></w:document>'
    ).encode()


@pytest.mark.security
def test_docx_character_budget_stops_streaming_before_the_rest_of_the_xml(monkeypatch):
    import zipfile

    reads: list[int] = []
    original = zipfile.ZipExtFile.read

    def read(member: zipfile.ZipExtFile, size: int = -1) -> bytes:
        if member.name == "word/document.xml" and size == 64 * 1024:
            reads.append(size)
        return original(member, size)

    data = _word_package(_word_body("<w:p><w:r><w:t>" + "x" * 300_000 + "</w:t></w:r></w:p>"))
    monkeypatch.setattr(zipfile.ZipExtFile, "read", read)
    with pytest.raises(_documents.DocumentTextTooLong):
        _documents.docx_text(data, max_chars=10)
    assert reads == [64 * 1024]


def test_streamed_word_text_preserves_paragraphs_links_and_run_controls():
    data = _word_package(
        _word_body("""
      <w:p><w:r><w:t>A</w:t><w:tab/><w:ptab/><w:noBreakHyphen/><w:br/><w:cr/><w:br w:type="page"/><w:br w:type="column"/><w:rPr/></w:r><w:hyperlink><w:r><w:t>😀</w:t></w:r></w:hyperlink></w:p>
      <w:tbl><w:tr><w:tc><w:p><w:r><w:t>a table</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
      <w:p/><w:p><w:r><w:t>Z</w:t></w:r></w:p>
    """)
    )
    expected = "A\t\t-\n\n😀\n\n| a table |\n|---|\n\n\nZ"
    assert _documents.docx_text(data, max_chars=len(expected)) == expected
    with pytest.raises(_documents.DocumentTextTooLong):
        _documents.docx_text(data, max_chars=len(expected) - 1)
    assert _documents.docx_text(_word_package(_word_body(""))) == ""


@pytest.mark.security
@pytest.mark.parametrize(
    "xml",
    [
        b"<wrong/>",
        b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"/>',
        b"<unfinished",
        b'<!DOCTYPE doc [<!ENTITY x "expanded">]><doc>&x;</doc>',
    ],
)
def test_streamed_word_xml_rejects_malformed_documents_and_dtds(xml):
    with pytest.raises(_documents.DocumentCorrupt):
        _documents.docx_text(_word_package(xml))


@pytest.mark.security
def test_streamed_word_xml_bounds_nesting_even_without_text():
    data = _word_package(_word_body("<x>" * 128 + "</x>" * 128))
    with pytest.raises(_documents.DocumentTooLarge):
        _documents.docx_text(data)


@pytest.mark.parametrize("fault", ["macros", "missing part"])
def test_a_word_package_that_only_streams_still_gives_its_paragraphs(fault: str):
    import io
    import zipfile

    data = _word_package(_word_body("<w:p><w:r><w:t>hello</w:t></w:r></w:p>"))
    faulty = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as source, zipfile.ZipFile(faulty, "w") as target:
        for name in source.namelist():
            content = source.read(name)
            if fault == "macros":
                content = content.replace(
                    b"application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml",
                    b"application/vnd.ms-word.document.macroEnabled.main+xml",
                )
            target.writestr(name, content)
        if fault == "missing part":
            target.writestr(
                "word/_rels/document.xml.rels",
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../NULL"/>'
                "</Relationships>",
            )

    assert _documents.docx_text(faulty.getvalue()) == "hello"


def test_a_word_document_is_refused_by_its_whole_text_and_by_its_cells(monkeypatch):
    table = "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>abcdef</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
    data = _word_package(_word_body(table))
    with pytest.raises(_documents.DocumentTextTooLong):
        _documents.docx_text(data, max_chars=5)
    monkeypatch.setattr(_documents, "MAX_DOCX_CELLS", 1)
    with pytest.raises(_documents.DocumentTooLarge, match="more than 1 table cells"):
        _documents.docx_text(data)


@pytest.mark.security
@pytest.mark.parametrize(
    "row", ["<w:tr><w:tc><w:p/></w:tc><w:tc><w:p/></w:tc></w:tr>", "<w:tr/>" * 2]
)
def test_table_cells_are_counted_before_a_tree_is_built(monkeypatch, row: str):
    """Blank cells compress to nothing and have no text, so only their number can stop them."""
    monkeypatch.setattr(_documents, "MAX_DOCX_CELLS", 1)
    monkeypatch.setattr("docx.Document", lambda _: pytest.fail("built the tree"))
    with pytest.raises(_documents.DocumentTooLarge, match="more than 1 table cells"):
        _documents.docx_text(_word_package(_word_body(f"<w:tbl>{row}</w:tbl>")))


@pytest.mark.security
def test_the_elements_of_every_part_are_counted_before_a_tree_is_built(monkeypatch):
    import io
    import zipfile

    package = io.BytesIO(_word_package(_word_body(_TEXT.format("A"))))
    with zipfile.ZipFile(package, "a") as archive:
        archive.writestr("word/media/picture.png", b"\x89PNG\r\n")
        archive.writestr("word/notes.bin", "<w:footnotes xmlns:w='w'>" + "<w:tc/>" * 50)
    assert _documents.docx_text(package.getvalue()) == "A"

    monkeypatch.setattr(_documents, "MAX_DOCX_ELEMENTS", 50)
    monkeypatch.setattr("docx.Document", lambda _: pytest.fail("built the tree"))
    with pytest.raises(_documents.DocumentTooLarge, match="more than 50 XML elements"):
        _documents.docx_text(package.getvalue())


@pytest.mark.parametrize("mark", ["del", "moveFrom"])
def test_paragraphs_joined_by_a_deleted_mark_are_measured_as_one(mark: str):
    def paragraph(text: str, properties: str = "") -> str:
        return f"<w:p>{properties}<w:r><w:t>{text}</w:t></w:r></w:p>"

    first = paragraph("a", f"<w:pPr><w:rPr><w:{mark}/></w:rPr></w:pPr>")
    joined = _word_package(_word_body(first + paragraph("b")))
    assert _documents.docx_text(joined, max_chars=2) == "ab"
    with pytest.raises(_documents.DocumentTextTooLong):
        _documents.docx_text(joined, max_chars=1)

    # There is nothing to run it on into where a table comes next.
    table = "<w:tbl><w:tr><w:tc><w:p/></w:tc></w:tr></w:tbl>"
    apart = _word_package(_word_body(first + table + paragraph("b")))
    assert _documents.docx_text(apart, max_chars=3) == "a\nb"
    with pytest.raises(_documents.DocumentTextTooLong):
        _documents.docx_text(apart, max_chars=2)


_TEXT = "<w:p><w:r><w:t>{}</w:t></w:r></w:p>"
_REMOVED = "<w:p><w:pPr><w:rPr><w:del/></w:rPr></w:pPr></w:p>"


@pytest.mark.parametrize(
    ("body", "text"),
    [
        (_TEXT.format("A") + _REMOVED + "<w:sectPr/>", "A"),
        (_TEXT.format("A") + _REMOVED, "A\n"),
        (_TEXT.format("A") + _REMOVED + _TEXT.format("B"), "A\nB"),
        (_REMOVED + _TEXT.format("B"), "B"),
        (_REMOVED * 3 + "<w:sectPr/>", ""),
        (_TEXT.format("A") + "<w:p/>" + _REMOVED + "<w:sectPr/>", "A\n"),
        ("<w:p/>" + _TEXT.format("B"), "\nB"),
    ],
)
def test_a_removed_empty_paragraph_costs_no_line_end(body: str, text: str):
    document = _word_package(_word_body(body))

    assert _documents.docx_text(document, max_chars=len(text)) == text
    if text:
        with pytest.raises(_documents.DocumentTextTooLong):
            _documents.docx_text(document, max_chars=len(text) - 1)


def test_a_word_document_whose_reading_fails_is_corrupt(monkeypatch):
    def broken(*_args: object, **_kwargs: object) -> None:
        raise KeyError("part")

    monkeypatch.setattr(_documents, "WordReader", broken)
    with pytest.raises(_documents.DocumentCorrupt):
        _documents.docx_text(_word_package(_word_body("<w:p/>")))


def _pdf_with_shared_resources(*, draw_on_second: bool) -> bytes:
    import pymupdf

    pixels = bytes(range(256)) * 12
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, 32, 32, pixels, False)
    with pymupdf.open() as doc:
        first = doc.new_page()
        xref = first.insert_image(pymupdf.Rect(10, 10, 110, 110), stream=pixmap.tobytes("png"))
        second = doc.new_page()
        if draw_on_second:
            second.insert_image(pymupdf.Rect(10, 10, 110, 110), xref=xref)
        else:
            resources = int(doc.xref_get_key(second.xref, "Resources")[1].split()[0])
            doc.xref_set_key(resources, "XObject", f"<</Listed {xref} 0 R>>")
        return bytes(doc.tobytes())


def test_a_page_whose_resources_list_a_picture_it_never_draws_is_not_scanned() -> None:
    result = _documents.pdf_text(_pdf_with_shared_resources(draw_on_second=False))

    assert result.scanned_pages == (1,)


def test_a_textless_page_that_draws_a_picture_is_scanned() -> None:
    result = _documents.pdf_text(_pdf_with_shared_resources(draw_on_second=True))

    assert result.scanned_pages == (1, 2)


def test_pdf_text_reads_a_ligature_as_its_letters():
    import pymupdf

    with pymupdf.open() as doc:
        doc.new_page().insert_htmlbox(
            pymupdf.Rect(72, 72, 400, 200), "<p>Lifts on every floor.</p>"
        )
        data = doc.tobytes()

    assert _documents.pdf_text(data).pages == ("Lifts on every floor.",)
