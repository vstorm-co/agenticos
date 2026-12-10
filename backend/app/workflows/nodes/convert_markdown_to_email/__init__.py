"""`convert.markdown_to_email` - registration and nothing else. See `_handler.py` and `README.md`."""

from app.workflows._registry import register
from app.workflows.contracts.definition import NodeDefinition, Port
from app.workflows.nodes.convert_markdown_to_email._handler import (
    ConvertMarkdownToEmailInput,
    ConvertMarkdownToEmailOutput,
    handle,
)

__all__ = ["ConvertMarkdownToEmailInput", "ConvertMarkdownToEmailOutput"]

register(
    NodeDefinition(
        id="convert.markdown_to_email",
        version=1,
        name="Markdown to email",
        category="files",
        description="Turn Markdown into an email body, its table and document images attached inline.",
        kind="action",
        config_schema=None,
        input_schema=ConvertMarkdownToEmailInput,
        output_schema=ConvertMarkdownToEmailOutput,
        ports=(
            Port(id="in", label="In", kind="input", schema=None),
            Port(id="out", label="Out", kind="output", schema=ConvertMarkdownToEmailOutput),
        ),
        effect_kind="read",
        retry_guarantee="idempotent",
        handler=handle,
    )
)
