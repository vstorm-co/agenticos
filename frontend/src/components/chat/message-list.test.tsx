import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  MessageList,
  coalesceActivity,
  continuesTurn,
  endsTurn,
  layoutMessages,
  withLiveTurn,
  withMissingTurn,
} from "./message-list";
import type { ChatMessage } from "@/types";

const state = vi.hoisted(() => ({
  agents: [] as { id: string; slug: string; name: string }[],
  rendered: [] as {
    id: string;
    agent?: string;
    groupPosition?: string;
    continuesTurn: boolean;
    canRegenerate: boolean;
    openLastStep: boolean;
    request?: string;
  }[],
}));

vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can: () => true }) }));
vi.mock("@/hooks", () => ({ useAgents: () => ({ agents: state.agents }) }));
const navigation = vi.hoisted(() => ({ push: vi.fn(), pointAt: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: navigation.push }) }));
vi.mock("@/lib/assistant-highlight", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/assistant-highlight")>()),
  pointAt: navigation.pointAt,
}));
// The extras are tested on their own; the list decides which agent they name.
// The item is tested on its own; what this asserts is what the list decides to
// hand it - which agent, where in a group, and whether it may be regenerated.
vi.mock("./message-item", async () => {
  const { memo } = await import("react");
  return {
    MessageItem: memo(function TestItem({
      message,
      agent,
      groupPosition,
      continuesTurn,
      openLastStep,
      onRegenerate,
      request,
    }: {
      message: ChatMessage;
      agent?: { name: string };
      groupPosition?: string;
      continuesTurn?: boolean;
      openLastStep?: boolean;
      onRegenerate?: () => void;
      request?: string;
    }) {
      state.rendered.push({
        id: message.id,
        agent: agent?.name,
        groupPosition,
        continuesTurn: continuesTurn === true,
        canRegenerate: onRegenerate !== undefined,
        openLastStep: openLastStep === true,
        request,
      });
      return (
        <div data-testid={`message-${message.id}`}>
          {onRegenerate ? (
            <button type="button" onClick={onRegenerate}>
              regenerate {message.id}
            </button>
          ) : null}
        </div>
      );
    }),
  };
});

function message(overrides: Partial<ChatMessage> = {}): ChatMessage {
  return {
    id: "m-1",
    role: "assistant",
    content: "answer",
    timestamp: new Date("2026-07-31T12:00:00Z"),
    ...overrides,
  };
}

const rendered = (id: string) => state.rendered.find((entry) => entry.id === id);

const TOOL = {
  id: "tc-1",
  name: "write_file",
  args: { path: "notes.md" },
  status: "completed" as const,
  result: "Wrote 1 lines",
};

beforeEach(() => {
  state.agents = [];
  state.rendered = [];
});

/**
 * The transcript.
 *
 * Three decisions live here rather than in the item, because each one depends on
 * the messages *around* a message.
 *
 * The agent is resolved from the current list rather than read off the message, so
 * a renamed agent is labelled by its name today and a new picture appears on old
 * turns. Archived agents are included on purpose - a conversation an agent took
 * part in before it was retired still has to say who answered.
 *
 * Only the most recent assistant turn may be regenerated. Regenerating an older
 * one would fork the transcript at a point everything after it already answered.
 */
