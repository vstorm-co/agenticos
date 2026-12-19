"""Searching the public web, through whichever service the agent was given.

Five providers behind one payload. The payload is the point: every provider
returns the same `WebSearchResults` JSON, so the chat renders clickable titles
and domains whoever did the searching, and swapping Tavily for Brave is a
dropdown rather than a change to how results look.

Which one to use is a real decision, not a preference:

- **DuckDuckGo** needs no key and no account. It is the default because an
  agent that can search on the day it is created is worth more than one that
  waits for somebody to sign up for an API.
- **Tavily** is built for agents - results come back summarised rather than as
  raw snippets, which is what you want when the model is the reader.
- **Brave** runs an index of its own rather than reselling one, which matters
  if you care where the answers come from.
- **Exa** searches by meaning rather than keywords; better for "find companies
  doing X", worse for "what does Y cost".
- **Keenable** needs no key either: a keyless public endpoint, with an optional
  key for account-backed requests.

Provider-native search - the model provider doing the searching itself - is not
here. It is not an HTTP call we make; it is a capability the model runs with, so
it lives in `_capability.py` as Pydantic AI's own `WebSearch`.
"""

import json
import logging
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field, ValidationError

from app.agents.untrusted_text import unfenced

logger = logging.getLogger(__name__)

SearchProvider = Literal["duckduckgo", "tavily", "brave", "exa", "keenable"]

# Long enough for a slow index, short enough that a hung search does not hold a
# conversation open while somebody watches a spinner.
_TIMEOUT_SECONDS = 15.0

# What a snippet is trimmed to. Ten results at full length is most of a small
# model's context spent on text it will quote two sentences of.
_SNIPPET_CHARS = 1000

_client: httpx.AsyncClient | None = None


def _http() -> httpx.AsyncClient:
    """The shared client for the HTTP-based providers, built once and reused.

    A search tool called several times in one run hits the same provider each
    time, and a client per call threw the connection pool away before it was
    reused (#1263). Built lazily and rebuilt if it was closed; `close_http_client`
    closes it at shutdown. The timeout rides each request, so one client serves
    every provider.
    """
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient()
    return _client


async def close_http_client() -> None:
    """Close the shared search client at shutdown."""
    global _client
    if _client is not None and not _client.is_closed:
        await _client.aclose()
    _client = None


class WebSearchResult(BaseModel):
    """A single web search hit, as every provider is normalised into."""

    title: str
    url: str
    content: str
    score: float | None = None


class WebSearchResults(BaseModel):
    """Structured web search payload returned by the `web_search` tool."""

    kind: Literal["web_search"] = "web_search"
    query: str
    provider: SearchProvider = "duckduckgo"
    results: list[WebSearchResult] = Field(default_factory=list)


class SearchUnavailable(Exception):
    """The provider cannot be reached, or was never configured.

    Raised rather than returned, so the caller decides what the model sees: an
    error in the same shape as a successful search is one the model reads as
    "nothing was found".
    """


def _unavailable(provider: str, exc: Exception) -> str:
    """What a failed provider call may tell the model, for an exception it may not.

    A search SDK puts the failing request in its message, so `str(exc)` routinely
    holds an endpoint and a query string with a key in it. On the model's last
    attempt `steer` *returns* this text rather than raising it, and a returned
    string is stored and streamed verbatim - the retry prompt is replaced with a
    notice (#681, #695), a return is the tool's own answer and is not. So only the
    class name travels, which still says whether the upstream timed out or refused
    the credential; the exception's own text stays in the `logger.exception` beside
    the raise. Same rule, and the same reason, as `app/services/rag/failures.py`.
    """
    return (
        f"{provider} search is unavailable ({type(exc).__name__}). "
        "The server log has the full error."
    )


async def search(
    query: str,
    *,
    provider: SearchProvider,
    api_key: str | None,
    max_results: int,
    objective: str | None = None,
) -> WebSearchResults:
    """Run one search and normalise it. Keenable can rerank by objective.

    Raises:
        SearchUnavailable: If the provider needs a key it does not have, its
            package is missing, or the request failed.
    """
    capped = max(1, min(max_results, 10))
    if provider == "duckduckgo":
        results = await _duckduckgo(query, capped)
    elif provider == "tavily":
        results = await _tavily(query, capped, _require_key(api_key, "Tavily"))
    elif provider == "brave":
        results = await _brave(query, capped, _require_key(api_key, "Brave Search"))
    elif provider == "keenable":
        results = await _keenable(query, capped, api_key, objective=objective)
    else:
        results = await _exa(query, capped, _require_key(api_key, "Exa"))
    return WebSearchResults(query=query, provider=provider, results=results)


def _require_key(api_key: str | None, name: str) -> str:
    if not api_key:
        raise SearchUnavailable(
            f"{name} needs an API key. Select one in the agent's web search settings."
        )
    return api_key


def _hit(title: Any, url: Any, content: Any, score: Any = None) -> WebSearchResult:
    """One result, from whatever shape the provider used for it."""
    return WebSearchResult(
        title=str(title or "Untitled"),
        url=str(url or ""),
        content=str(content or "")[:_SNIPPET_CHARS],
        score=float(score) if isinstance(score, int | float) else None,
    )


