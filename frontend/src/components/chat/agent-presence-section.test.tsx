import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AgentPresenceSection } from "./agent-presence-section";
import type { AgentPresence, PresenceRun } from "@/lib/agent-presence-api";

const listed = vi.fn<() => AgentPresence[]>(() => []);
const refetch = vi.fn();
const mutate = vi.fn();
const push = vi.fn();

vi.mock("@/hooks/use-agent-presence", () => ({
  useAgentPresence: () => ({ data: { items: listed(), total: listed().length }, refetch }),
  useSetAgentPin: () => ({ mutate, isPending: false }),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

const STARTED = new Date(Date.now() - 65_000).toISOString();

function run(overrides: Partial<PresenceRun> = {}): PresenceRun {
  return {
    run_id: "r1",
    state: "thinking",
    waiting_for: null,
    step: null,
    step_started_at: null,
    started_at: STARTED,
    ended_at: null,
    place: "chat",
    place_label: "Weekly report",
    conversation_id: "c1",
    trigger_id: null,
    for_agent_id: null,
    ...overrides,
  };
}

function agent(id: string, name: string, runs: PresenceRun[], pinned = false): AgentPresence {
  return {
    agent_id: id,
    name,
    slug: name.toLowerCase(),
    has_avatar: false,
    avatar_color: null,
    pinned,
    state: runs[0]?.state ?? "idle",
    runs,
  };
}

function renderSection() {
  const onOpenConversation = vi.fn();
  const onStartWith = vi.fn();
  render(
    <AgentPresenceSection
      currentConversationId={null}
      onOpenConversation={onOpenConversation}
      onStartWith={onStartWith}
    />,
  );
  return { onOpenConversation, onStartWith };
}

function row(name: string): HTMLElement {
  return screen.getByText(name).closest("button") as HTMLElement;
}

describe("AgentPresenceSection", () => {
  beforeEach(() => {
    listed.mockReset().mockReturnValue([]);
    mutate.mockReset();
    push.mockReset();
  });

  it("draws nothing for a person without agents to show", () => {
    const { container } = render(
      <AgentPresenceSection
        currentConversationId={null}
        onOpenConversation={vi.fn()}
        onStartWith={vi.fn()}
      />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("says what each agent does for the reader, ring and words", () => {
    listed.mockReturnValue([
      agent("a1", "Legal", [run({ state: "waiting", waiting_for: "approval" })]),
      agent("a2", "Researcher", [
        run({
          run_id: "r2",
          state: "working",
          step: "search_knowledge",
          step_started_at: STARTED,
          place: "delegation",
          for_agent_id: "a3",
        }),
      ]),
      agent("a3", "AgenticOS", [run({ run_id: "r3" })]),
      agent("a4", "Writer", [], true),
      agent("a5", "Coordinator", [run({ run_id: "r5", state: "working", step: "task" })]),
    ]);

    renderSection();

    expect(row("Legal")).toHaveTextContent("Needs your approval");
    expect(row("Legal").querySelector("[data-presence]")).toHaveAttribute(
      "data-presence",
      "waiting",
    );
    // A delegation names who it works for, and how long the step has run.
    expect(row("Researcher")).toHaveTextContent("Search knowledge · For AgenticOS");
    expect(screen.getAllByText(/^1m( 5s)?/).length).toBeGreaterThan(0);
    expect(row("AgenticOS")).toHaveTextContent("Thinking");
    // A step the chat has words for reads as what the agent is doing, not the tool's name.
    expect(row("Coordinator")).toHaveTextContent("Handing work to a delegate");
    expect(row("Writer").querySelector("[data-presence]")).toHaveAttribute("data-presence", "idle");
  });

  it("opens the conversation, the run without one, or a new chat for an idle agent", async () => {
    const user = userEvent.setup();
    listed.mockReturnValue([
      agent("a1", "Legal", [run({ conversation_id: "c9" })]),
      agent("a2", "Briefing", [run({ run_id: "r7", place: "routine", conversation_id: null })]),
      agent("a3", "Writer", []),
    ]);
    const { onOpenConversation, onStartWith } = renderSection();

    await user.click(row("Legal"));
    await user.click(row("Briefing"));
    await user.click(row("Writer"));

    expect(onOpenConversation).toHaveBeenCalledWith("c9");
    expect(push).toHaveBeenCalledWith("/runs?run=r7");
    expect(onStartWith).toHaveBeenCalledWith("a3");
  });

  it("starts a new chat with a busy agent too, beside its running ones", async () => {
    const user = userEvent.setup();
    listed.mockReturnValue([agent("a1", "Legal", [run({ conversation_id: "c9" })])]);
    const { onOpenConversation, onStartWith } = renderSection();

    await user.click(screen.getByRole("button", { name: "New chat with Legal" }));

    expect(onStartWith).toHaveBeenCalledWith("a1");
    expect(onOpenConversation).not.toHaveBeenCalled();
  });

  it("opens each routine run in its own chat, whether new per run or shared", async () => {
    const user = userEvent.setup();
    listed.mockReturnValue([
      agent("a1", "Briefing", [
        run({
          run_id: "r1",
          place: "routine",
          place_label: "Morning briefing",
          conversation_id: "shared",
        }),
        run({
          run_id: "r2",
          place: "routine",
          place_label: "Weekly digest",
          conversation_id: "c-r2",
        }),
      ]),
    ]);
    const { onOpenConversation } = renderSection();

    await user.click(screen.getByRole("button", { name: "What Briefing is doing" }));
    await user.click(await screen.findByText("Weekly digest"));

    expect(onOpenConversation).toHaveBeenCalledWith("c-r2");
  });

  it("pins and unpins", async () => {
    const user = userEvent.setup();
    listed.mockReturnValue([agent("a1", "Legal", []), agent("a2", "Writer", [], true)]);
    renderSection();

    await user.click(screen.getByRole("button", { name: "Pin Legal" }));
    await user.click(screen.getByRole("button", { name: "Unpin Writer" }));

    expect(mutate.mock.calls.map(([args]) => args)).toEqual([
      { agentId: "a1", pinned: true },
      { agentId: "a2", pinned: false },
    ]);
  });

  it("lists every run an agent stands for, each opening its own place", async () => {
    const user = userEvent.setup();
    listed.mockReturnValue([
      agent("a1", "AgenticOS", [
        run({ state: "waiting", waiting_for: "answer", place_label: "Pricing" }),
        run({
          run_id: "r2",
          place: "routine",
          place_label: "Morning briefing",
          conversation_id: null,
        }),
      ]),
    ]);
    const { onOpenConversation } = renderSection();

    expect(row("AgenticOS")).toHaveTextContent("Has a question for you");
    await user.click(screen.getByRole("button", { name: "What AgenticOS is doing" }));
    const runs = await screen.findByText("AgenticOS's runs");
    const list = runs.parentElement as HTMLElement;
    expect(within(list).getByText("Pricing")).toBeInTheDocument();
    await user.click(within(list).getByText("Morning briefing"));

    expect(push).toHaveBeenCalledWith("/runs?run=r2");
    expect(onOpenConversation).not.toHaveBeenCalled();
  });
});
