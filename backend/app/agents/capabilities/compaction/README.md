# Compaction

Keeps a run's message history inside the model's context window. Contributes no
tools: it rewrites what a request carries, and there is nothing in that for a
person to approve.

The strategies come from
[`pydantic-ai-harness`](https://github.com/pydantic/pydantic-ai-harness). This
package adds what a platform needs on top of them: a trigger that asks for
compaction where an author set it, metering for the summary, and a gauge.

## What it reaches, and what it does not

Completed turns checkpoint their model history, including tool calls, results and
local or native discovery. The next turn starts from that checkpoint. Compaction
therefore works across the conversation, and a summary is paid for once rather
than rebuilt from text on every turn.

The storage ceiling is 200 model messages and 2 MiB, independent of token-based
compaction. Eviction keeps call/result pairs together and explicitly reports lost
context. Discovery removed by eviction must be repeated. Current permissions,
configuration and approvals still govern execution.

## The strategies

| `strategy` | Cost | What it does |
|---|---|---|
| `summarize` *(default)* | one model call | Summarises older messages, keeping the recent tail |
| `tiered` | escalates | Clears old tool results; summarises only if still over target |
| `clear_tool_results` | zero-LLM | Blanks the content of old tool results, keeping the last few pairs |
| `sliding_window` | zero-LLM | Drops the oldest whole messages down to a tail |

`summarize` is the default because it is the only one that keeps what the older
turns *said*. The zero-LLM strategies are cheaper because they throw information
away — a sliding window drops the oldest messages outright, and clearing a tool
result blanks an answer the agent may still need — and an agent that silently
forgets what it was told mid-run is a worse failure than a summary nobody asked
for. `tiered` is the frugal choice and one binding away; it costs the summary
only when clearing was not enough.

Clearing retains the platform's controlled error envelopes, including their
argument corrections and error references. They must reach the model even when
`keep_tool_pairs` is zero or several calls fail together. Arbitrary external
failure text remains subject to ordinary clearing. Older exchanges can still be
summarized or dropped by the other strategies.

## Configuration

| Field | Default | What it is |
|---|---|---|
| `strategy` | `summarize` | Which of the four above |
| `max_fraction` | `0.9` | Fraction of the window at which compaction starts |
| `keep_messages` | `20` | Recent messages that survive a summary or a window |
| `keep_tool_pairs` | `3` | Recent tool calls that keep their results |
| `summary_prompt` | the library's own | What the summarising model is told; must contain `{messages}` |
| `context_window` | *(unset)* | Override the window in tokens |
| `fallback_context_window` | `200000` | Window to assume when the model's cannot be resolved |

Flat scalars and one enum, deliberately: the Builder generates this form from
`config_json_schema` and renders string, number, boolean and enum fields. A
nested list of tiers would arrive as a text box, so the tiers are chosen by
`strategy` rather than composed by the author.

`summary_prompt` is the default the library ships, read off it rather than copied
so the two cannot drift — a copy would go on being offered to authors long after
the upstream one changed. It must contain `{messages}`, which is where the
conversation being replaced is inserted; publish refuses one without it, because
the alternative is a turn that quietly summarises an empty conversation and throws
the real one away, on exactly the long turns that compact.

There is no field naming a cheaper model to summarise with. The summary inherits
the run's model because that is the one whose credential was resolved from the
vault; a model named here as a string would be looked up against process
environment variables, which on this platform is either nothing or somebody
else's key.

### When it fires

The strategies only compact; Pydantic AI asks them to through its
`compact_history` hook. `CompactionTrigger` asks once the run's history is past
`max_fraction` of the window, before each request. Core also compacts a request
the provider refuses as too long and sends it once more, whatever the trigger
said, and a summary request counts towards the run's request limit.

The trigger is the platform's own rather than Pydantic AI's `CompactionThreshold`.
That one measures the request rather than the history, and does not compact at
all where no window resolves, which would switch compaction off for a local
model. This one measures what it always did here, against the window resolved
the way it always was: the author's, else the profile's, else the model's own or
the pricing snapshot's, else `fallback_context_window`.

**What it measures is the provider's own number, where a history carries one.**
The estimator anchors on the most recent response with usage on it. That
request's `input_tokens` counted the instructions, every tool schema and every
prior message, so the overhead is inside the count rather than outside it.

**It gives up when there is no room.** If the overhead alone is past the trigger,
no summary can get under it, because the schemas are not in the history. Asking
anyway buys a summary on every request, for ever. So `summarize` and `tiered` are
not asked, and the run says so once, on the channel the summary narrates itself
on, with the overhead and the window: the pair somebody needs to pick a number
that works. The zero-LLM strategies still run, since they cost nothing. A
`context_window` smaller than the agent's own overhead is this case.

### Why a fraction, and when the fraction is wrong

An absolute token trigger is only correct for the model it was measured against.
The same agent here runs on whichever profile its spec points at, so the trigger
is a fraction resolved per request against the model's real window.

Resolution can be wrong in the direction that breaks a run rather than the one
that wastes a summary. **`genai-prices` records 1,000,000 for
`anthropic:claude-sonnet-4-5` against a real 200,000.** `max_fraction=0.9` there
resolves to a 900,000-token trigger, compaction never fires, and the provider
refuses the request instead. With fallback profiles, the window is the primary's.

The window is taken from the model profile, which recorded it from the provider's
own listing when somebody added the model (#773). Where the profile recorded
nothing — an older row, a curated list, a listing that could not be reached — the
strategy resolves the window itself and the two cases above apply.
`context_window` on the binding overrides both, for a deployment that knows better
than the provider: what a listing publishes is the maximum a model *can* be made
to accept, and a beta- or tier-gated one gets less.

## Saying it is working

A summary is a whole model request over a history that is by definition long,
made *between* two of the turn's own requests — where nothing else streams. The
chat stopped dead for the length of it: no token, no tool step, nothing to
distinguish it from a broken screen. Which is what makes somebody reload the
page, cancelling the turn and losing the summary they were waiting for.

`NotifyingSummarizingCompaction` emits `compaction_started` and
`compaction_finished` through `AgentDeps.on_compaction`, the same shape as
`subagent_events`: set by a surface that can show a run in progress, `None`
everywhere else, and the summary is then silent rather than refused.

Hooked on `compact_history`, which runs only once compaction was asked for, so a
frame is never a false alarm on a request that compacted nothing. It covers the
summarising *tier* of `tiered` for free, because `TieredCompaction` drives its
tiers through the same method. A summary that failed or came out no smaller is
declined: the finish frame then carries no message count, and the request goes
out as it was.

Only this strategy is narrated. The zero-LLM ones edit a list and return, so a
frame for them would be a notice that appeared and vanished within a frame.

The finish frame is sent in a `finally`: a summary that raised would otherwise
leave a surface spinning for ever, and the run carries on either way.

Both frames carry core's `reason`: `threshold` from the trigger, or
`context_overflow` when the provider refused the request and core compacts before
sending it again. Core also publishes `CompactionStartEvent` for every attempt,
including each tier `tiered` passes over without summarising, so the frames are
sent from the summary rather than from that event.

## Tool calls a compaction took away

`result.new_messages()` reads the history a run ended with, and a compaction
partway through has removed the run's earlier messages from it. The runner reads a
run's tool calls through `run_messages`, which puts back what each kept
`CompactionRecord.summarized` holds from this run (`message.run_id`). Messages
from an earlier run, or from a history stored before messages carried a run id,
are left out: whoever made them recorded them. Clearing tool results keeps the
message and replaces its content, so a result goes to the latest call before it
with its id that has none yet, and a cleared copy finds its call answered.

A provider that names every response's call `call_0` relies on
`UniqueToolCallIds` renaming a reused id as it arrives. After a compaction the
earlier call is no longer in the history the next request carries, so the
capability keeps the run's used ids itself, and the stream renames by the
history plus what the run's compactions replaced. Both pick the same id.

## Metering

`SummarizingCompaction` writes its summary through an `Agent` it constructs
itself, so that request never passes `BudgetGuard.wrap_model_request`: the guard
is a capability on *our* agent, not on the one the strategy builds. Core adds the
summary's cost to the run's usage as a response of its own, which no guard hook
sees either.

So the summary's model is wrapped in `_MeteredSummaryModel`, which books each
response the provider returns through `record_ambient_usage`, with the provider's
own bill where the response has one. The runner's `metered_by(built.ledger)`
block routes that to the run's ledger. It books at the model rather than in a
hook on the summary agent, because that agent rejects a summary cut off at its
token cap before a later hook sees it. A rejected response, or a summary that was
declined, was billed all the same and is booked all the same.

`MeteredCompaction` wraps every strategy, so the activity log and the budget see
every compaction the same way. It wraps the zero-LLM strategies too: an allowlist
of "these can spend" is a list somebody has to remember to add to.

What it cannot do is stop a summary once it has started.
`NotifyingSummarizingCompaction` asks the budget before the summary and skips it
at a cap. `MeteredCompaction` asks again after a summary was paid for, because
core compacts inside `BudgetGuard.wrap_model_request`: the guard's own check ran
before the summary, and a summary that crossed a cap would otherwise let the
request after it go out and be billed.

## The gauge

`build_gauge` is the other half of this package, and it is deliberately *not* a
config field. It fills a `ContextGauge` the factory hands to every agent, whether
or not the spec binds compaction at all — because the warning matters most to the
one that will not compact: that is the agent that reaches the ceiling and is
refused by the provider mid-answer.

**It reads the provider's own number.** The harness ships `ReportContextUsage`,
which estimates the size of the history about to be sent, and a character
heuristic cannot see the tool definitions — which are billed on every request. On
an agent with knowledge, a sandbox and delegation that is thousands of tokens of
schema: a real conversation measured 1,688 tokens by the estimate against 5,007
the provider charged for, on every turn. Three times short is not a rounding
error at 90% of a window.

So the reading is `input_tokens` off each response: exactly what the request
occupied, instructions and tool schemas included, as the provider counted it. The
newest wins, which for a tool loop is the last and largest.

**The count only — the window is not stored with it.** How much history there is
survives a model change; what share of a window that is does not, and the chat
lets somebody switch model between turns. A 500,000-token history is half of a
1M-context model and 390% of a 128K one, and the second is a request the provider
refuses outright. So the share is resolved where the selection is known.

## What this deliberately does not do

Compact across turns. That needs a history that survives a turn boundary as
`ModelMessage`s rather than as text, which is a change to how conversations are
replayed rather than a capability setting — see
`app.services.agent.build_message_history`.
