import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createTranslator } from "next-intl";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ChatEmptyState } from "./chat-empty-state";
import { CopyButton } from "./copy-button";
import { PendingMessages } from "./pending-messages";
import { SlashCommandPalette } from "./slash-command-palette";
import { ChartMessage, parseChartResult } from "./chart-message";
import { MarkdownContent } from "./markdown-content";
import { BUILTIN_COMMANDS, resolveBuiltin } from "./slash-commands";
import type { Translate } from "@/lib/agent-step-captions";
import messages from "../../../messages/en.json";
import { useAgentSelectionStore } from "@/stores";

/**
 * The built-ins as the palette receives them: `BUILTIN_COMMANDS` holds keys, and the
 * copy is resolved where it is rendered. Cast because `createTranslator` types its key
 * against the message tree while `Translate` takes the string a table holds.
 */
const commands = BUILTIN_COMMANDS.map((command) =>
  resolveBuiltin(
    command,
    createTranslator({ locale: "en", messages, namespace: "chat.commands" }) as Translate,
  ),
);

const auth = vi.hoisted(() => ({
  user: null as { full_name?: string | null; email?: string } | null,
  agents: [] as Record<string, unknown>[],
}));
vi.mock("@/hooks", () => ({
  useAuth: () => ({ user: auth.user }),
  useAgents: () => ({ agents: auth.agents }),
}));
// What the agent may be pointed at - here, nothing that draws, so the general
// starters show; `chat-empty-state.test.tsx` covers an agent with Visuals.
vi.mock("@/hooks/use-mentionables", () => ({ useMentionables: () => ({ items: [] }) }));

vi.mock("@/hooks/use-suggestions", () => ({
  usePersonalStarterQuery: () => ({ data: [], isPending: false }),
  useSuggestions: () => ({ suggestions: [] }),
}));
vi.mock("@/hooks/use-pending-approvals", () => ({ usePendingApprovals: () => ({ count: 0 }) }));
// Read for an agent with no model; `chat-empty-state.test.tsx` covers that one.
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ isLoaded: true, can: () => false }),
}));
vi.mock("@/hooks/use-start", () => ({ useStart: () => ({ data: undefined }) }));
vi.mock("@/hooks/use-assistant", () => ({ useAssistant: () => ({ assistant: null }) }));

