import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { Perm, type Permission } from "@/types/permissions";
import { MyDayWidget } from "./my-day";
import { MyWaitingWidget } from "./my-waiting";
import { MyWorkWidget } from "./my-work";

const state = vi.hoisted(() => ({
  perms: new Set<string>(),
  tasks: undefined as unknown,
  tasksError: null as Error | null,
  stop: vi.fn(),
  agenda: undefined as unknown,
  agendaError: null as Error | null,
  reading: false,
  clock: new Date(2026, 11, 29, 12) as Date | null,
  approvals: { count: 0, steps: [], tools: [] },
  suggestions: [] as unknown[],
  refetch: vi.fn(),
}));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: (permission: Permission) => state.perms.has(permission) }),
}));
vi.mock("@/hooks/use-conversation-tasks", async (original) => ({
  ...(await original<object>()),
  useConversationTasks: () => ({
    data: state.tasks,
    error: state.tasksError,
    isPending: state.reading,
    refetch: state.refetch,
    stop: { mutate: state.stop, isPending: false },
  }),
}));
vi.mock("@/hooks/use-pending-approvals", () => ({
  usePendingApprovals: () => ({ ...state.approvals, isLoading: state.reading }),
}));
vi.mock("@/hooks/use-suggestions", () => ({
  useSuggestions: () => ({ suggestions: state.suggestions }),
}));
vi.mock("@/hooks/use-waiting-chat-questions", () => ({
  useWaitingChatQuestions: () => ({ items: [], count: 0 }),
}));
vi.mock("@/hooks/use-waiting-workflow-questions", () => ({
  useWaitingWorkflowQuestions: () => ({ items: [], count: 0 }),
}));
vi.mock("@/components/inbox/workflow-questions-waiting", () => ({
  useStackedWorkflowQuestions: () => [],
}));
vi.mock("@/components/inbox/inbox-cards", () => ({
  InboxCards: ({ limit }: { limit: number }) => <p>{`first ${limit}`}</p>,
}));
vi.mock("@/hooks/use-agenda", () => ({
  useAgenda: () => ({
    data: state.agenda,
    error: state.agendaError,
    isLoading: state.reading,
    refetch: state.refetch,
  }),
}));
vi.mock("@/hooks/use-local-clock", () => ({ useLocalClock: () => state.clock }));
vi.mock("@/components/agents/agent-avatar", () => ({ AgentAvatar: () => null }));
vi.mock("@/components/dashboard/agent-face", () => ({ AgentFace: () => null }));

const PERIOD = { from: "2026-12-01", to: "2026-12-29" } as never;
const card = (title: string) => ({ title, hint: "", period: PERIOD, seeAll: "/all" });
const quiet = () => document.querySelector("[data-widget-quiet]");

const task = (id: string, status: string) => ({
  id,
  title: `Task ${id}`,
  status,
  agent_id: "a",
  conversation_id: `chat-${id}`,
  created_at: "2026-12-29T09:00:00Z",
  outcome: status === "completed" ? "# Done\n- **all** good" : null,
});

beforeEach(() => {
  state.perms = new Set([Perm.agentsRun, Perm.agentsView]);
  state.tasks = [];
  state.tasksError = null;
  state.agenda = { runs: { items: [] }, tasks: { items: [] } };
  state.agendaError = null;
  state.reading = false;
  state.clock = new Date(2026, 11, 29, 12);
  state.approvals = { count: 0, steps: [], tools: [] };
  state.suggestions = [];
  state.stop.mockReset();
  state.refetch.mockReset();
});

describe("what waits", () => {
  const show = () => render(<MyWaitingWidget {...card("Waiting for you")} />);

  it("leads with the first things, counts all of them and opens the Inbox", () => {
    state.approvals = { count: 4, steps: [], tools: [] };
    state.suggestions = [{ id: "s" }];
    show();
    expect(screen.getByRole("heading")).toHaveTextContent("Waiting for you · 5");
    expect(screen.getByText("first 3")).toBeInTheDocument();
    expect(screen.getByRole("link")).toHaveAttribute("href", "/all");
    expect(quiet()).toBeNull();
  });

  it("gives up its place with nothing waiting, but not while that is unknown", () => {
    state.reading = true;
    const { rerender } = show();
    expect(quiet()).toBeNull();
    state.reading = false;
    rerender(<MyWaitingWidget {...card("Waiting for you")} />);
    expect(quiet()).toHaveTextContent("Nothing is waiting for you");
  });
});

