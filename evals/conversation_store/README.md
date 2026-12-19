# Conversation store measurement

A read-only prototype for issue #3583. It runs one synthetic dataset through Pydantic AI
Harness's `SqliteConversationStore` and `SqliteStepStore`, and computes, for the same
messages, the model-history checkpoint AgenticOS would store. The results and what they
mean are on [the design page](../../docs/design/harness-conversation-store.md).

```bash
PYDANTIC_AI_NO_BANNER=1 uv run --directory backend python ../evals/conversation_store/run.py
```

Run it from the repository root. It prints one JSON report.

| Option | Default | Meaning |
|---|---|---|
| `--conversations` | 20 | Conversations saved to the store, alternating between two scopes |
| `--turns` | 30 | Turns per conversation: a prompt, a tool call, its result and an answer |
| `--image-every` | 10 | Every n-th prompt carries a 200 KiB image; `0` for none |
| `--forks` | 5 | Conversations forked at their midpoint, from 0 to `--conversations` |

Values outside those ranges are refused before anything runs. The recovery case that
exits a process starts this script again as a child, with an option the help does not
list.

What it does not touch: no model provider (every run is a `FunctionModel`), no AgenticOS
database (the Harness stores write SQLite files in a temporary directory, deleted at the
end), and no product code path. AgenticOS's checkpoint is serialized in memory with the
functions the runner uses (`without_standing_instructions`, `dump_messages`,
`bounded_stored_history`, `HistoryCheckpoint`), without the `media` capability's
offloading.

The script is outside the coverage gate and the test suite, and `make lint` checks it
with ruff.
