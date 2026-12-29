# History shelf

Sets aside the arguments and results of older tool calls from the history a
request carries, and leaves a pointer naming each call. One tool,
`recall_tool_call`, reads a call back a page at a time.

## Why

A web application firewall in front of a model gateway can refuse a request for
what it carries. The case that prompted this: Cloudflare's command-injection
rule matched `); curl -sL ` inside an earlier `execute` call's arguments, and
only within the first 128 KB of the body. The history the platform sends is
bounded by count and size, so as a conversation grew the old command slid into
the inspected window and every later turn failed with a 403 HTML page, which
read as an authentication error.

## What it does

- **On a filter's refusal** (`recover_filtered_requests`, on by default): the
  page is recognised (`app.agents.proxy_block`), every tool call and every
  reasoning part before the current turn is set aside and the request is sent
  again on the same step. If the filter still refuses, the current turn's calls
  and reasoning are set aside too. Reasoning goes with the calls because a model's
  reasoning repeats the command it is about to run; a reasoning part keeps its
  place with a one-line placeholder, so a provider that expects reasoning next to
  a tool call still gets one. It loses its signature: a signature vouches for the
  text it came with, and Anthropic refuses one sent with other text. An OpenAI
  reasoning item keeps its signature, which is the encrypted reasoning itself, and a
  part that has no text is left as it is. If it still refuses, the messages and replies of
  earlier turns are set aside last, since a reply can spell the command out in
  prose and a message can carry it as written; the latest message stays, and the
  person still sees everything in the transcript. A step that would send the same
  history again is skipped. The steps start afresh with every run and after any answered
  request, so a model that runs the refused command again is recovered again. After
  that the turn ends with `RequestFilteredError`, a sentence that names the
  filter and its Ray ID, and the chat frame carries `code: request_filtered`.
- **At a threshold** (`trigger_tokens`, unset by default): past it, calls older
  than the last `keep_turns` completed turns are set aside before the request
  goes out. When that sets nothing aside, because the history is one long
  working turn, every call but the 3 newest is set aside instead. Costs no
  model call, so it is the step before a summary.
- A call set aside after a refusal reads as one not to repeat, and
  `recall_tool_call` does not read it back, in that run or a later one: sending
  it again would be refused again, and a model that keeps producing what the
  filter matches would loop.
- Resends are capped: 6 per run, and a per-process budget of 20 in five minutes.

Every setting aside emits a `history_shelved` compaction event with the reason
and how many calls; the chat shows it as a short notice. The compacted history
is what the next turn starts from, so a conversation that was refused once is
not refused again on the same content.

## Storage

No new store. Calls set aside in the current run are kept in memory on the
capability; earlier ones are read from the conversation's own `tool_calls` rows,
which already exist and already fall under conversation retention. A person
still sees every step in the transcript.

## What it does not do

- Disguise, encode or rewrite content to get past a filter. The fix for a filter
  is an exemption from whoever runs it.
- Set aside the latest message or the current turn's own words. A filter that
  matches those is reported, not worked around.
