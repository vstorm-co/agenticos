"""Where a preview lives: `<preview id>.<SANDBOX_PREVIEW_BASE_URL host>`.

One host per preview, because dev servers emit root-relative imports and expect
their hot-reload socket at the origin root, and two previews sharing an origin
would share storage and cookies. The host only names a preview; the row and the
cookie decide access.
"""

from urllib.parse import urlsplit
from uuid import UUID

from app.core.config import settings
from app.core.exceptions import ConfigurationError

ENTRY_PATH = "/__agenticos/enter"
# Characters a URL path, query or fragment may carry as they are; anything else,
# a non-ASCII character included, is percent-encoded so the address is ASCII.
PATH_SAFE = "/?#[]@!$&'()*+,;=:%~"


def _base() -> str:
    base = settings.SANDBOX_PREVIEW_BASE_URL
    if base is None:
        raise ConfigurationError(
            message="Live app previews are not set up on this deployment.",
            details={"setting": "SANDBOX_PREVIEW_BASE_URL"},
        )
    return base


def preview_origin(preview_id: UUID) -> str:
    base = urlsplit(_base())
    return f"{base.scheme}://{preview_id.hex}.{base.netloc}"


def preview_id_from_host(host: str) -> UUID | None:
    """The preview a request's `Host` names, or `None` for any other host."""
    base = settings.SANDBOX_PREVIEW_BASE_URL
    if base is None:
        return None
    suffix = f".{urlsplit(base).netloc}"
    host = host.lower()
    if not host.endswith(suffix):
        return None
    label = host.removesuffix(suffix)
    if len(label) != 32 or any(char not in "0123456789abcdef" for char in label):
        return None
    return UUID(hex=label)
