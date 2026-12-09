"""Boundary cases for first-party browser credentials."""

import pytest
from fastapi import Request
from fastapi.exceptions import RequestValidationError

from app.api.browser_session import session_refresh_token, trusted_browser_origin
from app.core.config import settings
from app.core.exceptions import AuthenticationError
from app.schemas.token import RefreshTokenRequest


@pytest.mark.parametrize(
    ("public", "origin", "trusted"),
    [
        ("https://Console.Example.test:443/api", "https://console.example.test", True),
        ("https://[0:0:0:0:0:0:0:1]:8443", "https://[::1]:8443", True),
        ("https://console.example.test:8443", "https://console.example.test", False),
        ("http://console.example.test", "http://console.example.test", False),
        ("bad-url", "https://console.example.test", False),
        ("https://user@console.example.test", "https://console.example.test", False),
    ],
)
def test_browser_origin_uses_canonical_https_authority(
    public: str, origin: str, trusted: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", public)
    request = Request({"type": "http", "headers": [(b"origin", origin.encode())]})
    assert trusted_browser_origin(request) is trusted


def test_refresh_credentials_are_required_in_the_selected_transport() -> None:
    request = Request({"type": "http", "headers": []})
    body = RefreshTokenRequest(refresh_token="body-token")
    with pytest.raises(AuthenticationError):
        session_refresh_token(request, body, browser=True)
    with pytest.raises(RequestValidationError):
        session_refresh_token(request, None, browser=False)
    assert session_refresh_token(request, body, browser=False) == "body-token"