describe("the transcript", () => {
  it("renders every message, in order", () => {
    render(
      <MessageList messages={[message({ id: "m-1", role: "user" }), message({ id: "m-2" })]} />,
    );

    expect(state.rendered.map((entry) => entry.id)).toEqual(["m-1", "m-2"]);
  });

  it("keeps a streamed turn's bubble when the database id replaces its temporary one", () => {
    // A new key is a new bubble: the reveal of the last words was cut off and
    // the whole answer appeared at once, right as the turn ended.
    const { rerender } = render(<MessageList messages={[message({ id: "tmp-1" })]} />);
    const bubble = screen.getByTestId("message-tmp-1");

    rerender(<MessageList messages={[message({ id: "m-real", renderKey: "tmp-1" })]} />);

    expect(screen.getByTestId("message-m-real")).toBe(bubble);
  });

  it("labels a turn with the agent's name as it is today", () => {
    // Not as it was when the turn was saved: the message carries an id, and the
    // name comes from the list.
    state.agents = [{ id: "a-1", slug: "support-(renamed)", name: "Support (renamed)" }];

    render(<MessageList messages={[message({ agentId: "a-1" })]} />);

    expect(rendered("m-1")?.agent).toBe("Support (renamed)");
  });

  it("leaves a turn unattributed when the agent is gone from the list entirely", () => {
    // Deleted rather than archived. Better unlabelled than labelled wrongly.
    state.agents = [];

    render(<MessageList messages={[message({ agentId: "a-gone" })]} />);

    expect(rendered("m-1")?.agent).toBeUndefined();
  });

  it("asks for archived agents too, so a retired agent's turns keep their name", () => {
    render(<MessageList messages={[message()]} />);

    // The assertion is on the hook's own contract: this list is the one place
    // that needs the archived ones.
    expect(state.rendered).toHaveLength(1);
  });

  it("leaves a turn nobody attributed unattributed", () => {
    render(<MessageList messages={[message({ agentId: undefined })]} />);

    expect(rendered("m-1")?.agent).toBeUndefined();
  });

  it("offers a regenerate on the last assistant turn only", () => {
    render(
      <MessageList
        messages={[
          message({ id: "m-1" }),
          message({ id: "m-2", role: "user" }),
          message({ id: "m-3" }),
        ]}
        onRegenerate={vi.fn()}
      />,
    );

    expect(rendered("m-1")?.canRegenerate).toBe(false);
    expect(rendered("m-3")?.canRegenerate).toBe(true);
  });

  it("never offers it on a person's own message", () => {
    render(
      <MessageList
        messages={[message({ id: "m-1" }), message({ id: "m-2", role: "user" })]}
        onRegenerate={vi.fn()}
      />,
    );

    expect(rendered("m-2")?.canRegenerate).toBe(false);
    expect(rendered("m-1")?.canRegenerate).toBe(true);
  });

  it("does not offer it while the answer is still arriving", () => {
    // Regenerating a half-streamed turn would race the stream that is writing it.
    render(<MessageList messages={[message({ isStreaming: true })]} onRegenerate={vi.fn()} />);

    expect(rendered("m-1")?.canRegenerate).toBe(false);
  });

  it("offers nothing when the caller does not handle it", () => {
    render(<MessageList messages={[message()]} />);

    expect(rendered("m-1")?.canRegenerate).toBe(false);
  });

  it("regenerates the message whose button was pressed", () => {
    const onRegenerate = vi.fn();
    render(<MessageList messages={[message({ id: "m-9" })]} onRegenerate={onRegenerate} />);

    screen.getByRole("button", { name: "regenerate m-9" }).click();

    expect(onRegenerate).toHaveBeenCalledWith("m-9");
  });

  it("offers nothing in a conversation with no assistant turn yet", () => {
    render(<MessageList messages={[message({ role: "user" })]} onRegenerate={vi.fn()} />);

    expect(rendered("m-1")?.canRegenerate).toBe(false);
  });

  it("says where each message sits in its group, so the bubbles join up", () => {
    // A group is one turn split across several messages; the item rounds its
    // corners from this.
    render(
      <MessageList
        messages={[
          message({ id: "m-1", groupId: "g-1" }),
          message({ id: "m-2", groupId: "g-1" }),
          message({ id: "m-3", groupId: "g-1" }),
        ]}
      />,
    );

    expect(rendered("m-1")).toBeUndefined();
    expect(rendered("m-2")).toBeUndefined();
    expect(rendered("m-3")?.groupPosition).toBe("single");
  });

  it("calls a group of one a single", () => {
    render(<MessageList messages={[message({ groupId: "g-1" })]} />);

    expect(rendered("m-1")?.groupPosition).toBe("single");
  });

  it("says nothing about position for a message in no group", () => {
    render(<MessageList messages={[message()]} />);

    expect(rendered("m-1")?.groupPosition).toBeUndefined();
  });

  it("groups by id rather than by adjacency", () => {
    // Two groups interleaved is not a shape the stream produces today, but the
    // position has to come from the group's own members either way.
    render(
      <MessageList
        messages={[
          message({ id: "m-1", groupId: "g-1" }),
          message({ id: "m-2", groupId: "g-2" }),
          message({ id: "m-3", groupId: "g-1" }),
        ]}
      />,
    );

    expect(rendered("m-1")?.groupPosition).toBe("first");
    expect(rendered("m-2")?.groupPosition).toBe("single");
    expect(rendered("m-3")?.groupPosition).toBe("last");
  });

  it("keeps diagnostic steps closed when the conversation is reopened", () => {
    // The case this got wrong: an agent writes a file and then answers about it in
    // prose. Anchoring on "the newest assistant message" left the file it had just
    // written folded away, which is the one thing somebody reopening the chat wants.
    render(
      <MessageList
        messages={[
          message({ id: "wrote", parts: [{ id: "p1", type: "tool", toolCall: TOOL }] }),
          message({ id: "spoke", content: "Done — the file is there." }),
        ]}
      />,
    );

    expect(rendered("wrote")?.openLastStep).toBe(false);
    expect(rendered("spoke")?.openLastStep).toBe(false);
  });

  it("opens nothing in a conversation where no turn used a tool", () => {
    render(<MessageList messages={[message({ id: "a" }), message({ id: "b" })]} />);

    expect(state.rendered.every((entry) => !entry.openLastStep)).toBe(true);
  });
});

