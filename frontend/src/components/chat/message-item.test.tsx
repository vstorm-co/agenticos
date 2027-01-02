import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { avatarPalette } from "@/lib/avatar-color";
import { MessageItem } from "./message-item";
import { coalesceActivity, MessageList } from "./message-list";
import { MainChatContext } from "./main-chat-context";
import { RoomThreadsContext, type RoomThreads } from "./room-threads";
import { draftsAsText, draftsOf } from "@/lib/drafts";
import { correctionKey, useDraftCorrectionsStore } from "@/stores/draft-corrections-store";
import * as motion from "@/lib/motion";
import { groupWorkParts } from "@/lib/turn-timeline";
import { runsOf, TurnParts } from "./turn-parts";
import { apiClient } from "@/lib/api-client";
import { useAuthStore, useChatStore, useFilePreviewStore } from "@/stores";
import { ChatScope } from "@/stores/chat-scope";
import { useWorkingStore } from "@/stores/working-store";
import { useSourcesPanelStore } from "@/stores/sources-panel-store";
import type { Agent } from "@/types/agents";
import type {
  ChannelAccount,
  ChatMessage,
  ChatMessageFile,
  MessagePart,
  ToolCall,
  TurnUsage,
} from "@/types";

// The MCP connections a step is named from. `MessageItem` reads them once per turn
// and hands them to each step, so a public surface can render the same step without
// a session - the fetch would need one, and a query client to run it in.
// Its own test proves what a room keeps under a message; here only that it is drawn.
vi.mock("@/components/rooms/message-keeps", () => ({
  MessageKeeps: ({ messageId }: { messageId: string }) => (
    <div data-testid="keeps">{messageId}</div>
  ),
  MessageWords: ({ children }: { children: React.ReactNode }) => children,
}));
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can: () => true }) }));
vi.mock("@/hooks", () => ({ useAgents: () => ({ agents: [] }), useMcpToolServers: () => [] }));
// Anna (u-2) has the console open; nobody else is known.
vi.mock("@/hooks/use-presence", () => ({
  usePresence: (userId: string) =>
    userId === "u-2" ? { user_id: userId, state: "available" } : null,
}));
vi.mock("@/components/artifacts/artifact-frame", () => ({
  ArtifactFrame: ({ title }: { title: string }) => <span>page of {title}</span>,
}));
vi.mock("@/hooks/use-knowledge-bases", () => ({ useKnowledgeBaseFor: () => () => undefined }));
// Who the reader blocked, and the report a flag files: the chat folds a blocked
// teammate's turn and offers Report on what is not the reader's own.
const moderation = vi.hoisted(() => ({
  blocked: new Set<string>(),
  report: vi.fn(),
}));
vi.mock("@/hooks/use-moderation", () => ({
  useBlockedIds: () => moderation.blocked,
  useReportMessage: () => ({ mutateAsync: moderation.report, isPending: false }),
}));
vi.mock("./markdown-content", () => ({
  MarkdownContent: ({
    content,
    onCiteClick,
  }: {
    content: string;
    onCiteClick?: (index: number) => void;
  }) => (
    <div data-testid="markdown">
      {content}
      {onCiteClick ? (
        <button type="button" onClick={() => onCiteClick(2)}>
          cite 2
        </button>
      ) : null}
    </div>
  ),
}));
// The card is tested on its own; here it only needs to be identifiable.
vi.mock("./tool-results/routine", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./tool-results/routine")>();
  return {
    ...actual,
    RoutineResult: ({ routine }: { routine: { id: string } }) => (
      <div data-testid="routine-result">{routine.id}</div>
    ),
  };
});
vi.mock("./tool-call-card", () => ({
  ToolCallCard: ({ toolCall, startOpen }: { toolCall: ToolCall; startOpen?: boolean }) => (
    <div data-testid={`tool-${toolCall.id}`} data-open={String(startOpen === true)}>
      {toolCall.name}
    </div>
  ),
}));
// The shortcuts are tested on their own; here it only matters where they are
// offered, so each is a menu row naming what it was handed.
vi.mock("./turn-shortcuts", () => ({
  useTurnShortcuts: (input: { request: string; agentId: string | null } | null) => ({
    actions: input
      ? [
          {
            id: "keep",
            label: `Keep: ${input.request} (${input.agentId ?? "no agent"})`,
            icon: () => null,
            onSelect: () => {},
          },
        ]
      : [],
    dialog: null,
  }),
}));
vi.mock("@/components/datasets/use-dataset-target", () => ({ useCanAddToDataset: () => true }));
const reactionsApi = vi.hoisted(() => ({ addReaction: vi.fn(), removeReaction: vi.fn() }));
vi.mock("@/lib/message-reactions-api", () => reactionsApi);
// What a turn left - memory notes, cards - is tested on its own; here only that
// it sits above the time and actions, named by the agent that answered.
vi.mock("./turn-extras", () => ({
  // Nothing for an unnamed agent, as the real one draws nothing for a turn that
  // left nothing - so the tests about the answer's own parts are not about it.
  TurnExtras: ({ agentName }: { agentName?: string }) =>
    agentName ? <div data-testid="turn-extras" data-agent={agentName} /> : null,
}));
vi.mock("./skill-shortcut", () => ({
  useSkillShortcut: (input: { request: string; answer: string } | null) =>
    input
      ? {
          id: "skill",
          label: `Skill: ${input.request} -> ${input.answer}`,
          icon: () => null,
          onSelect: () => {},
        }
      : null,
}));
// Ratings own their own fetch; this file cares only that they are offered.
vi.mock("./rating-buttons", () => ({
  RatingButtons: ({
    isAssistant,
    onRatingChange,
  }: {
    isAssistant: boolean;
    onRatingChange?: (data: { rating: number; rating_count: unknown }) => void;
  }) =>
    isAssistant ? (
      <button
        type="button"
        onClick={() => onRatingChange?.({ rating: 1, rating_count: { likes: 1, dislikes: 0 } })}
      >
        rate
      </button>
    ) : null,
}));

function message(overrides: Partial<ChatMessage> = {}): ChatMessage {
  return {
    id: "m-1",
    role: "assistant",
    content: "Refunds run to thirty days.",
    timestamp: new Date("2026-07-31T12:00:00Z"),
    ...overrides,
  };
}

function file(overrides: Partial<ChatMessageFile> = {}): ChatMessageFile {
  return {
    id: "f-1",
    filename: "invoice.pdf",
    mime_type: "application/pdf",
    file_type: "pdf",
    ...overrides,
  };
}

function item(
  overrides: Partial<ChatMessage> = {},
  props: {
    agent?: Agent;
    onRegenerate?: () => void;
    latest?: boolean;
    onFork?: (messageId: string) => void;
    groupPosition?: "first" | "middle" | "last" | "single";
    continuesTurn?: boolean;
    endsTurn?: boolean;
    turnUsage?: TurnUsage;
    pins?: { pinned: readonly string[]; toggle: (prompt: string) => void };
  } = {},
) {
  return render(<MessageItem message={message(overrides)} {...props} />);
}

/** Open the message's "⋯" menu. */
async function openActions() {
  await userEvent.click(screen.getByRole("button", { name: "More actions" }));
}

/** What the message's "⋯" menu offers, by name, the menu left open. */
async function actionNames(): Promise<string[]> {
  await openActions();
  return screen.getAllByRole("menuitem").map((row) => row.textContent ?? "");
}

beforeEach(() => {
  useChatStore.setState({ messages: [], isStreaming: false, replyTo: null });
  useFilePreviewStore.getState().close();
  useSourcesPanelStore.getState().close();
  useAuthStore.setState({ user: null, avatarVersion: 0 });
  vi.stubGlobal("navigator", {
    onLine: true,
    clipboard: { writeText: vi.fn().mockResolvedValue(undefined) },
  });
});

/**
 * One turn in the transcript.
 *
 * The rule that shapes most of this: a turn is rendered from its *parts* when it
 * has any, and from the flat fields when it does not. Both shapes exist at once -
 * the live stream builds parts, and a conversation saved before parts existed has
 * only `content` and `toolCalls` - so a reader of an old thread and a watcher of a
 * live one have to see the same thing.
 *
 * Attribution is per turn, not per thread. A conversation that switched agents
 * mid-way says so, with the version that answered, because "why did it say that"
 * is a question about one frozen spec rather than about the agent as it is now.
 */
/** What the store has open, resolved through the set the container publishes. */
function openedFile() {
  const state = useFilePreviewStore.getState();
  return state.available.find((one) => one.id === state.openId);
}

