"""Knowledge search over the collections an agent is bound to."""

from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.tools import AgentDepsT
from pydantic_ai.toolsets import AbstractToolset

from app.agents.capabilities.knowledge._log import KnowledgeSearchLog
from app.agents.capabilities.knowledge._toolset import build_knowledge_toolset
from app.services.rag.models import ParentContextMode
from app.services.rag.query_analysis import QueryAnalysisMode


class KnowledgeConfig(BaseModel):
    """Per-agent settings for knowledge search."""

    default_top_k: int = Field(
        title="Passages per search",
        default=5,
        ge=1,
        le=50,
        description="Passages returned when the model does not ask for a number",
        json_schema_extra={"x-advanced": True},
    )
    self_query_enabled: bool = Field(
        title="Infer filters from the question",
        default=False,
        description=(
            "Infer FA-039 business filters (source, document type, organizational "
            "unit, date range) from the natural-language query with an LLM when the "
            "model searches without naming any filter itself. Off by default. Each "
            "such search makes one extra model request, billed to the run. It can "
            "only narrow within the agent's tenant and collections, never widen."
        ),
    )
    query_analysis_mode: QueryAnalysisMode = Field(
        title="Query expansion",
        default="off",
        description=(
            "Optionally analyse and expand the query before retrieval to improve "
            "recall on short or fuzzy questions. Off by default. `multi_query` and "
            "`hyde` each make one extra model call"
        ),
        # Flat scalar/enum fields, and labels the Builder renders in the picker:
        # the values are spec format and cannot say what they do, and the guess
        # that costs money is the one that turns on an LLM mode unknowingly. Same
        # `x-enum-labels` mechanism as CompactionConfig.strategy.
        json_schema_extra={
            "x-enum-labels": {
                "off": "Off - search the query as written",
                "multi_query": "Multi-query - search rephrasings too (one model call)",
                "hyde": "HyDE - search a hypothetical answer's embedding (one model call)",
            }
        },
    )
    query_analysis_max_variants: int = Field(
        title="Rephrasings at most",
        default=3,
        ge=1,
        le=5,
        description=(
            "How many rephrasings `multi_query` may add, bounding its fan-out and "
            "cost. Ignored by the other modes"
        ),
        json_schema_extra={"x-advanced": True},
    )
    # A `Literal`, not the `ParentContextMode` enum: the Builder's schema form
    # renders a select only from an inline `enum`, and an enum class reaches the
    # JSON schema as a `$ref` it shows as a free-text box.
    parent_context: Literal["off", "window", "parent"] = Field(
        title="Include the surrounding text",
        default="off",
        description=(
            "Small-to-big retrieval: return each matched chunk with the text "
            "around it. Matching and ranking always run on the small chunks, the "
            "matched chunk is never shortened, and the added context is bounded."
        ),
        json_schema_extra={
            "x-enum-labels": {
                "off": "The matched passage alone",
                "window": "The matched passage with its neighbours in the document",
                "parent": "The matched passage with as much of its document as fits",
            }
        },
    )
    read_documents: bool = Field(
        title="Read on in a document",
        default=False,
        description=(
            "Gives the agent a tool that reads a document in order from a page a search "
            "found, for an answer that goes on over several pages. It reads only the "
            "knowledge bases the agent searches. If searching needs approval, set the same "
            "for this tool."
        ),
    )


@dataclass
class Knowledge(AbstractCapability[AgentDepsT]):
    """Lets an agent search its bound collections.

    Which collections are searchable is not configured here - it is part of the
    agent spec and resolved server-side, so the model cannot widen its own
    reach by asking for a different collection.

    What the tool is *called* is not configured here either, any more: a binding
    says that through `tool_overrides`, which every capability has and which
    the approval gate can see through. See `README.md`.

    ```python
    from pydantic_ai import Agent
    from app.agents.capabilities.knowledge import Knowledge

    agent = Agent('openai:gpt-4.1', capabilities=[Knowledge()])
    ```
    """

    default_top_k: int = 5
    self_query_enabled: bool = False
    query_analysis_mode: QueryAnalysisMode = "off"
    query_analysis_max_variants: int = 3
    parent_context: ParentContextMode = ParentContextMode.OFF
    read_documents: bool = False
    search_log: KnowledgeSearchLog | None = field(default=None, repr=False, compare=False)

    _toolset: AbstractToolset[Any] | None = field(
        default=None, init=False, repr=False, compare=False
    )

    def get_toolset(self) -> AbstractToolset[Any]:
        """The search toolset, built once per capability instance."""
        if self._toolset is None:
            self._toolset = build_knowledge_toolset(
                default_top_k=self.default_top_k,
                self_query_enabled=self.self_query_enabled,
                query_analysis_mode=self.query_analysis_mode,
                query_analysis_max_variants=self.query_analysis_max_variants,
                parent_context=self.parent_context,
                search_log=self.search_log,
                read_documents=self.read_documents,
            )
        return self._toolset