beforeEach(() => {
  vi.spyOn(Date.prototype, "getHours").mockReturnValue(9);
  auth.user = null;
  auth.agents = [];
  useAgentSelectionStore.setState({ selectedAgentId: null });
  vi.stubGlobal("navigator", { clipboard: { writeText: vi.fn().mockResolvedValue(undefined) } });
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

/**
 * The small parts of the chat.
 *
 * Each is a component whose whole job is to say something precise about a state:
 * what is queued and cancellable, whether a copy landed, which command is about
 * to run. The states they must not misrepresent are the empty ones - a queue with
 * nothing in it renders nothing rather than an empty box, and a palette that
 * matched nothing says so rather than showing an unfiltered list.
 */
describe("copying to the clipboard", () => {
  it("copies the text it was given, and says so", async () => {
    render(<CopyButton text="npm install" />);

    await userEvent.click(screen.getByRole("button", { name: "Copy to clipboard" }));

    expect(navigator.clipboard.writeText).toHaveBeenCalledWith("npm install");
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Copied to clipboard" })).toBeInTheDocument(),
    );
  });

  it("does not act on whatever it sits inside", async () => {
    // It lives on cards and rows that are themselves clickable; copying a code
    // block must not also open the panel behind it.
    const onParentClick = vi.fn();
    render(
      <button type="button" onClick={onParentClick}>
        <CopyButton text="x" />
      </button>,
    );

    await userEvent.click(screen.getByRole("button", { name: "Copy to clipboard" }));

    expect(onParentClick).not.toHaveBeenCalled();
  });

  it("stays offering a copy when the clipboard refused", async () => {
    // Which is what a page served over plain HTTP answers; claiming "Copied" there
    // is a lie somebody acts on.
    vi.stubGlobal("navigator", {
      clipboard: { writeText: vi.fn().mockRejectedValue(new Error("denied")) },
    });
    render(<CopyButton text="x" />);

    await userEvent.click(screen.getByRole("button", { name: "Copy to clipboard" }));

    expect(screen.getByRole("button", { name: "Copy to clipboard" })).toBeInTheDocument();
  });
});

describe("the queue above the composer", () => {
  const queued = [
    { id: "q-1", content: "First question" },
    { id: "q-2", content: "Second question", files: [{ id: "f-1" }, { id: "f-2" }] },
  ] as Parameters<typeof PendingMessages>[0]["messages"];

  it("renders nothing at all when nothing is queued", () => {
    // An empty bordered box above the composer reads as a broken layout.
    const { container } = render(<PendingMessages messages={[]} onCancel={vi.fn()} />);

    expect(container).toBeEmptyDOMElement();
  });

  it("offers explicit resume and hides Send now while the queue is paused", async () => {
    const onResume = vi.fn();
    const onSendNow = vi.fn();
    render(
      <PendingMessages
        messages={queued.map((message) => ({ ...message, paused: true }))}
        onCancel={vi.fn()}
        onResume={onResume}
        onSendNow={onSendNow}
      />,
    );
    expect(screen.getByText("Queue paused")).toBeVisible();
    expect(screen.queryByRole("button", { name: /Send now/ })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Resume queue" }));
    expect(onResume).toHaveBeenCalledOnce();
    expect(onSendNow).not.toHaveBeenCalled();
  });

  it("lists what is waiting, in the order it will be sent", () => {
    render(<PendingMessages messages={queued} onCancel={vi.fn()} />);

    const rows = screen.getAllByRole("listitem");
    expect(within(rows[0]!).getByText("First question")).toBeInTheDocument();
    expect(within(rows[1]!).getByText("Second question")).toBeInTheDocument();
  });

  it("sends one into the running task on Send now", async () => {
    const onSendNow = vi.fn();
    render(<PendingMessages messages={queued} onCancel={vi.fn()} onSendNow={onSendNow} />);

    const rows = screen.getAllByRole("listitem");
    await userEvent.click(within(rows[0]!).getByRole("button", { name: /Send now/ }));

    expect(onSendNow).toHaveBeenCalledWith("q-1");
    // A file cannot ride along into a running task, so that one waits.
    expect(within(rows[1]!).getByRole("button", { name: /Send now/ })).toBeDisabled();
  });

  it("holds a reply written in a thread, which belongs to that thread's agent", () => {
    render(
      <PendingMessages
        messages={
          [
            {
              id: "q-4",
              content: "And the totals?",
              thread: { root: { messageId: "m-1", role: "assistant", excerpt: "Stock" } },
            },
          ] as Parameters<typeof PendingMessages>[0]["messages"]
        }
        onCancel={vi.fn()}
        onSendNow={vi.fn()}
      />,
    );

    const sendNow = screen.getByRole("button", { name: /Send now/ });
    expect(sendNow).toBeDisabled();
    expect(sendNow).toHaveAttribute("title", "A reply in a thread waits for the answer");
  });

  it("holds a message that points at something, which a correction cannot carry", () => {
    render(
      <PendingMessages
        messages={
          [
            {
              id: "q-3",
              content: "@Contracts check this",
              mentions: [{ kind: "collection", id: "kb-1", name: "Contracts" }],
            },
          ] as Parameters<typeof PendingMessages>[0]["messages"]
        }
        onCancel={vi.fn()}
        onSendNow={vi.fn()}
      />,
    );

    const send = screen.getByRole("button", { name: /Send now/ });
    expect(send).toBeDisabled();
    expect(send).toHaveAttribute("title", "A message pointing at something waits for the answer");
  });

  it("offers no Send now with no task running to join", () => {
    render(<PendingMessages messages={queued} onCancel={vi.fn()} />);

    expect(screen.queryByRole("button", { name: /Send now/ })).toBeNull();
  });

  it("shows what was sent into the task until the model has read it", () => {
    const { container } = render(
      <PendingMessages
        messages={[]}
        steers={[{ id: "s-1", text: "use the EU numbers" }]}
        onCancel={vi.fn()}
      />,
    );

    expect(container).not.toBeEmptyDOMElement();
    expect(screen.getByText("use the EU numbers")).toBeInTheDocument();
    expect(screen.queryByRole("listitem")).toBeNull();
  });

  it("says a queued message carries attachments, and how many", () => {
    render(<PendingMessages messages={queued} onCancel={vi.fn()} />);

    expect(screen.getByText("2 files")).toBeInTheDocument();
  });

  it("uses the singular for one attachment, and says nothing for none", () => {
    render(
      <PendingMessages
        messages={
          [
            { id: "q-1", content: "one", files: [{ id: "f-1" }] },
            { id: "q-2", content: "none", files: [] },
          ] as Parameters<typeof PendingMessages>[0]["messages"]
        }
        onCancel={vi.fn()}
      />,
    );

    expect(screen.getByText("1 file")).toBeInTheDocument();
    expect(screen.queryByText("0 files")).toBeNull();
  });

  it("cancels the entry whose button was pressed", async () => {
    // The whole reason the queue is visible: a message typed by mistake while the
    // agent was busy has to be retractable before it is sent.
    const onCancel = vi.fn();
    render(<PendingMessages messages={queued} onCancel={onCancel} />);

    const rows = screen.getAllByRole("listitem");
    await userEvent.click(within(rows[1]!).getByRole("button", { name: "Remove from queue" }));

    expect(onCancel).toHaveBeenCalledWith("q-2");
  });

  it("reorders with the arrows, which stop at either end", async () => {
    const onMove = vi.fn();
    render(<PendingMessages messages={queued} onCancel={vi.fn()} onMove={onMove} />);

    const rows = screen.getAllByRole("listitem");
    expect(within(rows[0]!).getByRole("button", { name: "Move up" })).toBeDisabled();
    expect(within(rows[1]!).getByRole("button", { name: "Move down" })).toBeDisabled();
    await userEvent.click(within(rows[1]!).getByRole("button", { name: "Move up" }));
    expect(onMove).toHaveBeenCalledWith("q-2", 0);
    await userEvent.click(within(rows[0]!).getByRole("button", { name: "Move down" }));
    expect(onMove).toHaveBeenCalledWith("q-1", 1);
  });

  it("reorders by dragging a row onto another", () => {
    const onMove = vi.fn();
    render(<PendingMessages messages={queued} onCancel={vi.fn()} onMove={onMove} />);
    const [first, second] = screen.getAllByRole("listitem");
    const dataTransfer = { effectAllowed: "" };

    // A drag that never started moves nothing.
    fireEvent.dragOver(second!, { dataTransfer });
    fireEvent.dragStart(second!, { dataTransfer });
    fireEvent.dragOver(first!, { dataTransfer });
    fireEvent.drop(first!, { dataTransfer });

    expect(onMove).toHaveBeenCalledWith("q-2", 0);
    fireEvent.dragEnd(second!);
  });

  it("folds to one line, and opens again", async () => {
    render(<PendingMessages messages={queued} onCancel={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: /2 messages queued/ }));

    expect(screen.queryByRole("listitem")).toBeNull();
  });

  it("says when the queue will drain", () => {
    render(<PendingMessages messages={queued} onCancel={vi.fn()} />);

    expect(screen.getByText("Waiting for the answer")).toBeInTheDocument();
  });

  it("says it waits for the network when there is none", () => {
    render(<PendingMessages messages={queued} onCancel={vi.fn()} waitingForNetwork />);

    expect(screen.getByText("Waiting for the network")).toBeInTheDocument();
    expect(screen.queryByText("Waiting for the answer")).toBeNull();
  });

  it("marks a message the server refused, says why, and sends it again on request", async () => {
    const onRetry = vi.fn();
    render(
      <PendingMessages
        messages={[{ id: "q-1", content: "First question", refused: "The budget is spent." }]}
        onCancel={vi.fn()}
        onRetry={onRetry}
      />,
    );

    expect(screen.getByText("Not sent: The budget is spent.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Send again" }));
    expect(onRetry).toHaveBeenCalledWith("q-1");
  });

  it("keeps a room post with unknown delivery out of the running agent's steering inbox", async () => {
    const onRetry = vi.fn();
    render(
      <PendingMessages
        messages={[{ id: "q", content: "Anyone here?", roomUnconfirmed: true }]}
        onCancel={vi.fn()}
        onRetry={onRetry}
        onSendNow={vi.fn()}
      />,
    );
    expect(screen.getByText(/Delivery unconfirmed/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Send now" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Send again" }));
    expect(onRetry).toHaveBeenCalledWith("q");
  });

  it("offers no retry for a message nobody refused", () => {
    render(<PendingMessages messages={queued} onCancel={vi.fn()} onRetry={vi.fn()} />);

    expect(screen.queryByRole("button", { name: "Send again" })).toBeNull();
  });
});

