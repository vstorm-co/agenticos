"""Measure Harness ConversationStore and StepPersistence beside AgenticOS's history checkpoint.

One synthetic dataset, no provider calls and no database of the product: every run is
a `FunctionModel`, the Harness stores write to SQLite files in a temporary directory,
and AgenticOS's side is the checkpoint its own code would store for the same messages,
serialized in memory. Everything is read back without changing what was saved.
"""

import argparse
import asyncio
import contextlib
import json
import os
import sqlite3
import sys
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from time import perf_counter
from typing import Any
from uuid import uuid4

from pydantic_ai import Agent, BinaryContent, Conversation
from pydantic_ai.conversation_store import ConversationConflict
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.usage import UsageLimits
from pydantic_ai_harness import StepPersistence
from pydantic_ai_harness.conversation_store import SqliteConversationStore
from pydantic_ai_harness.step_persistence import SqliteStepStore, continue_run, fork_run
from pydantic_ai_harness.step_persistence.recovery import inspect_recovery

from app.agents.ephemeral_media import dump_messages
from app.schemas.conversation import HistoryCheckpoint, HistoryProvenance
from app.services.message_history import bounded_stored_history, without_standing_instructions

INSTRUCTIONS = "Answer from the lookup tool. " + "Follow the house style guide. " * 70
PROVENANCE = HistoryProvenance(agent_id=uuid4(), configuration_digest="0" * 64)
IMAGE = BinaryContent(data=bytes(range(256)) * 800, media_type="image/png")
_COUNTS = {
    "conversation_records": "SELECT count(*) FROM conversation_records",
    "conversation_entries": "SELECT count(*) FROM conversation_entries",
    "conversation_messages": "SELECT count(*) FROM conversation_messages",
    "conversation_branches": "SELECT count(*) FROM conversation_branches",
    "media": "SELECT count(*) FROM media",
    "runs": "SELECT count(*) FROM runs",
    "events": "SELECT count(*) FROM events",
    "snapshots": "SELECT count(*) FROM snapshots",
    "snapshot_messages": "SELECT count(*) FROM snapshot_messages",
    "snapshot_message_refs": "SELECT count(*) FROM snapshot_message_refs",
    "tool_effects": "SELECT count(*) FROM tool_effects",
}


@dataclass
class Dataset:
    """The shape of the synthetic conversations.

    Attributes:
        conversations: How many conversations each store receives.
        turns: Turns per conversation; each is a prompt, a tool call, its result and an answer.
        image_every: Every n-th prompt carries a 200 KiB image; 0 for none.
        forks: Conversations forked at their midpoint.
    """

    conversations: int
    turns: int
    image_every: int
    forks: int


@dataclass
class Measured:
    """What one dataset produced, for the report."""

    rows: dict[str, int] = field(default_factory=dict)
    numbers: dict[str, Any] = field(default_factory=dict)


def _answering(turn: int) -> Callable[[list[ModelMessage], AgentInfo], ModelResponse]:
    def respond(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        last = messages[-1].parts[-1]
        if isinstance(last, ToolReturnPart):
            return ModelResponse(
                parts=[TextPart(f"Turn {turn}: the record says {last.content[:40]}")]
            )
        return ModelResponse(
            parts=[ToolCallPart("lookup", {"key": f"k{turn}"}, tool_call_id=f"call_{turn}")]
        )

    return respond


def _agent(turn: int, capabilities: Sequence[Any] = ()) -> Agent[None, str]:
    agent = Agent(
        FunctionModel(_answering(turn)), instructions=INSTRUCTIONS, capabilities=list(capabilities)
    )

    @agent.tool_plain
    def lookup(key: str) -> str:
        return f"{key}: " + "a recorded fact about the account. " * 60

    return agent


def _prompt(turn: int, data: Dataset) -> str | list[str | BinaryContent]:
    text = f"Question {turn} about the account."
    if data.image_every and (turn + 1) % data.image_every == 0:
        return [text, IMAGE]
    return text


def checkpoint_bytes(messages: Sequence[ModelMessage]) -> int:
    """The bytes AgenticOS stores as `conversations.summary_messages` after a turn."""
    checkpoint = HistoryCheckpoint(version=1, provenance=PROVENANCE, messages=[])
    overhead = len(json.dumps(checkpoint.model_dump(mode="json"), ensure_ascii=False).encode())
    checkpoint.messages = bounded_stored_history(
        dump_messages(without_standing_instructions(messages)), overhead_bytes=overhead
    )
    return len(json.dumps(checkpoint.model_dump(mode="json"), ensure_ascii=False).encode())


def _rows(database: Path) -> dict[str, int]:
    with contextlib.closing(sqlite3.connect(database)) as connection:
        tables = [
            name
            for (name,) in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        ]
        return {
            name: connection.execute(_COUNTS[name]).fetchone()[0]
            for name in tables
            if name in _COUNTS
        }


def _size(database: Path) -> int:
    """The main file's bytes once vacuumed and with nothing left in its write-ahead log."""
    with contextlib.closing(sqlite3.connect(database)) as connection:
        connection.execute("VACUUM")
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return database.stat().st_size


def _p(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(q * len(ordered)))] * 1000, 2)