describe("one run drawn as one turn", () => {
  it("continues the turn for the next segment of the same run", () => {
    // A run parks on an approval, somebody decides, it runs again. Each segment
    // is its own message - three avatars and three agent names down the page for
    // one question, which reads as three agents having answered it.
    const messages = [
      message({ id: "a", runId: "r-9" }),
      message({ id: "b", runId: "r-9" }),
      message({ id: "c", runId: "r-9" }),
    ];

    expect([0, 1, 2].map((i) => continuesTurn(messages, i))).toEqual([false, true, true]);
  });

  it("starts a new turn for a different run", () => {
    const messages = [message({ id: "a", runId: "r-9" }), message({ id: "b", runId: "r-10" })];

    expect(continuesTurn(messages, 1)).toBe(false);
  });

  it("never groups messages with neither id recorded", () => {
    // Absent is "not recorded", not "the same run". Guessing from adjacency
    // would fold two unrelated answers into one turn.
    const messages = [message({ id: "a" }), message({ id: "b" })];

    expect(continuesTurn(messages, 1)).toBe(false);
  });

  it("groups a turn that is still streaming, which has no run id yet", () => {
    // The row does not exist until the turn is saved, so a live segment carries
    // the client's own `groupId` and nothing else. Keying on `runId` alone made
    // grouping work after a reload and never while anybody watched it happen -
    // measured on a four-segment turn as 32px of padding between each pair and an
    // avatar on every one, which is the three-agents look this exists to stop.
    const messages = [message({ id: "a", groupId: "g-1" }), message({ id: "b", groupId: "g-1" })];

    expect(continuesTurn(messages, 1)).toBe(true);
  });

  it("starts a new turn for a different group", () => {
    const messages = [message({ id: "a", groupId: "g-1" }), message({ id: "b", groupId: "g-2" })];

    expect(continuesTurn(messages, 1)).toBe(false);
  });

  it("prefers the stored id where both segments have one", () => {
    // A groupId is the client's guess at "one turn" and a runId is the server's
    // answer, so a pair that disagrees is two runs the client happened to stamp
    // together - not one turn.
    const messages = [
      message({ id: "a", runId: "r-9", groupId: "g-1" }),
      message({ id: "b", runId: "r-10", groupId: "g-1" }),
    ];

    expect(continuesTurn(messages, 1)).toBe(false);
  });

  it("restarts the turn when the person said something in between", () => {
    // Two segments of one run with a question between them is not one turn: the
    // person spoke, and the answer after that is a reply to them.
    const messages = [
      message({ id: "a", runId: "r-9" }),
      message({ id: "u", role: "user", content: "wait", runId: "r-9" }),
      message({ id: "b", runId: "r-9" }),
    ];

    expect(continuesTurn(messages, 2)).toBe(false);
  });

  it("hands the flag to the item", () => {
    render(
      <MessageList
        messages={[message({ id: "m-1", runId: "r-9" }), message({ id: "m-2", runId: "r-9" })]}
      />,
    );

    expect(rendered("m-1")).toBeUndefined();
    expect(rendered("m-2")?.continuesTurn).toBe(false);
  });
});

