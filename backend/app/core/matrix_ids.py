"""Matrix user ids and homeserver URLs, read one way everywhere.

Here rather than in the channels package because the settings validate
`MATRIX_OIDC_HOMESERVERS` with the same rules the vouch applies at runtime, and
the settings cannot import that package. `canonical_matrix_server` is
re-exported from `app.services.channels.identity_scope` for its callers there.
"""

import ipaddress
import re

import httpx

_LOCALPART = re.compile(r"[a-z0-9._=\-/+]+")
_SERVER_NAME = re.compile(r"(?P<host>[A-Za-z0-9.\-]+)(?::[0-9]{1,5})?")


def canonical_matrix_server(api_base_url: str | None) -> str:
    """The exact homeserver authority, without cosmetic URL differences.

    Paths remain significant: two services hosted below one origin must not
    share identities. Credentials, queries and fragments cannot define a scope
    or appear on the account-link confirmation page.
    """
    if not api_base_url:
        raise ValueError("A Matrix identity requires its homeserver URL")
    try:
        url = httpx.URL(api_base_url)
    except httpx.InvalidURL:
        raise ValueError("A Matrix identity requires a valid homeserver URL") from None
    if (
        url.scheme not in {"http", "https"}
        or not url.host
        or any(char in url.host for char in "[]%")
    ):
        raise ValueError("A Matrix identity requires an HTTP or HTTPS homeserver URL")
    if (
        url.username
        or url.password
        or url.query
        or url.fragment
        or "?" in api_base_url
        or "#" in api_base_url
    ):
        raise ValueError("A Matrix homeserver URL cannot contain credentials, query or fragment")
    canonical = str(url).rstrip("/")
    if len(canonical) > 500:
        raise ValueError("A Matrix homeserver URL cannot exceed 500 characters")
    return canonical


def server_name(value: str) -> str | None:
    """A Matrix server name - a host name and an optional port - case-folded; else None.

    An IP literal is None: such a server has no name an operator could map.
    """
    match = _SERVER_NAME.fullmatch(value)
    if match is None or _is_ip(match["host"]):
        return None
    return value.lower()


def split_user_id(user_id: str) -> tuple[str, str] | None:
    """`@alice:example.org` as `("alice", "example.org")`, the server case-folded; else None.

    Only the current grammar and a host name server: a historical localpart, an
    IP literal or anything around the id (a trailing newline) is None.
    """
    if len(user_id.encode(errors="replace")) > 255 or not user_id.startswith("@"):
        return None
    localpart, colon, server = user_id[1:].partition(":")
    if not colon or not is_localpart(localpart):
        return None
    name = server_name(server)
    return None if name is None else (localpart, name)


def is_localpart(value: str) -> bool:
    """Whether `value` is, exactly as given, the localpart of a current-grammar user id."""
    return len(value) <= 255 and _LOCALPART.fullmatch(value) is not None


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True