async def conversations(data: Dataset, directory: Path) -> Measured:
    """Save every turn to a ConversationStore and compute AgenticOS's checkpoint beside it."""
    database = directory / "conversations.db"
    connection = sqlite3.connect(database, check_same_thread=False)
    try:
        return await _conversations(data, database, SqliteConversationStore(connection=connection))
    finally:
        connection.close()


def _state(conversation: Conversation | None) -> tuple[Any, str]:
    assert conversation is not None
    return conversation.revision, json.dumps(dump_messages(conversation.messages), sort_keys=True)


async def _conversations(data: Dataset, database: Path, store: SqliteConversationStore) -> Measured:
    measured = Measured()
    saves: list[float] = []
    loads: list[float] = []
    ours_latest: list[int] = []
    ours_written = 0
    for index in range(data.conversations):
        conversation_id = f"conv-{index}"
        scope = f"org-{index % 2}"
        latest = 0
        for turn in range(data.turns):
            started = perf_counter()
            conversation = await store.load(conversation_id, scope=scope) or Conversation(
                conversation_id=conversation_id
            )
            loads.append(perf_counter() - started)
            result = await _agent(turn).run(
                _prompt(turn, data),
                conversation=conversation,
                usage_limits=UsageLimits(request_limit=None),
            )
            started = perf_counter()
            await store.save(result.conversation, scope=scope)
            saves.append(perf_counter() - started)
            latest = checkpoint_bytes(result.all_messages())
            ours_written += latest
        ours_latest.append(latest)
    stored_messages = sum(
        len(c.messages)
        for c in [
            await store.load(f"conv-{i}", scope=f"org-{i % 2}") for i in range(data.conversations)
        ]
        if c
    )

    sources = {
        index: _state(await store.load(f"conv-{index}", scope=f"org-{index % 2}"))
        for index in range(data.forks)
    }
    for index in range(data.forks):
        await store.fork(
            f"conv-{index}",
            at=data.turns * 2,
            scope=f"org-{index % 2}",
            new_conversation_id=f"fork-{index}",
        )
    after = {
        index: _state(await store.load(f"conv-{index}", scope=f"org-{index % 2}"))
        for index in sources
    }
    measured.numbers["forks_left_sources_unchanged"] = after == sources if data.forks else None

    first = await store.load("conv-0", scope="org-0")
    second = await store.load("conv-0", scope="org-0")
    assert first is not None and second is not None
    first.messages.append(first.messages[-1])
    second.messages.append(second.messages[-1])
    await store.save(first, scope="org-0")
    try:
        await store.save(second, scope="org-0")
        measured.numbers["stale_save_refused"] = False
    except ConversationConflict:
        measured.numbers["stale_save_refused"] = True
    measured.numbers["other_scope_load_is_none"] = await store.load("conv-0", scope="org-1") is None

    shared = await store.load("conv-0", scope="org-0")
    assert shared is not None
    before = _rows(database)["conversation_messages"]
    await store.save(
        Conversation(conversation_id="copy-in-org-1", messages=shared.messages), scope="org-1"
    )
    measured.numbers["same_messages_in_another_scope_new_rows"] = (
        _rows(database)["conversation_messages"] - before
    )
    await store.delete("copy-in-org-1", scope="org-1")

    measured.rows = _rows(database)
    measured.numbers.update(
        harness_bytes=_size(database),
        harness_messages_held=stored_messages,
        ours_latest_checkpoints_bytes=sum(ours_latest),
        ours_checkpoint_bytes_written=ours_written,
        save_ms_p50=_p(saves, 0.5),
        save_ms_p95=_p(saves, 0.95),
        load_ms_p50=_p(loads, 0.5),
        load_ms_p95=_p(loads, 0.95),
    )

    if data.forks:
        before = _rows(database)
        await store.delete("conv-0", scope="org-0")
        after = _rows(database)
        forked = await store.load("fork-0", scope="org-0")
        measured.numbers["source_deleted_fork_messages"] = len(forked.messages) if forked else 0
        measured.numbers["source_deleted_message_rows"] = (
            before["conversation_messages"],
            after["conversation_messages"],
        )
    for record in await store.list_conversations(scope="org-0") + await store.list_conversations(
        scope="org-1"
    ):
        await store.delete(record.conversation_id, scope=record.scope)
    measured.numbers["after_delete_all"] = {
        name: count
        for name, count in _rows(database).items()
        if name.startswith(("conversation", "media"))
    }
    return measured


