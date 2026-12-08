"""A PDF original's pages, measured and drawn for the upload preview.

The preview shows the original as a column of page images beside its chunks, so
the two can scroll together page by page; a browser's own PDF viewer offers no
way to follow its scroll. PyMuPDF is already the default parser's dependency,
imported where it is used, as `documents` does.
"""

from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pymupdf import Document as PDFDocument

MAX_LISTED_PAGES = 2000
MIN_WIDTH = 200
MAX_WIDTH = 2000
_JPEG_QUALITY = 80


def page_sizes(source: Path | bytes) -> list[tuple[float, float]]:
    """Width and height in points of each page as displayed, rotation applied."""
    with _document(source) as doc:
        return [
            (page.rect.width, page.rect.height)
            for page in doc.pages(0, min(len(doc), MAX_LISTED_PAGES))
        ]


def render_page(source: Path | bytes, page_num: int, width: int) -> bytes | None:
    """Page `page_num` (from 1) as a JPEG `width` pixels wide, or None past the last page."""
    import pymupdf

    with _document(source) as doc:
        if not 1 <= page_num <= len(doc):
            return None
        page = doc[page_num - 1]
        zoom = max(MIN_WIDTH, min(width, MAX_WIDTH)) / page.rect.width
        pixmap = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        return pixmap.tobytes("jpeg", jpg_quality=_JPEG_QUALITY)


def _document(source: Path | bytes) -> PDFDocument:
    import pymupdf

    if isinstance(source, Path):
        return pymupdf.open(source)
    return pymupdf.open(stream=source, filetype="pdf")
