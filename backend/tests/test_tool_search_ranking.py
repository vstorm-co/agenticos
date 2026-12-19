"""Discovery must retain each requested operation, including long MCP descriptions."""

from pydantic_ai.models.test import TestModel
from pydantic_ai.tools import RunContext, ToolDefinition
from pydantic_ai.usage import RunUsage

from app.agents.capabilities.tool_search._ranking import rank_tools


def test_search_and_fetch_queries_each_reveal_the_requested_operation() -> None:
    ctx = RunContext(deps=None, model=TestModel(), usage=RunUsage())
    tools = [
        ToolDefinition(name="notion_notion-search", description="Search pages"),
        ToolDefinition(
            name="notion_notion-fetch",
            description=(
                "Retrieve a Notion page by URL or ID. "
                + "Pages contain Markdown, metadata, links and references. " * 60
            ),
        ),
        *[
            ToolDefinition(name=f"notion_notion-{action}", description="Search Notion pages")
            for action in (
                "get-users",
                "update-page",
                "memory-search",
                "search-agents",
                "move-pages",
            )
        ],
    ]

    found = rank_tools(ctx, ["notion search", "notion fetch page"], tools)

    assert list(found[:2]) == ["notion_notion-search", "notion_notion-fetch"]
    assert len(found) == len(set(found))
    assert set(found) <= {tool.name for tool in tools}


def test_an_exact_operation_is_not_outvoted_by_a_broad_second_query() -> None:
    ctx = RunContext(deps=None, model=TestModel(), usage=RunUsage())
    tools = [ToolDefinition(name="docs_fetch", description="Fetch a document. " * 100)]
    tools.extend(
        ToolDefinition(name=f"search_{index}", description="Search a document")
        for index in range(10)
    )

    assert rank_tools(ctx, ["docs_fetch", "search document"], tools)[0] == "docs_fetch"


def test_each_query_surfaces_its_qualified_platform_operation_within_the_top_three() -> None:
    ctx = RunContext(deps=None, model=TestModel(), usage=RunUsage())
    tools = [
        ToolDefinition(name=f"agenticos_{name}", description=description)
        for name, description in (
            ("create_dataset", "Create a versioned test dataset. " * 80),
            ("create_eval_suite", "Create eval suite"),
            ("get_workflow_definition_node", "Read one draft node"),
            ("get_workflow_node", "Read a step's contract"),
            ("ensure_task_board", "Get or create a task board"),
        )
    ]
    assert rank_tools(
        ctx, ["create eval dataset", "get workflow node", "create task board"], tools
    )[:3] == [
        "agenticos_create_dataset",
        "agenticos_get_workflow_node",
        "agenticos_ensure_task_board",
    ]
    assert rank_tools(ctx, ["create eval suite"], tools)[0] == "agenticos_create_eval_suite"
