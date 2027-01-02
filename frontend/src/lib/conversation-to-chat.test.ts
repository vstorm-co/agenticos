import { describe, expect, it } from "vitest";

import {
  buildAssistantParts,
  conversationMessageToChatMessage,
  conversationMessagesToChatMessages,
  type RawMessage,
} from "./conversation-to-chat";
import { draftOf } from "./drafts";
import type { ToolCall } from "@/types";

function raw(overrides: Partial<RawMessage> = {}): RawMessage {
  return {
    id: "m-1",
    conversation_id: "c-1",
    role: "assistant",
    content: "Refunds run to thirty days.",
    created_at: "2026-07-31T12:00:00Z",
    ...overrides,
  };
}

it("recovers the accepted answer on reload without treating a cancelled tail as final", () => {
  const stored = raw({
    content: "Ready.",
    run_status: "completed",
    parts: [
      { type: "text", text: "Checking." },
      { type: "tool", tool_call_id: "a" },
      { type: "text", text: "Ready." },
    ],
    tool_calls: [{ tool_call_id: "a", tool_name: "lookup", args: {}, status: "completed" }],
  });
  expect(conversationMessageToChatMessage(stored).parts?.map((p) => p.phase)).toEqual([
    "progress",
    undefined,
    "final",
  ]);
  expect(
    conversationMessageToChatMessage({ ...stored, run_status: "cancelled" }).parts?.at(-1)?.phase,
  ).toBeUndefined();
});

it("retains names for a missing answer without inventing calls or results", () => {
  const item = conversationMessageToChatMessage(raw({ role: "user", run_step_names: ["lookup"] }));
  expect(item.runStepNames).toEqual(["lookup"]);
  expect(item.toolCalls ?? []).toEqual([]);
  expect(item.runLive).toBeUndefined();
  expect(conversationMessageToChatMessage(raw({ role: "user", run_status: "running" }))).toEqual(
    expect.objectContaining({ runLive: true }),
  );
});

function toolCall(overrides: Partial<ToolCall> = {}): ToolCall {
  return { id: "tc-1", name: "search_documents", args: {}, status: "completed", ...overrides };
}

/**
 * Replaying a saved conversation as the live chat renders it.
 *
 * The database stores a flat row - content, plus tool calls, plus thinking - with
 * nothing saying what happened when. The live stream has an ordered timeline, so
 * this rebuilds one: reasoning, then the tools that ran, then the answer they
 * produced. Getting the order wrong puts the answer above the work that led to
 * it, and a reloaded conversation stops matching the one somebody just watched.
 */
describe("buildAssistantParts", () => {
  it("puts the reasoning first, then the tools, then the answer", () => {
    const parts = buildAssistantParts([toolCall()], "Thirty days.", "m-1", "Checking the policy.");

    expect(parts.map((part) => part.type)).toEqual(["thinking", "tool", "text"]);
  });

  it("keys each part off the message, so React does not reuse a row across turns", () => {
    const parts = buildAssistantParts([toolCall()], "Thirty days.", "m-1", "Thinking.");

    expect(parts.map((part) => part.id)).toEqual(["m-1-thinking", "tc-1", "m-1-text"]);
  });

  it("omits the reasoning when the model published none", () => {
    // Which is every turn on a model with thinking switched off.
    expect(buildAssistantParts([], "Thirty days.", "m-1").map((part) => part.type)).toEqual([
      "text",
    ]);
    expect(buildAssistantParts([], "Thirty days.", "m-1", null).map((part) => part.type)).toEqual([
      "text",
    ]);
  });

  it("omits the answer when a turn produced none", () => {
    // A run stopped at an approval has its tool call and nothing after it; a
    // blank text bubble would read as an empty reply.
    const parts = buildAssistantParts([toolCall({ status: "pending" })], "", "m-1");

    expect(parts.map((part) => part.type)).toEqual(["tool"]);
  });
});

