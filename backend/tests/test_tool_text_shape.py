"""One shape for what every tool tells the model, whoever wrote the tool.

A tool implemented here reaches the model through its docstring, and pydantic-ai
wraps a `Returns:` section in `<summary>` and `<returns>` on the way. A tool that
comes from a library is registered with an explicit `description=`, which takes
that path away - so its text goes through `ToolText`, which renders what the
framework would have rendered.

These tests are what stops the two drifting: one pins `ToolText` against a tool
the framework builds itself, and the rest assert that every tool this deployment
offers says what it returns, whichever of the two routes it took.
"""

from unittest.mock import MagicMock

import pytest
from pydantic_ai.toolsets import FunctionToolset

from app.agents.capabilities import all_capabilities, load_builtins
from app.agents.capabilities._registry import CapabilityBinding, build, get
from app.agents.capabilities._tool_text import ToolText
from app.services.capability_contracts import probe_context, tool_contracts

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _builtins_loaded() -> None:
    load_builtins()


async def _described(capability_id: str, config: dict[str, object] | None = None) -> dict[str, str]:
    """Every tool one capability offers, and the text the model reads for it."""
    built = build([CapabilityBinding(capability_id=capability_id, config=config or {})])
    toolset = built[0].get_toolset()
    assert toolset is not None
    tools = await toolset.get_tools(probe_context(built[0]))
    return {name: tool.tool_def.description or "" for name, tool in tools.items()}


class TestTheShapeIsTheFrameworksOwn:
    def test_tool_text_matches_a_tool_pydantic_ai_renders_itself(self) -> None:
        """Pinned against the framework, not a literal: it moves, this fails."""
        native: FunctionToolset[None] = FunctionToolset()

        @native.tool_plain
        def demo() -> str:
            """Do a thing.

            A second paragraph of usage.

            Returns:
                One line per entry.
            """
            return ""  # pragma: no cover - never called, only described

        rendered = ToolText(
            summary="Do a thing.",
            usage="A second paragraph of usage.",
            returns="One line per entry.",
        ).render()

        assert rendered == native.tools["demo"].tool_def.description

    def test_a_text_with_nothing_to_report_is_left_as_prose(self) -> None:
        """No `Returns:` section, no tags - which is what the framework does."""
        assert ToolText(summary="Do a thing.", usage="Carefully.").render() == (
            "Do a thing.\n\nCarefully."
        )

    def test_the_dynamic_half_lands_inside_the_summary(self) -> None:
        """Appended past the closing tag, the tags bracket half the text."""
        rendered = ToolText(summary="Do a thing.", returns="A line.").render("Models: gpt-5.4")

        assert "Models: gpt-5.4</summary>" in rendered


