"""FastAPI's opt-in, same-origin session transport for browser clients."""

from typing import Annotated

from fastapi import Depends, Request, Response
from fastapi.exceptions import RequestValidationError
from pydantic import HttpUrl, ValidationError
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
    try:
        public = HttpUrl(settings.PUBLIC_BASE_URL)
    except ValidationError:
        return False
    if public.scheme != "https" or public.username is not None or public.password is not None:
        return False
    port = "" if public.port == 443 else f":{public.port}"
    return connection.headers.get("origin") == f"https://{public.host}{port}"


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
    response = Response(status_code=204)
    set_browser_session(response, tokens)
    return response


def set_browser_session(response: Response, tokens: Token) -> None:
    """Attach the token pair to the response as HttpOnly cookies."""
    response.headers["Cache-Control"] = "no-store"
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
