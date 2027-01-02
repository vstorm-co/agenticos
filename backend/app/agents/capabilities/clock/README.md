# Clock

Adds the weekday, date and time in the configured time zone to the agent's
instructions. The model can read the weekday directly.

## Why not a tool

It was one - `current_datetime` - and that was the wrong shape.

The current time is context, not an action. A tool makes the model *decide* to
look it up, and a model that has to decide usually does not: it answers from
whatever date its training left it with, confidently and wrongly. The failure
is silent, because a plausible wrong date reads exactly like a right one.

It is also a whole round trip - a model request, a tool call, a second model
request - to retrieve one line the server already knew before the run started.
Every conversation pays for that, or skips it and gets the wrong answer.

As instructions, the agent simply knows. There is nothing to skip.

## Why it is resolved per run

`get_instructions` returns a callable, not a string. A string would be built
once when the agent was assembled, so a conversation open for an hour would
keep telling the model the minute it started with - the same class of bug,
quieter.

The callable answers once per run, not once per request. A platform run's line
is its stored start (`AgentDeps.run_started_at`, from the run's row), so a run
that parks on an approval or a question and is rebuilt on resume - possibly in
another process - sends the same line as before it parked. Anything else is
keyed on the model run id.

On a text run the line is moved out of the system prompt and onto that turn's
message, then kept there. The system prompt heads the provider's prompt cache,
so a new second on the next message would otherwise rewrite the cached
conversation. Frozen for the run, every request after the first still sees the
same time. The next message is a new run and reads the time again, on its own
message. A voice call runs no request hook, so it keeps the line in its
instructions. For the run-id fallback the last 64 runs are remembered, so a
long-lived agent instance does not grow without bound.

## Configuration

| Field | Default | What it is |
|---|---|---|
| `timezone` | `UTC` | IANA zone the agent thinks in, e.g. `Europe/Warsaw` |

Timezone is configuration because "today" is not a UTC question. For a team in
Warsaw a run at 00:30 CEST is still the previous day in UTC, and an agent
reporting yesterday's date is wrong in a way nobody catches until it schedules
something.

An unknown zone is refused when the capability is built, so it fails while
somebody is looking at the Builder rather than mid-run in front of a user.
Configuration reaches this from a JSON spec, so the type annotation guarantees
nothing on its own.

## Format

`Monday, 2026-07-27 10:59:03 +0200 (CEST)`

The weekday and ISO date come from the same local time, even when the date
differs from UTC. The offset and zone abbreviation identify the time zone.

## What this deliberately does not do

Timezone conversion, business-day arithmetic, "what time is it in Tokyo".
Those are computation, and computation is what a tool is for - but it would be
a different capability with its own reason to exist. This one answers exactly
one question, and answers it before it is asked.