describe("a turn in the transcript", () => {
  it("marks an answer whose run was stopped part-way through", () => {
    // A cancelled run leaves whatever had been written when the socket closed,
    // and that reads exactly like a finished answer - so a reader takes a
    // truncated one as everything the agent had to say.
    item({ role: "assistant", content: "The refund window is", wasStopped: true });

    expect(screen.getByText("stopped")).toBeVisible();
  });

  it("marks a turn spoken in a call, and an answer the caller talked over", () => {
    item({
      role: "assistant",
      content: "Tomorrow in Warsaw",
      turnId: "c1:2:assistant",
      interrupted: true,
    });

    expect(screen.getByText("Voice")).toBeVisible();
    expect(screen.getByText("Interrupted")).toHaveAttribute(
      "title",
      "Cut to roughly what was heard",
    );
  });

  it("says nothing about a turn that finished", () => {
    item({ role: "assistant", content: "Refunds run to thirty days." });

    expect(screen.queryByText("stopped")).toBeNull();
    expect(screen.queryByText("Voice")).toBeNull();
  });

  it("marks a stopped ask-only turn, whose only body is the answered question", () => {
    // Stopped after answering a question and before any text: content is empty
    // and the timeline is just the ask_user part, so the footer must key on the
    // parts, not on content, or the stopped indicator vanishes (#502).
    item({
      role: "assistant",
      content: "",
      wasStopped: true,
      parts: [{ id: "q-1", type: "ask_user", question: "Which region?", answer: "eu-west-1" }],
    });

    expect(screen.getByText("stopped")).toBeVisible();
  });

  it("never marks the question, only the answer", () => {
    // A user's turn is not produced by a run; a marker there would attribute the
    // agent's failure to what somebody typed.
    item({ role: "user", content: "How long?", wasStopped: true });

    expect(screen.queryByText("stopped")).toBeNull();
  });

  it("shows what a question pointed the agent at as chips above it (#2189)", () => {
    item({
      role: "user",
      content: "Find the brief",
      mentions: [{ kind: "skill", id: "s-1", name: "refund-policy" }],
    });
    expect(screen.getByTitle("refund-policy")).toHaveTextContent("refund-policy");
    expect(screen.queryByRole("button", { name: /Remove/ })).toBeNull();
  });

  it("renders an answer as Markdown and a question as plain text", () => {
    const { unmount } = item();
    expect(screen.getByTestId("markdown")).toHaveTextContent("Refunds run to thirty days.");
    expect(screen.getByTestId("markdown").closest(".chat-agent-reply")).not.toBeNull();
    unmount();

    item({ role: "user", content: "How long?" });
    expect(screen.queryByTestId("markdown")).toBeNull();
    expect(screen.getByText("How long?")).toBeInTheDocument();
    expect(screen.getByText("How long?").closest(".chat-agent-reply")).toBeNull();
  });

  it("lets the test panel pin a question, and unpin it, from the question's menu (#2075)", async () => {
    const toggle = vi.fn();
    const { unmount } = item(
      { role: "user", content: "Refunds?" },
      { pins: { pinned: [], toggle } },
    );
    await openActions();
    await userEvent.click(
      screen.getByRole("menuitem", { name: "Pin to ask again after each change" }),
    );
    unmount();

    item({ role: "user", content: "Refunds?" }, { pins: { pinned: ["Refunds?"], toggle } });
    await openActions();
    await userEvent.click(screen.getByRole("menuitem", { name: "Unpin this question" }));
    expect(toggle.mock.calls).toEqual([["Refunds?"], ["Refunds?"]]);
  });

  it("offers no pin outside the test panel, nor on an answer", async () => {
    item({ role: "user", content: "Refunds?" });
    expect(await actionNames()).not.toContain("Pin to ask again after each change");
  });

  it("puts what the turn left under the answer and above the question whether it helped", () => {
    item(
      { content: "Here they are", timestamp: new Date() },
      { agent: { id: "a-1", slug: "support", name: "Support" } as Agent, latest: true },
    );

    const extras = screen.getByTestId("turn-extras");
    expect(extras).toHaveAttribute("data-agent", "Support");
    const asked = screen.getByText("Was this helpful?");
    // Before it in the document: read with the answer, not after its receipt.
    expect(extras.compareDocumentPosition(asked) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("offers to keep a person's request, but not an answer, nor in the test panel", async () => {
    const { unmount } = item(
      { role: "user", content: "Refunds?" },
      { agent: { id: "a-1", slug: "support", name: "Support" } as Agent },
    );
    expect(await actionNames()).toContain("Keep: Refunds? (a-1)");
    unmount();

    const answer = render(<MessageItem message={message({ content: "Here they are" })} />);
    expect((await actionNames()).filter((name) => name.startsWith("Keep"))).toEqual([]);
    answer.unmount();

    render(
      <MessageItem
        message={message({ role: "user", content: "Refunds?" })}
        pins={{ pinned: [], toggle: vi.fn() }}
      />,
    );
    expect((await actionNames()).filter((name) => name.startsWith("Keep"))).toEqual([]);
  });

  it("offers to make a skill of a finished answer it was handed the request for", async () => {
    const { unmount } = render(
      <MessageItem message={message({ content: "Here they are" })} request="Refunds?" />,
    );
    expect(await actionNames()).toContain("Skill: Refunds? -> Here they are");
    unmount();

    // Still streaming: nothing to act on yet.
    const streaming = render(
      <MessageItem
        message={message({ content: "Here they", isStreaming: true })}
        request="Refunds?"
      />,
    );
    expect(screen.queryByRole("button", { name: "More actions" })).toBeNull();
    streaming.unmount();

    render(<MessageItem message={message({ content: "Here they are" })} />);
    expect((await actionNames()).filter((name) => name.startsWith("Skill"))).toEqual([]);
  });

  it("names the agent that answered, and the version that did", () => {
    // Not the agent selected now: a thread that switched agents has to say which
    // one produced which turn.
    item({ agentVersion: 3 }, { agent: { id: "a-1", slug: "support", name: "Support" } as Agent });

    expect(screen.getByText(/Support/)).toBeInTheDocument();
    expect(screen.getByText(/v3/)).toBeInTheDocument();
  });

  it("names the agent without a version when the transcript recorded none", () => {
    item({}, { agent: { id: "a-1", slug: "support", name: "Support" } as Agent });

    expect(screen.getByText("Support")).toBeInTheDocument();
    expect(screen.queryByText(/v\d/)).toBeNull();
  });

  it("says nothing about an agent on a person's own message", () => {
    item({ role: "user" }, { agent: { id: "a-1", slug: "support", name: "Support" } as Agent });

    expect(screen.queryByText("Support")).toBeNull();
  });

  it("says what it is doing until anything arrives", () => {
    // An empty bubble reads as an answer of nothing.
    item({ content: "", isStreaming: true });

    expect(screen.getByRole("status")).toHaveTextContent("Working out what you need");
  });

  it("stops saying so as soon as a tool call lands", () => {
    item({
      content: "",
      isStreaming: true,
      toolCalls: [{ id: "tc-1", name: "search_documents", args: {}, status: "running" }],
    });

    expect(screen.queryByRole("status")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Searching the documents/ }));
    expect(screen.getByTestId("tool-tc-1")).toBeVisible();
  });

  it("stops saying so as soon as a part lands", () => {
    item({
      content: "",
      isStreaming: true,
      parts: [{ id: "p-1", type: "text", content: "Refunds" }],
    });

    expect(screen.queryByRole("status")).toBeNull();
  });
});

describe("a turn in the narrow chat beside a page (the Architect, the test panel)", () => {
  const support = { id: "a-1", slug: "support", name: "Support" } as Agent;
  function compact(
    overrides: Partial<ChatMessage> = {},
    props: { agent?: Agent; groupPosition?: "first" | "single"; continuesTurn?: boolean } = {},
  ) {
    return render(
      <ChatScope agentId="a-1">
        <MessageItem message={message(overrides)} {...props} />
      </ChatScope>,
    );
  }

  it("draws what the person sent into the task as their own message, at the narrow size", () => {
    useAuthStore.setState({ user: { id: "u-1", email: "k@example.com" } as never });
    const sender = { user_id: "u-1", name: "Kacper", has_avatar: false, avatar_color: null };
    compact({
      parts: [
        { id: "p-1", type: "text", content: "Pulling the numbers." },
        { id: "p-2", type: "steer", content: "use the EU numbers", steeredBy: { sender } },
      ],
    });

    expect(screen.getByText("use the EU numbers").closest(".chat-bubble-self")).toBeInTheDocument();
    // Named for a screen reader alone, as their other words in the chat are.
    expect(screen.getByText("You")).toHaveClass("sr-only");
  });

  it("replays a stored question with nothing recorded as asked or answered", () => {
    compact({ parts: [{ id: "p-1", type: "ask_user" }] });

    expect(screen.getByText("Asked you")).toBeInTheDocument();
  });

  it("puts the face and the name on one line above an answer, with its version", () => {
    compact({ agentVersion: 2 }, { agent: support, groupPosition: "first" });

    expect(screen.getByText("Support")).toBeInTheDocument();
    expect(screen.getByText(/v2/)).toBeInTheDocument();
  });

  it("calls an answer by a generic name when the agent is unknown, without a version", () => {
    compact({});

    expect(screen.getByText("Agent")).toBeInTheDocument();
    expect(screen.queryByText(/v\d/)).toBeNull();
  });

  it("calls the person's own message theirs", () => {
    compact({ role: "user", content: "Refunds?" }, { agent: support });

    expect(screen.getByText("You")).toBeInTheDocument();
    expect(screen.queryByText("Support")).toBeNull();
  });

  it("draws no second line for a segment continuing the same turn", () => {
    compact({}, { agent: support, continuesTurn: true });

    expect(screen.queryByText("Support")).toBeNull();
  });
});

describe("the ordered timeline", () => {
  describe("a turn with a draft", () => {
    const write: ToolCall = {
      id: "tc-d",
      name: "write_draft",
      presentation_kind: "draft",
      status: "completed",
      result: "Drafted Reply.",
      args: {
        title: "Reply to Marta",
        kind: "email",
        versions: [{ fields: [{ text: "Hi Marta," }] }],
      },
    };
    const drafted = (result: string): MessagePart[] => [
      { id: "p-1", type: "text", content: "Here's a reply." },
      { id: "p-2", type: "tool", toolCall: { ...write, result } },
      { id: "p-3", type: "text", content: "Want it shorter?" },
    ];

    it("shows the card after the work and before what follows", () => {
      item({ parts: drafted("Drafted Reply.") });

      const before = screen.getByRole("button", { name: /^Worked/ });
      const card = screen.getByText("Reply to Marta");
      const after = screen.getByText("Want it shorter?");
      expect(before.compareDocumentPosition(card) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
      expect(card.compareDocumentPosition(after) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
      expect(screen.getAllByText("Reply to Marta")).toHaveLength(1);
    });

    it("shows no card for a refusal", () => {
      item({ parts: drafted("Each version needs a label.") });

      expect(screen.queryByText("Reply to Marta")).toBeNull();
    });

    it("allows correcting a draft only after the conversation turn is saved", () => {
      const draft = message({
        conversationId: "c-1",
        fileSource: { kind: "conversation", id: "c-1" },
        parts: drafted("Drafted Reply."),
      });
      const view = render(<MessageItem message={{ ...draft, isTemporaryId: true }} />);
      expect(screen.queryByRole("button", { name: "Edit" })).toBeNull();
      view.rerender(<MessageItem message={{ ...draft, isStreaming: true }} />);
      expect(screen.queryByRole("button", { name: "Edit" })).toBeNull();
      view.rerender(<MessageItem message={draft} />);
      fireEvent.click(screen.getByRole("button", { name: "Edit" }));
      expect(screen.getByRole("textbox", { name: "Your version" })).toHaveValue("Hi Marta,");
    });

    it("copies the answer and the draft with the message's own action", async () => {
      item({ content: "Here you go.", toolCalls: [write] });

      await openActions();
      await userEvent.click(screen.getByRole("menuitem", { name: "Copy" }));

      expect(navigator.clipboard.writeText).toHaveBeenCalledWith(
        "Here you go.\n\n" + draftsAsText(draftsOf([write])),
      );
    });

    it("copies a part the person corrected as corrected, not as the agent wrote it", async () => {
      // Codex on #3959: the card showed the correction, the message's Copy the original.
      useDraftCorrectionsStore.getState().correct(correctionKey("c-1", "tc-d", 0, 0), "Hi Marta!");
      try {
        item({ content: "Here you go.", toolCalls: [write], conversationId: "c-1" });

        await openActions();
        await userEvent.click(screen.getByRole("menuitem", { name: "Copy" }));

        const copied = vi.mocked(navigator.clipboard.writeText).mock.calls.at(-1)?.[0];
        expect(copied).toContain("Hi Marta!");
        expect(copied).not.toContain("Hi Marta,");
      } finally {
        useDraftCorrectionsStore.getState().reset();
      }
    });

    it("leaves another conversation's draft with the same call id as written", async () => {
      // Codex on #3959: call ids repeat across conversations, so corrections are per chat.
      useDraftCorrectionsStore.getState().correct(correctionKey("c-1", "tc-d", 0, 0), "Hi Marta!");
      try {
        item({ content: "Here you go.", toolCalls: [write], conversationId: "c-2" });

        await openActions();
        await userEvent.click(screen.getByRole("menuitem", { name: "Copy" }));

        const copied = vi.mocked(navigator.clipboard.writeText).mock.calls.at(-1)?.[0];
        expect(copied).not.toContain("Hi Marta!");
      } finally {
        useDraftCorrectionsStore.getState().reset();
      }
    });

    it("offers the copy action when the draft is all the turn produced", async () => {
      item({ content: "", parts: [{ id: "p-d", type: "tool", toolCall: write }] });

      await openActions();
      await userEvent.click(screen.getByRole("menuitem", { name: "Copy" }));

      expect(navigator.clipboard.writeText).toHaveBeenCalledWith(draftsAsText(draftsOf([write])));
    });
  });

  it("renders each part in the order it arrived", () => {
    // Reasoning, then the tool it led to, then the answer. Rendering them by kind
    // instead of by arrival would put the answer above the work behind it.
    const { container } = item({
      parts: [
        { id: "p-1", type: "thinking", content: "Check the handbook." },
        {
          id: "p-2",
          type: "tool",
          toolCall: { id: "tc-1", name: "search_documents", args: {}, status: "completed" },
        },
        { id: "p-3", type: "text", content: "Thirty days." },
      ],
    });
    // Finished, the work folds into one line above the answer; opened, it is in the
    // order it happened.
    fireEvent.click(screen.getByRole("button", { name: "Worked · 1 step" }));

    // Only the top level: the reasoning renders its own Markdown now, so its mock
    // sits *inside* the `details`. This is about the order of the parts, not of
    // everything they contain.
    const rendered = Array.from(container.querySelectorAll("details, [data-testid]"))
      .filter((node) => node.tagName === "DETAILS" || node.closest("details") === null)
      .map((node) => (node.tagName === "DETAILS" ? "thinking" : node.getAttribute("data-testid")));
    expect(rendered).toEqual(["thinking", "tool-tc-1", "markdown"]);
  });

  it("replays a mid-turn question and its answer as a step in the turn (#502)", () => {
    const { getByText } = item({
      parts: [
        { id: "p-1", type: "text", content: "I need to know first." },
        { id: "p-2", type: "ask_user", question: "Which region?", answer: "eu-west-1" },
        { id: "p-3", type: "text", content: "Deploying." },
      ],
    });

    const line = getByText("Asked you").closest("summary");
    expect(line).toHaveTextContent("Which region? eu-west-1");
  });

  it.each([true, false])(
    "styles a mid-run addition as my message (streaming %s)",
    (isStreaming) => {
      useAuthStore.setState({ user: { id: "u-1", email: "k@example.com" } as never });
      const sender = { user_id: "u-1", name: "Kacper", has_avatar: false, avatar_color: null };
      const { getByText } = item({
        isStreaming,
        parts: [
          { id: "p-1", type: "text", content: "Pulling the US numbers." },
          { id: "p-2", type: "steer", content: "use the EU numbers", steeredBy: { sender } },
          { id: "p-3", type: "text", content: "Switching to the EU numbers." },
        ],
      });

      // As the person's own message, not an aside saying they "added" something.
      expect(screen.queryByText("You added:")).toBeNull();
      expect(getByText("You")).toBeInTheDocument();
      expect(getByText("use the EU numbers").closest(".chat-bubble-self")).toHaveClass(
        "chat-bubble",
      );
      expect(getByText("Switching to the EU numbers.").closest(".chat-bubble")).toBeNull();
    },
  );

  it.each([
    ["Anna", { sender: { user_id: "u-2", name: "Anna", has_avatar: false, avatar_color: null } }],
    ["A former member", { sender: null, sender_gone: true }],
    ["Someone in this chat", { sender: null }],
    ["Someone in this chat", undefined],
  ])("puts %s, and never You, above an addition the reader did not write", (name, steeredBy) => {
    useAuthStore.setState({ user: { id: "u-1", email: "k@example.com" } as never });
    item({ parts: [{ id: "p-1", type: "steer", content: "use the EU numbers", steeredBy }] });

    expect(screen.getByText(name)).toBeInTheDocument();
    expect(screen.queryByText("You")).toBeNull();
    expect(screen.getByText("use the EU numbers").closest(".chat-bubble-self")).toBeNull();
  });

  it("puts the chat account above what it added from a channel, unless the reader linked it", () => {
    useAuthStore.setState({ user: { id: "u-1", email: "k@example.com" } as never });
    const added = (account: ChannelAccount) =>
      item({
        parts: [
          { id: "p-1", type: "steer", content: "use the EU numbers", steeredBy: { account } },
        ],
      });

    const { unmount } = added({ platform: "slack", name: "ada" });
    expect(screen.getByText("ada")).toBeInTheDocument();
    expect(screen.getByText("Unverified")).toBeInTheDocument();
    expect(screen.queryByText("You")).toBeNull();
    unmount();

    added({ platform: "slack", name: "kacper.w", userId: "u-1" });
    expect(screen.getByText("You")).toBeInTheDocument();
    expect(screen.queryByText("Unverified")).toBeNull();
    expect(screen.getByText("use the EU numbers").closest(".chat-bubble-self")).not.toBeNull();
  });

  it("names the delegate that asked, where one did (#1042)", () => {
    // "the deployer asked" and "the agent asked" are different things to read on
    // a replayed turn, and the transcript could not tell them apart.
    const { getByText, queryByText } = item({
      parts: [
        {
          id: "p-1",
          type: "ask_user",
          question: "Which region?",
          answer: "eu-west-1",
          askedBy: "deployer",
        },
      ],
    });

    expect(getByText("Asked by deployer")).toBeInTheDocument();
    expect(queryByText("Asked you")).not.toBeInTheDocument();
  });

  it("says what the reasoning is about while it runs, and leaves no line once it answered", () => {
    const parts: ChatMessage["parts"] = [{ id: "p-1", type: "thinking", content: "Checking." }];
    const { container, unmount } = item({ parts, isStreaming: true, content: "" });
    const toggle = screen.getByRole("button", { name: /^Thinking/ });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("Checking.")).toBeNull();
    fireEvent.click(toggle);
    expect(screen.getByText("Checking.")).toBeVisible();
    unmount();
    item({ parts, isStreaming: false });
    // "Thought for 3s" over an answer said nothing the answer does not.
    expect(screen.queryByRole("button", { name: /Thought/ })).toBeNull();
    expect(screen.queryByText("Checking.")).toBeNull();
    expect(container.querySelector("details")).toBeNull();
  });

  it("names the step the reasoning is on by the heading it last wrote", () => {
    item({
      isStreaming: true,
      content: "",
      parts: [
        {
          id: "p-1",
          type: "thinking",
          content: "**Reading the file**\nok\n\n**Comparing the totals**\nhm",
        },
      ],
    });
    expect(screen.getByRole("button", { name: /Comparing the totals/ })).toBeInTheDocument();
  });

  it("shows a concise answer receipt with one disclosure for its full question", async () => {
    const { container } = item({
      parts: [{ id: "q", type: "ask_user", question: "Which team?", answer: "Engineering" }],
    });
    const disclosure = container.querySelector("details")!;
    expect(disclosure).not.toHaveAttribute("open");
    expect(disclosure.querySelector("summary")).toHaveTextContent("Engineering");
    await userEvent.click(screen.getByText("Asked you"));
    expect(disclosure).toHaveAttribute("open");
    expect(screen.getAllByText("Engineering").every((node) => node.closest("details")?.open)).toBe(
      true,
    );
  });

  it("drops the reasoning's line once the answer is streaming", async () => {
    const reduced = vi.spyOn(motion, "prefersReducedMotion").mockReturnValue(true);
    const { container } = item({
      isStreaming: true,
      content: "",
      parts: [
        { id: "p-1", type: "thinking", content: "Checking." },
        { id: "p-2", type: "text", content: "Thirty" },
      ],
    });
    expect(container.querySelector("details")).toBeNull();
    expect(await screen.findByText("Thirty")).toBeVisible();
    expect(screen.queryByText("Checking.")).toBeNull();
    expect(screen.queryByRole("button", { name: /Thinking|Thought/ })).toBeNull();
    reduced.mockRestore();
  });

  it("marks the part being written, and no other", () => {
    const { container } = item({
      isStreaming: true,
      parts: [
        { id: "p-1", type: "text", content: "First." },
        { id: "p-2", type: "text", content: "Second" },
      ],
    });

    expect(container.querySelectorAll("[data-opens-answer]")).toHaveLength(1);
  });

  it("gives the answer a little air after the thinking, and none after a plain line", () => {
    const { getAllByTestId } = item({
      isStreaming: true,
      parts: [
        { id: "p-1", type: "thinking", content: "Checking." },
        { id: "p-2", type: "text", content: "Answer." },
        { id: "p-3", type: "text", content: "More." },
      ],
    });

    const [answer, more] = getAllByTestId("markdown")
      .slice(-2)
      .map((node) => node.parentElement!);
    // Set on the page, no bubble; the one after the thinking stands a little off it.
    expect(answer!.className).toContain("pt-1");
    expect(answer!.className).not.toContain("chat-bubble");
    expect(more!.className).not.toContain("pt-1");
  });

  it("skips a part with nothing in it yet", () => {
    // The store creates a part before its first delta arrives.
    const { container } = item({
      parts: [
        { id: "p-1", type: "thinking", content: "" },
        { id: "p-2", type: "text", content: "" },
        { id: "p-3", type: "tool" },
      ],
    });

    expect(container.querySelector("details")).toBeNull();
    expect(screen.queryByTestId("markdown")).toBeNull();
  });

  it("falls back to the flat fields for a conversation saved before parts existed", () => {
    // A replayed old thread has `thinking`, `content` and `toolCalls` and no parts
    // at all.
    const { container } = item({
      thinking: "Checked the handbook.",
      content: "Thirty days.",
      toolCalls: [{ id: "tc-1", name: "search_documents", args: {}, status: "completed" }],
    });

    expect(container.querySelector("details")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Worked/ }));
    expect(container.querySelector("details")).toBeInTheDocument();
    // Two of them: the reasoning is Markdown as well as the answer. The answer is
    // the one outside the `details`.
    const answer = Array.from(container.querySelectorAll('[data-testid="markdown"]')).find(
      (node) => node.closest("details") === null,
    );
    expect(answer).toHaveTextContent("Thirty days.");
    expect(screen.getByTestId("tool-tc-1")).toBeVisible();
  });

  it("shows no reasoning block on a person's own message that happens to carry one", () => {
    item({ role: "user", thinking: "should not show", content: "How long?" });

    expect(screen.queryByText("should not show")).toBeNull();
  });
});