describe("what agents work on", () => {
  const show = () => render(<MyWorkWidget {...card("Work")} />);

  it("shows what runs now, which can be stopped, before what was finished", async () => {
    state.tasks = [
      task("3", "completed"),
      task("1", "running"),
      task("2", "awaiting_approval"),
      task("4", "failed"),
    ];
    show();
    expect(screen.getByRole("link", { name: "Task 1" })).toHaveAttribute("href", "/chat?id=chat-1");
    await userEvent.click(screen.getByRole("button", { name: /Task 1/ }));
    expect(state.stop).toHaveBeenCalledWith("1");
    const cards = screen.getAllByRole("listitem");
    expect(cards.at(-1)).toHaveTextContent(/all good/);
    expect(cards.at(-1)).not.toHaveTextContent("*");
    expect(screen.queryByText("Task 4")).toBeNull();
  });

  it("gives up its place with no work, but not while reading or after a failure", async () => {
    state.reading = true;
    const { rerender } = show();
    expect(quiet()).toBeNull();
    state.reading = false;
    state.tasks = undefined;
    state.tasksError = new Error("down");
    rerender(<MyWorkWidget {...card("Work")} />);
    expect(quiet()).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /retry|try again/i }));
    expect(state.refetch).toHaveBeenCalledOnce();
    state.tasksError = null;
    rerender(<MyWorkWidget {...card("Work")} />);
    expect(quiet()).toHaveTextContent("No work in progress");
  });
});

describe("today", () => {
  const show = () => render(<MyDayWidget {...card("Today")} />);
  const run = (id: string, start: string, by: unknown = null) => ({
    id,
    title: `Run ${id}`,
    start,
    run: by,
  });
  const byAgent = {
    trigger_id: "t1",
    agent_id: "a",
    agent_slug: null,
    agent_name: "Support",
    agent_has_avatar: false,
    agent_avatar_color: null,
  };

  it("lists today's routines, then the week's own tasks", () => {
    state.agenda = {
      runs: {
        items: [
          run("early", new Date(2026, 11, 29, 8).toISOString(), byAgent),
          run("late", new Date(2026, 11, 29, 18).toISOString()),
          run("tomorrow", new Date(2026, 11, 30, 8).toISOString()),
        ],
      },
      tasks: {
        items: [
          { id: "x", title: "Send it", start: "2026-12-29", table_id: "tb", record_id: "r" },
          { id: "y", title: "Read it", start: "2026-12-31", table_id: null, record_id: null },
        ],
      },
    };
    show();
    const early = screen.getByRole("link", { name: /Run early/ });
    expect(early).toHaveAttribute("href", "/routines?routine=t1");
    expect(early).toHaveAttribute("data-past");
    expect(screen.getByRole("link", { name: /Run late/ })).toHaveAttribute("href", "/routines");
    expect(screen.queryByText("Run tomorrow")).toBeNull();
    expect(screen.getByRole("link", { name: /Send it/ })).toHaveTextContent("Today");
    expect(screen.getByRole("link", { name: /Read it/ })).toHaveTextContent("Thursday");
    expect(screen.getByRole("link", { name: /Read it/ })).toHaveAttribute("href", "/tables");
  });

  it("says a clear day is clear, and holds its place while it is read", () => {
    state.clock = null;
    state.perms = new Set([Perm.tablesView]);
    const { rerender } = show();
    expect(screen.queryByText("Nothing planned for today")).toBeNull();
    state.clock = new Date(2026, 11, 29, 12);
    state.agenda = undefined;
    rerender(<MyDayWidget {...card("Today")} />);
    expect(screen.getByText("Nothing planned for today")).toBeInTheDocument();
    expect(quiet()).toBeNull();
  });

  it("retries a day that could not be read", async () => {
    state.agendaError = new Error("down");
    show();
    await userEvent.click(screen.getByRole("button", { name: /retry|try again/i }));
    expect(state.refetch).toHaveBeenCalledOnce();
  });
});