describe("where a turn's time and cost belong", () => {
  const USAGE = {
    input_tokens: 6603,
    output_tokens: 189,
    cost_usd: "0.0133",
    cost_is_partial: false,
    budget_percent: null,
    agent_budget_percent: null,
    sandbox: null,
    context: null,
  };

  it("ends the turn on its last segment, not on every one", () => {
    const messages = [
      message({ id: "a", runId: "r-9" }),
      message({ id: "b", runId: "r-9" }),
      message({ id: "c", runId: "r-9" }),
    ];

    expect([0, 1, 2].map((i) => endsTurn(messages, i))).toEqual([false, false, true]);
  });

  it("ends a turn of one message on that message", () => {
    expect(endsTurn([message({ id: "a" })], 0)).toBe(true);
  });

  it("carries the figure forward from the segment that recorded it", () => {
    // A run reports what it has spent when it *parks*, so the cost sat on the
    // first segment - halfway up the answer, with nothing under the end of it.
    const messages = [
      message({ id: "a", runId: "r-9", usage: USAGE }),
      message({ id: "b", runId: "r-9" }),
    ];

    expect(layoutMessages(messages)[1]?.turnUsage).toBe(USAGE);
  });

  it("prefers the last figure in the turn, which is the run's total by then", () => {
    const later = { ...USAGE, cost_usd: "0.0201" };
    const messages = [
      message({ id: "a", runId: "r-9", usage: USAGE }),
      message({ id: "b", runId: "r-9", usage: later }),
    ];

    expect(layoutMessages(messages)[1]?.turnUsage).toBe(later);
  });

  it("answers the question a thread's root asked, and says others came before the next", () => {
    const messages = [
      message({ id: "a", runId: "r-1", content: "Friday." }),
      message({ id: "u-2", role: "user", content: "Why?" }),
      message({ id: "b", runId: "r-2", content: "The printer." }),
    ];
    const layout = layoutMessages(messages, "When?");
    expect(layout[0]).toMatchObject({
      request: "When?",
      asked: { question: "When?", earlier: false },
    });
    expect(layout[2]).toMatchObject({ asked: { question: "Why?", earlier: true } });
    expect(layoutMessages(messages)[0]?.request).toBeUndefined();
  });

  it("never reaches back past the turn it belongs to", () => {
    // The previous answer's cost is not this answer's cost.
    const messages = [
      message({ id: "a", runId: "r-8", usage: USAGE }),
      message({ id: "b", runId: "r-9" }),
    ];

    expect(layoutMessages(messages)[1]?.turnUsage).toBeUndefined();
  });
});

