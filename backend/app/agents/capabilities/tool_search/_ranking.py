"""Portable BM25 ranking over the tools already authorized for this run."""

import json
import math
import re
from collections import Counter
from collections.abc import Sequence

from pydantic_ai.tools import RunContext, ToolDefinition


def _terms(text: str) -> list[str]:
    separated = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    return re.findall(r"[^\W_]+", separated.casefold())


def rank_tools(
    ctx: RunContext[object], queries: Sequence[str], tools: Sequence[ToolDefinition]
) -> Sequence[str]:
    """Rank matching identifiers, descriptions and argument schemas without model IO."""
    if not tools:
        return []
    query_terms = [terms for raw in queries if (terms := _terms(raw))]
    if not query_terms:
        return []
    documents = [
        Counter(
            _terms(
                f"{tool.name} {tool.name} {tool.name} {tool.description or ''} "
                f"{json.dumps(list(tool.parameters_json_schema.get('properties', {})), ensure_ascii=False)}"
            )
        )
        for tool in tools
    ]
    frequency = Counter(term for document in documents for term in document)
    average = sum(sum(document.values()) for document in documents) / len(documents)
    rankings: list[list[str]] = []
    for terms in query_terms:
        query = set(terms)
        scores: list[tuple[float, str]] = []
        for tool, document in zip(tools, documents, strict=True):
            length = sum(document.values())
            identifiers = _terms(tool.name)
            score = 0.0
            for term in query:
                count = document[term]
                if count:
                    rarity = math.log(
                        1 + (len(tools) - frequency[term] + 0.5) / (frequency[term] + 0.5)
                    )
                    score += rarity * count * 2.2 / (count + 1.2 * (0.25 + 0.75 * length / average))
                    # An operation named in a query must not lose to short,
                    # generic descriptions because its own contract is long.
                    if term in identifiers:
                        score += 4.0 * rarity
            if terms == identifiers or terms == identifiers[1:]:
                score += 100.0
            elif (
                identifiers[:1] == ["agenticos"]
                and len(identifiers) >= 3
                and set(identifiers[1:]) <= query
            ):
                # An optional qualifier in "create eval dataset" should not bury
                # the complete create_dataset operation under loosely related tools.
                score += 50.0
            if score > 0:
                scores.append((score, tool.name))
        rankings.append([name for _, name in sorted(scores, key=lambda item: (-item[0], item[1]))])

    # Queries describe separate operations. A shared top-k would let one broad
    # query consume every slot and hide the fetch needed after a search.
    found: dict[str, None] = {}
    for index in range(max(map(len, rankings))):
        for ranking in rankings:
            if index < len(ranking):
                found.setdefault(ranking[index], None)
    return list(found)
