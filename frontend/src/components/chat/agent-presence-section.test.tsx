import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AgentPresenceRail, AgentPresenceSection } from "./agent-presence-section";
import type { AgentPresence, PresenceRun } from "@/lib/agent-presence-api";
import { useChatBandsStore } from "@/stores";

const listed = vi.fn<() => AgentPresence[]>(() => []);
const refetch = vi.fn();
const mutate = vi.fn();
const push = vi.fn();

vi.mock("@/hooks/use-agent-presence", () => ({
  useAgentPresence: () => ({ data: { items: listed(), total: listed().length }, refetch }),
  useSetAgentPin: () => ({ mutate, isPending: false }),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("./presence-needs", () => ({
  PresenceNeeds: ({ run }: { run: PresenceRun }) => <span data-needs={run.run_id} />,
}));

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
    project_id: null,
    project_name: null,
    trigger_id: null,
    for_agent_id: null,
    approvals: [],
    questions: [],
    live_view: null,
    headline: null,
    ...overrides,
  };
}

function agent(
  id: string,
  name: string,
  runs: PresenceRun[],
  pinned = false,
  extra: Partial<AgentPresence> = {},
): AgentPresence {
  return {
    agent_id: id,
    name,
    slug: name.toLowerCase(),
    has_avatar: false,
    avatar_color: null,
    pinned,
    draft: false,
    last_conversation_id: null,
    description: null,
    last_active_at: null,
    state: runs[0]?.state ?? "idle",
    runs,
    ...extra,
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

/** Lists an agent's runs from the keyboard, as a submenu opens. */
async function openRuns(user: ReturnType<typeof userEvent.setup>, name: string) {
  row(name).focus();
  await user.keyboard("{ArrowRight}");
}

function row(name: string): HTMLElement {
  return screen.getByText(name).closest("button") as HTMLElement;
}

describe("AgentPresenceSection", () => {
  beforeEach(() => {
    useChatBandsStore.setState({ folded: [], opened: [] });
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

  it("says in the row what a run asks, and what came of an ended one", () => {
    listed.mockReturnValue([
      agent("a1", "Legal", [
        run({
          state: "waiting",
          waiting_for: "approval",
          approvals: [{ id: "ap1", tool_name: "send_email", may_decide: true }],
        }),
      ]),
      agent("a2", "Support", [
        run({
          run_id: "r2",
          state: "waiting",
          waiting_for: "answer",
          questions: [{ tool_call_id: "q1", questions: [{ question: "Which region?" }] }],
        }),
      ]),
      agent("a3", "Finance", [run({ run_id: "r3", state: "done", headline: "Q4 is 6% over" })]),
      agent("a4", "Ops", [run({ run_id: "r4", state: "stopped", headline: "Budget reached" })]),
      agent("a5", "Writer", [run({ run_id: "r5", state: "done" })]),
    ]);

    renderSection();

    expect(row("Legal")).toHaveTextContent("Approve: Send email");
    expect(row("Support")).toHaveTextContent("Which region?");
    expect(row("Finance")).toHaveTextContent("Q4 is 6% over");
    expect(row("Ops")).toHaveTextContent("Budget reached");
    expect(row("Writer")).toHaveTextContent("Answer ready");
  });

  it("says that somebody else has to decide where the reader may not", async () => {
    const user = userEvent.setup();
    listed.mockReturnValue([
      agent("a1", "Legal", [
        run({
          state: "waiting",
          waiting_for: "approval",
          approvals: [{ id: "ap1", tool_name: "send_email", may_decide: false }],
        }),
      ]),
    ]);
    renderSection();

    expect(row("Legal")).toHaveTextContent("Someone else has to approve");
    expect(row("Legal")).not.toHaveTextContent("Waiting for you");

    await openRuns(user, "Legal");

    const said = await screen.findAllByText("Someone else has to approve");
    expect(said.some((line) => line.closest("[data-presence-run]") !== null)).toBe(true);
    expect(screen.queryByText("Needs your approval")).toBeNull();
  });

  it("names the call that the reader may decide, not one parked before it", () => {
    listed.mockReturnValue([
      agent("a1", "Legal", [
        run({
          state: "waiting",
          waiting_for: "approval",
          approvals: [
            { id: "ap1", tool_name: "send_email", may_decide: false },
            { id: "ap2", tool_name: "web_search", may_decide: true },
          ],
        }),
      ]),
    ]);
    renderSection();

    expect(row("Legal")).toHaveTextContent("Approve: Web Search");
  });

  it("says only that a run waits in its runs list, where the ask is spelt out below", async () => {
    const user = userEvent.setup();
    listed.mockReturnValue([
      agent("a1", "Legal", [
        run({
          state: "waiting",
          waiting_for: "approval",
          approvals: [{ id: "ap1", tool_name: "send_email", may_decide: true }],
        }),
      ]),
    ]);
    renderSection();

    await openRuns(user, "Legal");

    const said = await screen.findAllByText("Needs your approval");
    expect(said.some((line) => line.closest("[data-presence-run]") !== null)).toBe(true);
  });

  it("opens a row's runs on the right arrow, with focus inside, and draws no arrow button", async () => {
    const user = userEvent.setup();
    listed.mockReturnValue([agent("a1", "Legal", [run()])]);
    renderSection();

    expect(screen.queryByRole("button", { name: /is doing/ })).toBeNull();
    expect(row("Legal")).toHaveAttribute("aria-expanded", "false");
    await openRuns(user, "Legal");

    expect(row("Legal")).toHaveAttribute("aria-expanded", "true");
    const runs = await screen.findByRole("dialog");
    expect(runs).toContainElement(document.activeElement as HTMLElement);
  });

  it("offers a run's open screen to watch, from the row and from its runs", async () => {
    const user = userEvent.setup();
    listed.mockReturnValue([
      agent("a1", "Browser", [
        run({ run_id: "r 1", state: "working", step: "browser_click", live_view: "call/1" }),
      ]),
      agent("a2", "Writer", [run({ run_id: "r2" })]),
    ]);
    renderSection();

    expect(screen.getByRole("img", { name: "Its browser or screen is open" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Watch Writer's screen" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Watch Browser's screen" }));
    expect(push).toHaveBeenLastCalledWith("/browse/r%201/call%2F1");

    await openRuns(user, "Browser");
    await user.click(await screen.findByRole("button", { name: "Watch the screen" }));
    expect(push).toHaveBeenCalledTimes(2);
  });

  it("names the project a run works in", async () => {
    const user = userEvent.setup();
    listed.mockReturnValue([
      agent("a1", "Analyst", [run({ project_id: "p1", project_name: "Q1 launch" })]),
    ]);
    renderSection();

    expect(row("Analyst")).toHaveTextContent("Thinking · Q1 launch");
    await openRuns(user, "Analyst");
    expect(await screen.findByText("Q1 launch · Weekly report")).toBeInTheDocument();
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

  it("says when an idle agent last worked for the reader, or what a new one is for", () => {
    // Every row says something, even before the first chat.
    listed.mockReturnValue([
      agent("a1", "Legal", [], false, {
        last_active_at: new Date(Date.now() - 2 * 3600_000).toISOString(),
      }),
      agent("a2", "Scout", [], false, { description: "Finds leads in the CRM" }),
    ]);
    renderSection();

    expect(row("Legal")).toHaveTextContent("Active 2h ago");
    expect(row("Scout")).toHaveTextContent("Finds leads in the CRM");
  });

  it("opens an idle agent's last chat, and a draft in its builder with no chat to start", async () => {
    const user = userEvent.setup();
    listed.mockReturnValue([
      agent("a1", "Legal", [], false, { last_conversation_id: "c4" }),
      agent("a2", "Scout", [], false, { draft: true }),
    ]);
    const { onOpenConversation, onStartWith } = renderSection();

    expect(screen.getAllByText("Ready").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Draft").length).toBeGreaterThan(0);
    expect(document.querySelector('[data-presence="draft"]')).not.toBeNull();
    expect(screen.queryByRole("button", { name: "New chat with Scout" })).toBeNull();
    await user.click(row("Legal"));
    await user.click(row("Scout"));

    expect(onOpenConversation).toHaveBeenCalledWith("c4");
    expect(push).toHaveBeenCalledWith("/agents/a2");
    expect(onStartWith).not.toHaveBeenCalled();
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

    await openRuns(user, "Briefing");
    await user.click(await screen.findByText("Weekly digest"));

    expect(onOpenConversation).toHaveBeenCalledWith("c-r2");
  });

  it("folds away like a chat band, counting what it holds, and stays folded", async () => {
    listed.mockReturnValue([agent("a1", "Legal", []), agent("a2", "Writer", [])]);
    renderSection();

    const heading = screen.getByRole("button", { name: "Agents" });
    expect(heading).toHaveAttribute("aria-expanded", "true");
    await userEvent.click(heading);

    expect(screen.getByRole("button", { name: /^Agents\s*2$/ })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
    // Folded rows stay in the page to slide away, out of reach.
    expect(screen.queryByRole("button", { name: /^Legal/ })).toBeNull();
    cleanup();

    renderSection();
    expect(screen.getByRole("button", { name: /^Agents\s*2$/ })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
    await userEvent.click(screen.getByRole("button", { name: /^Agents\s*2$/ }));
    expect(screen.getByText("Legal")).toBeVisible();
  });

  it("keeps the busy, the pinned and the first few in view, the quiet rest a click away", async () => {
    listed.mockReturnValue([
      agent("a1", "Legal", []),
      agent("a2", "Writer", []),
      agent("a3", "Sales", []),
      agent("a4", "Support", []),
      agent("a5", "Finance", [], true),
      agent("a6", "Research", [run({ run_id: "r6", state: "waiting", waiting_for: "answer" })]),
      agent("a7", "Ops", []),
    ]);
    renderSection();

    for (const name of ["Legal", "Writer", "Sales", "Finance", "Research"])
      expect(screen.getByText(name)).toBeVisible();
    expect(screen.queryByText("Support")).not.toBeInTheDocument();
    expect(screen.queryByText("Ops")).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "2 more agents" }));
    expect(screen.getByText("Support")).toBeVisible();
    expect(screen.getByText("Ops")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Show fewer" }));
    expect(screen.queryByText("Ops")).not.toBeInTheDocument();
  });

  it("offers no more when every agent is already in view", () => {
    listed.mockReturnValue([agent("a1", "Legal", []), agent("a2", "Writer", [])]);
    renderSection();
    expect(screen.queryByRole("button", { name: /more agent/ })).not.toBeInTheDocument();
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
    await openRuns(user, "AgenticOS");
    const runs = await screen.findByText("AgenticOS's runs");
    const list = runs.parentElement as HTMLElement;
    expect(within(list).getByText("Pricing")).toBeInTheDocument();
    await user.click(within(list).getByText("Morning briefing"));

    expect(push).toHaveBeenCalledWith("/runs?run=r2");
    expect(onOpenConversation).not.toHaveBeenCalled();
  });

  it("counts an agent's runs beside its name when it has more than one, beside the elapsed time", () => {
    listed.mockReturnValue([
      agent("a1", "AgenticOS", [run(), run({ run_id: "r2", place_label: "Solar system" })]),
      agent("a2", "Scout", [run({ run_id: "r3" })]),
    ]);
    renderSection();

    expect(row("AgenticOS")).toHaveTextContent("×2");
    expect(within(row("AgenticOS")).getByText("2 runs")).toHaveClass("sr-only");
    expect(row("AgenticOS").parentElement).toHaveTextContent("1m");
    expect(row("Scout").querySelector("[data-agent-run-count]")).toBeNull();
  });
});

describe("AgentPresenceRail", () => {
  beforeEach(() => {
    listed.mockReset().mockReturnValue([]);
    push.mockReset();
  });

  function renderRail() {
    const onOpenConversation = vi.fn();
    const onStartWith = vi.fn();
    const view = render(
      <AgentPresenceRail
        currentConversationId={null}
        onOpenConversation={onOpenConversation}
        onStartWith={onStartWith}
      />,
    );
    return { onOpenConversation, onStartWith, ...view };
  }

  it("draws nothing for a person without agents to show", () => {
    const { container } = renderRail();
    expect(container).toBeEmptyDOMElement();
  });

  it("draws each agent's ring and opens what its row opens", async () => {
    listed.mockReturnValue([
      agent("a1", "Legal", [run({ state: "waiting", waiting_for: "approval" })]),
      agent("a2", "Researcher", [run({ run_id: "r2", conversation_id: null })]),
      agent("a3", "Writer", []),
    ]);
    const { onOpenConversation, onStartWith, container } = renderRail();

    expect(container.querySelector('[data-agent-rail-face="a1"] [data-presence]')).toHaveAttribute(
      "data-presence",
      "waiting",
    );
    const faces = screen.getAllByRole("button");
    expect(faces).toHaveLength(3);
    expect(faces[0]).toHaveAccessibleName(/^Legal, /);

    await userEvent.click(faces[0]!);
    expect(onOpenConversation).toHaveBeenCalledWith("c1");
    await userEvent.click(faces[1]!);
    expect(push).toHaveBeenCalledWith(expect.stringContaining("run=r2"));
    await userEvent.click(faces[2]!);
    expect(onStartWith).toHaveBeenCalledWith("a3");
  });

  it("leaves the quiet agents the list keeps behind its more to the list", () => {
    listed.mockReturnValue([
      agent("a1", "Legal", []),
      agent("a2", "Writer", []),
      agent("a3", "Sales", []),
      agent("a4", "Support", []),
      agent("a5", "Research", [run({ state: "working" })]),
    ]);
    renderRail();
    expect(screen.getAllByRole("button").map((face) => face.getAttribute("aria-label"))).toEqual([
      expect.stringMatching(/^Legal/),
      expect.stringMatching(/^Writer/),
      expect.stringMatching(/^Sales/),
      expect.stringMatching(/^Research/),
    ]);
  });
});
