"""Knowledge capability - search the collections an agent is bound to."""

from app.agents.capabilities._registry import (
    CapabilityBuildContext,
    CapabilityToolInfo,
    register,
)
from app.agents.capabilities.knowledge._capability import Knowledge, KnowledgeConfig
from app.agents.capabilities.knowledge._log import (
    KNOWLEDGE_SEARCH_LOG_RESOURCE,
    FoundPassage,
    KnowledgeSearchLog,
)
from app.agents.capabilities.knowledge._search import (
    reset_retrieval_service,
    search_knowledge_base,
)
from app.services.rag.models import ParentContextMode

__all__ = [
    "KNOWLEDGE_SEARCH_LOG_RESOURCE",
    "FoundPassage",
    "Knowledge",
    "KnowledgeConfig",
    "KnowledgeSearchLog",
    "reset_retrieval_service",
    "search_knowledge_base",
]


@register(
    id="knowledge",
    read_only=True,
    name="Knowledge search",
    category="knowledge",
    description="Search the collections this agent is connected to and cite the sources.",
    # Declared under the id approval is keyed by. A binding may rename it for
    # its own model through `tool_overrides`; the gate resolves the id back to
    # that name, so the two cannot disagree.
    tools=(
        CapabilityToolInfo(
            id="search_documents",
            description=(
                "Search the organization's documents for passages relevant to a question."
            ),
        ),
        CapabilityToolInfo(
            id="view_picture",
            description="Open a picture from a document, to look at it and show it to the user.",
        ),
        CapabilityToolInfo(
            id="read_document",
            description="Read on in one document, from a place in it.",
        ),
    ),
    config_schema=KnowledgeConfig,
    tunable=True,
    scopes=("knowledge:read",),
)
def _build(ctx: CapabilityBuildContext) -> Knowledge | None:
    """Build the capability, or nothing when no collection is bound.

    An agent with knowledge search but no collections would advertise a tool
    that always returns empty - worse than not having it, because the model
    keeps trying.
    """
    if not ctx.resources.get("kb_collection_names"):
        return None
    config = ctx.config if isinstance(ctx.config, KnowledgeConfig) else KnowledgeConfig()
    return Knowledge(
        default_top_k=config.default_top_k,
        self_query_enabled=config.self_query_enabled,
        query_analysis_mode=config.query_analysis_mode,
        query_analysis_max_variants=config.query_analysis_max_variants,
        parent_context=ParentContextMode(config.parent_context),
        read_documents=config.read_documents,
        search_log=ctx.resources.get(KNOWLEDGE_SEARCH_LOG_RESOURCE),
    )
