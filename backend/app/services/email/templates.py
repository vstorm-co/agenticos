"""Template loader - reads pre-rendered HTML/text from `emails/compiled/`.

`EmailTemplateError` is an `AppException`, so everything it carries reaches a
caller as a 500 body. Where the templates were looked for is an operator's
question and is answered in the log; the refusal names the template, which is
the only part of this a reader can act on (agenticos#342).
"""

import html as html_lib
import logging
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.services.email.exceptions import EmailTemplateError

logger = logging.getLogger(__name__)

# Where the compiled templates sit, relative to whichever ancestor holds them.
_COMPILED_RELATIVE = Path("emails") / "compiled"

# The starting point for the upward search. Module-level so a test can point the
# search somewhere else without reaching into the search itself.
_SEARCH_ORIGIN = Path(__file__).resolve()


def _compiled_dir() -> Path:
    """Locate `emails/compiled/`, which lives outside the Python package.

    Two layouts have to work, and a fixed number of `.parent` hops cannot
    satisfy both. Locally the directory is a sibling of `backend/` at the
    repository root, so it is four levels above this file. In the container it
    is `/app/emails` - a bind mount beside the `app` package, three levels up -
    because the image is built with `./backend` as its context and therefore
    cannot contain it.

    The previous fixed path resolved to `backend/emails/compiled`, which is
    neither: every email in local development failed with a template-not-found
    error that the callers log and swallow, while the same code worked under
    Docker. Walking up until the directory appears satisfies both layouts and
    stops guessing at the depth.
    """
    for parent in _SEARCH_ORIGIN.parents:
        candidate = parent / _COMPILED_RELATIVE
        if candidate.is_dir():
            return candidate
    logger.error(
        "Compiled email templates not found",
        extra={"searched_for": str(_COMPILED_RELATIVE), "searched_from": str(_SEARCH_ORIGIN)},
    )
    raise EmailTemplateError(
        message=f"Compiled email template directory '{_COMPILED_RELATIVE}' not found",
        details={"directory": str(_COMPILED_RELATIVE)},
    )


def _load_raw(key: str, ext: str) -> str:
    path = _compiled_dir() / f"{key}.{ext}"
    if not path.exists():
        logger.error("Email template not found", extra={"template": key, "path": str(path)})
        raise EmailTemplateError(
            message=f"Email template '{key}.{ext}' not found",
            details={"template": key, "format": ext},
        )
    return path.read_text(encoding="utf-8")


# `[[#name]]...[[/name]]` shows its body once per item of a list, with that item's keys
# in scope, or once for any other value that is set; `[[^name]]...[[/name]]` shows its
# body only when `name` is unset, empty or false. A section closes on its own name, so
# two of different names nest.
_TOKEN = re.compile(r"\[\[([#^])(\w+)\]\](.*?)\[\[/\2\]\]|\[\[(\w+)\]\]", re.DOTALL)


def _render(template: str, context: Mapping[str, object], *, escape: bool = False) -> str:
    """Replace [[variable]] placeholders and expand [[#section]]s from context values.

    `escape=True` HTML-escapes each value before substitution - the html body
    is markup a context value is spliced directly into, and a context value
    is routinely builder-controlled text (an agent's name, a tool id) that
    reaches it through `render_context` on a stored notification, not
    something this module already trusts. Left off for the text body and the
    subject, which are never interpreted as markup by anything that reads
    them - escaping there would corrupt the plain text rather than protect it.

    One pass, left to right: what a value inserts is never read again as a
    placeholder, so a tool argument that happens to spell `[[approvals_url]]`
    prints those characters rather than the link. A placeholder the context does
    not name is left as written.
    """

    def replace(match: re.Match[str]) -> str:
        kind, name, body, placeholder = match.groups()
        if placeholder is not None:
            if placeholder not in context:
                return match.group(0)
            value = context[placeholder]
            text = "" if value is None else str(value)
            return html_lib.escape(text) if escape else text
        value = context.get(name)
        if kind == "^":
            return "" if value else _render(body, context, escape=escape)
        if not isinstance(value, list):
            return _render(body, context, escape=escape) if value else ""
        parts = []
        for item in value:
            if not isinstance(item, Mapping):
                raise EmailTemplateError(
                    message=f"Email section '{name}' holds an item that is not a set of values",
                    details={"section": name},
                )
            parts.append(_render(body, {**context, **item}, escape=escape))
        return "".join(parts)

    return _TOKEN.sub(replace, template)


def _built_in_mark_url() -> str:
    """Where an email loads the deployment's mark from: its own touch icon, as a PNG.

    The console's `apple-icon.tsx` draws it - the AgenticOS app icon on its violet
    tile, or a renamed deployment's initial on that same tile - so a rename
    reaches the email header the way it reaches a phone's home screen. A PNG at
    the origin every email link already uses, because mail clients drop SVG and
    `data:` images inconsistently, and an address on somebody else's host would
    tell that host who opened the mail. The console serves it without a session.
    """
    return f"{settings.FRONTEND_URL.rstrip('/')}/apple-icon"


def render_email(key: str, context: dict[str, Any]) -> tuple[str, str, str]:
    """Return (subject, html, text) for the given template key and context."""
    # Queued notices from before currency snapshots carry only accounting USD.
    legacy = {
        "budget_exceeded": ("spent", "reported_spent"),
        "usage_report": ("total", "reported_total"),
    }.get(key)
    if legacy is not None and legacy[1] not in context:
        amount = context.get(legacy[0])
        context = {
            **context,
            legacy[1]: f"${amount}" if amount is not None else "USD amount unavailable",
        }
    # Every template's header draws the mark. Filled here rather than by each
    # caller, so no send can leave it out.
    context = {"logo_url": _built_in_mark_url(), **context}
    html_raw = _load_raw(key, "html")
    text_raw = _load_raw(key, "txt")

    # Subject is stored in the first line of .txt as "Subject: ..."
    lines = text_raw.splitlines()
    subject_line = lines[0] if lines else ""
    subject_raw = (
        subject_line.removeprefix("Subject:").strip()
        if subject_line.startswith("Subject:")
        else key
    )
    text_body = "\n".join(lines[1:]).strip()

    subject = _render(subject_raw, context)
    html = _render(html_raw, context, escape=True)
    text = _render(text_body, context)
    return subject, html, text
