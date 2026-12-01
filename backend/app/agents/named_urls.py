"""The page addresses a person wrote, in the one spelling a fetch is compared in.

A fetch of one of them may run without asking (`web_fetch`'s
`named_pages_without_approval`), so this module decides two things and nothing
else: which addresses a piece of text names, and whether a URL a model asked
for is one of them.

The match is on the whole address, not the host. A host match would let a page
the person named steer the agent's next request to the same host, with whatever
the conversation holds in its path or query, and that request would go unasked.

Example:
    >>> sorted(addresses_named_in("read example.com and https://Example.com/pricing/"))
    ['https://example.com/', 'https://example.com/pricing']
    >>> page_address("https://example.com:443/pricing?plan=team#faq")
    'https://example.com/pricing?plan=team'
"""

import re
from urllib.parse import quote, unquote_to_bytes, urlsplit

import httpx

__all__ = ["addresses_named_in", "page_address"]

_DEFAULT_PORTS = {"http": 80, "https": 443}
_PATH_SAFE = "!$&'()*+,;=:@-._~"

_WITH_SCHEME = re.compile(r"\bhttps?://[^\s<>\"'`]+", re.IGNORECASE)
_LABEL = r"[^\W_](?:[\w-]*[^\W_])?"
# Dotted labels ending in one of two or more characters with a letter in it, outside
# an email address, a path or a longer name: `v1.2` and `e.g` are not domains.
_BARE = re.compile(
    rf"(?<![\w@./:-])((?:{_LABEL}\.)+(?=[\w-]*[^\W\d_])[^\W_][\w-]*[^\W_])"
    r"(:\d{1,5})?(/[^\s<>\"'`]*)?(?![\w@-])"
)
_TRAILING = ".,;:!?'\""
_CLOSERS = {")": "(", "]": "[", "}": "{"}


def page_address(url: str) -> str | None:
    """`url` as the comparison spells it, or `None` for one that names no page.

    Scheme and host lower-cased, the host in the ASCII form the request goes out
    under, a default port dropped, each path segment percent-encoded one way and
    a trailing slash dropped. The query is kept exactly; the fragment never
    leaves the browser, so it is dropped. A URL with credentials in it, one that
    is not http(s), and a host the two IDNA codecs spell differently name none.
    """
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    if scheme not in _DEFAULT_PORTS or not parts.hostname:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    host = _wire_host(parts.hostname.rstrip("."))
    if host is None:
        return None
    authority = f"[{host}]" if ":" in host else host
    if port is not None and port != _DEFAULT_PORTS[scheme]:
        authority = f"{authority}:{port}"
    # Decoded to bytes, not text: a malformed escape would otherwise become U+FFFD,
    # and two different paths the same key.
    segments = [
        quote(unquote_to_bytes(segment), safe=_PATH_SAFE) for segment in parts.path.split("/")
    ]
    path = "/".join(segments).rstrip("/")
    query = f"?{parts.query}" if parts.query else ""
    return f"{scheme}://{authority}{path or '/'}{query}"


def addresses_named_in(text: str) -> frozenset[str]:
    """Every page address `text` names, each as :func:`page_address` spells it.

    A URL counts as written. A domain written without a scheme is read as
    `https://`, so a bare `example.com` names its root page and nothing under it.
    An email address names no page.
    """
    found: set[str] = set()
    for match in _WITH_SCHEME.finditer(text):
        address = page_address(_trimmed(match.group()))
        if address is not None:
            found.add(address)
    rest = _WITH_SCHEME.sub(" ", text)
    for match in _BARE.finditer(rest):
        host, port, path = match.group(1), match.group(2) or "", match.group(3) or ""
        address = page_address(_trimmed(f"https://{host}{port}{path}"))
        if address is not None:
            found.add(address)
    return frozenset(found)


def _wire_host(host: str) -> str | None:
    if ":" in host:
        return host.lower()
    try:
        legacy = host.encode("idna").decode("ascii").lower()
        if host.isascii():
            return legacy
        wire = httpx.URL(f"http://{host}/").raw_host.decode("ascii")
    except UnicodeError, httpx.InvalidURL:
        return None
    # Python's codec is IDNA 2003 and the HTTP client encodes with IDNA 2008, which
    # spell some names differently: such a host would match one and reach the other.
    return wire if wire == legacy else None


def _trimmed(url: str) -> str:
    """A URL without the punctuation of the sentence it ended.

    A closing bracket stays when the URL opened it, as a Wikipedia title does.
    """
    while url[-1] in _TRAILING or (
        url[-1] in _CLOSERS and url.count(_CLOSERS[url[-1]]) < url.count(url[-1])
    ):
        url = url[:-1]
    return url
