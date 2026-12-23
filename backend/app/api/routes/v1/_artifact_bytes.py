"""How an artifact's page reaches a browser - the one place its headers are set.

The page is agent-authored HTML with script in it, which the workspace routes
refuse to serve inline for exactly that reason. Here it is the product, so it is
served inline and the isolation moves into the headers: the `sandbox` policy
gives the document an opaque origin whatever address it was loaded from, and
the source list keeps it self-contained.
"""

from contextlib import AsyncExitStack
from functools import partial

from fastapi import Response, status

from app.api.routes.v1._workspace_bytes import ranged_file_response
from app.services import rate_limit
from app.services.artifact import EmbedDocument, ServedArtifact, content_security_policy
from app.services.artifact_files import Download


def artifact_response(served: ServedArtifact) -> Response:
    """One rendered artifact version as an HTTP response."""
    return Response(
        content=served.document,
        media_type="text/html; charset=utf-8",
        headers={
            "Content-Security-Policy": content_security_policy(
                embed_origins=served.embed_origins, file_path=served.file_path
            ),
            "X-Content-Type-Options": "nosniff",
            # The address carries a signed token; a link clicked inside the page
            # must not hand it to wherever the link goes.
            "Referrer-Policy": "no-referrer",
            # Each frame asks for a fresh address, and a shared cache holding a
            # page behind a token that has since expired is a page served to
            # nobody who may still read it.
            "Cache-Control": "private, no-store",
            "Cross-Origin-Resource-Policy": "cross-origin",
        },
    )


def mcp_app_page_response(document: bytes, *, policy: str) -> Response:
    """An MCP server's page under its declared and connection-approved CSP."""
    return Response(
        content=document,
        media_type="text/html; charset=utf-8",
        headers={
            "Content-Security-Policy": policy,
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Cache-Control": "private, no-store",
            "Cross-Origin-Resource-Policy": "cross-origin",
        },
    )


def library_response(data: bytes, media_type: str) -> Response:
    """One file of the library set, cached for a year: its name carries its version."""
    return Response(
        content=data,
        media_type=media_type,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "public, max-age=31536000, immutable",
            # Loaded by a page in an opaque origin, which is cross-origin to
            # everything - `same-origin` here would refuse every page it is for.
            "Cross-Origin-Resource-Policy": "cross-origin",
            # A module script (three.js) is fetched in CORS mode, and from an
            # opaque origin its `Origin` is `null`: without this the import is
            # refused. The files are public and versioned, so `*` gives away
            # nothing a plain `<script src>` did not.
            "Access-Control-Allow-Origin": "*",
        },
    )


def map_tile_response(data: bytes, media_type: str) -> Response:
    """One map tile: an image, cached for a day, loadable from a page's opaque origin."""
    return Response(
        content=data,
        media_type=media_type,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "public, max-age=86400",
            "Cross-Origin-Resource-Policy": "cross-origin",
        },
    )


def visual_frame_response(document: bytes, *, diagram: bool = False) -> Response:
    """The renderer sandbox. Diagrams require only inline images and no dialogs."""
    return Response(
        content=document,
        media_type="text/html; charset=utf-8",
        headers={
            "Content-Security-Policy": content_security_policy(
                modals=not diagram, map_tiles=not diagram
            ),
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            # The same page for every visual, and no secret in it - but ten
            # kilobytes, so it is fetched fresh rather than risk a frame and a
            # console from two different releases.
            "Cache-Control": "no-cache",
            "Cross-Origin-Resource-Policy": "cross-origin",
        },
    )


def embed_response(embed: EmbedDocument) -> Response:
    """The embed document, under a policy naming the sites allowed to frame it."""
    return Response(
        content=embed.document,
        media_type="text/html; charset=utf-8",
        status_code=status.HTTP_200_OK if embed.available else status.HTTP_404_NOT_FOUND,
        headers={
            "Content-Security-Policy": embed.policy,
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            # It frames a fresh signed address each time; a cached copy would
            # frame one that has expired.
            "Cache-Control": "private, no-store",
            "Cross-Origin-Resource-Policy": "cross-origin",
        },
    )


def visual_image_response(data: bytes, media_type: str) -> Response:
    """One image of a visual, for the console to read - never a page of its own.

    An SVG among them is the agent's choice of file, so the response is sandboxed
    and allows nothing: opened directly it renders as an image and runs no script.
    """
    return Response(
        content=data,
        media_type=media_type,
        headers={
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=3600",
        },
    )


async def app_file_response(
    file: Download, byte_range: str | None, *, scope: AsyncExitStack, caller: str
) -> Response:
    """Stream a single authorized file using the workspace media and range policies."""
    scope.enter_context(
        rate_limit.artifact_stream(file.key.organization_id, public=file.public, caller=caller)
    )
    response = await ranged_file_response(
        partial(file.open_range, scope=scope),
        size=file.size,
        path=file.name,
        download=False,
        byte_range=byte_range,
    )
    response.headers.update(
        {
            "Cache-Control": "private, no-store",
            "Cross-Origin-Resource-Policy": "cross-origin",
            "Referrer-Policy": "no-referrer",
        }
    )
    return response
