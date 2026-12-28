# Guardrails

An input/output/tool-result check that can **redact** content or **stop** a run.
This is the one capability that is governance rather than convenience: the
platform's value is "mostly in what it refuses", and a guardrail is that sentence
made executable.

## What it does

A screened parent message can carry only text. A user prompt can also
carry attachments. The input check preserves that distinction when
it replaces content so the same policy works with both supported
Harness message contracts.

Four edges, each configured independently:

- **input** — the user's prompt, before the first model request. A prompt with a
  picture is screened by its text parts alone (an inline UTF-8 text file as
  text, a link too, where a redaction blocks), and a redaction rewrites those
  parts and keeps the picture (`ScreenedPrompt`, #2566). With `redact_secrets_in`
  on, a person's turn, an attachment briefing, an answer to a question and a
  rejection note are also stored and shown without their secrets
  (`redacts_question_secrets`); otherwise the original human transcript remains intact; a separate screened replay copy includes attachment briefings and survives later guardrail changes. Legacy user turns and compaction summaries are screened before context management.
- **output** — the agent's final answer, and everything a streaming surface shows
  on the way to it. `ScreenedStream` holds each text and reasoning part back until
  it is complete and runs the same detector over it, so a redacted key never reaches the screen or the transcript's parts (#1900).
  A refused reasoning part is withheld rather than ending the run. Two copies of
  the raw messages remain: a run parked on an approval, and a conversation's
  summarised history. A delegate's streamed text and reasoning pass the same check
  in its delegation panel (`SubagentRuntime.output_screen`, #2000). Such an agent
  streams a step at a time.
- **tool result** — what a tool returned, before the model reads it: a fetched page,
  a file, an MCP server's response. It redacts secrets and personal data and blocks
  listed words; it does not detect instructions planted in that content. What stops
  a planted instruction from acting is the approval gate on side-effecting tools,
  and what reaches the model from outside is framed as data where it is read.
- **tool arguments** — what the agent passes a tool. `ScreenedToolArgs` screens
  every string in a call's arguments as the model's response arrives, so the tool,
  the transcript and the stream all hold the screened value, and holds a streamed
  call back until it is complete (#2000). Its own edge, because redacting an
  argument changes what the tool does.

On each edge, two kinds of check, drawn from `pydantic-ai-harness`'s ready-made
detectors:

- **redact** secrets (API keys, tokens, JWTs, PEM blocks) and/or personal data
  (email, IBAN with mod-97, card with Luhn, US SSN, phone number). A match is
  rewritten in place and the run carries on — an agent that quoted a key back has
  still done the work.

- **block** on a keyword list. A match ends the run.

Phone matching lives in `app/core/phone.py`, shared with the ML PII service.
It uses libphonenumber (`phonenumberslite`) with strict grouping to avoid matching
IDs such as `ORD-2026-000417`. National formats use `phone_regions`; international
(`+`) formats work regardless of that list. Bare digits remain ambiguous:
`123456789` is a valid Polish landline, so listing PL also redacts that order ID.
Grouping cuts both ways: a US ZIP+4 starting with `0`, such as `02134-1234`,
reads as a German area code and number, so listing DE redacts it.
The region setting is limited to 256 characters before splitting or normalizing,
so repeated codes and empty entries cannot cause unbounded parser allocations
when validating a stored draft.

Each region scans the whole text. `phone_limits` allows 200,000 characters and
10,000 digits for up to four regions, reducing both proportionally beyond four;
at the maximum 16 regions, the limits are 50,000 characters and 2,500 digits.
These bounds address both duplicate-match memory use and synchronous CPU work:
the original four-region measurements were about 0.7 seconds for digit-heavy
text at the digit limit or repeated full-width brackets at the character limit.
The matcher's rejected-candidate cutoff is disabled so it cannot silently skip
numbers near the end of a text.

Guardrails check raw length before any redaction, then length and digits after
the harness redactors, raising `GuardrailBlocked` on refusal. The ML endpoint
checks the original input against its character limit and the shared phone
limits, returning a field error. Neither passes an unchecked input to the matcher.

## Why a block *stops* the run

The harness makes a `block` graceful: an input block substitutes a refusal and the
run *completes* with it, a tool block replaces the result and the model continues.
Here a block instead raises `GuardrailBlocked`, which the runner maps to
`RunStatus.GUARDRAIL_BLOCKED` — its own status, beside `BUDGET_EXCEEDED`, because a
trip is the platform working and an operator filtering for problems should not wade
through it. A refusal that reads like a normal completed answer is not a refusal
anyone can find later.

Redaction keeps the harness semantics: `replace` rewrites and the run finishes.

## What it deliberately does not do

- **No `guard=<callable>`.** An agent is data, not code. The config selects and
  parameterises detectors; it cannot carry a Python function. A detector the config
  cannot express is a follow-up to the detector library, not a hole here.
- **No `approve` verdict.** The harness tool guard can defer a call for human
  approval. AgenticOS already has that: the approval gate (`approval/`) parks a run
  at `AWAITING_APPROVAL` per tool. A second, rule-driven path to the same mechanism
  would be the thing this capability is here to avoid — two ways to do one thing,
  drifting. A guardrail here is automated; the human decision stays with the gate.
- **No model-calling detector.** Every detector shipped is a pure function, so an
  agent's budget is untouched and #16's ambient-spend metering is not engaged. A
  future detector that calls a model must book its spend through
  `record_ambient_usage`, the way `MeteredCompaction` does, before the guard can be
  trusted not to hide cost.

## Known edge

An **input** redaction on a **multimodal** prompt raises `UserError` in the harness
(substituting a scrubbed string would drop the attachments), which fails the run
rather than blocking it cleanly. Redaction is intended for text prompts; a
multimodal agent should not enable input redaction until the harness grows a
text-part-only rewrite.