describe("conversationMessageToChatMessage", () => {
  it("carries the fields the chat renders a turn from", () => {
    const message = conversationMessageToChatMessage(
      raw({ agent_id: "a-1", agent_version: 3, thinking: "Checking." }),
    );

    expect(message).toMatchObject({
      id: "m-1",
      role: "assistant",
      content: "Refunds run to thirty days.",
      conversationId: "c-1",
      agentId: "a-1",
      agentVersion: 3,
      thinking: "Checking.",
    });
    expect(message.timestamp).toEqual(new Date("2026-07-31T12:00:00Z"));
  });

  it("carries who typed a user turn, and nothing where nobody is named", () => {
    const anna = { user_id: "u-2", name: "Anna", has_avatar: false, avatar_color: null };

    expect(conversationMessageToChatMessage(raw({ role: "user", sender: anna })).sender).toEqual(
      anna,
    );
    expect(conversationMessageToChatMessage(raw({ sender: null })).sender).toBeUndefined();
    expect(conversationMessageToChatMessage(raw({ sender_gone: true })).senderGone).toBe(true);
    expect(
      conversationMessageToChatMessage(
        raw({ reply_to: { message_id: "m-0", role: "user", excerpt: "x", sender: null } }),
      ).replyTo,
    ).toEqual({ messageId: "m-0", role: "user", excerpt: "x", sender: undefined });
    expect(conversationMessageToChatMessage(raw({})).senderGone).toBeUndefined();
  });

  it("keeps a saved selected passage as plain text in a nested reply", () => {
    const excerpt = "  a__b = 1\n\nprint(a__b)";
    const message = conversationMessageToChatMessage(
      raw({
        reply_to: {
          message_id: "m-root",
          role: "user",
          excerpt: "The plan",
          quoted: { message_id: "m-reply", role: "assistant", excerpt, passage: true },
        },
      }),
    );
    expect(message.replyTo?.quoted).toMatchObject({ excerpt, passage: true });
  });

  it("carries the chat account a channel's message came from, on the message and in a quote", () => {
    const author = { platform: "slack", display_name: null, username: "ada", user_id: "u-2" };
    const account = { platform: "slack", name: "@ada", userId: "u-2" };

    expect(conversationMessageToChatMessage(raw({ role: "user", author })).account).toEqual(
      account,
    );
    expect(
      conversationMessageToChatMessage(raw({ author: { ...author, display_name: "Ada" } })).account
        ?.name,
    ).toBe("Ada");
    expect(
      conversationMessageToChatMessage(raw({ author: { platform: "slack" } })).account,
    ).toEqual({ platform: "slack" });
    expect(
      conversationMessageToChatMessage(
        raw({ reply_to: { message_id: "m-0", role: "user", excerpt: "x", author } }),
      ).replyTo?.account,
    ).toEqual(account);
    expect(conversationMessageToChatMessage(raw({ author: null })).account).toBeUndefined();
  });

  it("draws a person's mentions as the chips they picked, never as timeline blocks", () => {
    const user = conversationMessageToChatMessage(
      raw({
        role: "user",
        parts: [
          { type: "mention", mention_kind: "mcp", mention_id: "gdrive", text: "Google Drive" },
          { type: "mention", mention_kind: "skill", mention_id: "s-1", text: null },
          { type: "mention", mention_kind: null, mention_id: "broken" },
        ],
      }),
    );
    expect(user.mentions).toEqual([
      { kind: "mcp", id: "gdrive", name: "Google Drive" },
      { kind: "skill", id: "s-1", name: "s-1" },
    ]);
    expect(user.parts).toBeUndefined();

    const answer = conversationMessageToChatMessage(
      raw({ parts: [{ type: "mention", mention_kind: "mcp", mention_id: "x", text: "X" }] }),
    );
    expect(answer.parts).toEqual([]);
    expect(conversationMessageToChatMessage(raw()).mentions).toBeUndefined();
  });

  it("renames a failed tool call to the status the UI knows", () => {
    // The backend says `failed`; every renderer in the chat branches on `error`,
    // and an unrecognised status renders as still-running forever.
    const message = conversationMessageToChatMessage(
      raw({
        tool_calls: [
          { tool_call_id: "tc-1", tool_name: "search_documents", args: {}, status: "failed" },
        ],
      }),
    );

    expect(message.toolCalls?.[0]).toMatchObject({
      id: "tc-1",
      name: "search_documents",
      status: "error",
    });
  });

  it("leaves every other status alone", () => {
    const message = conversationMessageToChatMessage(
      raw({
        tool_calls: [
          { tool_call_id: "tc-1", tool_name: "x", args: {}, result: "42", status: "completed" },
        ],
      }),
    );

    expect(message.toolCalls?.[0]).toMatchObject({ status: "completed", result: "42" });
  });

  it("keeps a draft's arguments and result, so a reopened chat redraws its card", () => {
    const message = conversationMessageToChatMessage(
      raw({
        tool_calls: [
          {
            tool_call_id: "tc-1",
            tool_name: "write_draft",
            presentation_kind: "draft",
            args: {
              title: "Reply",
              kind: "email",
              versions: [{ fields: [{ name: "Body", text: "Hi Marta," }] }],
            },
            result: "Drafted Reply.",
            status: "completed",
          },
        ],
      }),
    );

    expect(draftOf(message.toolCalls![0]!)?.versions[0]?.fields[0]?.text).toBe("Hi Marta,");
  });

  it("builds a timeline for an assistant turn and none for a person's", () => {
    // A user message has no tools and no reasoning; giving it parts would make
    // the renderer look for a timeline that says nothing.
    expect(conversationMessageToChatMessage(raw()).parts).toBeDefined();
    expect(conversationMessageToChatMessage(raw({ role: "user" })).parts).toBeUndefined();
  });

  it("keeps the attachments, and their ids, which is what a re-send needs", () => {
    const message = conversationMessageToChatMessage(
      raw({
        role: "user",
        files: [
          { id: "f-1", filename: "invoice.pdf", mime_type: "application/pdf", file_type: "pdf" },
        ],
      }),
    );

    expect(message.files).toHaveLength(1);
    expect(message.fileIds).toEqual(["f-1"]);
  });

  it("treats a non-list files field as no attachments rather than crashing on it", () => {
    // Reachable from an older row where the column held null.
    const message = conversationMessageToChatMessage(raw({ files: null }));

    expect(message.files).toBeUndefined();
    expect(message.fileIds).toBeUndefined();
  });

  it("carries a rating and the tally beside it", () => {
    const message = conversationMessageToChatMessage(
      raw({ user_rating: 1, rating_count: { likes: 3, dislikes: 1 } }),
    );

    expect(message).toMatchObject({ user_rating: 1, rating_count: { likes: 3, dislikes: 1 } });
  });

  it("leaves the optional fields absent rather than null", () => {
    // `undefined` is what the live shape uses; a null would render as a rating of
    // zero and an agent id of nothing.
    const message = conversationMessageToChatMessage(raw({ agent_id: null, user_rating: null }));

    expect(message.agentId).toBeUndefined();
    expect(message.user_rating).toBeUndefined();
    expect(message.toolCalls).toBeUndefined();
  });
});