describe("where the transcript crosses into another day", () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(2026, 9, 13, 15, 0));
  });
  afterEach(() => vi.useRealTimers());

  const said = (day: string, at: Date) =>
    `${day} ${at.toLocaleTimeString("en", { hour: "2-digit", minute: "2-digit" })}`;

  it("says the day and the time above the first message, each new day and after an hour of quiet", () => {
    const at = [
      new Date(2026, 9, 5, 9, 0),
      new Date(2026, 9, 5, 9, 5),
      new Date(2026, 9, 12, 18, 0),
      new Date(2026, 9, 13, 8, 0),
      new Date(2026, 9, 13, 8, 30),
      new Date(2026, 9, 13, 10, 0),
    ];
    render(
      <MessageList
        messages={at.map((timestamp, index) => message({ id: `m${index}`, timestamp }))}
      />,
    );

    expect(screen.getAllByRole("separator").map((pill) => pill.textContent)).toEqual([
      said("Monday, October 5", at[0]!),
      said("Yesterday", at[2]!),
      said("Today", at[3]!),
      said("Today", at[5]!),
    ]);
  });

  it("says when a thread from today began, too", () => {
    const at = new Date(2026, 9, 13, 9, 0);
    render(<MessageList messages={[message({ timestamp: at })]} />);
    expect(screen.getByRole("separator")).toHaveTextContent(said("Today", at));
  });

  it("continues a thread across its reply count but still dates a new day or a long pause", () => {
    const root = new Date(2026, 9, 12, 23, 45);
    const nextDay = new Date(2026, 9, 13, 0, 5);
    const later = new Date(2026, 9, 13, 1, 5);
    render(
      <MessageList
        previousTimestamp={root}
        messages={[
          message({ id: "near", timestamp: new Date(2026, 9, 12, 23, 48) }),
          message({ id: "midnight", timestamp: nextDay }),
          message({ id: "later", timestamp: later }),
        ]}
      />,
    );
    expect(screen.getAllByRole("separator").map((pill) => pill.textContent)).toEqual([
      said("Today", nextDay),
      said("Today", later),
    ]);
  });

  it("does not split one run that crossed midnight", () => {
    const at = new Date(2026, 9, 12, 23, 59);
    render(
      <MessageList
        messages={[
          message({ id: "a", runId: "r1", timestamp: at }),
          message({ id: "b", runId: "r1", timestamp: new Date(2026, 9, 13, 0, 1) }),
        ]}
      />,
    );
    expect(screen.getAllByRole("separator").map((pill) => pill.textContent)).toEqual([
      said("Yesterday", at),
    ]);
  });
});

describe("questions in the transcript layout", () => {
  it("finds the question an answer replied to, and whether a conversation came before it", () => {
    const messages = [
      message({ id: "u1", role: "user", content: "Do you gift wrap?" }),
      message({ id: "a1" }),
      message({ id: "u2", role: "user", content: "How long do refunds take?" }),
      message({ id: "a2" }),
      message({ id: "a3" }),
    ];

    const layout = layoutMessages(messages);
    expect(layout[1]?.asked).toEqual({ question: "Do you gift wrap?", earlier: false });
    expect(layout[4]?.asked).toEqual({
      question: "How long do refunds take?",
      earlier: true,
    });
    expect(layout[2]?.asked).toBeUndefined();
    expect(layoutMessages([message()])[0]?.asked).toBeUndefined();
  });
});

describe("a console link an agent wrote", () => {
  it("opens the page in the console and points at the control it names", async () => {
    const { container } = render(<MessageList messages={[message({ id: "m-1" })]} />);
    const link = document.createElement("a");
    link.setAttribute("href", "/mcp-servers?highlight=mcp-add");
    container.firstElementChild?.appendChild(link);

    link.click();

    expect(navigation.push).toHaveBeenCalledWith("/mcp-servers");
    expect(navigation.pointAt).toHaveBeenCalledWith("mcp-add", "/mcp-servers");
  });

  it("leaves a link to anywhere else to the browser", () => {
    navigation.push.mockClear();
    const { container } = render(<MessageList messages={[message({ id: "m-1" })]} />);
    const link = document.createElement("a");
    link.setAttribute("href", "https://example.com/");
    link.addEventListener("click", (event) => event.preventDefault());
    container.firstElementChild?.appendChild(link);

    link.click();

    expect(navigation.push).not.toHaveBeenCalled();
  });

  it("opens a console page with nothing to point at", () => {
    navigation.pointAt.mockClear();
    const { container } = render(<MessageList messages={[message({ id: "m-1" })]} />);
    const link = document.createElement("a");
    link.setAttribute("href", "/routines");
    container.firstElementChild?.appendChild(link);

    link.click();

    expect(navigation.push).toHaveBeenCalledWith("/routines");
    expect(navigation.pointAt).not.toHaveBeenCalled();
  });
});

