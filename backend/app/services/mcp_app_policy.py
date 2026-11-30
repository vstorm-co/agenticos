"""Restrict a server page to its declared, separately approved HTTPS origins."""

from collections.abc import Mapping, Sequence
from urllib.parse import urlsplit

from app.core.config import settings
from app.schemas.mcp_app import app_domain_origin


def _mapping(value: object) -> Mapping[str, object]:
    return (
        {key: item for key, item in value.items() if isinstance(key, str)}
        if isinstance(value, dict)
        else {}
    )


def page_policy(read: Mapping[str, object], allowed: Sequence[str]) -> str:
    """CSP for one resource response; unrequested or unapproved origins stay denied.

    The caller resolves resource-list metadata before this function. Content-level
    metadata takes precedence as required by MCP Apps. Nested frames, base URLs,
    native dialogs and access to deployment origins remain refused.
    """
    contents = read.get("contents")
    first = contents[0] if isinstance(contents, list) and contents else None
    ui = _mapping(_mapping(_mapping(first).get("_meta")).get("ui"))
    csp = _mapping(ui.get("csp"))
    forbidden = set()
    for origin in (settings.FRONTEND_URL, settings.PUBLIC_BASE_URL, settings.ARTIFACT_ORIGIN):
        if origin is None:
            continue
        try:
            parts = urlsplit(origin)
            forbidden.add(app_domain_origin(f"{parts.scheme}://{parts.netloc}"))
        except ValueError:
            # Local HTTP deployments are never admitted by the HTTPS validator.
            pass
    approved = set(allowed) - forbidden

    def sources(key: str) -> str:
        requested = csp.get(key)
        if not isinstance(requested, list):
            return ""
        granted = set()
        for value in requested:
            if not isinstance(value, str):
                continue
            try:
                normalized = app_domain_origin(value)
            except ValueError:
                continue
            if normalized in approved:
                granted.add(normalized)
        return " ".join(sorted(granted))

    resources = sources("resourceDomains")
    connections = sources("connectDomains")
    return "; ".join(
        [
            "sandbox allow-scripts",
            "default-src 'none'",
            "script-src 'unsafe-inline' 'unsafe-eval' data: blob:"
            + (f" {resources}" if resources else ""),
            "style-src 'unsafe-inline' data:" + (f" {resources}" if resources else ""),
            "img-src data: blob:" + (f" {resources}" if resources else ""),
            "font-src data:" + (f" {resources}" if resources else ""),
            "media-src data: blob:" + (f" {resources}" if resources else ""),
            "worker-src blob:",
            "connect-src " + (connections or "'none'"),
            "form-action 'none'",
            "base-uri 'none'",
            "frame-src 'none'",
            "object-src 'none'",
            f"frame-ancestors {settings.FRONTEND_URL.rstrip('/')}",
        ]
    )