describe("an app the turn published", () => {
  const publishing = {
    toolCalls: [
      {
        id: "tc-1",
        name: "publish_artifact",
        args: {},
        status: "completed" as const,
        result: JSON.stringify({
          kind: "artifact",
          artifact_id: "app-1",
          version_id: "v-2",
          version: 2,
          title: "Revenue dashboard",
        }),
      },
    ],
  };

  it("is a card under the answer, opening the version this turn wrote", () => {
    item(publishing);

    const card = screen.getByRole("region", { name: "Revenue dashboard" });
    expect(card).toHaveTextContent("Version 2");
    expect(card.querySelector("iframe, img")).toBeNull();
    expect(within(card).getByRole("link", { name: /Open the app/ })).toHaveAttribute(
      "href",
      "/apps/app-1?version=v-2",
    );
  });

  it("shows an already published app while the parent continues", () => {
    item({ ...publishing, isStreaming: true });

    expect(screen.getByRole("region", { name: "Revenue dashboard" })).toBeVisible();
  });

  it("opens the published version with a way back to its saved conversation", () => {
    const conversationId = "866b63c3-92b5-4ac7-82b9-8e97b6f09b9f";
    item({ ...publishing, conversationId });
    const link = screen.getByRole("link", { name: /Open the app/ });
    expect(link).toHaveAttribute(
      "href",
      "/apps/app-1?version=v-2&returnTo=" + encodeURIComponent("/chat?id=" + conversationId),
    );
  });
});