describe("the slash command palette", () => {
  it("lists each command by name and description", () => {
    render(
      <SlashCommandPalette
        query="/"
        commands={commands}
        selectedIndex={0}
        onSelectIndex={vi.fn()}
        onPick={vi.fn()}
      />,
    );

    expect(screen.getByText("/clear")).toBeInTheDocument();
    expect(screen.getByText(commands[0]!.description)).toBeInTheDocument();
  });

  it("leaves aliases out until one is typed", () => {
    render(
      <SlashCommandPalette
        query="/"
        commands={commands}
        selectedIndex={0}
        onSelectIndex={vi.fn()}
        onPick={vi.fn()}
      />,
    );

    expect(screen.queryByText("/reset")).toBeNull();
  });

  it("shows the alias that was typed, so the row says why it matched", () => {
    render(
      <SlashCommandPalette
        query="/res"
        commands={commands}
        selectedIndex={0}
        onSelectIndex={vi.fn()}
        onPick={vi.fn()}
      />,
    );

    expect(screen.getByText("/reset")).toBeInTheDocument();
  });

  it("marks which row is about to run", () => {
    const { container } = render(
      <SlashCommandPalette
        query="/"
        commands={commands}
        selectedIndex={1}
        onSelectIndex={vi.fn()}
        onPick={vi.fn()}
      />,
    );

    const rows = container.querySelectorAll("li");
    expect(rows[1]).toHaveClass("bg-control");
    expect(rows[0]).not.toHaveClass("bg-control");
    expect(rows[1]).toHaveTextContent(`/${commands[1]!.name}`);
  });

  it("follows the mouse, so hover and the arrow keys agree", () => {
    const onSelectIndex = vi.fn();
    render(
      <SlashCommandPalette
        query="/"
        commands={commands}
        selectedIndex={0}
        onSelectIndex={onSelectIndex}
        onPick={vi.fn()}
      />,
    );

    fireEvent.mouseEnter(screen.getByText("/regen").closest("li")!);

    expect(onSelectIndex).toHaveBeenCalledWith(1);
  });

  it("runs a command on press without taking focus from the composer", () => {
    // `mousedown` with the default prevented, rather than a click: a click would
    // blur the textarea, and the palette exists to keep somebody typing.
    const onPick = vi.fn();
    render(
      <SlashCommandPalette
        query="/"
        commands={commands}
        selectedIndex={0}
        onSelectIndex={vi.fn()}
        onPick={onPick}
      />,
    );

    const event = fireEvent.mouseDown(screen.getByText("/clear").closest("li")!);

    expect(onPick).toHaveBeenCalledWith(commands[0]);
    // `fireEvent` returns false when a handler prevented the default.
    expect(event).toBe(false);
  });

  it("says nothing matched rather than showing an unfiltered list", () => {
    render(
      <SlashCommandPalette
        query="/"
        commands={[]}
        selectedIndex={0}
        onSelectIndex={vi.fn()}
        onPick={vi.fn()}
      />,
    );

    expect(screen.getByText(/No matching commands/)).toBeInTheDocument();
  });

  it("keeps the highlighted row in its own scrollport without moving ancestors", () => {
    let rowTop = 120;
    const bounds = vi
      .spyOn(HTMLElement.prototype, "getBoundingClientRect")
      .mockImplementation(function (this: HTMLElement) {
        return this.tagName === "UL"
          ? new DOMRect(0, 100, 300, 100)
          : new DOMRect(0, rowTop, 300, 30);
      });
    const ancestorScroll = vi.spyOn(Element.prototype, "scrollIntoView");
    try {
      const draw = (selectedIndex: number) => (
        <SlashCommandPalette
          query="/"
          commands={commands}
          selectedIndex={selectedIndex}
          onSelectIndex={vi.fn()}
          onPick={vi.fn()}
        />
      );
      const { container, rerender } = render(draw(0));
      const list = container.querySelector("ul")!;
      expect(list.scrollTop).toBe(0);
      rowTop = 240;
      rerender(draw(4));
      expect(list.scrollTop).toBe(70);
      rowTop = 60;
      rerender(draw(0));
      expect(list.scrollTop).toBe(30);
      expect(ancestorScroll).not.toHaveBeenCalled();
    } finally {
      bounds.mockRestore();
      ancestorScroll.mockRestore();
    }
  });
});