class TestEveryToolSaysWhatItReturns:
    """Whoever wrote the tool, the model is told what comes back."""

    @pytest.mark.parametrize(
        ("capability_id", "config"),
        [
            ("charts", None),
            ("sandbox", None),
            ("code_execution", None),
            ("web_research", None),
            ("web_fetch", None),
            ("planning", {"enable_subtasks": True}),
            ("tool_output_limits", None),
            ("browser_use", None),
        ],
    )
    async def test_the_capabilitys_tools_carry_a_return_shape(
        self, capability_id: str, config: dict[str, object] | None
    ) -> None:
        described = await _described(capability_id, config)

        assert described
        assert all("<returns>" in text for text in described.values()), capability_id

    async def test_the_context_tools_carry_one(self) -> None:
        from app.agents.capabilities.context._toolset import ContextItem, ContextToolset

        toolset = ContextToolset(
            [
                ContextItem(
                    name="glossary", description="terms", content="c", mode="link", format="md"
                )
            ]
        )

        assert all(
            "<returns>" in (tool.tool_def.description or "") for tool in toolset.tools.values()
        )

    async def test_the_knowledge_tool_carries_one(self) -> None:
        from app.agents.capabilities.knowledge._toolset import build_knowledge_toolset

        toolset = build_knowledge_toolset(default_top_k=5)

        assert all(
            "<returns>" in (tool.tool_def.description or "") for tool in toolset.tools.values()
        )

    async def test_the_channel_tools_carry_one(self) -> None:
        from app.agents.capabilities.channel_tools._toolset import build_channel_toolset

        toolset = build_channel_toolset(
            directory=MagicMock(),
            default_limit=20,
            tools=(
                "get_channel_info",
                "list_channel_members",
                "search_channels",
                "read_channel_history",
            ),
        )

        assert all(
            "<returns>" in (tool.tool_def.description or "") for tool in toolset.tools.values()
        )

    @pytest.mark.parametrize("per_run", [False, True])
    async def test_a_toolset_it_cannot_rewrite_is_refused_rather_than_left_alone(
        self, per_run: bool
    ) -> None:
        """Left alone, the model reads one text and the Builder shows another."""
        from dataclasses import dataclass
        from typing import Any

        from pydantic_ai.capabilities import AbstractCapability

        from app.agents.capabilities.tool_output_limits._capability import (
            MeteredToolOutputLimits,
        )

        @dataclass
        class _PerRun(AbstractCapability[Any]):
            def get_toolset(self) -> Any:
                return (lambda ctx: FunctionToolset()) if per_run else FunctionToolset()

        wrapped = MeteredToolOutputLimits(wrapped=_PerRun(id="per_run"))

        with pytest.raises(TypeError, match="read_tool_result"):
            wrapped.get_toolset()

    async def test_the_skills_tool_carries_one(self) -> None:
        """A third party's library, this deployment's answer to "what do I get"."""
        from app.agents.capabilities.skills._capability import SKILL_TEXTS, Skills
        from app.db.models.skill import Skill, SkillResource

        skill = Skill(name="probe", description="d", content="c")
        skill.resources = [SkillResource(name="r.md", description="rd", content="rc")]
        toolset = Skills(skills=[skill]).get_toolset()

        assert toolset is not None
        assert set(toolset.tools) == set(SKILL_TEXTS)
        assert all(
            tool.description == SKILL_TEXTS[name].render() for name, tool in toolset.tools.items()
        )

    async def test_skills_that_ship_no_files_carry_no_tool_at_all(self) -> None:
        """Nothing to read means nothing to describe, not a tool that reads nothing."""
        from app.agents.capabilities.skills._capability import Skills
        from app.db.models.skill import Skill

        skill = Skill(name="probe", description="d", content="c")
        skill.resources = []

        assert Skills(skills=[skill]).get_toolset() is None

    async def test_a_skills_tool_we_have_no_text_for_keeps_the_librarys(self) -> None:
        """`run_skill_script` is excluded, not described - and may come back."""
        from pydantic_ai_skills import Skill as ToolkitSkill
        from pydantic_ai_skills import SkillResource as ToolkitResource
        from pydantic_ai_skills import SkillsCapability, SkillScript

        from app.agents.capabilities.skills._capability import SKILL_TEXTS, _describe

        # Built straight from the library, with the script tool this deployment
        # switches off - which is the only tool `_describe` is ever handed
        # without an answer for it. Two toolsets, because `_describe` edits in
        # place and the comparison needs one that it did not touch.
        probe = ToolkitSkill(
            name="probe",
            description="d",
            content="c",
            resources=[ToolkitResource(name="r.md", description="rd", content="rc")],
            scripts=[SkillScript(name="s.py", uri="file:///probe/s.py")],
        )
        untouched = SkillsCapability(skills=[probe]).get_toolset()
        described = SkillsCapability(skills=[probe]).get_toolset()
        assert untouched is not None
        assert described is not None
        _describe(described)

        extra = set(described.tools) - set(SKILL_TEXTS)
        assert extra
        assert all(
            described.tools[name].description == untouched.tools[name].description for name in extra
        )

    async def test_tool_search_carries_one(self) -> None:
        """The tool a model reaches for when it is already lost."""
        from app.agents.capabilities.tool_search._capability import SEARCH_TEXT, build_tool_search

        capability = build_tool_search("auto", max_results=10)

        assert SEARCH_TEXT.summary in capability.tool_description
        assert "at most 10 matches in total" in capability.tool_description
        assert "<returns>" in SEARCH_TEXT.render()