describe("a replayed turn that stopped to ask the person a question", () => {
  it("replays the question and the answer in the place they happened (#502)", () => {
    const message = conversationMessageToChatMessage(
      raw({
        content: "Deploying to eu-west-1.",
        parts: [
          { type: "text", text: "I need to know first. " },
          { type: "ask_user", question: "Which region?", answer: "eu-west-1" },
          { type: "text", text: "Deploying to eu-west-1." },
        ],
      }),
    );

    expect(
      message.parts?.map((p) =>
        p.type === "ask_user" ? [p.type, p.question, p.answer] : [p.type, p.content],
      ),
    ).toEqual([
      ["text", "I need to know first. "],
      ["ask_user", "Which region?", "eu-west-1"],
      ["text", "Deploying to eu-west-1."],
    ]);
  });

  it("carries which delegate asked, where one did (#1042)", () => {
    const message = conversationMessageToChatMessage(
      raw({
        parts: [
          {
            type: "ask_user",
            question: "Which region?",
            answer: "eu-west-1",
            asked_by: "deployer",
          },
        ],
      }),
    );

    expect(message.parts?.[0]?.askedBy).toBe("deployer");
  });

  it("leaves it unset for a question the main agent asked itself", () => {
    const message = conversationMessageToChatMessage(
      raw({ parts: [{ type: "ask_user", question: "Which region?", answer: "eu-west-1" }] }),
    );

    expect(message.parts?.[0]?.askedBy).toBeUndefined();
  });
});

