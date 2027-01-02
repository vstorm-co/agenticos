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
  }),
}));
vi.mock("@/hooks/use-pending-approvals", () => ({
  usePendingApprovals: () => ({ ...state.approvals, isLoading: state.reading }),
}));
vi.mock("@/hooks/use-suggestions", () => ({
  useSuggestions: () => ({ suggestions: state.suggestions, isLoading: state.reading }),
}));
vi.mock("@/hooks/use-waiting-chat-questions", () => ({
  useWaitingChatQuestions: () => ({ items: [], count: 0, isLoading: false }),
}));
vi.mock("@/hooks/use-waiting-workflow-questions", () => ({
  useWaitingWorkflowQuestions: () => ({ items: [], count: 0, isLoading: false }),
}));
vi.mock("@/components/inbox/workflow-questions-waiting", () => ({
  useStackedWorkflowQuestions: () => [],
}));
vi.mock("@/components/dashboard/waiting-rows", () => ({
  WaitingRows: ({ limit }: { limit: number }) => <p>{`first ${limit}`}</p>,
}));
vi.mock("@/components/dashboard/day-tasks", async (original) => ({
  ...(await original<object>()),
  DayTasks: ({ tasks, editable }: { tasks: { title: string }[]; editable: boolean }) => (
    <p>{`${tasks.map((one) => one.title).join(", ")} ${editable ? "to tick" : "to read"}`}</p>
  ),
  AddTask: () => <button type="button">Add a task</button>,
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
const card = (title: string) => ({ title, period: PERIOD, seeAll: "/all" });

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
  state.refetch.mockReset();
});

describe("what waits", () => {
  const show = () => render(<MyWaitingWidget {...card("Waiting for you")} />);

  it("shows the first things, counts them when it holds some back, and opens the Inbox", () => {
    state.approvals = { count: 4, steps: [], tools: [] };
    state.suggestions = [{ id: "s" }];
    const { rerender } = show();
    expect(screen.getByText("first 5")).toBeInTheDocument();
    expect(screen.queryByText("5")).toBeNull();
    expect(screen.getByRole("link", { name: "Open Inbox" })).toHaveAttribute("href", "/all");

    state.approvals = { count: 8, steps: [], tools: [] };
    rerender(<MyWaitingWidget {...card("Waiting for you")} />);
    expect(screen.getByText("9")).toBeInTheDocument();
  });

  it("says nothing waits only once every list has answered", () => {
    state.reading = true;
    const { rerender } = show();
    expect(screen.getByRole("status")).toBeInTheDocument();
    expect(screen.queryByText("Nothing is waiting for you")).toBeNull();
    state.reading = false;
    rerender(<MyWaitingWidget {...card("Waiting for you")} />);
    expect(screen.getByText("Nothing is waiting for you")).toBeInTheDocument();
  });
});

describe("what agents work on", () => {
  const show = () => render(<MyWorkWidget {...card("Work")} />);

  it("puts what runs now before what was finished, and leaves failures out", () => {
    state.tasks = [
      task("3", "completed"),
      task("1", "running"),
      task("2", "awaiting_approval"),
      task("4", "failed"),
    ];
    show();
    const links = screen.getAllByRole("link", { name: /Task/ });
    expect(links.map((link) => link.getAttribute("href"))).toEqual([
      "/chat?id=chat-1",
      "/chat?id=chat-2",
      "/chat?id=chat-3",
    ]);
    expect(links[2]!.closest("li")).toHaveTextContent(/all good/);
    expect(links[2]!.closest("li")).not.toHaveTextContent("*");
  });

  it("says where finished work will be, but not while reading or after a failure", async () => {
    const empty = "Finished work shows up here";
    state.reading = true;
    const { rerender } = show();
    expect(screen.queryByText(empty)).toBeNull();
    state.reading = false;
    state.tasks = undefined;
    state.tasksError = new Error("down");
    rerender(<MyWorkWidget {...card("Work")} />);
    expect(screen.queryByText(empty)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(state.refetch).toHaveBeenCalledOnce();
    state.tasksError = null;
    rerender(<MyWorkWidget {...card("Work")} />);
    expect(screen.getByText(empty)).toBeInTheDocument();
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

  it("lists the tasks by their day, then today's routines", () => {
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
          { id: "y", title: "Read it", start: "2026-12-31", table_id: null, record_id: null },
          { id: "x", title: "Send it", start: "2026-12-29", table_id: "tb", record_id: "r" },
        ],
      },
    };
    show();
    const early = screen.getByRole("link", { name: /Run early/ });
    expect(early).toHaveAttribute("href", "/routines?routine=t1");
    expect(early).toHaveAttribute("data-past");
    expect(screen.getByRole("link", { name: /Run late/ })).toHaveAttribute("href", "/routines");
    expect(screen.queryByText("Run tomorrow")).toBeNull();
    expect(screen.getByText("Send it, Read it to read")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add a task" })).toBeNull();
  });

  it("says a clear day is clear, and holds its place while it is read", () => {
    state.clock = null;
    state.perms = new Set([Perm.tablesView]);
    const { rerender } = show();
    expect(screen.queryByText("No tasks for today")).toBeNull();
    state.clock = new Date(2026, 11, 29, 12);
    state.agenda = undefined;
    rerender(<MyDayWidget {...card("Today")} />);
    expect(screen.getByText("No tasks for today")).toBeInTheDocument();
  });

  it("lets whoever may edit tasks add one", () => {
    state.perms = new Set([Perm.tablesView, Perm.tablesCreate, Perm.tablesEdit]);
    show();
    expect(screen.getByRole("button", { name: "Add a task" })).toBeInTheDocument();
  });

  it("retries a day that could not be read", async () => {
    state.agendaError = new Error("down");
    show();
    await userEvent.click(screen.getByRole("button", { name: /retry|try again/i }));
    expect(state.refetch).toHaveBeenCalledOnce();
  });
});
