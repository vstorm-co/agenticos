"""A run history stored by an older Pydantic AI still loads, and loses nothing.

Run histories, durable checkpoints and fork summaries are stored as
`ModelMessagesTypeAdapter` JSON and read back by whatever Pydantic AI the
deployment runs after an upgrade. The fixture was written by Pydantic AI 2.76
and covers each part kind those histories hold: prompts with inline and linked
media, thinking with a signature, tool and native tool calls and returns, a
retry prompt, a generated file, usage and provider details.

Regenerate it, on the version it is named after, from `backend/`:

    uv run -q --no-project --with pydantic-ai-slim==2.76.0 python -I -c \
        "import sys; sys.path.insert(0, 'tests'); import test_stored_history_compat as t; t.print_fixture()"
"""

import json
import sys
import warnings
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path

from pydantic_ai.exceptions import PydanticAIDeprecationWarning
from pydantic_ai.messages import (
    BinaryContent,
    FilePart,
    ImageUrl,
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    NativeToolCallPart,
    NativeToolReturnPart,
    RetryPromptPart,
    SystemPromptPart,
    TextPart,
    ThinkingPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.usage import RequestUsage

_STORED_ON_2_76 = Path(__file__).parent / "fixtures" / "model_history_pydantic_ai_2_76.json"
_AT = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8


def _history() -> list[ModelMessage]:
    with warnings.catch_warnings():
        # Deprecated in favour of `ToolReturnPart(outcome="retried")`, and still in
        # every history stored before that, which is what this file is about.
        warnings.simplefilter("ignore", PydanticAIDeprecationWarning)
        retry = RetryPromptPart(
            content="Pass `path` as a string.",
            tool_name="read_file",
            tool_call_id="call-2",
            timestamp=_AT,
        )
    return [
        ModelRequest(
            parts=[
                SystemPromptPart(content="You are a careful assistant.", timestamp=_AT),
                UserPromptPart(
                    content=[
                        "Describe both.",
                        BinaryContent(data=_PNG, media_type="image/png"),
                        ImageUrl(url="https://example.com/a.png"),
                    ],
                    timestamp=_AT,
                ),
            ],
            instructions="Answer briefly.",
            run_id="run-1",
        ),
        ModelResponse(
            parts=[
                ThinkingPart(content="Two images.", signature="sig-1", provider_name="anthropic"),
                TextPart(content="Checking the file."),
                ToolCallPart(
                    tool_name="read_file",
                    args={"path": "a.txt", "offset": 2},
                    tool_call_id="call-1",
                ),
                NativeToolCallPart(
                    tool_name="web_search",
                    args={"query": "png"},
                    tool_call_id="b-1",
                    provider_name="anthropic",
                ),
                NativeToolReturnPart(
                    tool_name="web_search",
                    content=[{"url": "https://example.com"}],
                    tool_call_id="b-1",
                    provider_name="anthropic",
                    timestamp=_AT,
                ),
            ],
            usage=RequestUsage(input_tokens=120, output_tokens=30, cache_read_tokens=10),
            model_name="claude-test",
            timestamp=_AT,
            provider_name="anthropic",
            provider_details={"finish_reason": "tool_use"},
            provider_response_id="resp-1",
            finish_reason="tool_call",
            run_id="run-1",
        ),
        ModelRequest(
            parts=[
                ToolReturnPart(
                    tool_name="read_file",
                    content={"text": "2\thello"},
                    tool_call_id="call-1",
                    metadata={"bytes": 5},
                    timestamp=_AT,
                ),
                retry,
            ],
            run_id="run-1",
        ),
        ModelResponse(
            parts=[
                FilePart(content=BinaryContent(data=_PNG, media_type="image/png")),
                TextPart(content="Done."),
            ],
            usage=RequestUsage(input_tokens=200, output_tokens=5),
            model_name="claude-test",
            timestamp=_AT,
            finish_reason="stop",
            run_id="run-1",
        ),
    ]


def print_fixture() -> None:
    """Print the history as the installed Pydantic AI writes it, and as it reads it back."""
    stored = ModelMessagesTypeAdapter.dump_python(_history(), mode="json")
    reloaded = ModelMessagesTypeAdapter.dump_python(
        ModelMessagesTypeAdapter.validate_python(stored), mode="json"
    )
    fixture = {
        "pydantic_ai_slim": version("pydantic-ai-slim"),
        "history": stored,
        "reloaded": reloaded,
    }
    json.dump(fixture, sys.stdout, indent=1)


def _stored() -> dict[str, object]:
    return json.loads(_STORED_ON_2_76.read_text())


def test_a_history_stored_on_2_76_reads_back_as_2_76_read_it() -> None:
    """The upgrade changes nothing about how a stored history is read.

    Compared with what 2.76 itself read, not with the stored JSON: a reader of
    either version already turns the deprecated `retry-prompt` part into a
    `tool-return` with the outcome `retried`.
    """
    stored = _stored()

    assert stored["pydantic_ai_slim"] == "2.76.0"
    reloaded = ModelMessagesTypeAdapter.validate_python(stored["history"])
    assert ModelMessagesTypeAdapter.dump_python(reloaded, mode="json") == stored["reloaded"]


def test_the_same_history_is_written_as_2_76_wrote_it() -> None:
    """A history saved after the upgrade is one a deployment rolled back to 2.76 still reads."""
    assert ModelMessagesTypeAdapter.dump_python(_history(), mode="json") == _stored()["history"]
