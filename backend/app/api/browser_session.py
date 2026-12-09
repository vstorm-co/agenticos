"""FastAPI's opt-in, same-origin session transport for browser clients."""

from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, Request, Response
from fastapi.exceptions import RequestValidationError
from starlette.requests import HTTPConnection

from app.core.config import settings
from app.core.exceptions import AuthenticationError, AuthorizationError
from app.schemas.token import RefreshTokenRequest, Token

ACCESS_COOKIE = "__Host-agenticos-browser-access"
REFRESH_COOKIE = "__Host-agenticos-browser-refresh"
MODE_HEADER = "X-AgenticOS-Browser-Session"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
COOKIE_RESPONSE: dict[int | str, dict[str, str]] = {
    204: {"description": "Browser session cookies set. No response body."}
}


def trusted_browser_origin(connection: HTTPConnection) -> bool:
    """Compare the browser's Origin with the configured HTTPS public origin."""
    public = urlsplit(settings.PUBLIC_BASE_URL)
    origin = f"https://{public.netloc.removesuffix(':443')}"
    return (
        public.scheme == "https"
        and bool(public.hostname)
        and connection.headers.get("origin") == origin
    )


def require_browser_origin(request: Request) -> None:
    """Reject cookie-authenticated mutations from any other origin."""
    if not trusted_browser_origin(request):
        raise AuthorizationError(message="Invalid browser session origin")


def browser_session_mode(request: Request) -> bool:
    """Opt in to cookie responses and require an Origin even during sign-in."""
    if request.headers.get(MODE_HEADER) != "1":
        return False
    require_browser_origin(request)
    return True


BrowserSessionMode = Annotated[bool, Depends(browser_session_mode)]


def browser_session_response(tokens: Token) -> Response:
    """Set cookies using the existing token pair without returning it to JavaScript."""
    response = Response(status_code=204, headers={"Cache-Control": "no-store"})
    response.set_cookie(
        ACCESS_COOKIE,
        tokens.access_token,
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        path="/",
        secure=True,
        httponly=True,
        samesite="lax",
    )
    response.set_cookie(
        REFRESH_COOKIE,
        tokens.refresh_token,
        max_age=settings.REFRESH_TOKEN_EXPIRE_MINUTES * 60,
        path="/",
        secure=True,
        httponly=True,
        samesite="lax",
    )
    return response


def clear_browser_session(response: Response) -> None:
    """Remove the session cookies with the same scope used to issue them."""
    response.headers["Cache-Control"] = "no-store"
    response.delete_cookie(ACCESS_COOKIE, path="/", secure=True, httponly=True, samesite="lax")
    response.delete_cookie(
        REFRESH_COOKIE,
        path="/",
        secure=True,
        httponly=True,
        samesite="lax",
    )


def session_refresh_token(
    request: Request, body: RefreshTokenRequest | None, *, browser: bool
) -> str:
    """Read only the credential selected by the caller's transport."""
    if browser:
        if token := request.cookies.get(REFRESH_COOKIE):
            return token
        raise AuthenticationError(message="Missing browser session")
    if body is None:
        raise RequestValidationError(
            [{"type": "missing", "loc": ("body",), "msg": "Field required"}]
        )
    return body.refresh_token