it("gives each addition of a replayed turn the person who wrote it", () => {
  const nora = { user_id: "u-2", name: "Nora", has_avatar: false, avatar_color: null };
  const { parts } = conversationMessageToChatMessage(
    raw({
      role: "assistant",
      parts: [
        { type: "steer", text: "" },
        { type: "text", text: "Looking." },
        { type: "steer", text: "In euros" },
        { type: "steer", text: "And round them" },
      ],
      steered_by: [{ sender: null }, { sender: nora }, { sender: null, sender_gone: true }],
    }),
  );

  expect(parts?.map((part) => [part.content, part.steeredBy])).toEqual([
    ["Looking.", undefined],
    ["In euros", { sender: nora }],
    ["And round them", { sender: null, sender_gone: true }],
  ]);
});

it("gives an addition from a channel the chat account that wrote it", () => {
  const { parts } = conversationMessageToChatMessage(
    raw({
      role: "assistant",
      parts: [{ type: "steer", text: "In euros" }],
      steered_by: [
        { sender: null, sender_gone: false, author: { platform: "slack", username: "ada" } },
      ],
    }),
  );

  expect(parts?.[0]?.steeredBy?.account).toEqual({ platform: "slack", name: "@ada" });
});

describe("conversationMessagesToChatMessages", () => {
  it("converts a whole history in order", () => {
    const messages = conversationMessagesToChatMessages([
      raw({ id: "m-1", role: "user", content: "How long?" }),
      raw({ id: "m-2" }),
    ]);

    expect(messages.map((message) => message.id)).toEqual(["m-1", "m-2"]);
  });
});

describe("what a stored message says it cost", () => {
  it("travels with the message, so a reopened thread prices its own answers", () => {
    const message = conversationMessageToChatMessage({
      id: "m-1",
      conversation_id: "c-1",
      role: "assistant",
      content: "answered",
      created_at: "2026-08-03T20:00:00Z",
      input_tokens: 4055,
      output_tokens: 24,
      cost_usd: "0.001200",
    });

    expect(message.usage).toMatchObject({
      input_tokens: 4055,
      output_tokens: 24,
      cost_usd: "0.001200",
    });
  });

  it("carries nothing for a message written before it was recorded", () => {
    const message = conversationMessageToChatMessage({
      id: "m-1",
      conversation_id: "c-1",
      role: "assistant",
      content: "answered",
      created_at: "2026-08-03T20:00:00Z",
    });

    expect(message.usage).toBeUndefined();
  });

  it("keeps the agent and the version the row names", () => {
    // The chat page had its own copy of this mapping that dropped both, so a
    // reloaded transcript drew a generic robot beside every answer.
    const message = conversationMessageToChatMessage({
      id: "m-1",
      conversation_id: "c-1",
      role: "assistant",
      content: "answered",
      created_at: "2026-08-03T20:00:00Z",
      agent_id: "a-1",
      agent_version: 3,
    });

    expect(message).toMatchObject({ agentId: "a-1", agentVersion: 3 });
  });
});

describe("which run a replayed turn belongs to", () => {
  it("carries the run through, so a reloaded turn groups as the live one did", () => {
    // A run that parked on an approval leaves several messages. The list draws
    // them as one turn by matching this id, and a reload that dropped it would
    // show three agents where the live chat showed one.
    expect(conversationMessageToChatMessage(raw({ run_id: "r-9" })).runId).toBe("r-9");
  });

  it("leaves a turn written outside a run ungrouped", () => {
    // Null is "not recorded", not "the same run as the one above".
    expect(conversationMessageToChatMessage(raw({ run_id: null })).runId).toBeUndefined();
  });
});

describe("a replayed turn whose run was stopped", () => {
  it("says so, because a truncated answer reads like a finished one", () => {
    expect(conversationMessageToChatMessage(raw({ run_status: "cancelled" })).wasStopped).toBe(
      true,
    );
  });

  it("marks only a cancelled run", () => {
    // A completed run needs no marker; a run still going has no answer on screen
    // to mark; a failed one has its own persisted failure marker.
    for (const status of ["completed", "running", "failed", "budget_exceeded", null]) {
      expect(conversationMessageToChatMessage(raw({ run_status: status })).wasStopped).toBe(false);
    }
  });
});

describe("how long a replayed turn's run took", () => {
  it("carries the run's span, which folds the work into one line", () => {
    expect(conversationMessageToChatMessage(raw({ run_duration_ms: 12_400 })).runDurationMs).toBe(
      12_400,
    );
  });

  it("says nothing for a run with no end", () => {
    expect(conversationMessageToChatMessage(raw({ run_duration_ms: null })).runDurationMs).toBe(
      undefined,
    );
  });
});