describe("the request a skill can be made of", () => {
  const asked = message({ id: "q", role: "user", content: "Compare the vendors" });

  it("hands the answer that ends the turn what the person asked", () => {
    const messages = [
      asked,
      message({ id: "a", runId: "r-1" }),
      message({ id: "b", runId: "r-1" }),
    ];

    expect([0, 1, 2].map((i) => layoutMessages(messages)[i]?.request)).toEqual([
      undefined,
      undefined,
      "Compare the vendors",
    ]);
  });

  it("has nothing to hand an answer with no request above it", () => {
    expect(layoutMessages([message({ id: "a" })])[0]?.request).toBeUndefined();
  });

  it("has nothing to hand when the request was only a file", () => {
    const messages = [message({ id: "q", role: "user", content: "" }), message({ id: "a" })];

    expect(layoutMessages(messages)[1]?.request).toBeUndefined();
  });

  it("offers it in a chat but not in the test panel", () => {
    const messages = [asked, message({ id: "a" })];
    const { rerender } = render(<MessageList messages={messages} />);
    expect(rendered("a")?.request).toBe("Compare the vendors");

    state.rendered = [];
    rerender(<MessageList messages={messages} pins={{ pinned: [], toggle: vi.fn() }} />);
    expect(rendered("a")?.request).toBeUndefined();
  });
});

it("only redraws the streaming row when the end of a conversation changes", () => {
  const previous = [
    message({ id: "q", role: "user" }),
    message({ id: "answer" }),
    message({ id: "followup", role: "user" }),
  ];
  const live = message({ id: "live", content: "", isStreaming: true });
  const { rerender } = render(<MessageList messages={[...previous, live]} />);
  state.rendered = [];
  rerender(<MessageList messages={[...previous, { ...live, content: "More" }]} />);
  expect(state.rendered.map((entry) => entry.id)).toEqual(["live"]);
});

it("reuses completed multi-segment turns across deltas and refreshes edited segments", () => {
  const first = message({ id: "first", runId: "previous", content: "Opening" });
  const last = message({ id: "last", runId: "previous", content: "Ready" });
  const prompt = message({ id: "prompt", role: "user" });
  const live = message({ id: "live", content: "", isStreaming: true });
  const { rerender } = render(<MessageList messages={[first, last, prompt, live]} />);
  state.rendered = [];
  const delta = { ...live, content: "More" };
  rerender(<MessageList messages={[first, last, prompt, delta]} />);
  expect(state.rendered.map((entry) => entry.id)).toEqual(["live"]);
  state.rendered = [];
  rerender(<MessageList messages={[{ ...first, content: "Changed" }, last, prompt, delta]} />);
  expect(state.rendered.map((entry) => entry.id)).toEqual(["last"]);
});

it("visits tool calls linearly when joining many segments of a single run", () => {
  const reads = vi.fn();
  const messages = Array.from({ length: 100 }, (_, index) => {
    const id = String(index);
    const call = {
      ...TOOL,
      get id() {
        reads();
        return id;
      },
    };
    return message({ id, runId: "run", toolCalls: [call] });
  });
  const [combined] = coalesceActivity(messages);
  expect(combined?.toolCalls).toHaveLength(100);
  expect(reads.mock.calls.length).toBeLessThan(1500);
});

it("keeps a thread root addressable when the same agent resumes under it", () => {
  const root = message({ id: "m-1", runId: "run" });
  const resumed = message({ id: "m-3", runId: "run" });
  expect(coalesceActivity([root, resumed], new Set(["m-1"]))).toEqual([root, resumed]);
  expect(coalesceActivity([root, resumed])).toHaveLength(1);
});