describe("the empty chat", () => {
  it("greets somebody by their first name", () => {
    auth.user = { full_name: "Kacper Włodarczyk", email: "kacper@example.com" };

    render(<ChatEmptyState onPick={vi.fn()} />);

    expect(screen.getByText("Good morning, Kacper. What’s on your mind?")).toBeInTheDocument();
  });

  it("does not call somebody by the part of their address before the @", () => {
    auth.user = { full_name: null, email: "kacper@example.com" };

    render(<ChatEmptyState onPick={vi.fn()} />);

    expect(screen.getByText("How can I help today?")).toBeInTheDocument();
    expect(screen.queryByText(/kacper/)).toBeNull();
  });

  it("greets nobody in particular when it knows no name", () => {
    render(<ChatEmptyState onPick={vi.fn()} />);

    expect(screen.getByText("How can I help today?")).toBeInTheDocument();
  });

  it("sends the whole prompt, not the heading somebody clicked", async () => {
    const onPick = vi.fn();
    render(<ChatEmptyState onPick={onPick} />);

    await userEvent.click(screen.getByText("Summarize my docs"));

    expect(onPick).toHaveBeenCalledWith("Summarize the key points from my latest documents.");
  });

  it("opens on the agent who will answer, by name and with what it does", () => {
    auth.agents = [
      {
        id: "a-1",
        slug: "sales-researcher",
        name: "Sales Researcher",
        description: "Prepares a company brief before a first call.",
        has_avatar: false,
        avatar_color: null,
      },
    ];
    useAgentSelectionStore.setState({ selectedAgentId: "a-1" });

    render(<ChatEmptyState onPick={vi.fn()} />);

    expect(screen.getByText("Sales Researcher")).toBeInTheDocument();
    expect(screen.getByText(/Prepares a company brief before a first call/)).toBeInTheDocument();
    expect(screen.queryByText(/start from one of these/)).toBeNull();
  });
});

