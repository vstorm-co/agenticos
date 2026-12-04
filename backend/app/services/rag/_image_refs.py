"""Image references shared by Markdown-producing document parsers."""

import base64
import binascii
import logging
import re

from app.services.rag.models import DocumentImage, DocumentPage

logger = logging.getLogger(__name__)

IMAGE_REFERENCE = re.compile(r"!\[\]\(img_(?:p\d+_\d+|[0-9a-f-]{36})\.[a-z0-9]+\)")
_DATA_IMAGE = re.compile(r"!\[([^\]\n]*)\]\(data:image/([a-z0-9.+-]+);base64,([^)]*)\)")
_MAX_IMAGE_BASE64 = 12 * 1024 * 1024
_SUPPORTED_FORMATS = frozenset({"png", "jpeg", "webp", "gif"})


def image_reference(image: DocumentImage) -> str:
    return f"![](img_{image.image_id}.png)"


def page_with_inline_images(page_num: int, markdown: str, *, enabled: bool) -> DocumentPage:
    """Replace parser-exported data URLs with references to bounded image payloads."""
    images: list[DocumentImage] = []

    def replace(match: re.Match[str]) -> str:
        caption, subtype, payload = match.groups()
        if not enabled:
            return caption
        if subtype not in _SUPPORTED_FORMATS or len(payload) > _MAX_IMAGE_BASE64:
            logger.warning("Skipping an unsupported or oversized inline image on page %d", page_num)
            return caption
        try:
            data = base64.b64decode(payload, validate=True)
        except ValueError, binascii.Error:
            logger.warning("Skipping an unreadable inline image on page %d", page_num)
            return caption
        if not data:
            return caption
        image = DocumentImage(page_num=page_num, image_bytes=data, mime_type=f"image/{subtype}")
        image.reference = image_reference(image)
        images.append(image)
        return f"{caption} {image.reference}".strip()

    return DocumentPage(
        page_num=page_num,
        content=_DATA_IMAGE.sub(replace, markdown),
        images=images,
    )
