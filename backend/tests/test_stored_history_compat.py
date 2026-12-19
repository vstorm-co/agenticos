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

The rollback fixture is the same history written by 2.81 and read back by 2.80,
the version a deployment returns to. Write it on 2.81, then read it on 2.80:

    uv run -q python -I -c "import sys; sys.path.insert(0, 'tests'); \
        import test_stored_history_compat as t; t.print_fixture()" > /tmp/written.json
    uv run -q --no-project --with pydantic-ai-slim==2.80.0 python -I -c "import sys; \
        sys.path.insert(0, 'tests'); import test_stored_history_compat as t; \
        t.print_read_back('/tmp/written.json')" > tests/fixtures/model_history_written_on_2_81_read_on_2_80.json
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

_FIXTURES = Path(__file__).parent / "fixtures"
_STORED_ON_2_76 = _FIXTURES / "model_history_pydantic_ai_2_76.json"
_ROLLED_BACK_TO_2_80 = _FIXTURES / "model_history_written_on_2_81_read_on_2_80.json"
# Optional `ModelResponse` fields that 2.78-2.80 added and an older reader ignores.
_ADDED_SINCE_2_76 = frozenset({"duration", "pricing_provider", "request_timestamp"})
# Optional part fields that 2.81 added and an older reader ignores.
_PART_FIELDS_ADDED_SINCE_2_80 = frozenset({"answered_by"})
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


def print_read_back(written: str) -> None:
    """Print a history another version wrote, as the installed Pydantic AI reads it back."""
    data = json.loads(Path(written).read_text())
    reloaded = ModelMessagesTypeAdapter.dump_python(
        ModelMessagesTypeAdapter.validate_python(data["history"]), mode="json"
    )
    fixture = {
        "written_by": data["pydantic_ai_slim"],
        "read_by": version("pydantic-ai-slim"),
        "history": data["history"],
        "reloaded": reloaded,
    }
    json.dump(fixture, sys.stdout, indent=1)


def _stored() -> dict[str, object]:
    return json.loads(_STORED_ON_2_76.read_text())


def _without_new_part_fields(history: list[dict[str, object]]) -> list[dict[str, object]]:
    return [
        {
            **message,
            "parts": [
                {
                    key: value
                    for key, value in part.items()
                    if key not in _PART_FIELDS_ADDED_SINCE_2_80
                }
                for part in message["parts"]
            ],
        }
        for message in history
    ]


def _without_added_fields(history: list[dict[str, object]]) -> list[dict[str, object]]:
    return [
        {key: value for key, value in message.items() if key not in _ADDED_SINCE_2_76}
        if message["kind"] == "response"
        else message
        for message in _without_new_part_fields(history)
    ]


def test_a_history_stored_on_2_76_reads_back_as_2_76_read_it() -> None:
    """The upgrade changes nothing about how a stored history is read.

    Compared with what 2.76 itself read, not with the stored JSON: a reader of
    either version already turns the deprecated `retry-prompt` part into a
    `tool-return` with the outcome `retried`.
    """
    stored = _stored()

    assert stored["pydantic_ai_slim"] == "2.76.0"
    reloaded = ModelMessagesTypeAdapter.validate_python(stored["history"])
    read_now = ModelMessagesTypeAdapter.dump_python(reloaded, mode="json")
    assert _without_added_fields(read_now) == stored["reloaded"]


def test_the_same_history_is_written_as_2_76_wrote_it_plus_unset_new_fields() -> None:
    """Only optional fields are new, and a history that never set them writes them empty."""
    written = ModelMessagesTypeAdapter.dump_python(_history(), mode="json")

    assert _without_added_fields(written) == _stored()["history"]
    for message in written:
        if message["kind"] == "response":
            assert {key: message[key] for key in _ADDED_SINCE_2_76} == dict.fromkeys(
                _ADDED_SINCE_2_76
            )
        for part in message["parts"]:
            assert all(part.get(key) is None for key in _PART_FIELDS_ADDED_SINCE_2_80)


def test_a_history_written_now_loads_on_2_80_after_a_rollback() -> None:
    """A deployment rolled back to 2.80 reads what this version stored, and loses only the new fields.

    `reloaded` is what a real 2.80 read from `history`, which this version still writes.
    """
    rolled_back = json.loads(_ROLLED_BACK_TO_2_80.read_text())
    read_now = ModelMessagesTypeAdapter.dump_python(
        ModelMessagesTypeAdapter.validate_python(rolled_back["history"]), mode="json"
    )

    assert rolled_back["read_by"] == "2.80.0"
    assert rolled_back["history"] == ModelMessagesTypeAdapter.dump_python(_history(), mode="json")
    assert rolled_back["reloaded"] == _without_new_part_fields(read_now)
