"""A file PyMuPDF cannot read as a PDF is refused with a `ValueError` naming the file.

MuPDF picks a format from the content: an HTML page saved as `.pdf` opened as HTML
and failed on the first PDF-only call with a bare `AssertionError`, a crash rather
than the document's own failure. The library's messages also named the file by its
path on the worker. Found by the parsing benchmark (`evals/parsing`).
"""

from pathlib import Path

import pymupdf
import pytest

from app.services.rag.documents import PyMuPDFParser

pytestmark = pytest.mark.anyio


def _pdf(tmp_path: Path, *, user_password: str | None = None) -> Path:
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "The boathouse opens at seven.")
    path = tmp_path / "minutes.pdf"
    if user_password is None:
        doc.save(path)
    else:
        doc.save(
            path,
            encryption=pymupdf.mupdf.PDF_ENCRYPT_AES_256,
            owner_pw="owner",
            user_pw=user_password,
        )
    doc.close()
    return path


@pytest.mark.parametrize(
    "content",
    [b"", b"<!doctype html><html><body><p>Not a PDF</p></body></html>", b"%PDF-1.7\n\x00\x01"],
    ids=["empty", "html", "garbage"],
)
async def test_a_file_that_is_not_a_readable_pdf_is_refused_by_name(
    tmp_path: Path, content: bytes
) -> None:
    path = tmp_path / "upload.pdf"
    path.write_bytes(content)

    with pytest.raises(ValueError, match=r"^upload\.pdf is not a PDF that can be read") as caught:
        await PyMuPDFParser().parse(path)

    assert str(tmp_path) not in str(caught.value)


async def test_a_pdf_locked_by_a_password_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match=r"^minutes\.pdf is protected by a password"):
        await PyMuPDFParser().parse(_pdf(tmp_path, user_password="reader"))


async def test_a_pdf_with_only_an_owner_password_is_read(tmp_path: Path) -> None:
    document = await PyMuPDFParser().parse(_pdf(tmp_path, user_password=""))

    assert "The boathouse opens at seven." in document.pages[0].content
