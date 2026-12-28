"""Keep chat guidance aligned with the interactive formats the renderer accepts."""

import json

from app.agents.capabilities import ToolOverride
from app.agents.chat_presentation import with_chat_presentation
from app.agents.spec import AgentSpec, CapabilityBindingSpec


def test_a_plain_agent_can_offer_an_inline_control_without_borrowing_tools() -> None:
    original = AgentSpec(name="Planner", instructions="Answer in Polish.")
    guided = with_chat_presentation(original)

    assert original.instructions == "Answer in Polish."
    assert guided.instructions.startswith("Answer in Polish.\n\n## Intelligent UI")
    assert guided.capabilities == original.capabilities
    assert "`draw`" not in guided.instructions
    assert "`publish_artifact`" not in guided.instructions
    assert "`create_chart`" not in guided.instructions
    assert "sortable Markdown table" in guided.instructions
    assert "<details><summary>" in guided.instructions
    example = guided.instructions.split("```ui\n", 1)[1].split("\n```", 1)[0]
    assert json.loads(example) == {
        "type": "allocation",
        "label": "Design",
        "remainder": "Testing",
        "value": 24,
        "total": 40,
        "unit": "h",
    }


def test_chat_explains_valid_multi_share_and_offer_cards_without_claiming_a_reply() -> None:
    instructions = with_chat_presentation(AgentSpec(name="Planner")).instructions
    _, _, allocation, offers = instructions.split("```ui\n")
    split = json.loads(allocation.split("\n```")[0])
    assert split["type"] == "allocation"
    assert 3 <= len(split["items"]) <= 8
    assert sum(item["value"] for item in split["items"]) == split["total"]
    cards = json.loads(offers.split("\n```")[0])
    assert cards["type"] == "offers"
    assert 2 <= len(cards["options"]) <= 6
    assert "Never treat a choice as a reply or approval" in instructions


def test_only_enabled_visible_presentation_tools_are_suggested_by_their_effective_names() -> None:
    spec = AgentSpec(
        name="Analyst",
        capabilities=[
            CapabilityBindingSpec(id="charts", enabled=False),
            CapabilityBindingSpec(
                id="visuals", tool_overrides={"draw": ToolOverride(name="diagram")}
            ),
            CapabilityBindingSpec(
                id="artifacts",
                tool_overrides={"publish_artifact": ToolOverride(ui_visibility="private")},
            ),
            CapabilityBindingSpec(id="clock"),
        ],
    )
    instructions = with_chat_presentation(spec).instructions
    assert instructions.startswith("## Intelligent UI")
    assert "`diagram`" in instructions
    assert "`draw`" not in instructions
    assert "`publish_artifact`" not in instructions
    assert "`create_chart`" not in instructions