describe("citations", () => {
  const withSources = {
    toolCalls: [
      {
        id: "tc-1",
        name: "search_documents",
        args: {},
        status: "completed" as const,
        result:
          "[1] Source: handbook.pdf (score: 0.8)\nRefunds.\n[2] Source: policy.md (score: 0.4)\nGift cards.",
      },
    ],
  };

  it("counts the sources behind an answer", () => {
    item({ ...withSources });

    expect(screen.getByRole("button", { name: /2 sources/ })).toBeInTheDocument();
  });

  it("uses the singular for one source", () => {
    item({
      toolCalls: [
        {
          id: "tc-1",
          name: "search_documents",
          args: {},
          status: "completed",
          result: "[1] Source: a.md (score: 0.8)\nOne.",
        },
      ],
    });

    expect(screen.getByRole("button", { name: /1 source/ })).toBeInTheDocument();
  });

  it("stacks a mark for each document an answer drew on, by its kind", () => {
    // A file's kind for a knowledge base passage, the site's favicon for a page:
    // a reader scanning a thread sees where an answer came from without opening it.
    item({
      toolCalls: [
        {
          id: "tc-1",
          name: "search_documents",
          args: {},
          status: "completed",
          result: "[1] Source: a.md (score: 0.8)\nOne.\n[2] Source: a.md (score: 0.7)\nTwo.",
        },
        {
          id: "tc-2",
          name: "web_search",
          args: {},
          status: "completed",
          result: JSON.stringify({
            kind: "web_search",
            results: [{ title: "Hit", url: "https://a.example/" }],
          }),
        },
      ],
    });

    // Two passages of one file are one source.
    const footer = screen.getByRole("button", { name: /2 sources/ });
    expect(footer.querySelector("img")).toHaveAttribute("src", "/api/link-icon?host=a.example");
    expect(footer.querySelectorAll("svg")).toHaveLength(2);
  });

  it("opens the source panel directly from the compact footer", async () => {
    item({ ...withSources });

    const trigger = screen.getByRole("button", { name: /2 sources/ });
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(trigger);
    expect(useSourcesPanelStore.getState().isOpen).toBe(true);
    expect(useSourcesPanelStore.getState().highlightedIndex).toBeNull();
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    await userEvent.click(trigger);
    expect(useSourcesPanelStore.getState().isOpen).toBe(false);
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    await userEvent.keyboard("{Enter}");
    expect(useSourcesPanelStore.getState().isOpen).toBe(true);
    act(() => useSourcesPanelStore.getState().close());
    expect(trigger).toHaveAttribute("aria-expanded", "false");
  });

  it("switches to another answer even when both cite the same evidence", async () => {
    const first = item({ ...withSources, id: "answer-one" });
    const second = item({ ...withSources, id: "answer-two" });
    const firstTrigger = within(first.container).getByRole("button", { name: /2 sources/ });
    const secondTrigger = within(second.container).getByRole("button", { name: /2 sources/ });
    await userEvent.click(firstTrigger);
    await userEvent.click(secondTrigger);
    expect(useSourcesPanelStore.getState()).toMatchObject({
      isOpen: true,
      messageId: "answer-two",
    });
    expect(firstTrigger).toHaveAttribute("aria-expanded", "false");
    expect(secondTrigger).toHaveAttribute("aria-expanded", "true");
    await userEvent.click(secondTrigger);
    expect(useSourcesPanelStore.getState().isOpen).toBe(false);
  });

  it("opens on the citation that was clicked in the answer", async () => {
    // The point of the inline badge: it lands on the passage it refers to.
    item({ ...withSources });

    await userEvent.click(screen.getByRole("button", { name: "cite 2" }));

    expect(useSourcesPanelStore.getState().highlightedIndex).toBe(2);
    await userEvent.click(screen.getByRole("button", { name: "cite 2" }));
    expect(useSourcesPanelStore.getState().isOpen).toBe(true);
    expect(screen.getByRole("button", { name: /2 sources/ })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    await userEvent.click(screen.getByRole("button", { name: /2 sources/ }));
    expect(useSourcesPanelStore.getState().isOpen).toBe(false);
  });

  it("offers no citations while the answer is still arriving", () => {
    // The list is not final until the turn is.
    item({ ...withSources, isStreaming: true });

    expect(screen.queryByRole("button", { name: /sources/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "cite 2" })).toBeNull();
  });

  it("offers nothing for an answer with no sources", () => {
    item();

    expect(screen.queryByRole("button", { name: /source/ })).toBeNull();
  });
});

describe("what a person attached", () => {
  it("shows an image inline, and opens it over the whole window", async () => {
    item({
      role: "user",
      content: "See this",
      files: [file({ filename: "logo.png", file_type: "image", mime_type: "image/png" })],
    });

    await userEvent.click(screen.getByTitle("Open logo.png"));

    expect(useFilePreviewStore.getState().picture?.filename).toBe("logo.png");
  });

  it("treats a file the server did not classify as an image by its MIME type", async () => {
    item({
      role: "user",
      content: "See this",
      files: [file({ filename: "logo.png", file_type: "unknown", mime_type: "image/png" })],
    });

    expect(screen.getByTitle("Open logo.png")).toBeInTheDocument();
  });

  it("shows a TIFF as a file card, not an inline thumbnail", async () => {
    // A TIFF has `file_type: "image"` and `mime_type: "image/tiff"`, but no browser
    // draws it inline, so it must be a card whose src is not the download URL (#1591).
    item({
      role: "user",
      content: "See this",
      files: [file({ filename: "scan.tiff", file_type: "image", mime_type: "image/tiff" })],
    });

    // No inline thumbnail; the shared card names it and its type instead.
    expect(screen.queryByRole("img")).toBeNull();
    expect(screen.getByText("TIFF")).toBeInTheDocument();
  });

  it("shows anything else as a chip that opens the preview", async () => {
    item({ role: "user", content: "See this", files: [file()] });

    await userEvent.click(screen.getByRole("button", { name: /invoice\.pdf/ }));

    expect(openedFile()?.id).toBe("f-1");
  });

  it("names the type on the card", () => {
    item({ role: "user", content: "x", files: [file({ filename: "invoice.pdf" })] });

    // Upper case, as the shared card sets it - the transcript used to draw its own
    // pill, so one file read three ways on one screen.
    expect(screen.getByText("PDF")).toBeInTheDocument();
  });

  it("shows a chip with no extension for a file that has none", () => {
    item({ role: "user", content: "x", files: [file({ filename: "Makefile" })] });

    expect(screen.getByText("Makefile")).toBeInTheDocument();
  });

  it("calls a long paste what it was, not the name invented for it", () => {
    item({
      role: "user",
      content: "x",
      files: [
        file({ filename: "pasted-2026-10-12.txt", mime_type: "text/plain", file_type: "text" }),
      ],
    });

    expect(screen.getByText("Pasted")).toBeInTheDocument();
  });

  it("falls back to a link for a legacy attachment with only an id", () => {
    // Older messages stored ids and no metadata; the preview panel needs the
    // metadata, so those open in a tab instead.
    item({ role: "user", content: "x", fileIds: ["f-9"] });

    expect(screen.getByRole("link", { name: /Attached file/ })).toHaveAttribute(
      "href",
      "/api/files/f-9",
    );
  });

  it("shows nothing for a message with no attachments", () => {
    item({ role: "user", content: "x", files: [] });

    expect(screen.queryByRole("link")).toBeNull();
  });

  it("keeps readable initials beside a message while its picture loads or fails", () => {
    // jsdom never loads an image, which is what a missing file looks like: a
    // bare <img> left an empty circle there (#2248).
    useAuthStore.setState({
      user: {
        id: "u-1",
        full_name: "Kacper W",
        email: "k@example.com",
        avatar_url: "/api/users/avatar/u-1",
      } as never,
      avatarVersion: 2,
    });

    item({ role: "user", content: "x", speaking: { unsettled: "" } });

    expect(screen.getByText("KW")).toBeVisible();
  });

  it("draws initials for a person who uploaded no picture", () => {
    useAuthStore.setState({
      user: { id: "u-1", full_name: "Kacper W", email: "k@example.com" } as never,
    });

    item({ role: "user", content: "x", speaking: { unsettled: "" } });

    expect(screen.getByText("KW")).toBeVisible();
  });

  it("keeps its author for a screen reader alone on the reader's own words", () => {
    const { container } = item({ role: "user", content: "x" });

    expect(container.querySelector("[data-message-author]")).toHaveTextContent("You");
    expect(screen.getByText("You")).toHaveClass("sr-only");
  });

  it("names a teammate's turn in a project's chat by them, not as You", () => {
    useAuthStore.setState({ user: { id: "u-1", email: "k@example.com" } as never });
    const anna = { user_id: "u-2", name: "Anna", has_avatar: false, avatar_color: null };

    const { unmount } = item({ role: "user", content: "picking this up", sender: anna });
    expect(screen.getByText("Anna")).toBeInTheDocument();
    expect(screen.queryByText("You")).toBeNull();
    unmount();

    // The reader's own turn, signed with their own id, is still theirs.
    item({ role: "user", content: "x", sender: { ...anna, user_id: "u-1", name: "Kacper" } });
    expect(screen.getByText("You")).toBeInTheDocument();
  });

  it("opens a teammate's card from their face, and not the reader's own", () => {
    useAuthStore.setState({ user: { id: "u-1", email: "k@example.com" } as never });
    const anna = { user_id: "u-2", name: "Anna", has_avatar: false, avatar_color: null };

    const { unmount } = item({ role: "user", content: "picking this up", sender: anna });
    expect(screen.getByRole("button", { name: "Show Anna's card" })).toBeInTheDocument();
    unmount();

    item({ role: "user", content: "x" });
    expect(screen.queryByRole("button", { name: /card/ })).toBeNull();
  });

  it("says at a teammate's face whether they can be reached, and nothing at the reader's own", () => {
    useAuthStore.setState({ user: { id: "u-1", email: "k@example.com" } as never });
    const anna = { user_id: "u-2", name: "Anna", has_avatar: false, avatar_color: null };

    const { unmount } = item({ role: "user", content: "picking this up", sender: anna });
    const face = screen.getByRole("button", { name: "Show Anna's card" });
    expect(face.querySelector("[data-presence-dot]")).not.toBeNull();
    expect(face).toHaveAccessibleDescription("Available");
    unmount();

    item({ role: "user", content: "x" });
    expect(document.querySelector("[data-presence]")).toBeNull();
  });

  it("offers Reply on a stored message, and quotes what a reply answers", async () => {
    useAuthStore.setState({ user: { id: "u-1", email: "k@example.com" } as never });
    const { unmount } = item({
      id: "m-2",
      role: "assistant",
      content: "Plan:\n step one",
      conversationId: "c-1",
    });
    await userEvent.click(screen.getByRole("button", { name: "Reply" }));
    expect(useChatStore.getState().replyTo).toEqual({
      messageId: "m-2",
      role: "assistant",
      excerpt: "Plan: step one",
      sender: undefined,
      agentId: undefined,
      agentName: undefined,
    });
    unmount();

    item({
      role: "user",
      content: "bigger",
      isTemporaryId: true,
      replyTo: { messageId: "m-2", role: "assistant", excerpt: "Plan: step one" },
    });
    expect(screen.getByText("Plan: step one")).toBeInTheDocument();
    // Its own id is this tab's: nothing can be addressed to it yet.
    expect(screen.queryByRole("button", { name: "Reply" })).toBeNull();
  });

  it("quotes a selected passage of an answer, not the start of the message", async () => {
    useAuthStore.setState({ user: { id: "u-1", email: "k@example.com" } as never });
    item({
      id: "m-2",
      role: "assistant",
      content: "Plan: step one, then step two about dates, then step three",
      conversationId: "c-1",
    });
    Range.prototype.getBoundingClientRect = () =>
      ({
        x: 8,
        y: 8,
        top: 8,
        left: 8,
        bottom: 24,
        right: 80,
        width: 72,
        height: 16,
        toJSON() {
          return {};
        },
      }) as DOMRect;
    const body = document.querySelector("[data-message-text]");
    expect(body).not.toBeNull();
    const walker = document.createTreeWalker(body!, NodeFilter.SHOW_TEXT);
    let node: Node | null = walker.nextNode();
    let found = false;
    while (node) {
      const at = node.textContent?.indexOf("step two about dates") ?? -1;
      if (at >= 0) {
        const range = document.createRange();
        range.setStart(node, at);
        range.setEnd(node, at + "step two about dates".length);
        window.getSelection()?.removeAllRanges();
        window.getSelection()?.addRange(range);
        found = true;
        break;
      }
      node = walker.nextNode();
    }
    expect(found).toBe(true);
    fireEvent(document, new Event("selectionchange"));
    fireEvent.pointerUp(body!);

    await userEvent.click(screen.getByRole("button", { name: "Reply to selected text" }));
    expect(useChatStore.getState().replyTo).toMatchObject({
      messageId: "m-2",
      role: "assistant",
      excerpt: "step two about dates",
      passage: true,
    });
  });

  it("offers Reply on a selected passage of an earlier saved segment", async () => {
    useAuthStore.setState({ user: { id: "u-1", email: "k@example.com" } as never });
    item(
      {
        id: "m-2",
        role: "assistant",
        content: "Plan: step one, then step two about dates, then step three",
        conversationId: "c-1",
      },
      { endsTurn: false },
    );
    Range.prototype.getBoundingClientRect = () =>
      ({
        x: 8,
        y: 8,
        top: 8,
        left: 8,
        bottom: 24,
        right: 80,
        width: 72,
        height: 16,
        toJSON() {
          return {};
        },
      }) as DOMRect;
    const body = document.querySelector("[data-message-text]");
    expect(body).not.toBeNull();
    const walker = document.createTreeWalker(body!, NodeFilter.SHOW_TEXT);
    let node: Node | null = walker.nextNode();
    let found = false;
    while (node) {
      const at = node.textContent?.indexOf("step two about dates") ?? -1;
      if (at >= 0) {
        const range = document.createRange();
        range.setStart(node, at);
        range.setEnd(node, at + "step two about dates".length);
        window.getSelection()?.removeAllRanges();
        window.getSelection()?.addRange(range);
        found = true;
        break;
      }
      node = walker.nextNode();
    }
    expect(found).toBe(true);
    fireEvent(document, new Event("selectionchange"));
    fireEvent.pointerUp(body!);

    expect(screen.queryByRole("button", { name: "Reply" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Reply to selected text" }));
    expect(useChatStore.getState().replyTo).toMatchObject({
      messageId: "m-2",
      excerpt: "step two about dates",
      passage: true,
    });
  });

  it("quotes a selected passage from an earlier segment of a merged answer", async () => {
    useAuthStore.setState({ user: { id: "u-1", email: "k@example.com" } as never });
    const first = message({
      id: "m-early",
      role: "assistant",
      runId: "run-1",
      content: "Checking the unique Poland dates.",
      conversationId: "c-1",
    });
    const last = message({
      id: "m-final",
      role: "assistant",
      runId: "run-1",
      content: "Finished the plan.",
      conversationId: "c-1",
    });
    const [merged] = coalesceActivity([first, last]);
    expect(merged?.id).toBe("m-final");
    item(merged!);
    Range.prototype.getBoundingClientRect = () =>
      ({
        x: 8,
        y: 8,
        top: 8,
        left: 8,
        bottom: 24,
        right: 80,
        width: 72,
        height: 16,
        toJSON() {
          return {};
        },
      }) as DOMRect;
    const bodies = [...document.querySelectorAll("[data-message-text]")];
    const body = bodies.find((node) => node.textContent?.includes("unique Poland dates"));
    expect(body).toBeTruthy();
    const walker = document.createTreeWalker(body!, NodeFilter.SHOW_TEXT);
    let node: Node | null = walker.nextNode();
    let found = false;
    while (node) {
      const at = node.textContent?.indexOf("unique Poland dates") ?? -1;
      if (at >= 0) {
        const range = document.createRange();
        range.setStart(node, at);
        range.setEnd(node, at + "unique Poland dates".length);
        window.getSelection()?.removeAllRanges();
        window.getSelection()?.addRange(range);
        found = true;
        break;
      }
      node = walker.nextNode();
    }
    expect(found).toBe(true);
    fireEvent(document, new Event("selectionchange"));
    fireEvent.pointerUp(body!);

    await userEvent.click(screen.getByRole("button", { name: "Reply to selected text" }));
    expect(useChatStore.getState().replyTo).toMatchObject({
      messageId: "m-early",
      excerpt: "unique Poland dates",
      passage: true,
    });
  });

  it.each([false, true])(
    "ignores the previous passage after the selection collapses (%s)",
    async (collapse) => {
      useAuthStore.setState({ user: { id: "u-1", email: "k@example.com" } as never });
      item({
        id: "m-2",
        role: "assistant",
        content: "Plan: step one, then step two about dates, then step three",
        conversationId: "c-1",
      });
      Range.prototype.getBoundingClientRect = () =>
        ({
          x: 8,
          y: 8,
          top: 8,
          left: 8,
          bottom: 24,
          right: 80,
          width: 72,
          height: 16,
          toJSON() {
            return {};
          },
        }) as DOMRect;
      const body = document.querySelector("[data-message-text]");
      const walker = document.createTreeWalker(body!, NodeFilter.SHOW_TEXT);
      const node = walker.nextNode()!;
      const at = node.textContent!.indexOf("step two about dates");
      const range = document.createRange();
      range.setStart(node, at);
      range.setEnd(node, at + "step two about dates".length);
      window.getSelection()?.removeAllRanges();
      window.getSelection()?.addRange(range);
      fireEvent(document, new Event("selectionchange"));

      if (collapse) {
        window.getSelection()?.collapse(node, at);
        fireEvent(document, new Event("selectionchange"));
      }
      await userEvent.click(screen.getByRole("button", { name: "Reply" }));
      expect(useChatStore.getState().replyTo).toMatchObject({
        messageId: "m-2",
        excerpt: collapse
          ? "Plan: step one, then step two about dates, then step three"
          : "step two about dates",
        passage: collapse ? undefined : true,
      });
    },
  );

  it("in a room opens a message's thread on Reply, and quotes nothing it answers", async () => {
    const open = vi.fn();
    const room = (threads: RoomThreads, overrides: Partial<ChatMessage>) =>
      render(
        <RoomThreadsContext value={threads}>
          <MessageItem message={message({ conversationId: "c-1", ...overrides })} />
        </RoomThreadsContext>,
      );
    const reply = { messageId: "m-2", role: "assistant" as const, excerpt: "Booked." };

    const { unmount } = room(
      { open, replies: () => [] },
      { id: "m-4", role: "user", replyTo: reply },
    );
    await userEvent.click(screen.getByRole("button", { name: "Reply" }));
    // A reply in a thread is written in that thread, not under itself.
    expect(open).toHaveBeenCalledWith("m-2");
    expect(useChatStore.getState().replyTo).toBeNull();
    expect(screen.queryByText("Booked.")).toBeNull();
    unmount();

    // Inside the open thread its composer is the reply.
    room({ replies: () => [] }, { id: "m-6", role: "assistant", replyTo: reply });
    expect(screen.queryByRole("button", { name: "Reply" })).toBeNull();
    expect(screen.queryByText("Booked.")).toBeNull();
  });

  it("keeps the quote on a file-only reply with no message text", () => {
    item({
      role: "user",
      content: "",
      replyTo: { messageId: "source", role: "assistant", excerpt: "Please attach the file." },
    });
    expect(screen.getByText("Please attach the file.")).toBeVisible();
  });

  it("puts the quoted request before the assistant's reply, outside the answer text", () => {
    item({
      content: "Seven days.",
      replyTo: { messageId: "source", role: "user", excerpt: "How long?" },
    });
    const quote = screen.getByText("How long?");
    expect(quote.closest("button")).toBeVisible();
    expect(quote.closest("[data-message-text]")).toBeNull();
    expect(
      quote.compareDocumentPosition(screen.getByText("Seven days.")) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
  });

  it("draws a turn whose writer has left as a former member, never as You", () => {
    useAuthStore.setState({ user: { id: "u-1", email: "k@example.com" } as never });

    item({ role: "user", content: "an old idea", senderGone: true });

    expect(screen.getByText("A former member")).toBeInTheDocument();
    expect(screen.queryByText("You")).toBeNull();
  });

  it("names the chat account that wrote a channel's message, and says nobody verified it", () => {
    useAuthStore.setState({ user: { id: "u-1", email: "k@example.com" } as never });

    const { unmount } = item({
      role: "user",
      content: "where is it?",
      account: { platform: "slack", name: "ada" },
    });
    expect(screen.getByText("ada")).toBeInTheDocument();
    expect(screen.getByText("Unverified")).toBeInTheDocument();
    expect(screen.queryByText("You")).toBeNull();
    unmount();

    item({ role: "user", content: "and now?", account: { platform: "slack" } });
    expect(screen.getByText("Anonymous participant")).toBeInTheDocument();
  });

  it("calls a channel's message You where the reader linked the account, and by the member where one is known", () => {
    useAuthStore.setState({ user: { id: "u-1", email: "k@example.com" } as never });
    const account = { platform: "slack", name: "kacper.w", userId: "u-1" };

    const { unmount } = item({ role: "user", content: "x", account });
    expect(screen.getByText("You")).toBeInTheDocument();
    expect(screen.queryByText("Unverified")).toBeNull();
    unmount();

    item({
      role: "user",
      content: "x",
      sender: { user_id: "u-2", name: "Anna", has_avatar: false, avatar_color: null },
      account: { ...account, name: "anna.k", userId: "u-2" },
    });
    expect(screen.getByText("Anna")).toBeInTheDocument();
    expect(screen.queryByText("anna.k")).toBeNull();
    expect(screen.queryByText("Unverified")).toBeNull();
  });

  it("names nobody's account as the reader's in a chat read without signing in", () => {
    useAuthStore.setState({ user: null });

    item({ role: "user", content: "x", account: { platform: "slack", name: "ada" } });

    expect(screen.getByText("ada")).toBeInTheDocument();
  });

  it("quotes a channel's message with the account that wrote it", async () => {
    item({
      id: "m-3",
      role: "user",
      content: "where is it?",
      conversationId: "c-1",
      account: { platform: "slack", name: "ada" },
    });
    await userEvent.click(screen.getByRole("button", { name: "Reply" }));

    expect(useChatStore.getState().replyTo).toMatchObject({
      messageId: "m-3",
      account: { platform: "slack", name: "ada" },
    });
  });

  it("confirms a phone copy on the button below the answer", async () => {
    vi.stubGlobal("matchMedia", () => ({ matches: true }));
    try {
      item({ content: "Short answer." }, { latest: true });
      const button = screen.getByRole("button", { name: "Copy" });
      await userEvent.click(button);
      expect(navigator.clipboard.writeText).toHaveBeenCalledWith("Short answer.");
      expect(button).toHaveAccessibleName("Copied!");
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("draws the agent's face mid-thought while the turn is still streaming", () => {
    // The one picture in the product that says an agent is still working, which
    // is why it is worth the inline SVG the motion costs.
    const { container } = item(
      { content: "", parts: [], isStreaming: true },
      { agent: { id: "a-1", slug: "support", name: "Support" } as Agent },
    );

    // The expression class, which is the half that only a turn in flight adds.
    expect(container.querySelector("g.mo-expr")).toBeInTheDocument();
  });
});

describe("what can be done with a message", () => {
  it("offers the six reactions behind a face, Reply and the rest behind one menu, the time at its foot", async () => {
    item({ conversationId: "c-1" }, { onRegenerate: vi.fn() });

    expect(screen.queryByRole("button", { name: "React with 👍" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Add a reaction" }));
    for (const emoji of ["👍", "❤️", "😂", "🎉", "😮", "👎"]) {
      expect(screen.getByRole("button", { name: `React with ${emoji}` })).toBeInTheDocument();
    }
    expect(screen.getByRole("button", { name: "Reply" })).toBeInTheDocument();
    expect(await actionNames()).toEqual([
      "Copy",
      "Regenerate response",
      "Rate this answer",
      "Add to dataset",
      "Report",
    ]);
    expect(screen.getByText(/\d{1,2}:\d{2}/)).toBeInTheDocument();
  });

  it("repeats the actions at the end of a long answer, Copy first and the time beside them", async () => {
    let height: number | undefined = 900;
    vi.stubGlobal(
      "ResizeObserver",
      class {
        constructor(private readonly callback: ResizeObserverCallback) {}
        observe() {
          this.callback(
            height === undefined ? [] : [{ contentRect: { height } } as ResizeObserverEntry],
            this as unknown as ResizeObserver,
          );
        }
        unobserve() {}
        disconnect() {}
      },
    );
    try {
      item({ conversationId: "c-1" }, { onRegenerate: vi.fn() });

      const rows = document.querySelectorAll("[data-message-toolbar]");
      expect(rows).toHaveLength(2);
      const end = rows[1] as HTMLElement;
      const buttons = within(end).getAllByRole("button");
      expect(buttons[0]).toHaveAccessibleName("Copy");
      expect(end).toHaveTextContent(/\d{1,2}:\d{2}/);
      await userEvent.click(within(end).getByRole("button", { name: "More actions" }));
      expect(screen.getAllByRole("menuitem").map((row) => row.textContent)).not.toContain("Copy");

      cleanup();
      height = 200;
      item({ conversationId: "c-1" });
      expect(document.querySelectorAll("[data-message-toolbar]")).toHaveLength(1);

      cleanup();
      height = undefined;
      item({ conversationId: "c-1" });
      expect(document.querySelectorAll("[data-message-toolbar]")).toHaveLength(1);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("keeps the row reachable by Tab while no pointer rests on the message", async () => {
    item({ conversationId: "c-1" });

    const row = document.querySelector("[data-message-toolbar]") as HTMLElement;
    // `display: none` would take its buttons out of the tab order; it is only unseen.
    // Keyboard focus shows it; a clicked reaction's focus does not keep it up.
    expect(row).not.toHaveClass("hidden");
    expect(row).toHaveClass("opacity-0", "has-[:focus-visible]:opacity-100");
    expect(row).not.toHaveClass("focus-within:opacity-100");
    await userEvent.tab();
    expect(row).toContainElement(document.activeElement as HTMLElement);
  });

  it("puts the row on the author's line, at the far end from the name", () => {
    item({ conversationId: "c-1" }, { continuesTurn: true });
    const row = document.querySelector("[data-message-toolbar]") as HTMLElement;
    expect(row).toHaveClass("absolute", "top-0", "right-0");
  });

  it("puts the row of the reader's own message in its author line, left of the name", async () => {
    useAuthStore.setState({
      user: { id: "u-1", email: "k@example.com", full_name: "Kacper" } as never,
    });
    item({ role: "user", conversationId: "c-1", userId: "u-1" } as never);
    const row = document.querySelector("[data-message-toolbar]") as HTMLElement;
    expect(row).not.toHaveClass("absolute");
    expect(row.parentElement).toHaveTextContent("You");
    await userEvent.click(screen.getByRole("button", { name: "Add a reaction" }));
    expect(
      screen.getByRole("button", { name: "React with 👍" }).closest("[data-align]"),
    ).toHaveAttribute("data-align", "end");
  });

  it("asks whether the latest answer helped until it is rated, and no other", () => {
    const { unmount } = item({}, { latest: true });
    // Asked under the pointer, not standing under every latest answer.
    expect(screen.getByText("Was this helpful?")).toHaveClass(
      "opacity-0",
      "group-hover:opacity-100",
    );
    unmount();

    const rated = item({ user_rating: 1 }, { latest: true });
    expect(screen.queryByText("Was this helpful?")).toBeNull();
    rated.unmount();

    item();
    expect(screen.queryByText("Was this helpful?")).toBeNull();
  });

  it("asks it under any answer somebody chose to rate", async () => {
    item();

    await openActions();
    await userEvent.click(screen.getByRole("menuitem", { name: "Rate this answer" }));

    expect(screen.getByText("Was this helpful?")).toBeInTheDocument();
  });

  it("offers no rating on a person's own message, nor on an answer the server never saved", async () => {
    // A turn that failed before `message_saved` keeps its client id, which the
    // rating endpoint answers with "Message not found".
    const { unmount } = item({ role: "user", content: "x" }, { latest: true });
    expect(await actionNames()).not.toContain("Rate this answer");
    expect(screen.queryByText("Was this helpful?")).toBeNull();
    unmount();

    item({ isTemporaryId: true }, { latest: true });
    expect(await actionNames()).not.toContain("Rate this answer");
    expect(screen.queryByText("Was this helpful?")).toBeNull();
  });

  it("writes a rating back into the message it belongs to, and keeps asking where it was asked", async () => {
    // The store is the source of truth for the transcript; a rating that only
    // lived in the button would vanish on the next re-render.
    useChatStore.getState().addMessage(message());
    item({}, { latest: true });

    await userEvent.click(screen.getByRole("button", { name: "rate" }));

    expect(useChatStore.getState().messages[0]).toMatchObject({
      user_rating: 1,
      rating_count: { likes: 1, dislikes: 0 },
    });
    // Its dialogs - what went wrong, add to a dataset - outlive the click.
    expect(screen.getByText("Was this helpful?")).toBeInTheDocument();
  });

  it("offers nothing while the answer is streaming", () => {
    // Copying half an answer, or reacting to one, is worse than waiting.
    item({ isStreaming: true }, { latest: true });

    expect(screen.queryByRole("button", { name: "More actions" })).toBeNull();
    expect(screen.queryByRole("button", { name: "React with 👍" })).toBeNull();
    expect(screen.queryByText("Was this helpful?")).toBeNull();
  });

  it("offers a regenerate only where the caller allows one", async () => {
    const onRegenerate = vi.fn();
    const { unmount } = item({}, { onRegenerate });
    await openActions();
    await userEvent.click(screen.getByRole("menuitem", { name: "Regenerate response" }));
    expect(onRegenerate).toHaveBeenCalled();
    unmount();

    item();
    expect(await actionNames()).not.toContain("Regenerate response");
  });

  it("offers a fork of a saved answer where the caller may fork", async () => {
    const onFork = vi.fn();
    const { unmount } = item({ id: "m-9" }, { onFork });
    await openActions();
    await userEvent.click(screen.getByRole("menuitem", { name: "Fork into a new conversation" }));
    expect(onFork).toHaveBeenCalledWith("m-9");
    unmount();

    // Not the owner's thread: the container passes no handler.
    item();
    expect(await actionNames()).not.toContain("Fork into a new conversation");
  });

  it("never offers a fork of a person's message, a system note or an answer not yet saved", async () => {
    const { unmount } = item({ role: "user", content: "x" }, { onFork: vi.fn() });
    expect(await actionNames()).not.toContain("Fork into a new conversation");
    unmount();

    const system = item({ role: "system", content: "x" }, { onFork: vi.fn() });
    expect(await actionNames()).not.toContain("Fork into a new conversation");
    system.unmount();

    item({ isTemporaryId: true }, { onFork: vi.fn() });
    expect(await actionNames()).not.toContain("Fork into a new conversation");
  });

  it("never offers a regenerate on a person's own message", async () => {
    item({ role: "user", content: "x" }, { onRegenerate: vi.fn() });

    expect(await actionNames()).not.toContain("Regenerate response");
  });

  it("offers nothing for a turn that produced no text", () => {
    // A tool-only turn has nothing to copy, react to or reply to.
    item({ content: "" });

    expect(screen.queryByRole("button", { name: "More actions" })).toBeNull();
  });

  it("survives a message with no timestamp", async () => {
    item({ timestamp: undefined as unknown as Date });

    expect(await actionNames()).toContain("Copy");
  });
});

describe("reactions", () => {
  const groups = [
    { emoji: "👍", count: 2, mine: false, people: ["Anna Kowal", "Marek Wolny"] },
    { emoji: "🎉", count: 3, mine: true, people: ["Anna Kowal", "Marek Wolny", "Kacper"] },
  ];

  beforeEach(() => {
    reactionsApi.addReaction.mockReset();
    reactionsApi.removeReaction.mockReset();
    useAuthStore.setState({
      user: { id: "u-1", email: "k@example.com", full_name: "Kacper" } as never,
    });
  });

  it("uses the same profile colour beside my reaction and my message", () => {
    const reader = useAuthStore.getState().user!;
    useAuthStore.setState({ user: { ...reader, avatar_color: 4 } });
    item({
      reactions: [
        { emoji: "👍", count: 1, mine: true, people: ["Kacper"] },
        { emoji: "🎉", count: 2, mine: true, people: ["Anna Kowal", "Kacper"] },
        { emoji: "🔥", count: 1, mine: false, people: ["Kacper"] },
      ],
      conversationId: "c-1",
    });
    for (const emoji of ["👍", "🎉"]) {
      const chip = screen.getByRole("button", { name: new RegExp(emoji) });
      expect(within(chip).getByText("K")).toHaveClass(avatarPalette("u-1", 4).bg);
    }
    const other = screen.getByRole("button", { name: /🔥/ });
    expect(within(other).getByText("K")).toHaveClass(avatarPalette("Kacper").bg);
  });

  it("sits on the message: who reacted by face while there are two, a number past that", () => {
    item({ reactions: groups, conversationId: "c-1" });

    const thumbs = screen.getByRole("button", { name: "👍 2: Anna Kowal, Marek Wolny" });
    expect(thumbs).toHaveTextContent("AK");
    expect(thumbs).toHaveTextContent("MW");
    expect(thumbs).toHaveAttribute("aria-pressed", "false");
    const party = screen.getByRole("button", { name: "🎉 3: Anna Kowal, Marek Wolny, Kacper" });
    expect(party).toHaveTextContent("3");
    expect(party).toHaveAttribute("aria-pressed", "true");
  });

  const react = async (emoji: string) => {
    await userEvent.click(screen.getByRole("button", { name: "Add a reaction" }));
    await userEvent.click(screen.getByRole("button", { name: `React with ${emoji}` }));
  };

  it("puts the reader's emoji on at once and takes the server's answer after", async () => {
    const after = [{ emoji: "❤️", count: 1, mine: true, people: ["Kacper"] }];
    let answer: (value: typeof after) => void = () => {};
    reactionsApi.addReaction.mockReturnValue(new Promise((resolve) => (answer = resolve)));
    useChatStore.getState().addMessage(message({ conversationId: "c-1" }));
    const view = item({ conversationId: "c-1" });

    await react("❤️");
    expect(reactionsApi.addReaction).toHaveBeenCalledWith("c-1", "m-1", "❤️");
    expect(useChatStore.getState().messages[0]?.reactions).toEqual([
      { emoji: "❤️", count: 1, mine: true, people: ["Kacper"] },
    ]);

    await act(async () => answer(after));
    view.rerender(<MessageItem message={useChatStore.getState().messages[0]!} />);
    expect(screen.getByRole("button", { name: "❤️ 1: Kacper" })).toBeInTheDocument();
  });

  it("sends a quick add then remove in order and keeps the last click's state", async () => {
    // Codex on #3959: the add's late answer put the heart back after the remove.
    const heart = [{ emoji: "❤️", count: 1, mine: true, people: ["Kacper"] }];
    let added: (value: typeof heart) => void = () => {};
    reactionsApi.addReaction.mockReturnValue(new Promise((resolve) => (added = resolve)));
    reactionsApi.removeReaction.mockResolvedValue([]);
    useChatStore.getState().addMessage(message({ conversationId: "c-1" }));
    const view = item({ conversationId: "c-1" });

    await react("❤️");
    view.rerender(<MessageItem message={useChatStore.getState().messages[0]!} />);
    await userEvent.click(screen.getByRole("button", { name: "❤️ 1: Kacper" }));
    expect(useChatStore.getState().messages[0]?.reactions).toEqual([]);
    // The remove waits for the add to reach the server first.
    expect(reactionsApi.removeReaction).not.toHaveBeenCalled();

    await act(async () => added(heart));
    expect(reactionsApi.removeReaction).toHaveBeenCalledWith("c-1", "m-1", "❤️");
    await vi.waitFor(() => expect(useChatStore.getState().messages[0]?.reactions).toEqual([]));
  });

  it("ends on the server's last answer when the click after it is refused", async () => {
    // Codex on #3959: add (refused), remove (saved), add (refused) ended on a heart
    // the server never had.
    let refuse: (error: Error) => void = () => {};
    reactionsApi.addReaction
      .mockReturnValueOnce(new Promise((_, reject) => (refuse = reject)))
      .mockRejectedValueOnce(new Error("offline"));
    reactionsApi.removeReaction.mockResolvedValue([]);
    useChatStore.getState().addMessage(message({ conversationId: "c-1" }));
    const view = item({ conversationId: "c-1" });

    await react("❤️");
    view.rerender(<MessageItem message={useChatStore.getState().messages[0]!} />);
    await userEvent.click(screen.getByRole("button", { name: "❤️ 1: Kacper" }));
    await react("❤️");

    await act(async () => refuse(new Error("offline")));
    await vi.waitFor(() => expect(reactionsApi.addReaction).toHaveBeenCalledTimes(2));
    await vi.waitFor(() => expect(useChatStore.getState().messages[0]?.reactions).toEqual([]));
  });

  it("takes the reader's own off with a click on its chip", async () => {
    reactionsApi.removeReaction.mockResolvedValue([groups[0]]);
    useChatStore.getState().addMessage(message({ conversationId: "c-1", reactions: groups }));
    item({ conversationId: "c-1", reactions: groups });

    await userEvent.click(screen.getByRole("button", { name: /^🎉 3/ }));

    expect(reactionsApi.removeReaction).toHaveBeenCalledWith("c-1", "m-1", "🎉");
    await vi.waitFor(() =>
      expect(useChatStore.getState().messages[0]?.reactions).toEqual([groups[0]]),
    );
  });

  it("puts back what was there when the server refuses", async () => {
    reactionsApi.addReaction.mockRejectedValue(new Error("offline"));
    useChatStore.getState().addMessage(message({ conversationId: "c-1", reactions: groups }));
    item({ conversationId: "c-1", reactions: groups });

    await react("😮");

    await vi.waitFor(() => expect(useChatStore.getState().messages[0]?.reactions).toEqual(groups));
  });

  it("offers no reaction on a message the server has not saved", () => {
    item({ conversationId: "c-1", isTemporaryId: true, reactions: groups });

    expect(screen.queryByRole("button", { name: "React with 👍" })).toBeNull();
    expect(screen.getByRole("button", { name: /^👍 2/ })).toBeDisabled();
  });
});

describe("a turn split across several messages", () => {
  it("sits its parts closer together than two separate turns", () => {
    const { container, unmount } = item({}, { groupPosition: "middle" });
    expect(container.querySelector("[data-message-id]")).toHaveClass("pt-2");
    unmount();

    const single = item({}, { groupPosition: "single" });
    expect(single.container.querySelector("[data-message-id]")).toHaveClass("pt-3");
  });
});

describe("what a turn cost, under the turn", () => {
  const usage = {
    input_tokens: 1200,
    output_tokens: 300,
    cost_usd: "0.0125",
    cost_is_partial: false,
    budget_percent: null,
    agent_budget_percent: null,
    sandbox: null,
    context: null,
  };

  it("prices an assistant answer in its menu, beside the time", async () => {
    item({ usage });
    await openActions();

    // Rounded to the cent, the exact figure on hover, and no token counts.
    expect(screen.getByText("$0.01")).toHaveAttribute("title", "$0.0125");
    expect(screen.queryByText(/\u2193/)).toBeNull();
  });

  it("marks an answer that is only part of what was asked, next to its cost", () => {
    item({ usage: { ...usage, partial_reason: "goal_unmet" } });

    expect(screen.getByText("Partial")).toBeVisible();
  });

  it("marks nothing on a whole answer", () => {
    item({ usage: { ...usage, partial_reason: null } });

    expect(screen.queryByText("Partial")).toBeNull();
  });

  it("says nothing on a reloaded turn, which carries no measurement", () => {
    // Usage is measured when a run finishes and is not stored per message, so
    // absent means "not recorded" - and zeroes would be a claim.
    item({});

    expect(screen.queryByText(/\u2193/)).toBeNull();
  });

  it("never prices a person's own message", () => {
    item({ role: "user", content: "How long do refunds take?", usage });

    expect(screen.queryByText(/\u2193/)).toBeNull();
  });
});

/**
 * How a turn's parts become stretches of work.
 *
 * The grouping is what makes consecutive tool calls read as one thread rather than a
 * dashed line of separately bordered rows - and what a part of any other kind closes,
 * because the agent said something and what follows is new work.
 */
describe("the runs a turn is made of", () => {
  const tool = (id: string) => ({
    id,
    type: "tool" as const,
    toolCall: { id: `tc-${id}`, name: "ls", args: {}, status: "completed" as const },
  });

  it("gathers consecutive tool calls into one run", () => {
    const runs = runsOf([tool("a"), tool("b"), tool("c")]);

    expect(runs).toHaveLength(1);
    const [run] = runs;
    expect(run?.kind === "tools" && run.parts).toHaveLength(3);
    expect(run?.isLast).toBe(true);
  });

  it("closes a run when the agent says something", () => {
    const runs = runsOf([tool("a"), { id: "t1", type: "text", content: "Done." }, tool("b")]);

    expect(runs.map((run) => run.kind)).toEqual(["tools", "other", "tools"]);
    expect(runs.at(-1)?.isLast).toBe(true);
  });

  it("leaves out a call drawn under the answer instead, without splitting the run around it", () => {
    const offer = {
      id: "s",
      type: "tool" as const,
      toolCall: { id: "tc-s", name: "suggest_next_steps", args: {}, status: "completed" as const },
    };
    const runs = runsOf([tool("a"), offer, tool("b")]);

    expect(runs).toHaveLength(1);
    expect(runs[0]?.kind === "tools" && runs[0].parts.map((part) => part.id)).toEqual(["a", "b"]);
  });

  it("drops an empty text or thinking part rather than drawing an empty bubble", () => {
    expect(runsOf([{ id: "t1", type: "text", content: "" }])).toEqual([]);
    expect(runsOf([{ id: "t2", type: "thinking" }])).toEqual([]);
    expect(runsOf([])).toEqual([]);
  });

  it("keeps a steer as its own run and drops an empty one (#2087)", () => {
    const runs = runsOf([
      { id: "s1", type: "steer", content: "shorter" },
      { id: "s2", type: "steer", content: "" },
    ]);

    expect(runs).toHaveLength(1);
    expect(runs[0]?.kind === "other" && runs[0].part.type).toBe("steer");
  });

  it("keeps an ask_user part as its own run, empty content notwithstanding (#502)", () => {
    const runs = runsOf([
      { id: "q1", type: "ask_user", question: "Which region?", answer: "eu-west-1" },
    ]);

    expect(runs).toHaveLength(1);
    const [run] = runs;
    expect(run?.kind === "other" && run.part.type).toBe("ask_user");
    expect(run?.isLast).toBe(true);
  });
});

describe("diagnostic steps in a reopened turn", () => {
  const toolPart = (id: string) => ({
    id: `p-${id}`,
    type: "tool" as const,
    toolCall: { id: `tc-${id}`, name: "ls", args: {}, status: "completed" as const },
  });

  it("shows individual tool calls directly inside the main chat work summary", () => {
    const { container } = render(
      <MainChatContext.Provider value={true}>
        <MessageItem message={message({ parts: [toolPart("a"), toolPart("b")] })} />
      </MainChatContext.Provider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Worked · 2 steps" }));
    expect(screen.getByTestId("tool-tc-a")).toBeVisible();
    expect(screen.getByTestId("tool-tc-b")).toBeVisible();
    expect(container.querySelector("[data-chat-work-steps] summary")).toBeNull();
  });

  it("keeps visible prose between chronological work groups when both are folded", () => {
    render(
      <MainChatContext.Provider value={true}>
        <MessageItem
          message={message({
            parts: [
              { id: "intro", type: "text", content: "I will check both sources." },
              toolPart("a"),
              { id: "update", type: "text", content: "The first source has a match." },
              toolPart("b"),
              { id: "answer", type: "text", content: "Both sources confirm it." },
            ],
          })}
        />
      </MainChatContext.Provider>,
    );
    const folds = screen.getAllByRole("button", { name: /Worked.*1 step/ });
    expect(folds).toHaveLength(2);
    for (const fold of folds) expect(fold).toHaveAttribute("aria-expanded", "false");
    const intro = screen.getByText("I will check both sources.");
    const update = screen.getByText("The first source has a match.");
    const answer = screen.getByText("Both sources confirm it.");
    for (const line of [intro, update, answer]) expect(line).toBeVisible();
    expect(intro.compareDocumentPosition(folds[0]!)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    expect(folds[0]!.compareDocumentPosition(update)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    expect(update.compareDocumentPosition(folds[1]!)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
  });

  it("keeps each diagnostic step closed when its work group is expanded", () => {
    render(<MessageItem message={message({ parts: [toolPart("a"), toolPart("b")] })} />);

    fireEvent.click(screen.getByRole("button", { name: "Worked · 2 steps" }));
    expect(screen.getByTestId("tool-tc-a")).toHaveAttribute("data-open", "false");
    expect(screen.getByTestId("tool-tc-b")).toHaveAttribute("data-open", "false");
  });

  it("opens nothing in a run the agent has already answered after", () => {
    // The reader's eye belongs on the answer, not on the listing that led to it.
    render(
      <MessageItem
        message={message({ parts: [toolPart("a"), { id: "p-t", type: "text", content: "Done." }] })}
      />,
    );

    expect(screen.queryByTestId("tool-tc-a")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Worked · 1 step" }));
    expect(screen.getByTestId("tool-tc-a")).toHaveAttribute("data-open", "false");
  });

  it("shows every step on demand through a single live activity disclosure", () => {
    render(
      <MessageItem
        message={message({ parts: [toolPart("a"), toolPart("b")], isStreaming: true })}
      />,
    );
    const toggle = screen.getByRole("button", { name: /Listing/ });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByTestId("tool-tc-a")).toBeNull();
    fireEvent.click(toggle);
    expect(screen.getByTestId("tool-tc-a")).toBeVisible();
    expect(screen.getByTestId("tool-tc-b")).toBeVisible();
  });

  it("opens the last call of a turn saved before parts existed", () => {
    // An old thread has `toolCalls` and no parts, and has to read the same way.
    const calls: ToolCall[] = [
      { id: "old-1", name: "ls", args: {}, status: "completed" },
      { id: "old-2", name: "read_file", args: {}, status: "completed" },
    ];
    render(<MessageItem message={message({ parts: [], toolCalls: calls })} />);

    expect(screen.queryByTestId("tool-old-1")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Worked/ }));
    expect(screen.getByTestId("tool-old-1")).toHaveAttribute("data-open", "false");
    expect(screen.getByTestId("tool-old-2")).toHaveAttribute("data-open", "false");
  });
});

describe("a segment that continues the turn above it", () => {
  it("names the agent once, at the top of the turn", () => {
    // A run that parked on an approval leaves several messages. Repeating the
    // avatar and the name on each one read as three agents answering one
    // question - see `continuesTurn` in `MessageList`.
    item(
      {},
      { agent: { id: "a-1", slug: "support", name: "Support" } as Agent, continuesTurn: true },
    );

    expect(screen.queryByText("Support")).toBeNull();
  });

  it("closes the gap below it as well as above, inside one turn", () => {
    // A turn that ran three commands is three segments, each carrying one step.
    // Only the top half was tightened, so they sat a message-gap apart and read
    // as three separate things the agent did rather than one run.
    const { container } = item(
      {},
      {
        agent: { id: "a-1", slug: "support", name: "Support" } as Agent,
        continuesTurn: true,
        endsTurn: false,
      },
    );

    const row = container.firstElementChild!;

    expect(row.className).toContain("pt-0");
    expect(row.className).toContain("pb-0");
    // And no shorthand under them. `py-3 pt-0 pb-0` leaves which utility wins to
    // the order of the generated stylesheet, and the padding survived.
    expect(row.className).not.toMatch(/\bpy-/);
  });

  it("keeps its bottom padding on the segment that ends the turn", () => {
    const { container } = item(
      {},
      {
        agent: { id: "a-1", slug: "support", name: "Support" } as Agent,
        continuesTurn: true,
        endsTurn: true,
      },
    );

    expect(container.firstElementChild!.className).not.toContain("pb-0");
  });

  it("draws no second face or name, so the turn reads as one message", () => {
    const { container } = item(
      {},
      { agent: { id: "a-1", slug: "support", name: "Support" } as Agent, continuesTurn: true },
    );

    // The face and the name head the turn once, over the full-width column, so a
    // segment that continues it starts straight with its content.
    expect(container.querySelector("[data-agent-avatar]")).toBeNull();
    expect(screen.queryByText("Support")).toBeNull();
  });
});

describe("the footer of a turn drawn in several messages", () => {
  const USAGE: TurnUsage = {
    input_tokens: 6603,
    output_tokens: 189,
    cost_usd: "0.0133",
    cost_is_partial: false,
    budget_percent: null,
    agent_budget_percent: null,
    sandbox: null,
    context: null,
  };

  it("offers nothing on a segment the turn continues past", async () => {
    // The run reports what it has spent when it parks, so this used to put the
    // time, the tokens and the cost halfway up the answer.
    const { unmount } = item({ content: "Waiting.", usage: USAGE }, { endsTurn: false });
    expect(screen.queryByRole("button", { name: "More actions" })).toBeNull();
    unmount();

    // The same message where the turn does end, so the absence above is the
    // grouping and not a query that matches nothing.
    item({ content: "Waiting.", usage: USAGE });
    await openActions();
    expect(screen.getByTitle("$0.0133")).toBeInTheDocument();
  });

  it("prices the turn on the message that ends it", async () => {
    // Recorded on an earlier segment, shown on the last one - one figure for
    // one turn, where the answer actually ends.
    item({ content: "Six sheets." }, { turnUsage: USAGE });
    await openActions();

    expect(screen.getByTitle("$0.0133")).toBeInTheDocument();
  });

  it("falls back to its own figure when it is the whole turn", async () => {
    item({ content: "Six sheets.", usage: USAGE });
    await openActions();

    expect(screen.getByTitle("$0.0133")).toBeInTheDocument();
  });
});

describe("the work before an answer", () => {
  const call = (
    id: string,
    status: ToolCall["status"] = "completed",
    name = "ls",
  ): MessagePart => ({
    id: `p-${id}`,
    type: "tool",
    toolCall: { id: `tc-${id}`, name, args: {}, status },
  });
  const text = (id: string, content: string): MessagePart => ({ id, type: "text", content });
  const thought: MessagePart = { id: "p-th", type: "thinking", content: "Hmm." };

  it("keeps prose and question receipts visible between collapsed work groups", () => {
    const groups = groupWorkParts(
      runsOf([
        thought,
        call("a"),
        text("report", "Audit findings."),
        call("question", "awaiting_answer", "ask_user_question"),
        call("b"),
        text("answer", "Done."),
      ]),
    );
    expect(groups.map((group) => group.kind)).toEqual([
      "work",
      "visible",
      "visible",
      "work",
      "visible",
    ]);
  });

  it("does not show Working above a question that is waiting for an answer", () => {
    item({
      parts: [
        {
          ...call("question", "awaiting_answer", "ask_user_question"),
          toolCall: {
            id: "tc-question",
            name: "ask_user_question",
            status: "awaiting_answer",
            args: { questions: [{ question: "Which format?" }] },
          },
        },
      ],
      isStreaming: true,
    });
    expect(screen.queryByText(/Working/)).toBeNull();
    expect(screen.getByText("Questions and answers")).toBeVisible();
    expect(screen.getByText("Questions and answers").closest("summary")).toHaveTextContent(
      "Which format?",
    );
  });

  it("does not settle a turn while a delegate still needs approval", () => {
    item({
      parts: [text("progress", "Waiting for the specialist."), call("delegate")],
      isStreaming: false,
      runWaitingFor: "approval",
    });
    expect(screen.getByRole("button", { name: /Waiting for approval/ })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
    expect(screen.getByText("Waiting for the specialist.")).toBeVisible();
    expect(screen.queryByRole("button", { name: /Worked/ })).toBeNull();
  });

  it("times a reloaded turn by its run, under its last segment only", () => {
    const parts = [call("a"), text("ans", "Done.")];
    const { unmount } = item({ parts, runDurationMs: 12_400 });
    expect(screen.getByRole("button", { name: "Worked for 12s · 1 step" })).toBeInTheDocument();
    unmount();

    item({ parts, runDurationMs: 12_400 }, { endsTurn: false });
    expect(screen.getByRole("button", { name: "Worked · 1 step" })).toBeInTheDocument();
  });

  it("shows a report before a declined question even when this segment is not the last", () => {
    item(
      {
        parts: [
          thought,
          call("inspect"),
          text("report", "Audit findings that the person needs to read."),
          call("question", "completed", "ask_user_question"),
        ],
        isStreaming: false,
      },
      { endsTurn: false },
    );
    expect(screen.getByText("Audit findings that the person needs to read.")).toBeVisible();
    expect(screen.getByRole("button", { name: /Worked/ })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
  });

  it("uses the shared run clock instead of a resumed segment timestamp", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-11-06T00:03:00Z"));
    useWorkingStore.getState().start("clock-chat", "2026-11-06T00:00:00Z");
    try {
      item({
        conversationId: "clock-chat",
        timestamp: new Date("2026-11-06T00:02:50Z"),
        runStartedAt: new Date("2026-11-06T00:02:50Z"),
        parts: [call("a", "running")],
        isStreaming: true,
      });
      act(() => vi.advanceTimersByTime(1000));
      expect(screen.getByRole("button", { name: /Listing… 3m 1s/ })).toBeInTheDocument();
    } finally {
      useWorkingStore.getState().reset();
      vi.useRealTimers();
    }
  });

  it("says the turn is working while it streams, and only once there is work", () => {
    const { unmount } = item({ parts: [call("a", "running")], isStreaming: true });
    expect(screen.getByRole("button", { name: /Listing/ })).toBeInTheDocument();
    unmount();

    item({ parts: [text("ans", "Thir")], isStreaming: true });
    expect(screen.queryByText(/Working|Listing/)).not.toBeInTheDocument();
  });

  it("keeps failures and pending tools reachable in the chronological timeline", async () => {
    item({
      parts: [
        thought,
        call("read"),
        text("n", "Checking permissions."),
        call("bad", "error"),
        call("approve", "awaiting_approval"),
      ],
      isStreaming: true,
    });
    expect(screen.getByText("Checking permissions.")).toBeVisible();
    expect(screen.queryByTestId("tool-tc-read")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /Worked/ }));
    expect(screen.getByTestId("tool-tc-read")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: /Waiting for approval/ }));
    expect(screen.getByTestId("tool-tc-bad")).toBeVisible();
    expect(screen.getByTestId("tool-tc-approve")).toBeVisible();
  });

  it("preserves narration in place while routine steps stay folded", async () => {
    item({
      parts: [
        call("before"),
        text("n", "The board already exists."),
        thought,
        call("after"),
        call("last"),
      ],
    });
    const prose = screen.getByText("The board already exists.");
    expect(prose).toBeVisible();
    const toggles = screen.getAllByRole("button", { name: /Worked/ });
    expect(toggles).toHaveLength(2);
    for (const toggle of toggles) {
      expect(toggle).toHaveAttribute("aria-expanded", "false");
      await userEvent.click(toggle);
    }
    expect(screen.getByTestId("tool-tc-before")).toBeVisible();
    expect(screen.getByTestId("tool-tc-after")).toBeVisible();
    expect(screen.getByTestId("tool-tc-last")).toBeVisible();
    expect(screen.getByText("The board already exists.")).toBe(prose);
  });

  it("keeps the answer outside one disclosure across streaming and settlement", async () => {
    const parts = [
      text("first", "I will check Poland first."),
      call("poland"),
      text("second", "Now I will compare Norway and Australia."),
      call("norway"),
      call("australia"),
    ];
    const view = item({ parts, isStreaming: true });
    // What it said on the way stays while it works, and folds once it has answered.
    expect(screen.getByText("I will check Poland first.")).toBeVisible();
    expect(screen.getByText("Now I will compare Norway and Australia.")).toBeVisible();
    const final = "Here is the final comparison.";
    view.rerender(
      <MessageItem
        message={message({
          parts: [...parts, { ...text("final", final), phase: "final" }],
          content: final,
          isStreaming: false,
        })}
      />,
    );
    expect(screen.getByText(final)).toBeVisible();
    expect(screen.queryByText("Now I will compare Norway and Australia.")).toBeNull();
    const toggle = screen.getByRole("button", { name: /Worked.*3 steps/ });
    await userEvent.click(toggle);
    expect(screen.getByText("I will check Poland first.")).toBeVisible();
    expect(screen.getByTestId("tool-tc-poland")).toBeVisible();
    expect(screen.getByTestId("tool-tc-norway")).toBeVisible();
    expect(screen.getByText(final).closest('[role="region"]')).toBeNull();
  });

  it("groups a stopped timeline even when every tool succeeded", () => {
    item({
      parts: [
        text("one", "Looking."),
        call("a"),
        text("two", "Still looking."),
        call("b"),
        text("last", "Unfinished."),
      ],
      wasStopped: true,
      runDurationMs: 12400,
    });
    expect(screen.getByRole("button", { name: "Stopped after 12s · 2 steps" })).toBeVisible();
    expect(screen.getByText("Last update · No final answer")).toBeVisible();
    expect(screen.getByText("Unfinished.")).toBeVisible();
    expect(screen.queryByText("Looking.")).toBeNull();
  });

  it("does not interpret headings in reasoning as process steps", async () => {
    item({
      parts: [
        {
          id: "reason",
          type: "thinking",
          content: "**Investigating project details**\nRead the instructions.",
        },
        call("read"),
        text("final", "Ready."),
      ],
    });
    await userEvent.click(screen.getByRole("button", { name: /Worked/ }));
    expect(screen.getByText("Thought about it")).toBeVisible();
    expect(screen.getByTestId("tool-tc-read")).toBeVisible();
    expect(screen.queryByText("Investigating project details")).toBeNull();
  });

  it("folds a stopped turn's work into one line that says it stopped, with no Done", () => {
    const parts = [call("a"), call("b")];
    item({ parts, runDurationMs: 12_400, wasStopped: true });

    expect(screen.getByRole("button", { name: "Stopped after 12s · 2 steps" })).toBeInTheDocument();
    expect(screen.queryByText("Done")).toBeNull();
    // The line says it, so the footer does not say it again.
    expect(screen.queryByText("stopped")).toBeNull();
  });

  it("keeps the footer's mark for a turn cut off with nothing to fold", () => {
    item({ parts: [text("ans", "Half an ans")], wasStopped: true });

    expect(screen.getByText("stopped")).toBeInTheDocument();
  });
});

it("keeps a settled message out of a sibling's streaming rerender", async () => {
  const reduced = vi.spyOn(motion, "prefersReducedMotion").mockReturnValue(true);
  const settled = message({ id: "settled" });
  const content = vi.fn(() => "A settled answer");
  Object.defineProperty(settled, "content", { get: content });
  const streaming = message({ id: "live", content: "Starting", isStreaming: true });
  const { rerender } = render(
    <>
      <MessageItem message={settled} />
      <MessageItem message={streaming} />
    </>,
  );
  expect(content).toHaveBeenCalled();
  content.mockClear();
  rerender(
    <>
      <MessageItem message={settled} />
      <MessageItem message={{ ...streaming, content: "The next delta" }} />
    </>,
  );
  expect(content).not.toHaveBeenCalled();
  expect(await screen.findByText("The next delta")).toBeInTheDocument();
  reduced.mockRestore();
});

describe("a routine created in the conversation", () => {
  const routineId = "00000000-0000-4000-8000-000000000001";
  const agentId = "00000000-0000-4000-8000-000000000002";
  const toolCall: ToolCall = {
    id: "routine-call",
    name: "agenticos_create_routine",
    args: {},
    status: "completed",
    result: JSON.stringify({ id: routineId, agent_id: agentId, trigger_type: "schedule" }),
  };

  it("shows a management card to a signed-in person after the response finishes", () => {
    useAuthStore.setState({
      user: {
        id: "u-1",
        email: "ada@example.com",
        is_active: true,
        created_at: "2026-11-02T00:00:00Z",
      },
    });
    render(<MessageItem message={message({ toolCalls: [toolCall] })} />);
    expect(screen.getByTestId("routine-result")).toHaveTextContent(routineId);
  });

  it("does not fetch or expose routine controls on a public conversation", () => {
    render(<MessageItem message={message({ toolCalls: [toolCall] })} />);
    expect(screen.queryByTestId("routine-result")).not.toBeInTheDocument();
  });
});

describe("on a phone", () => {
  const row = () => document.querySelector("[data-message-id]")!;
  const touchAt = (x: number, y = 100) => ({ touches: [{ clientX: x, clientY: y }] });

  beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: true }));
  afterEach(() => vi.useRealTimers());

  it("offers the same actions from a short answer's menu without a long press", () => {
    item({ conversationId: "c-1" }, { latest: true });
    const menu = screen.getByRole("button", { name: "Message actions" });
    expect(menu).toHaveAttribute("data-short-answer-menu");
    fireEvent.click(menu);
    const sheet = screen.getByRole("dialog", { name: "Message actions" });
    expect(within(sheet).getByRole("button", { name: "Reply" })).toBeVisible();
  });

  it("opens the reactions and the actions on a long press, and closes before acting", async () => {
    const regenerate = vi.fn();
    item({ conversationId: "c-1" }, { onRegenerate: regenerate });

    fireEvent.touchStart(row(), touchAt(10));
    act(() => vi.advanceTimersByTime(500));

    const sheet = screen.getByRole("dialog", { name: "Message actions" });
    expect(within(sheet).getByRole("button", { name: "React with 👍" })).toBeInTheDocument();
    expect(within(sheet).getByRole("button", { name: "Reply" })).toBeInTheDocument();
    fireEvent.click(within(sheet).getByRole("button", { name: "Regenerate response" }));
    expect(regenerate).toHaveBeenCalledOnce();
    expect(screen.queryByRole("dialog", { name: "Message actions" })).toBeNull();
  });

  it("previews only the interrupted fragment in the action sheet", () => {
    item({
      conversationId: "c-1",
      wasStopped: true,
      content: "Checking.Partial.",
      parts: [
        { type: "text", id: "start", content: "Checking." },
        {
          type: "tool",
          id: "a",
          toolCall: { id: "a", name: "lookup", args: {}, status: "completed" },
        },
        { type: "text", id: "end", content: "Partial." },
      ],
    });
    fireEvent.touchStart(row(), touchAt(110));
    act(() => vi.advanceTimersByTime(450));
    const sheet = screen.getByRole("dialog", { name: "Message actions" });
    expect(within(sheet).getByText("Partial.")).toBeVisible();
    expect(sheet).not.toHaveTextContent("Checking.");
  });

  it("takes a finger that moves for scrolling, not for a press", () => {
    item({ conversationId: "c-1" });

    fireEvent.touchStart(row(), touchAt(10));
    fireEvent.touchMove(row(), touchAt(12, 140));
    act(() => vi.advanceTimersByTime(600));

    expect(screen.queryByRole("dialog", { name: "Message actions" })).toBeNull();
  });

  it.each(["user", "assistant"] as const)("never quotes a %s message by dragging", (role) => {
    item({ role, conversationId: "c-1" });
    for (const dx of [90, -90]) {
      fireEvent.touchStart(row(), touchAt(150));
      fireEvent.touchMove(row(), touchAt(150 + dx));
      act(() => vi.advanceTimersByTime(600));
      expect(row()).not.toHaveAttribute("data-gesture");
      fireEvent.touchEnd(row());
      expect(useChatStore.getState().replyTo).toBeNull();
      expect(screen.queryByRole("dialog", { name: "Message actions" })).toBeNull();
    }
  });

  it("leaves a two-finger touch, a stray move and a tremble alone", () => {
    item({ conversationId: "c-1" });

    // Two fingers are a pinch: no press starts.
    fireEvent.touchStart(row(), {
      touches: [
        { clientX: 10, clientY: 100 },
        { clientX: 60, clientY: 100 },
      ],
    });
    act(() => vi.advanceTimersByTime(600));
    expect(screen.queryByRole("dialog", { name: "Message actions" })).toBeNull();
    // A move with no touch begun on the message, and one with no finger, do nothing.
    fireEvent.touchMove(row(), touchAt(90));
    fireEvent.touchStart(row(), touchAt(10));
    fireEvent.touchMove(row(), { touches: [] });
    fireEvent.touchStart(row(), touchAt(10));
    // A finger trembling within a few pixels is still a press.
    fireEvent.touchMove(row(), touchAt(12, 102));
    act(() => vi.advanceTimersByTime(500));
    expect(screen.getByRole("dialog", { name: "Message actions" })).toBeInTheDocument();
  });

  it("offers nothing before the streamed turn finishes", () => {
    item({ isStreaming: true });

    fireEvent.touchStart(row(), touchAt(10));
    act(() => vi.advanceTimersByTime(600));

    expect(screen.queryByRole("dialog", { name: "Message actions" })).toBeNull();
  });
});

vi.mock("@/components/watches/watches-card", () => ({
  WatchesCard: ({ watchId }: { watchId: string }) => <div>Manage watch {watchId}</div>,
}));
it("keeps a successful watch write visible as an authorized management reference", () => {
  useAuthStore.setState({
    user: {
      id: "user",
      email: "user@example.com",
      is_active: true,
      created_at: "2026-11-01T00:00:00Z",
    },
  });
  const id = "11111111-1111-4111-8111-111111111111";
  item({
    toolCalls: [
      {
        id: "watch",
        name: "agenticos_create_watch",
        args: {},
        status: "completed",
        result: JSON.stringify({ id, connection_id: "22222222-2222-4222-8222-222222222222" }),
      },
    ],
  });
  expect(screen.getByText(`Manage watch ${id}`)).toBeInTheDocument();
});

vi.mock("./model-setup-card", () => ({
  ModelSetupCard: ({ messageId }: { messageId: string }) => (
    <div data-testid="model-setup" data-message={messageId} />
  ),
}));

it("offers setup actions in the main chat without a secondary chat scope", () => {
  render(
    <MessageItem
      message={message({ parts: [{ id: "setup", type: "model_setup", setupAgentId: "starter" }] })}
    />,
  );
  expect(screen.getByTestId("model-setup")).toHaveAttribute("data-message", message({}).id);
});

it("keeps shared turn parts free of private setup actions by default", () => {
  render(
    <TurnParts
      parts={[{ id: "setup", type: "model_setup", setupAgentId: "starter" }]}
      isStreaming={false}
      isUser={false}
      mcpServers={[]}
      messageId="m1"
    />,
  );
  expect(screen.queryByTestId("model-setup")).toBeNull();
});

it("defers a newly received setup card until its answer has been revealed", () => {
  render(
    <MessageItem
      message={message({
        content: "Connect a model to continue.",
        animateSetupReply: true,
        parts: [
          { id: "text", type: "text", content: "Connect a model to continue." },
          { id: "setup", type: "model_setup", setupAgentId: "starter" },
        ],
      })}
    />,
  );
  expect(screen.queryByTestId("model-setup")).not.toBeInTheDocument();
});

it("keeps a failed run's cause visible outside folded tool work", () => {
  render(
    <MessageItem
      message={message({
        content: "",
        runFailed: true,
        runError: "The model provider blocked this response with its content filter.",
        parts: [{ id: "thinking-failure", type: "thinking", content: "Working" }],
      })}
    />,
  );
  expect(screen.getByRole("alert")).toHaveTextContent(
    "The model provider blocked this response with its content filter.",
  );
});

it.each([
  [true, true],
  [false, false],
])("says why a decided run still waits, on its last segment only (%s)", (endsTurn, shown) => {
  render(
    <MessageItem
      endsTurn={endsTurn}
      message={message({
        runWaitingFor: "approval",
        runWaitingReason: "ask_all_owner_lost_configuration",
      })}
    />,
  );
  const notice = screen.queryByRole("status");
  if (shown) expect(notice).toHaveTextContent(/can no longer view this agent's configuration/);
  else expect(notice).not.toBeInTheDocument();
});

it("shows a generic failure notice without inventing an answer", () => {
  render(<MessageItem message={message({ content: "", runFailed: true })} />);
  expect(screen.getByRole("alert")).toHaveTextContent("No final answer was produced.");
});

it("does not repeat the failure notice on an earlier continuation segment", () => {
  render(
    <MessageItem endsTurn={false} message={message({ runFailed: true, runError: "filtered" })} />,
  );
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});

it("offers regeneration when a failed response contains only the failure notice", async () => {
  const onRegenerate = vi.fn();
  render(
    <MessageItem message={message({ content: "", runFailed: true })} onRegenerate={onRegenerate} />,
  );
  await openActions();
  await userEvent.click(screen.getByRole("menuitem", { name: "Regenerate response" }));
  expect(onRegenerate).toHaveBeenCalledOnce();
});

it("links a failed run to its page", () => {
  render(<MessageItem message={message({ content: "", runFailed: true, runId: "run-7" })} />);
  expect(screen.getByRole("link", { name: "View run" })).toHaveAttribute("href", "/runs?run=run-7");
});

describe("reporting and blocking", () => {
  const choose = async (reason: string) => {
    await userEvent.click(screen.getByRole("combobox", { name: "What is wrong with it?" }));
    await userEvent.click(await screen.findByRole("option", { name: reason }));
  };
  const anna = { user_id: "u-2", name: "Anna", has_avatar: false, avatar_color: null };

  beforeEach(() => {
    useAuthStore.setState({ user: { id: "u-1", email: "k@example.com" } as never });
    moderation.blocked = new Set();
    moderation.report.mockReset();
  });

  it("offers Report on a saved agent answer, without a block", async () => {
    moderation.report.mockResolvedValue({ id: "r-1", blocked_author: false });
    item({ conversationId: "c-1" });
    await openActions();
    await userEvent.click(screen.getByRole("menuitem", { name: "Report" }));
    expect(screen.getByRole("heading", { name: "Report this answer" })).toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).toBeNull();
    const send = screen.getByRole("button", { name: "Send report" });
    expect(send).toBeDisabled();
    await choose("Spam");
    await userEvent.click(send);
    expect(moderation.report).toHaveBeenCalledWith({
      reason: "spam",
      note: null,
      block_author: false,
    });
    expect(screen.queryByRole("heading", { name: "Report this answer" })).toBeNull();
  });

  it("reports a teammate's message and blocks its author when asked", async () => {
    moderation.report.mockResolvedValue({ id: "r-1", blocked_author: true });
    item({ role: "user", content: "rude words", sender: anna, conversationId: "c-1" });
    await openActions();
    await userEvent.click(screen.getByRole("menuitem", { name: "Report" }));
    await choose("Harassment");
    await userEvent.type(screen.getByRole("textbox", { name: /Details/ }), "  again  ");
    await userEvent.click(screen.getByRole("checkbox", { name: "Block Anna" }));
    await userEvent.click(screen.getByRole("button", { name: "Send report" }));
    expect(moderation.report).toHaveBeenCalledWith({
      reason: "harassment",
      note: "again",
      block_author: true,
    });
  });

  it("keeps the dialog open when the report is refused", async () => {
    moderation.report.mockRejectedValue(new Error("offline"));
    item({ conversationId: "c-1" });
    await openActions();
    await userEvent.click(screen.getByRole("menuitem", { name: "Report" }));
    await choose("Offensive");
    await userEvent.click(screen.getByRole("button", { name: "Send report" }));
    expect(screen.getByRole("heading", { name: "Report this answer" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("heading", { name: "Report this answer" })).toBeNull();
  });

  it("offers no Report on the reader's own turn or an unsaved one", async () => {
    const { unmount } = item({ role: "user", content: "mine", conversationId: "c-1" });
    expect(await actionNames()).not.toContain("Report");
    unmount();
    item({ conversationId: "c-1", isTemporaryId: true });
    expect(await actionNames()).not.toContain("Report");
  });

  it("folds a blocked teammate's message until the reader shows it", async () => {
    moderation.blocked = new Set(["u-2"]);
    item({ role: "user", content: "rude words", sender: anna, conversationId: "c-1" });
    expect(screen.queryByText("rude words")).toBeNull();
    expect(screen.getByText("A message from a member you blocked.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show" }));
    expect(screen.getByText("rude words")).toBeInTheDocument();
  });
});

describe("a message in a room (#3902)", () => {
  const anna = { user_id: "u-anna", name: "Anna", has_avatar: false, avatar_color: null };
  const at = message().timestamp.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

  function roomItem(
    overrides: Partial<ChatMessage>,
    props: { agent?: Agent } = {},
    present: ReadonlySet<string> = new Set(),
  ) {
    return render(
      <RoomThreadsContext value={{ open: vi.fn(), replies: () => [], present }}>
        <MessageItem message={message(overrides)} {...props} />
      </RoomThreadsContext>,
    );
  }

  it.each([
    { reader: "reader", moderator: false, everyone: false },
    { reader: "u-anna", moderator: false, everyone: true },
    { reader: "owner", moderator: true, everyone: true },
  ])(
    "restricts withdrawal to the writer and moderators ($reader)",
    async ({ reader, moderator, everyone }) => {
      // An answer in two parts goes whole, whichever part was pressed.
      const remove = vi
        .spyOn(apiClient, "delete")
        .mockResolvedValue({ message_ids: ["m-1", "m-2"] });
      const forgetQuotes = vi.fn();
      try {
        const row = message({ role: "user", content: "Quarterly summary", sender: anna });
        useChatStore.setState({ messages: [row, message({ id: "m-2", content: "Its end" })] });
        render(
          <RoomThreadsContext
            value={{
              roomId: "room-1",
              myId: reader,
              canModerate: moderator,
              forgetQuotes,
              open: vi.fn(),
              replies: () => [],
            }}
          >
            <MessageItem message={row} />
          </RoomThreadsContext>,
        );
        const choices = await actionNames();
        expect(choices).toContain("Delete for me");
        expect(choices.includes("Delete for everyone")).toBe(everyone);
        await userEvent.click(
          screen.getByRole("menuitem", {
            name: everyone ? "Delete for everyone" : "Delete for me",
          }),
        );
        if (everyone) {
          expect(remove).not.toHaveBeenCalled();
          await userEvent.click(await screen.findByRole("button", { name: "Delete for everyone" }));
        }
        expect(remove).toHaveBeenCalledWith(
          "/rooms/room-1/messages/m-1?everyone=" + String(everyone),
        );
        expect(useChatStore.getState().messages[0]).toMatchObject({
          roomRemoved: true,
          content: "",
        });
        expect(useChatStore.getState().messages[1]).toMatchObject({ roomRemoved: true });
        expect(forgetQuotes).toHaveBeenCalled();
      } finally {
        remove.mockRestore();
      }
    },
  );

  it("sets everybody's words flat on the left, under their name and the time", () => {
    useAuthStore.setState({
      user: { id: "u-1", email: "ada@example.com", full_name: "Ada Admin" } as never,
    });
    const own = roomItem({ role: "user", content: "Shipping Friday?" });
    expect(screen.getByText("Ada Admin")).toBeVisible();
    expect(screen.queryByText("You")).toBeNull();
    expect(screen.getByText(at)).toBeVisible();
    expect(own.container.querySelector(".chat-bubble")).toBeNull();
    expect(own.container.querySelector("[data-message-id]")).not.toHaveClass("items-end");
    own.unmount();

    const theirs = roomItem({ role: "user", content: "Friday works.", sender: anna });
    expect(screen.getByText("Anna")).toBeVisible();
    expect(screen.getByText("Friday works.")).toBeVisible();
    expect(theirs.container.querySelector(".chat-bubble")).toBeNull();
    expect(theirs.container.querySelector("[data-message-id]")).not.toHaveClass("items-end");
  });

  const post = (id: string, minute = 0, overrides: Partial<ChatMessage> = {}) =>
    message({
      id,
      sender: anna,
      conversationId: "room-1",
      role: "user",
      content: id,
      timestamp: new Date(2026, 6, 31, 12, minute),
      ...overrides,
    });

  function roomList(messages: ChatMessage[], threads: RoomThreads = { replies: () => [] }) {
    return (
      <RoomThreadsContext value={threads}>
        <MessageList messages={messages} />
      </RoomThreadsContext>
    );
  }

  it("shares the heading across quick posts, keeping each time and reply target", async () => {
    const open = vi.fn();
    const messages = [post("first"), post("second", 5), post("third", 9)];
    const { container, rerender } = render(roomList(messages, { open, replies: () => [] }));
    expect(container.querySelectorAll("[data-room-face]")).toHaveLength(1);
    expect(container.querySelectorAll("[data-message-author]")).toHaveLength(1);
    expect(container.querySelectorAll("[data-message-toolbar]")).toHaveLength(3);
    const second = container.querySelector<HTMLElement>('[data-message-id="second"]')!;
    expect(second.querySelector("time")).toHaveAttribute(
      "datetime",
      messages[1]!.timestamp.toISOString(),
    );
    expect(within(second).getByText("Anna")).toHaveClass("sr-only");
    await userEvent.click(within(second).getByRole("button", { name: "Reply" }));
    expect(open).toHaveBeenCalledWith("second");
    rerender(roomList(messages.slice(1)));
    expect(second.querySelector("[data-room-face]")).toBeInTheDocument();
    rerender(<MessageList messages={messages} />);
    expect(container.querySelectorAll("[data-message-author]")).toHaveLength(3);
  });

  it("opens a quick post's actions from its time on a phone", async () => {
    const { container } = render(
      roomList([post("first"), post("second", 5)], { open: vi.fn(), replies: () => [] }),
    );
    const second = container.querySelector<HTMLElement>('[data-message-id="second"]')!;
    const opener = second.querySelector("time")!.parentElement!.querySelector("button")!;

    await userEvent.click(opener);

    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });

  it("starts a fresh heading after a change of identity, gaps, midnight and withdrawals", () => {
    const messages = [
      post("first"),
      post("another", 1, { sender: { ...anna, user_id: "other-anna" } }),
      post("back", 2),
      post("later", 8),
      post("earlier", 7),
      post("unknown", 8, { sender: undefined }),
      post("still unknown", 9, { sender: undefined }),
      post("former", 10, { senderGone: true, sender: undefined }),
      post("before withdrawal", 11),
      post("withdrawn", 12, { roomRemoved: true }),
      post("after withdrawal", 13),
      post("agent", 14, { role: "assistant", sender: undefined }),
      post("after agent", 15),
      post("evening", 719),
      post("midnight", 720),
    ];
    const { container } = render(roomList(messages));
    expect(container.querySelectorAll("[data-room-follow-up]")).toHaveLength(0);
    expect(container.querySelectorAll("[data-message-author]")).toHaveLength(messages.length - 1);
  });

  it("restarts after a thread link and groups replies only within their thread", () => {
    const replyTo = { messageId: "root", role: "user" as const, excerpt: "Plans?" };
    const replies = [post("reply1", 1, { replyTo }), post("reply2", 2, { replyTo })];
    const { container, rerender } = render(
      roomList([post("root"), post("next", 3)], {
        open: vi.fn(),
        replies: (id) => (id === "root" ? replies : []),
      }),
    );
    expect(container.querySelectorAll("[data-message-author]")).toHaveLength(2);
    rerender(
      roomList([...replies, post("different", 3, { replyTo: { ...replyTo, messageId: "next" } })]),
    );
    expect(container.querySelectorAll("[data-room-follow-up]")).toHaveLength(1);
    expect(container.querySelector("[data-room-follow-up]")).toHaveAttribute(
      "data-message-id",
      "reply2",
    );
  });

  it("identifies a single revealed post when the previous one stays blocked", async () => {
    moderation.blocked = new Set([anna.user_id]);
    try {
      const { container } = render(roomList([post("first"), post("second", 1)]));
      await userEvent.click(screen.getAllByRole("button", { name: "Show" })[1]!);
      expect(container.querySelector("[data-message-author]")).toHaveTextContent("Anna");
      expect(screen.queryByText("first")).toBeNull();
    } finally {
      moderation.blocked = new Set();
    }
  });

  it("keeps actions on a file sent on its own under a shared heading", async () => {
    const open = vi.fn();
    const { container } = render(
      roomList([post("first"), post("file", 1, { content: "", files: [file()] })], {
        open,
        replies: () => [],
      }),
    );
    const row = container.querySelector<HTMLElement>("[data-room-follow-up]")!;
    await userEvent.click(within(row).getByRole("button", { name: "Reply" }));
    expect(open).toHaveBeenCalledWith("file");
  });

  it("sets a room message's words right under its name, the face beside both", () => {
    const { container } = roomItem({ role: "user", content: "Friday works.", sender: anna });
    // The face holds no line of its own: the name line is as tall as the name.
    const name = screen.getByText("Anna").parentElement!;
    expect(name).toHaveClass("pl-11");
    expect(name.querySelector("[data-room-face]")).toHaveClass("absolute");
    expect(container.querySelector("[data-message-id]")).toHaveClass("gap-0.5");
  });

  it.each([false, true])("renders the saved room passage (nested: %s)", (nested) => {
    const passage = {
      messageId: "source",
      role: "assistant" as const,
      excerpt: "The saved passage",
      passage: true,
    };
    roomItem({
      role: "user",
      content: "Can you explain?",
      replyTo: nested
        ? { messageId: "root", role: "user", excerpt: "Thread root", quoted: passage }
        : passage,
    });

    expect(screen.getByText("The saved passage")).toBeVisible();
    expect(screen.queryByText("Thread root")).toBeNull();
  });

  it("draws what its run waits on inside the answer, above the question whether it helped", () => {
    const approval = vi.fn((runId: string) => <p>waits on {runId}</p>);
    render(
      <RoomThreadsContext value={{ replies: () => [], approval }}>
        <MessageItem message={message({ runId: "run-1" })} latest />
      </RoomThreadsContext>,
    );

    const waits = screen.getByText("waits on run-1");
    const asked = screen.getByText("Was this helpful?");
    expect(waits.compareDocumentPosition(asked) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    // In the answer's own column, so the gap under the words is the answer's.
    expect(waits.closest("[data-message-id]")).not.toBeNull();
    expect(approval).toHaveBeenCalledWith("run-1");
  });

  it.each([
    ["a segment the turn goes on after", { runId: "run-1" }, false],
    ["an answer no run wrote", {}, true],
    ["a person's message", { role: "user" as const, runId: "run-1" }, true],
  ])("asks nothing about %s", (_case, overrides, ends) => {
    const approval = vi.fn(() => <p>waits</p>);
    render(
      <RoomThreadsContext value={{ replies: () => [], approval }}>
        <MessageItem message={message(overrides)} endsTurn={ends} />
      </RoomThreadsContext>,
    );

    expect(approval).not.toHaveBeenCalled();
  });

  it("marks an agent's answer as an agent's, beside its name", () => {
    roomItem({}, { agent: { id: "a-1", slug: "support", name: "Support" } as Agent });
    expect(screen.getByText("Support")).toBeVisible();
    expect(screen.getByText("agent")).toBeVisible();
    expect(screen.getByText(at)).toBeVisible();
  });

  it("marks the faces of the people who have the room open now", () => {
    useAuthStore.setState({ user: { id: "u-1", full_name: "Ada Admin" } as never });
    const here = new Set(["u-anna", "u-1"]);
    const theirs = roomItem({ role: "user", content: "Friday works.", sender: anna }, {}, here);
    expect(theirs.container.querySelectorAll("[data-here]")).toHaveLength(1);
    expect(theirs.container.querySelector("[data-presence-dot]")).toBeNull();
    theirs.unmount();

    const own = roomItem({ role: "user", content: "Shipping Friday?" }, {}, here);
    expect(own.container.querySelectorAll("[data-here]")).toHaveLength(1);
    own.unmount();

    const away = roomItem(
      { role: "user", content: "Back Monday.", sender: { ...anna, user_id: "u-ola", name: "Ola" } },
      {},
      here,
    );
    expect(away.container.querySelector("[data-here]")).toBeNull();
    away.unmount();

    // An agent is not somebody with the room open.
    roomItem({}, { agent: { id: "a-1", slug: "support", name: "Support" } as Agent }, here);
    expect(document.querySelector("[data-here]")).toBeNull();
  });

  it("keeps a chat's bubbles, sides and You outside a room", () => {
    const { container } = item({ role: "user", content: "Hello" });
    expect(container.querySelector(".chat-bubble")).not.toBeNull();
    expect(container.querySelector("[data-message-id]")).toHaveClass("items-end");
    expect(screen.queryByText("agent")).toBeNull();
  });

  it("greys the last words of somebody still speaking, and says it is them now", () => {
    const { container, unmount } = item({
      role: "user",
      content: "Write to them that",
      speaking: { unsettled: "the invoice is late" },
    });
    expect(screen.getByText("You, speaking now")).toBeVisible();
    expect(container.querySelector(".chat-bubble")).toHaveTextContent(
      "Write to them that the invoice is late",
    );
    expect(container.querySelector("[data-unsettled]")).toHaveTextContent("the invoice is late");
    unmount();

    const first = item({ role: "user", content: "", speaking: { unsettled: "Write" } });
    expect(first.container.querySelector(".chat-bubble")).toHaveTextContent("Write");
  });
});