describe("a stored tool call that never finished", () => {
  it("keeps a live run's tool active until it has an outcome", () => {
    const message = conversationMessageToChatMessage(
      raw({
        run_status: "running",
        tool_calls: [
          { tool_call_id: "one", tool_name: "execute", args: {}, status: "running" },
          { tool_call_id: "two", tool_name: "execute", args: {}, status: "completed" },
        ],
      }),
    );
    expect(message.toolCalls?.map((call) => call.status)).toEqual(["running", "completed"]);
  });

  it("stops looking like it is running", () => {
    // Nothing on this screen can finish it: the frames that would have are long
    // gone, and some rows never get an outcome at all - an expired approval, a run
    // that broke mid-call. Left as `running` the step pulsed forever, in the
    // present tense, under a conversation that ended days ago.
    const message = conversationMessageToChatMessage(
      raw({
        tool_calls: [
          { tool_call_id: "tc-1", tool_name: "execute", args: {}, status: "running" },
          { tool_call_id: "tc-2", tool_name: "execute", args: {}, status: "pending" },
        ],
      }),
    );

    expect(message.toolCalls?.map((call) => call.status)).toEqual(["unfinished", "unfinished"]);
  });

  it("keeps every status that did record an outcome", () => {
    // `failed` is this repository's word for what the chat calls `error`.
    const message = conversationMessageToChatMessage(
      raw({
        tool_calls: [
          { tool_call_id: "tc-1", tool_name: "execute", args: {}, status: "completed" },
          { tool_call_id: "tc-2", tool_name: "execute", args: {}, status: "failed" },
        ],
      }),
    );

    expect(message.toolCalls?.map((call) => call.status)).toEqual(["completed", "error"]);
  });

  it("keeps a parked call saying it waits for approval", () => {
    // Not an unwritten outcome: the run parked on this call and a person can
    // still decide it. Mapped to `unfinished` the one step somebody has to act
    // on read as a step that ran, and the reloaded page said nothing about
    // waiting (#601).
    const message = conversationMessageToChatMessage(
      raw({
        tool_calls: [
          { tool_call_id: "tc-1", tool_name: "send_email", args: {}, status: "awaiting_approval" },
        ],
      }),
    );

    expect(message.toolCalls?.map((call) => call.status)).toEqual(["awaiting_approval"]);
  });
});

describe("a replayed turn spoken in a call (#54)", () => {
  it("keeps its turn id and whether the caller talked over it", () => {
    const spoken = conversationMessageToChatMessage(
      raw({ turn_id: "c1:3:assistant", interrupted: true }),
    );
    expect(spoken.turnId).toBe("c1:3:assistant");
    expect(spoken.interrupted).toBe(true);
  });

  it("marks nothing on a typed turn", () => {
    const typed = conversationMessageToChatMessage(raw({ turn_id: null, interrupted: false }));
    expect(typed.turnId).toBeUndefined();
    expect(typed.interrupted).toBeUndefined();
  });
});

it("keeps the persisted submission correlation for reconnect reconciliation", () => {
  expect(
    conversationMessageToChatMessage(raw({ role: "user", client_message_id: "nonce" }))
      .clientMessageId,
  ).toBe("nonce");
});

it("restores a phone receipt card without copying a private report into the timeline", () => {
  const message = conversationMessageToChatMessage(
    raw({
      parts: [{ type: "phone_call", phone_call_id: "phone-intent" }],
      content: "Telephone call requested.",
    }),
  );
  expect(message.parts).toEqual([
    { id: expect.any(String), type: "phone_call", phoneCallId: "phone-intent" },
  ]);
});

it("restores the recorded turn workspace independently of current Work on", () => {
  const message = conversationMessageToChatMessage(
    raw({
      parts: [
        { type: "text", text: "Done", file_source: { kind: "local", id: "original-source" } },
      ],
    }),
  );
  expect(message.fileSource).toEqual({ kind: "local", id: "original-source" });
});

describe("a pause inside a delegated task", () => {
  it.each([
    ["awaiting_approval", "approval"],
    ["awaiting_answer", "answer"],
    ["running", undefined],
    ["completed", undefined],
  ])("retains %s at the run level", (status, expected) => {
    expect(conversationMessageToChatMessage(raw({ run_status: status })).runWaitingFor).toBe(
      expected,
    );
  });
});