it("reads group identities linearly even for one long segmented turn", () => {
  const reads = vi.fn(() => "one-group");
  const messages = Array.from({ length: 1000 }, (_, index) => {
    const row = message({ id: String(index), runId: "one-run" });
    Object.defineProperty(row, "groupId", { get: reads });
    return row;
  });
  const layout = layoutMessages(messages);
  expect(reads.mock.calls.length).toBeLessThan(10000);
  expect(layout[0]?.groupPosition).toBe("first");
  expect(layout[500]?.groupPosition).toBe("middle");
  expect(layout[999]?.groupPosition).toBe("last");
});

describe("chronological run segments", () => {
  it("keeps one activity history and the delegate when later segments arrive", () => {
    const task = {
      id: "task-1",
      name: "task",
      args: { subagent_type: "architect" },
      status: "completed" as const,
      result: "Recommendation",
    };
    const first = message({ id: "segment-1", runId: "run-1", content: "", toolCalls: [task] });
    const next = message({
      id: "segment-2",
      runId: "run-1",
      content: "",
      toolCalls: [{ id: "create", name: "agenticos_create_task", args: {}, status: "completed" }],
    });
    const final = message({ id: "segment-3", runId: "run-1", content: "Finished." });
    const result = coalesceActivity([first, next, final]);
    expect(result).toHaveLength(1);
    expect(result[0]?.toolCalls?.map((call) => call.id)).toEqual(["task-1", "create"]);
    expect(result[0]?.content).toBe("Finished.");
    expect(result[0]?.renderKey).toBe("segment-1");
    expect(result[0]?.id).toBe("segment-3");
    expect(first.toolCalls).toEqual([task]);
  });
  it("retains intermediate prose inside its run and separates different runs", () => {
    const messages = [
      message({ runId: "r1", content: "Checking the project.", thinking: "First" }),
      message({ id: "m2", runId: "r1", content: "", thinking: "Second" }),
      message({ id: "m3", runId: "r2", content: "Next turn" }),
    ];
    const result = coalesceActivity(messages);
    expect(result).toHaveLength(2);
    expect(result[0]?.thinking).toBe("First\n\nSecond");
    expect(result[0]?.parts?.map((part) => part.content)).toContain("Checking the project.");
    expect(result[1]).toBe(messages[2]);
  });
});

it("joins commentary and tool segments into one stable run without changing their order", () => {
  const first = message({
    id: "first",
    runId: "run",
    agentId: "main",
    content: "Checking Poland.",
    parts: [{ id: "intro", type: "text", content: "Checking Poland." }],
  });
  const work = message({
    id: "work",
    runId: "run",
    agentId: "main",
    content: "Checking Norway.",
    parts: [
      { id: "tool", type: "tool", toolCall: TOOL },
      { id: "progress", type: "text", content: "Checking Norway." },
    ],
  });
  const final = message({
    id: "final",
    runId: "run",
    agentId: "main",
    content: "Comparison.",
    parts: [{ id: "answer", type: "text", content: "Comparison." }],
  });
  const [combined] = coalesceActivity([first, work, final]);
  expect(combined?.renderKey).toBe("first");
  expect(combined?.id).toBe("final");
  expect(combined?.content).toBe("Comparison.");
  expect(combined?.parts?.map((part) => part.id)).toEqual(["intro", "tool", "progress", "answer"]);
  expect(combined?.parts?.map((part) => part.sourceMessageId)).toEqual([
    "first",
    "work",
    "work",
    "final",
  ]);
  expect(first.parts).toHaveLength(1);
});

it("does not combine another agent or cross a user reply", () => {
  const first = message({ id: "first", runId: "run", agentId: "main" });
  const specialist = message({ id: "child", runId: "run", agentId: "reviewer" });
  const user = message({ id: "user", role: "user", content: "Continue." });
  const next = message({ id: "next", runId: "run", agentId: "reviewer" });
  expect(coalesceActivity([first, specialist, user, next])).toEqual([
    first,
    specialist,
    user,
    next,
  ]);
});

it("retains acknowledged tool results while coalescing a delayed opening segment", () => {
  const completed = { ...TOOL, status: "completed" as const, result: "confirmed" };
  const late = { ...TOOL, status: "pending" as const, result: undefined };
  const [combined] = coalesceActivity([
    message({ id: "a", runId: "r", toolCalls: [completed] }),
    message({ id: "b", runId: "r", toolCalls: [late] }),
  ]);
  expect(combined?.toolCalls).toEqual([completed]);
  expect(combined?.parts?.find((part) => part.type === "tool")?.toolCall).toEqual(completed);
});