EXIT_IN_TOOL = 17
"""The child's exit code from inside `charge`; Python's own failures exit 1."""


class _Crash(BaseException):
    """Raised inside a tool; nothing below the agent catches a BaseException."""


def _recovery_agent(store: SqliteStepStore, charge: Callable[[int], str]) -> Agent[None, str]:
    calls = 0

    def respond(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        nonlocal calls
        calls += 1
        if calls <= 3:
            return ModelResponse(
                parts=[ToolCallPart("lookup", {"key": f"k{calls}"}, tool_call_id=f"call_{calls}")]
            )
        return ModelResponse(
            parts=[ToolCallPart("charge", {"amount": 10}, tool_call_id="call_charge")]
        )

    agent = Agent(
        FunctionModel(respond),
        instructions=INSTRUCTIONS,
        capabilities=[StepPersistence(store=store, run_id="run-1")],
    )

    @agent.tool_plain
    def lookup(key: str) -> str:
        return f"{key}: " + "a recorded fact. " * 40

    agent.tool_plain(charge, name="charge")
    return agent


def _raise(amount: int) -> str:
    raise _Crash(amount)


def _exit(amount: int) -> str:
    os._exit(EXIT_IN_TOOL)


def _store(database: Path, max_snapshots: int | None) -> SqliteStepStore:
    return SqliteStepStore(database=str(database), max_snapshots_per_run=max_snapshots)


async def recovery(
    directory: Path, *, max_snapshots: int | None, process_exit: bool
) -> dict[str, Any]:
    """A run stopped inside a side-effecting tool, then read back without running anything.

    With `process_exit` a child process runs the agent and exits inside the tool, so
    no hook of the run gets to save anything; otherwise the tool raises, and
    `StepPersistence.on_run_error` saves the live history before the error leaves.
    """
    case = "exit" if process_exit else "raise"
    database = directory / f"steps-{case}-{max_snapshots}.db"
    if process_exit:
        child = [sys.executable, __file__, "--child-run", str(database)]
        if max_snapshots is not None:
            child += ["--child-max-snapshots", str(max_snapshots)]
        process = await asyncio.create_subprocess_exec(*child)
        exited = await process.wait()
        assert exited == EXIT_IN_TOOL, f"the child stopped before the tool, with {exited}"
    else:
        with contextlib.suppress(_Crash):
            await _recovery_agent(_store(database, max_snapshots), _raise).run(
                "Settle the account."
            )
    store = _store(database, max_snapshots)
    inspection = await inspect_recovery(store=store, run_id="run-1")
    unresolved = await store.list_unresolved_tool_effects(run_id="run-1")
    settled = await continue_run(store, run_id="run-1")
    frontier = await fork_run(store, run_id="run-1", include_interrupted=True)
    snapshots = await store.list_snapshots(run_id="run-1", include_interrupted=True)
    return {
        "snapshots_kept": {
            state: sum(snapshot.state == state for snapshot in snapshots)
            for state in ("complete", "interrupted")
        },
        "unresolved_tools": [(record.tool_name, record.status) for record in unresolved],
        "completed_tools": sorted(inspection.completed_tools),
        "settled_history_messages": len(settled),
        "interrupted_history_messages": len(frontier),
        "bytes": _size(database),
    }


async def measure(data: Dataset) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as temporary:
        directory = Path(temporary)
        measured = await conversations(data, directory)
        return {
            "dataset": data.__dict__,
            "conversation_store": {"rows": measured.rows, **measured.numbers},
            **{
                f"recovery_{case}_{label}": await recovery(
                    directory, max_snapshots=limit, process_exit=case == "process_exit"
                )
                for case in ("tool_exception", "process_exit")
                for label, limit in (("unbounded", None), ("bounded_2", 2))
            },
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--conversations", type=int, default=20)
    parser.add_argument("--turns", type=int, default=30)
    parser.add_argument("--image-every", type=int, default=10)
    parser.add_argument("--forks", type=int, default=5)
    parser.add_argument("--child-run", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--child-max-snapshots", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.child_run:
        agent = _recovery_agent(_store(args.child_run, args.child_max_snapshots), _exit)
        asyncio.run(agent.run("Settle the account."))
        return
    if args.conversations < 1 or args.turns < 1:
        parser.error("--conversations and --turns must be at least 1")
    if args.image_every < 0:
        parser.error("--image-every must be 0 or more")
    if not 0 <= args.forks <= args.conversations:
        parser.error("--forks must be between 0 and --conversations")
    data = Dataset(args.conversations, args.turns, args.image_every, args.forks)
    print(json.dumps(asyncio.run(measure(data)), indent=2, default=str))


if __name__ == "__main__":
    main()