class TestTheBuilderReadsWhatTheModelReads:
    """A contract is the whole text; the catalog entry is its first sentence."""

    async def test_every_capability_that_builds_reports_its_tools(self) -> None:
        """An unreadable toolset shows the catalog one-liner and logs, silently."""
        from app.services.capability_contracts import tool_contracts

        contracts = await tool_contracts()

        for capability_id in ("context", "tool_output_limits", "planning", "sandbox", "charts"):
            assert contracts.get(capability_id), capability_id

    async def test_the_contract_opens_with_the_sentence_the_catalog_shows(self) -> None:
        """Two copies drift; the Builder must not paraphrase what the model reads."""
        from app.agents.capabilities._registry import all_capabilities
        from app.services.capability_contracts import tool_contracts

        contracts = await tool_contracts()

        for definition in all_capabilities():
            for tool in definition.tools:
                contract = contracts.get(definition.id, {}).get(tool.id)
                if contract is None:
                    continue
                assert contract.description.startswith(
                    f"<summary>{tool.description}"
                ) or contract.description.startswith(tool.description), f"{definition.id}.{tool.id}"


class TestEveryCapabilityHasContracts:
    """A capability the prober cannot build shows the Builder a one-liner.

    `tool_contracts` builds each capability with a stub so the Builder can show
    what the model actually reads, and falls back to the catalog's summary when a
    build returns `None`. A capability whose key is required *unconditionally*
    returns `None` without one - so a keyed capability showed one sentence beside a
    checkbox while the model was reading six, and an author reworded a tool from a
    value that was never sent (#1473).
    """

    async def test_a_capability_needing_a_key_still_reports_its_tools(self) -> None:
        load_builtins()
        contracts = await tool_contracts()

        assert set(contracts["image_generation"]) == {"generate_image"}

    async def test_the_contract_is_what_the_model_reads_not_the_catalog_summary(self) -> None:
        load_builtins()
        remember = (await tool_contracts())["image_generation"]["generate_image"]
        declared = next(
            tool.description
            for tool in get("image_generation").tools
            if tool.id == "generate_image"
        )

        assert remember.description.startswith("<summary>")
        assert declared in remember.description
        assert len(remember.description) > len(declared)

    async def test_every_registered_capability_with_tools_has_them(self) -> None:
        """One assertion for the whole registry, so the next capability that needs a
        credential to build fails here rather than silently showing a summary."""
        load_builtins()
        contracts = await tool_contracts()
        missing = [
            definition.id
            for definition in all_capabilities()
            if definition.tools and not contracts.get(definition.id)
        ]

        assert missing == [], (
            "these capabilities offer tools the Builder cannot describe; give the "
            "documentation prober whatever their build needs"
        )


@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize("available", [False, True])
async def test_documentation_resolves_a_context_dependent_toolset(
    asynchronous: bool, available: bool
) -> None:
    from dataclasses import replace

    from app.services.capability_contracts import _contracts_for

    toolset = FunctionToolset()
    toolset.add_function(lambda: "unused", name="probe", description="A described tool")
    built = MagicMock()

    async def resolve(_ctx: object) -> object:
        return toolset if available else None

    built.get_toolset.return_value = (
        resolve if asynchronous else lambda _ctx: toolset if available else None
    )
    definition = replace(get("external_acp"), builder=MagicMock(return_value=built))
    result = await _contracts_for(definition)
    assert set(result) == ({"probe"} if available else set())


async def test_invalid_toolset_contract_is_reported_instead_of_inventing_tool_documentation() -> (
    None
):
    from dataclasses import replace

    from app.services.capability_contracts import _contracts_for

    built = MagicMock()
    built.get_toolset.return_value = object()
    definition = replace(get("external_acp"), builder=MagicMock(return_value=built))
    with pytest.raises(TypeError, match="requires a toolset"):
        await _contracts_for(definition)