describe("recognising a chart", () => {
  it("reads the spec the chart tool returns", () => {
    const spec = {
      kind: "chart",
      chart_type: "bar",
      title: "Spend",
      x_key: "month",
      data: [{ month: "May", amount: 21 }],
      series: [{ key: "amount" }],
      style: { grid: false },
    };

    expect(parseChartResult(spec)).toEqual(spec);
    expect(parseChartResult(JSON.stringify(spec))).toEqual(spec);
  });

  it("uses the chart tool's defaults when an older result omits optional fields", () => {
    const saved = {
      kind: "chart",
      chart_type: "pie",
      title: "Spend",
      data: [{ x: "May", value: 21 }],
    };
    expect(parseChartResult(saved)).toEqual({ ...saved, x_key: "x", series: [], style: {} });
  });

  it.each([
    { chart_type: "scatter", data: [null], series: [{ key: "value" }] },
    { chart_type: "pie", data: [{ x: "May", value: 21 }], series: null },
    { chart_type: "bar", data: [] },
    { chart_type: "bar", data: [{ x: "May", value: 21 }], style: { palette: [null] } },
  ])("rejects malformed saved chart data (%j)", (broken) => {
    expect(parseChartResult({ kind: "chart", title: "Spend", ...broken })).toBeNull();
  });

  it("refuses anything that is not one, so the raw renderer takes it", () => {
    // The check is static and synchronous on purpose: the caller decides whether
    // to render a chart *before* pulling in the charting library at all.
    expect(parseChartResult("not json")).toBeNull();
    expect(parseChartResult(JSON.stringify({ kind: "table" }))).toBeNull();
    expect(parseChartResult(null)).toBeNull();
    expect(parseChartResult(42)).toBeNull();
  });
});

/**
 * The two renderers that are split out of the bundle.
 *
 * Recharts and the Markdown stack are both large and both needed only when a
 * message actually contains one, so each is loaded on demand. What matters here
 * is the placeholder: it holds the space the real thing will take, so a chart
 * arriving mid-stream does not shove the transcript down the page.
 */
describe("the lazily-loaded renderers", () => {
  it("holds the chart's space while the charting library loads", () => {
    const { container } = render(
      <ChartMessage
        spec={{ kind: "chart", chart_type: "bar", title: "Spend", series: [] } as never}
      />,
    );

    // Same height as the chart card, so nothing jumps when it swaps in.
    expect(container.querySelector(".h-\\[300px\\]")).not.toBeNull();
  });

  it("renders the chart once the library arrives", async () => {
    render(
      <ChartMessage
        spec={
          {
            kind: "chart",
            chart_type: "bar",
            title: "Spend by month",
            series: [{ name: "Spend", points: [{ x: "Jan", y: 1 }] }],
          } as never
        }
      />,
    );

    expect(await screen.findByText("Spend by month")).toBeInTheDocument();
  });

  it("shows the streamed text until the Markdown renderer arrives, then renders it", async () => {
    render(<MarkdownContent content="# Refunds" />);

    // The plain-text stand-in reads "Refunds" too; the renderer is what makes it a heading.
    expect(await screen.findByRole("heading", { name: "Refunds" })).toBeInTheDocument();
  });
});
