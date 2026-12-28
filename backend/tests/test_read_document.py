"""Who is offered `read_document`, and what it says when it cannot read (#4304)."""

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from pydantic_ai import ModelRetry, RunContext
from pydantic_ai.models.test import TestModel
from pydantic_ai.usage import RunUsage

from app.agents.capabilities._registry import CapabilityBuildContext, get
from app.agents.capabilities.knowledge._toolset import build_knowledge_toolset
from app.agents.deps import AgentDeps
from app.agents.isolation import LIVE_IN_ISOLATION
from app.agents.spec import CapabilityBinding
from app.services.embed_session import source_names

pytestmark = pytest.mark.anyio


def _tools(config: dict[str, object]) -> set[str]:
    definition = get("knowledge")
    built = definition.builder(
        CapabilityBuildContext(
            binding=CapabilityBinding(capability_id="knowledge", config=config),
            config=definition.validate_config(config),
            resources={"kb_collection_names": ["kb"]},
            secret=None,
        )
    )
    assert built is not None
    return set(built.get_toolset().tools)


@pytest.mark.security
async def test_an_agent_published_before_gains_no_tool() -> None:
    """It may need approval to search, and a new tool would come without one."""
    assert _tools({}) == {"search_documents", "view_picture"}
    assert _tools({"read_documents": True}) == {
        "search_documents",
        "view_picture",
        "read_document",
    }


async def test_reading_works_in_an_isolated_run() -> None:
    assert "capability:knowledge.read_document" in LIVE_IN_ISOLATION


def _ctx(deps: AgentDeps) -> RunContext[AgentDeps]:
    return RunContext(deps=deps, model=TestModel(), usage=RunUsage(), retry=0, max_retries=1)


async def test_nothing_is_read_without_a_base_or_an_organization() -> None:
    read = build_knowledge_toolset(default_top_k=5, read_documents=True).tools["read_document"]
    for deps in (AgentDeps(organization_id=uuid4()), AgentDeps(kb_collection_names=["kb"])):
        assert "No knowledge base" in await read.function(_ctx(deps), document="x")


async def test_an_outage_asks_for_another_try() -> None:
    read = build_knowledge_toolset(default_top_k=5, read_documents=True).tools["read_document"]
    service = MagicMock(resolve_scope=AsyncMock(side_effect=RuntimeError("down")))
    deps = AgentDeps(kb_collection_names=["kb"], organization_id=uuid4())
    with (
        patch(
            "app.agents.capabilities.knowledge._search.get_retrieval_service",
            return_value=service,
        ),
        pytest.raises(ModelRetry, match="temporarily unavailable"),
    ):
        await read.function(_ctx(deps), document="x")


def test_a_widget_names_what_was_read() -> None:
    told = "[1] Source: House rules.pdf, page 3 [kb]\n```\ntext\n```"
    assert source_names(told) == ["House rules.pdf"]
