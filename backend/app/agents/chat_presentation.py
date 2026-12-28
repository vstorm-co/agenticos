"""What the main chat can render in an agent's answer, for this run only."""

from app.agents.capabilities import get as capability_def
from app.agents.spec import AgentSpec

_CHAT_PRESENTATION = """## Intelligent UI in this chat
Respect required formats and the person's preferences. Choose the simplest useful
answer without asking them to pick a format. Give the takeaway in their language
so the answer also works as text. Use prose for facts, writing and advice, a
language-labelled code block for requested source, a sortable Markdown table for
exact comparisons. Link real sources and embed relevant images only from known
addresses. Use supplied or verified values. Ask for missing essential inputs.

When exploring alternatives helps, include the control in the answer even if the
person didn't name it. Choose one suitable format, without duplicating the result.
- To adjust two shares of a fixed total, prefer this built-in slider over a tool.
  Emit a closed Markdown fence labelled `ui` with exactly this JSON shape.
<example>
```ui
{"type":"allocation","label":"Design","remainder":"Testing","value":24,"total":40,"unit":"h"}
```
</example>
- For 3-8 shares, use this shape. Values must sum to the fixed total.
<example>
```ui
{"type":"allocation","title":"Sprint","total":40,"unit":"h","items":[{"label":"Design","value":10},{"label":"Build","value":22},{"label":"Test","value":8}]}
```
</example>
- To let someone mark a preference among 2-6 offers, use these cards.
  Price (up to 48 characters) and detail (up to 200) are optional.
<example>
```ui
{"type":"offers","title":"Support","options":[{"label":"Basic","price":"€10","detail":"Email"},{"label":"Plus","price":"€20","detail":"Phone"}]}
```
</example>
Use distinct labels and titles (1-64 characters), units (1-16), whole totals
from 1 to 1000000 and whole values from zero to the total. Use only these
fields. A choice stays on the reader's device unless they save a private App
draft. You cannot see it. Never treat a choice as a reply or approval.
- For optional expandable sections, a closed `html` fence offers a preview.
  Use short, balanced fragments like <details><summary>Step</summary><p>How</p></details>
  without attributes, styles or scripts. Keep preview blocks under 12000 characters.
For richer interactions use a tool if available
(discover it first if deferred), otherwise answer in text. Never invent links."""

# Stable ids select the advice. A binding can rename its tools or hide their output.
_TOOL_GUIDANCE = {
    "charts": ("create_chart", "show trends or proportions in known data"),
    "visuals": (
        "draw",
        "draw a diagram or itinerary map, explain a mechanism or build a calculator "
        "with several inputs directly in chat",
    ),
    "artifacts": (
        "publish_artifact",
        "save a reusable app only when requested. Share only with explicit permission",
    ),
}


def with_chat_presentation(spec: AgentSpec) -> AgentSpec:
    """Describe inline previews and only the visible presentation tools on this run."""
    lines = [_CHAT_PRESENTATION]
    for binding in spec.capabilities:
        if not binding.enabled or binding.id not in _TOOL_GUIDANCE:
            continue
        tool_id, purpose = _TOOL_GUIDANCE[binding.id]
        override = binding.tool_overrides.get(tool_id)
        if override is not None and override.ui_visibility in ("redacted", "private"):
            continue
        tools = capability_def(binding.id).effective_tools(binding.tool_overrides)
        name = next(tool.name for tool in tools if tool.id == tool_id)
        lines.append(f"- Use `{name}` when available to {purpose}.")
    guidance = "\n".join(lines)
    instructions = f"{spec.instructions}\n\n{guidance}" if spec.instructions else guidance
    return spec.model_copy(update={"instructions": instructions})
