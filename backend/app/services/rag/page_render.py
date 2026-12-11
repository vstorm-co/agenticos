"""A PDF original's pages, measured and drawn for the upload preview.

The preview shows the original as a column of page images beside its chunks, so
the two can scroll together page by page; a browser's own PDF viewer offers no
way to follow its scroll. PyMuPDF is already the default parser's dependency,
imported where it is used, as `documents` does.
"""

import math
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pymupdf import Document as PDFDocument

MAX_LISTED_PAGES = 2000
MIN_WIDTH = 200
MAX_WIDTH = 2000
# A page's drawing is bounded by its pixels, not only its width: a narrow, very
# tall page drawn at the widest width would allocate gigabytes in the API
# process. JPEG also cannot hold a side longer than 65,535 pixels.
MAX_PIXELS = 12_000_000
MAX_SIDE = 16_384
_JPEG_QUALITY = 80


def page_sizes(source: Path | bytes) -> list[tuple[float, float]]:
    """Width and height in points of each page as displayed, rotation applied."""
    with _document(source) as doc:
        return [
            (page.rect.width, page.rect.height)
            for page in doc.pages(0, min(len(doc), MAX_LISTED_PAGES))
        ]


def render_page(source: Path | bytes, page_num: int, width: int) -> bytes | None:
    """Page `page_num` (from 1) as a JPEG, or None past the last page or for an empty one.

    The JPEG is `width` pixels wide (within `MIN_WIDTH` and `MAX_WIDTH`) unless that
    would take more than `MAX_PIXELS` or a side longer than `MAX_SIDE`; then the
    page is drawn smaller, keeping its shape.
    """
    import pymupdf

    with _document(source) as doc:
        if not 1 <= page_num <= len(doc):
            return None
        page = doc[page_num - 1]
        page_width, page_height = page.rect.width, page.rect.height
        if page_width <= 0 or page_height <= 0:
            return None
        zoom = min(
            max(MIN_WIDTH, min(width, MAX_WIDTH)) / page_width,
            math.sqrt(MAX_PIXELS / (page_width * page_height)),
            MAX_SIDE / max(page_width, page_height),
        )
        pixmap = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        return pixmap.tobytes("jpeg", jpg_quality=_JPEG_QUALITY)


def _document(source: Path | bytes) -> PDFDocument:
    import pymupdf

    if isinstance(source, Path):
        return pymupdf.open(source)
    return pymupdf.open(stream=source, filetype="pdf")
