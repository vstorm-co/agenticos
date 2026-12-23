"""The public API's OpenAPI document (#1796).

Served in every environment, unlike `/openapi.json` and `/docs`: those describe
every route the console calls, which a production deployment keeps to itself,
while this one is the contract an integration is written against - and an
integrator needs it from the deployment they integrate with.
"""

import asyncio
from typing import Any

from fastapi import APIRouter, Request, Response

from app.api import public_document
from app.api.public_api import PUBLIC_OPENAPI_PATH

router = APIRouter()

_rendering = asyncio.Lock()


@router.get(PUBLIC_OPENAPI_PATH, include_in_schema=False, response_model=None)
async def get_public_openapi(request: Request) -> Any:
    """The OpenAPI document of the routes an organization API key may call."""
    state = request.app.state
    if getattr(state, "public_openapi", None) is None:
        async with _rendering:
            if getattr(state, "public_openapi", None) is None:
                state.public_openapi = await asyncio.to_thread(public_document.render, request.app)
    return Response(content=state.public_openapi, media_type="application/json")
