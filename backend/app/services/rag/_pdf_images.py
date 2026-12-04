"""Resolve visible PDF placements to their original embedded image bytes."""

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from app.services.rag._image_refs import image_reference
from app.services.rag._pdf_layout import LayoutText
from app.services.rag.models import DocumentImage

if TYPE_CHECKING:
    from liteparse.types import ExtractedImage
    from pymupdf import Document, Page

logger = logging.getLogger(__name__)


def extract_images(
    doc: Document,
    page: Page,
    *,
    image_cache: dict[int, tuple[bytes, str] | None],
) -> tuple[list[DocumentImage], list[LayoutText]]:
    """Extract each placed image once, keeping the first position on each page."""
    from pymupdf import TEXT_PRESERVE_IMAGES, Rect

    page_number = page.number
    assert page_number is not None
    page_num = page_number + 1
    images: list[DocumentImage] = []
    regions: list[LayoutText] = []
    seen: set[bytes] = set()
    inline = None
    links = page.get_links()
    for placement in page.get_image_info(xrefs=True):
        bbox = placement["bbox"]
        # Keep partially clipped images in full. An image outside the page
        # entirely is not visible content.
        if not (Rect(bbox) * page.rotation_matrix).intersects(page.rect):
            continue
        digest = placement["digest"]
        if digest in seen:
            continue
        seen.add(digest)
        xref = placement["xref"]
        if xref:
            if xref not in image_cache:
                image_cache[xref] = _extract_xref(doc, xref, page_num)
            payload = image_cache[xref]
        else:
            if inline is None:
                inline = {
                    block["number"]: block
                    for block in page.get_text("dict", flags=TEXT_PRESERVE_IMAGES)["blocks"]
                    if block["type"] == 1
                }
            block = inline.get(placement["number"])
            payload = (block["image"], block["ext"]) if block is not None else None
        if payload is None:
            continue
        image_bytes, ext = payload
        image = DocumentImage(
            page_num=page_num,
            image_bytes=image_bytes,
            mime_type="image/jpeg" if ext in {"jpg", "jpeg"} else f"image/{ext}",
            source_url=next(
                (
                    link["uri"]
                    for link in links
                    if link.get("uri", "").startswith(("https://", "http://"))
                    and (Rect(bbox) * page.rotation_matrix) in link["from"]
                ),
                None,
            ),
        )
        image.reference = image_reference(image)
        images.append(image)
        regions.append(LayoutText(bbox, image.reference))
    return images, regions


def _extract_xref(doc: Document, xref: int, page_num: int) -> tuple[bytes, str] | None:
    try:
        base = doc.extract_image(xref)
    except RuntimeError, ValueError:
        logger.warning("Skipping an unreadable image on page %d", page_num)
        return None
    if not base or not base["image"]:
        return None
    return base["image"], base.get("ext", "png")


def native_liteparse_images(path: Path, images: list[ExtractedImage]) -> dict[str, DocumentImage]:
    """Recover native resolution when the SDK image matches an unambiguous placement."""
    if path.suffix.lower() != ".pdf" or not images:
        return {}

    import pymupdf

    matched: dict[str, DocumentImage] = {}
    cache: dict[int, tuple[bytes, str] | None] = {}
    by_page: dict[int, list[ExtractedImage]] = {}
    for image in images:
        by_page.setdefault(image.page, []).append(image)
    try:
        with pymupdf.open(path) as pdf:
            for number, placements in by_page.items():
                page = pdf[number - 1]
                native, regions = extract_images(pdf, page, image_cache=cache)
                for placement in placements:
                    box = placement.bbox
                    visible = (box.x, box.y, box.x + box.width, box.y + box.height)
                    candidates = [
                        image
                        for image, region in zip(native, regions, strict=True)
                        if all(
                            abs(a - b) <= 3
                            for a, b in zip(
                                pymupdf.Rect(region.box) * page.rotation_matrix,
                                visible,
                                strict=True,
                            )
                        )
                    ]
                    if len(candidates) == 1:
                        matched[placement.id] = candidates[0]
    except RuntimeError, ValueError:
        logger.warning("Could not match LiteParse images to native PDF placements")
    return matched