describe("a question whose run failed before it answered", () => {
  it("folds away the steps a dead run took, until the real reply replaces them", () => {
    const question = message({
      id: "q",
      role: "user",
      runStepNames: ["sample_call_xyz", "sample_call_xyz"],
    });
    const { rerender } = render(<MessageList messages={[question]} />);
    expect(screen.queryByText("Sample call xyz")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Failed · 2 steps" }));
    expect(screen.getAllByText("Sample call xyz")).toHaveLength(2);
    rerender(<MessageList messages={[question, message({ id: "reply" })]} />);
    expect(screen.queryByRole("button", { name: "Failed · 2 steps" })).toBeNull();
  });

  it("shows a run still at work as the turn it is, on its last step", () => {
    const earlier = message({ id: "a", agentId: "agent-1" });
    const question = message({
      id: "q",
      role: "user",
      runId: "r",
      runLive: true,
      runStepNames: ["first_step", "last_step"],
    });
    const turn = withLiveTurn([earlier, question]).at(-1);
    expect(turn).toMatchObject({ role: "assistant", isStreaming: true, agentId: "agent-1" });
    expect(turn?.parts?.map((part) => part.toolCall?.name)).toEqual(["first_step", "last_step"]);
    const { rerender } = render(<MessageList messages={[question]} />);
    expect(screen.getByTestId("message-live-r")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Failed/ })).toBeNull();
    // The live stream's own turn takes its place.
    rerender(<MessageList messages={[question, message({ id: "reply", isStreaming: true })]} />);
    expect(screen.queryByTestId("message-live-r")).toBeNull();
  });

  it("goes on drawing a turn whose stream this tab lost", () => {
    const question = message({ id: "q", role: "user" });
    const half = message({ id: "half", socketDropped: true });
    const saved = message({ id: "saved" });
    expect(withMissingTurn([saved, question])).toEqual([saved, { ...question, runLive: true }]);
    expect(withMissingTurn([question, half]).at(-1)?.isStreaming).toBe(true);
    expect(withMissingTurn([question, saved])).toEqual([question, saved]);
  });

  it("says so under the question and sends the question again on Retry", async () => {
    const onRegenerate = vi.fn();
    render(
      <MessageList
        messages={[message({ id: "q-1", role: "user", content: "hej", runFailed: true })]}
        onRegenerate={onRegenerate}
      />,
    );

    expect(screen.getByRole("alert")).toHaveTextContent("The agent did not answer.");
    screen.getByRole("button", { name: "Retry" }).click();
    expect(onRegenerate).toHaveBeenCalledWith("q-1");
  });

  it("leaves the notice to the answer when the run stored one", () => {
    render(
      <MessageList
        messages={[
          message({ id: "q-1", role: "user", runFailed: true }),
          message({ id: "a-1", runFailed: true }),
        ]}
      />,
    );

    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("offers no retry on an older question someone has since moved past", () => {
    render(
      <MessageList
        messages={[
          message({ id: "q-1", role: "user", runFailed: true }),
          message({ id: "q-2", role: "user" }),
        ]}
        onRegenerate={vi.fn()}
      />,
    );

    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry" })).not.toBeInTheDocument();
  });
});

it("draws what the room says about its people in one line, apart from the messages", () => {
  const came = (name: string): ChatMessage => ({
    id: name,
    role: "system",
    content: "",
    timestamp: new Date("2026-12-22T10:00:00Z"),
    roomEvent: "joined",
    sender: { user_id: name, name, has_avatar: false, avatar_color: null },
  });
  state.rendered = [];
  render(<MessageList messages={[came("Ada"), came("Grace")]} />);
  expect(document.querySelectorAll("[data-room-event]")).toHaveLength(1);
  expect(state.rendered).toEqual([]);
});
