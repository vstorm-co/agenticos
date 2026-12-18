"""`outlook.message.mark` - registration and nothing else.

See `_handler.py` and `README.md`.
"""

from app.workflows._registry import register
from app.workflows.contracts.definition import NodeDefinition, Port
from app.workflows.nodes.outlook_message_mark._handler import (
    OutlookMessageMarkInput,
    OutlookMessageMarkOutput,
    handle,
)

register(
    NodeDefinition(
        id="outlook.message.mark",
        version=1,
        name="Mark a message",
        category="outlook",
        description="Add categories to a message in the organization's Outlook mailbox, "
        "mark it read or unread, or move it to a folder.",
        kind="action",
        config_schema=None,
        input_schema=OutlookMessageMarkInput,
        output_schema=OutlookMessageMarkOutput,
        ports=(
            Port(id="in", label="In", kind="input", schema=None),
            Port(id="out", label="Out", kind="output", schema=OutlookMessageMarkOutput),
        ),
        effect_kind="write",
        # Categories are merged, read is a state, and the message keeps its immutable
        # id in its new folder: a repeat changes nothing a first attempt did not.
        retry_guarantee="idempotent",
        handler=handle,
    )
)
