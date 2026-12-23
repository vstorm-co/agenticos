"""Bounded, data-free preview images; callers must authorize the version first."""

import base64
import logging
import time
from collections import OrderedDict
from uuid import UUID

from pydantic import ConfigDict, JsonValue, TypeAdapter, ValidationError

from app.core.exceptions import ConfigurationError, ExternalServiceError
from app.schemas.artifact import ArtifactThumbnailRead
from app.schemas.artifact_slides import SlidePage
from app.services import artifact_render

logger = logging.getLogger(__name__)

_MAX_BYTES = 16 * 1024 * 1024
_MAX_ENTRIES = 32
_TTL_SECONDS = 30 * 60
_IMAGES: OrderedDict[UUID, tuple[float, bytes]] = OrderedDict()


_DECK = TypeAdapter(dict[str, list[dict[str, JsonValue]]], config=ConfigDict(allow_inf_nan=False))


def _first_slide(document: bytes) -> SlidePage | None:
    """The native player builds its DOM in JS. Expose only static slide objects."""
    _, marker, tail = document.partition(b'<script id="agenticos-slides" type="application/json">')
    if not marker:
        return None
    payload, closing, _ = tail.partition(b"</script>")
    if not closing:
        return None
    try:
        slides = _DECK.validate_json(payload).get("slides")
        if not slides:
            return None
        cover = slides[0]
        items = cover.get("items")
        if isinstance(items, list):
            # A listing must never resolve file IDs or live chart values.
            cover["items"] = [item for item in items if not _needs_data(item)]
        return SlidePage.model_validate(cover)
    except ValidationError:
        # Ordinary HTML can contain the marker too. It is not necessarily a deck.
        return None


def _needs_data(item: JsonValue) -> bool:
    if not isinstance(item, dict):
        return False
    points = item.get("points")
    return item.get("kind") == "file" or (
        item.get("kind") == "chart"
        and isinstance(points, list)
        and any(isinstance(p, dict) and isinstance(p.get("value"), str) for p in points)
    )


async def render_thumbnail(
    version_id: UUID, request: artifact_render.RenderRequest
) -> ArtifactThumbnailRead:
    """Reuse an immutable version's preview, without running its JavaScript again.

    No record bindings or workflow actions may enter this cache. A fresh access
    decision belongs to the calling ArtifactService, even for a cached image.
    """
    if request.bindings or request.output != "image":
        raise ValueError("Thumbnail renders must contain no live data and request an image")
    now = time.monotonic()
    for key, (created, _) in list(_IMAGES.items()):
        if now - created >= _TTL_SECONDS:
            del _IMAGES[key]
    found = _IMAGES.get(version_id)
    if found is not None:
        _IMAGES.move_to_end(version_id)
        image = found[1]
    else:
        try:
            drawn = await artifact_render.render(request)
        except ConfigurationError:
            return ArtifactThumbnailRead(
                version_id=version_id,
                state="unavailable",
                image=None,
                first_slide=_first_slide(request.document),
            )
        except ExternalServiceError:
            logger.warning(
                "artifact_thumbnail_unavailable",
                extra={"version_id": str(version_id), "reason": "renderer_error"},
            )
            return ArtifactThumbnailRead(
                version_id=version_id, state="unavailable", image=None, retryable=True
            )
        if drawn.image is None:
            logger.warning(
                "artifact_thumbnail_unavailable",
                extra={
                    "version_id": str(version_id),
                    "reason": "deadline" if drawn.timed_out else "empty_image",
                },
            )
            return ArtifactThumbnailRead(
                version_id=version_id, state="unavailable", image=None, retryable=True
            )
        image = drawn.image
        if len(image) <= _MAX_BYTES:
            _IMAGES[version_id] = (now, image)
            while (
                len(_IMAGES) > _MAX_ENTRIES
                or sum(len(value[1]) for value in _IMAGES.values()) > _MAX_BYTES
            ):
                _IMAGES.popitem(last=False)
    return ArtifactThumbnailRead(
        version_id=version_id,
        state="ready",
        image="data:image/jpeg;base64," + base64.b64encode(image).decode("ascii"),
    )