it("preserves the parent run start instead of using the segment save time", () => {
  const converted = conversationMessageToChatMessage({
    id: "segment",
    role: "assistant",
    content: "",
    conversation_id: "chat",
    created_at: "2026-11-05T18:11:53Z",
    run_started_at: "2026-11-05T18:11:13Z",
  });
  expect(converted.runStartedAt?.toISOString()).toBe("2026-11-05T18:11:13.000Z");
});

it("replays a persisted setup reply with its original agent and configuration card", () => {
  const message = conversationMessageToChatMessage(
    raw({
      agent_id: "starter",
      content: "Connect a model.",
      parts: [
        { type: "text", text: "Connect a model." },
        { type: "model_setup", setup_agent_id: "starter" },
      ],
    }),
  );
  expect(message.agentId).toBe("starter");
  expect(message.runId).toBeUndefined();
  expect(message.parts?.map((part) => part.type)).toEqual(["text", "model_setup"]);
  expect(message.parts?.[1]?.setupAgentId).toBe("starter");
});

it("keeps renderer identity when rebuilding a saved or run-timeline turn", () => {
  const message = conversationMessageToChatMessage(
    raw({
      tool_calls: [
        {
          tool_call_id: "call",
          tool_name: "compose",
          tool_id: "write_draft",
          presentation_kind: "draft",
          args: {},
          result: "Drafted Reply.",
          status: "completed",
        },
      ],
    }),
  );
  expect(message.toolCalls?.[0]).toMatchObject({
    name: "compose",
    tool_id: "write_draft",
    presentation_kind: "draft",
  });
});

it("keeps a hidden call's stamp when rebuilding a saved turn", () => {
  const call = {
    tool_call_id: "call",
    tool_name: "look_up_account",
    args: {},
    result: "[REDACTED]",
    status: "completed",
  };
  const message = conversationMessageToChatMessage(
    raw({
      tool_calls: [
        { ...call, ui_visibility: "redacted" },
        { ...call, tool_call_id: "other" },
      ],
    }),
  );
  expect(message.toolCalls?.map((tc) => tc.ui_visibility)).toEqual(["redacted", null]);
});

it("restores a failed turn's state and safe cause after reloading", () => {
  const message = conversationMessageToChatMessage(
    raw({
      run_status: "failed",
      run_error: "The model provider blocked this response with its content filter.",
    }),
  );
  expect(message.runFailed).toBe(true);
  expect(message.runError).toContain("content filter");
});

it("marks a failed turn even when no detailed cause is available", () => {
  const message = conversationMessageToChatMessage(raw({ run_status: "failed", run_error: null }));
  expect(message.runFailed).toBe(true);
  expect(message.runError).toBeUndefined();
});

it.each([
  ["awaiting_approval", "ask_all_owner_lost_configuration"],
  ["completed", undefined],
])("says why a decided %s run still waits only while it waits", (status, expected) => {
  const message = conversationMessageToChatMessage(
    raw({ run_status: status, run_waiting_reason: "ask_all_owner_lost_configuration" }),
  );
  expect(message.runWaitingReason).toBe(expected);
});

it("does not show a stale failure on a completed turn", () => {
  const message = conversationMessageToChatMessage(
    raw({ run_status: "completed", run_error: "old failure" }),
  );
  expect(message.runFailed).toBe(false);
  expect(message.runError).toBeUndefined();
});

for (const status of ["budget_exceeded", "guardrail_blocked", "loop_stopped"]) {
  it(`keeps the failure notice after reloading a ${status} turn`, () => {
    const message = conversationMessageToChatMessage(raw({ run_status: status }));
    expect(message.runFailed).toBe(true);
    expect(message.wasStopped).toBe(false);
  });
}

it.each([
  "completed",
  "cancelled",
  "failed",
  "guardrail_blocked",
  "budget_exceeded",
  "loop_stopped",
])("marks a persisted %s run as terminal", (status) => {
  expect(conversationMessageToChatMessage(raw({ run_status: status })).runFinished).toBe(true);
});

it.each([null, "awaiting_approval", "awaiting_answer", "running"])(
  "never infers completion from a %s run",
  (status) => {
    expect(conversationMessageToChatMessage(raw({ run_status: status })).runFinished).toBe(false);
  },
);