async def _duckduckgo(query: str, max_results: int) -> list[WebSearchResult]:
    """The keyless default.

    The client is synchronous and does network I/O, so it runs in a worker
    thread: calling it inline would stall the event loop - and therefore every
    other conversation on the process - for as long as the search takes.
    """
    try:
        from ddgs import DDGS
        from ddgs.exceptions import DDGSException
    except ImportError as exc:  # pragma: no cover - shipped as a hard dependency
        raise SearchUnavailable(
            "DuckDuckGo search is unavailable: the 'ddgs' package is not installed."
        ) from exc

    # The submodule by name: `import anyio` alone does not bind `anyio.to_thread`,
    # and the attribute only resolves at runtime because something else in the
    # process imported it first.
    from anyio import to_thread

    def _run() -> list[dict[str, Any]]:
        with DDGS() as client:
            return list(client.text(query, max_results=max_results))

    try:
        rows = await to_thread.run_sync(_run)
    except Exception as exc:
        # DDGS uses this exact sentinel only when it has neither hits nor an upstream error.
        if isinstance(exc, DDGSException) and str(exc) == "No results found.":
            return []
        logger.exception("DuckDuckGo search failed")
        raise SearchUnavailable(_unavailable("DuckDuckGo", exc)) from exc

    return [
        _hit(row.get("title"), row.get("href") or row.get("url"), row.get("body")) for row in rows
    ]


async def _tavily(query: str, max_results: int, api_key: str) -> list[WebSearchResult]:
    """Tavily, which summarises for a reader that is a model."""
    try:
        from tavily import AsyncTavilyClient
    except ImportError as exc:
        raise SearchUnavailable(
            "Tavily search is unavailable: the 'tavily-python' package is not installed."
        ) from exc

    try:
        response = await AsyncTavilyClient(api_key=api_key).search(
            query=query, max_results=max_results
        )
    except Exception as exc:
        logger.exception("Tavily search failed")
        raise SearchUnavailable(_unavailable("Tavily", exc)) from exc

    return [
        _hit(row.get("title"), row.get("url"), row.get("content"), row.get("score"))
        for row in response.get("results", [])
    ]


async def _brave(query: str, max_results: int, api_key: str) -> list[WebSearchResult]:
    """Brave, reached over plain HTTP - the SDK adds nothing over one GET."""
    try:
        response = await _http().get(
            "https://api.search.brave.com/res/v1/web/search",
            params={"q": query, "count": max_results},
            headers={"Accept": "application/json", "X-Subscription-Token": api_key},
            timeout=_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        payload = response.json()
    except Exception as exc:
        logger.exception("Brave search failed")
        raise SearchUnavailable(_unavailable("Brave", exc)) from exc

    return [
        _hit(row.get("title"), row.get("url"), row.get("description"))
        for row in payload.get("web", {}).get("results", [])[:max_results]
    ]


async def _exa(query: str, max_results: int, api_key: str) -> list[WebSearchResult]:
    """Exa, which searches by meaning. `text` is requested so there is a snippet."""
    try:
        response = await _http().post(
            "https://api.exa.ai/search",
            json={
                "query": query,
                "numResults": max_results,
                "contents": {"text": {"maxCharacters": _SNIPPET_CHARS}},
            },
            headers={"Content-Type": "application/json", "x-api-key": api_key},
            timeout=_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        payload = response.json()
    except Exception as exc:
        logger.exception("Exa search failed")
        raise SearchUnavailable(_unavailable("Exa", exc)) from exc

    return [
        _hit(row.get("title"), row.get("url"), row.get("text"), row.get("score"))
        for row in payload.get("results", [])[:max_results]
    ]


class _KeenableHit(BaseModel):
    title: str | None = None
    url: str | None = None
    snippet: str | None = None
    description: str | None = None


class _KeenableResponse(BaseModel):
    results: list[_KeenableHit]


async def _keenable(
    query: str, max_results: int, api_key: str | None, *, objective: str | None
) -> list[WebSearchResult]:
    """Use query-relevant snippets, with the deprecated description as a fallback."""
    headers = {"Content-Type": "application/json", "X-Keenable-Title": "AgenticOS"}
    url = "https://api.keenable.ai/v1/search/public"
    if api_key:
        headers["X-API-Key"] = api_key
        url = "https://api.keenable.ai/v1/search"
    body: dict[str, str | int] = {
        "query": query,
        "max_results": max_results,
        "snippet_max_length": _SNIPPET_CHARS,
    }
    if objective is not None and (trimmed_objective := objective.strip()):
        body["objective"] = trimmed_objective
    try:
        response = await _http().post(
            url,
            json=body,
            headers=headers,
            timeout=_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        payload = _KeenableResponse.model_validate(response.json())
    except (httpx.HTTPError, ValueError) as exc:
        logger.exception("Keenable search failed")
        raise SearchUnavailable(_unavailable("Keenable", exc)) from exc

    return [
        _hit(row.title, row.url, row.snippet or row.description)
        for row in payload.results[:max_results]
        if row.url
    ]


def parse_web_search(result: str) -> WebSearchResults | None:
    """Parse a `web_search` tool result back into a model, fenced as data or from before.

    Returns None when the result is an error or a plain string rather than a
    structured payload - the frontend and channel layers fall back to text.
    """
    try:
        payload = json.loads(unfenced(result))
    except json.JSONDecodeError, TypeError:
        return None
    if not isinstance(payload, dict) or payload.get("kind") != "web_search":
        return None
    try:
        return WebSearchResults.model_validate(payload)
    except ValidationError:
        return None
