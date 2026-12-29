import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import { Perm, type Permission } from "@/types/permissions";
import { MyDay } from "./my-day";

const state = vi.hoisted(() => ({
  perms: new Set<string>(),
  agents: [] as unknown[],
  usage: undefined as unknown,
  usageError: null as Error | null,
  tasks: undefined as unknown,
  stop: vi.fn(),
  agenda: undefined as unknown,
  approvals: { count: 0, steps: [], tools: [] },
  suggestions: [] as unknown[],
  refetch: vi.fn(),
}));
vi.mock("@/hooks", () => ({
  useAgents: () => ({ agents: state.agents }),
  usePermissions: () => ({ can: (permission: Permission) => state.perms.has(permission) }),
}));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: (permission: Permission) => state.perms.has(permission) }),
}));
vi.mock("@/hooks/use-usage-stats", () => ({
  useUsageStats: () => ({ usage: state.usage, error: state.usageError, refetch: state.refetch }),
}));
vi.mock("@/hooks/use-conversation-tasks", async (original) => ({
  ...(await original<object>()),
  useConversationTasks: () => ({
    data: state.tasks,
    stop: { mutate: state.stop, isPending: false },
  }),
}));
vi.mock("@/hooks/use-pending-approvals", () => ({ usePendingApprovals: () => state.approvals }));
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
vi.mock("@/hooks/use-agenda", () => ({ useAgenda: () => ({ data: state.agenda }) }));
vi.mock("@/hooks/use-local-clock", () => ({ useLocalClock: () => new Date(2026, 11, 29, 12) }));
vi.mock("@/components/agents/agent-avatar", () => ({ AgentAvatar: () => null }));
vi.mock("@/components/dashboard/agent-face", () => ({ AgentFace: () => null }));

const PERIOD = { from: "2026-12-01", to: "2026-12-29" } as never;
const show = () => render(<MyDay period={PERIOD} onPeriodChange={vi.fn()} />);
const agent = (id: string, extra = {}) => ({
  id,
  slug: id,
  name: `Agent ${id}`,
  description: `Does ${id}`,
  status: "published",
  published_version: 1,
  can_run: true,
  ...extra,
});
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
  state.agents = [];
  state.usage = undefined;
  state.usageError = null;
  state.tasks = undefined;
  state.agenda = undefined;
  state.approvals = { count: 0, steps: [], tools: [] };
  state.suggestions = [];
  state.stop.mockReset();
  state.refetch.mockReset();
});

it("leaves out every part that has nothing in it", () => {
  show();
  expect(screen.getAllByRole("region")).toHaveLength(1);
  expect(screen.queryByRole("complementary")).toBeNull();
});

it("leads with the first things that wait, and counts all of them", () => {
  state.approvals = { count: 4, steps: [], tools: [] };
  state.suggestions = [{ id: "s" }];
  show();
  const waiting = screen.getByRole("region", { name: "Waiting for you" });
  expect(waiting).toHaveTextContent("5");
  expect(within(waiting).getByText("first 3")).toBeInTheDocument();
  expect(within(waiting).getByRole("link")).toHaveAttribute("href", "/inbox");
});

it("shows what agents do now, which can be stopped, apart from what they finished", async () => {
  state.tasks = [
    task("1", "running"),
    task("2", "awaiting_approval"),
    task("3", "completed"),
    task("4", "failed"),
  ];
  show();
  expect(screen.getByRole("link", { name: "Task 1" })).toHaveAttribute("href", "/chat?id=chat-1");
  await userEvent.click(screen.getByRole("button", { name: /Task 1/ }));
  expect(state.stop).toHaveBeenCalledWith("1");
  expect(screen.getByText(/all good/)).not.toHaveTextContent("*");
  expect(screen.queryByText("Task 4")).toBeNull();
});

it("orders a person's agents by how much they use them", () => {
  state.agents = [agent("a"), agent("b")];
  state.usage = { total_runs: 3, by_agent: [{ agent_id: "b", runs: 3 }], by_status: [] };
  show();
  const links = screen.getAllByRole("link", { name: /Agent/ });
  expect(links.map((link) => link.getAttribute("href"))).toEqual(["/chat?with=b", "/chat?with=a"]);
});

it("opens an agent's own page for somebody who may only read it", () => {
  state.perms = new Set([Perm.agentsView]);
  state.agents = [agent("a"), agent("draft", { status: "draft" })];
  show();
  expect(screen.getByRole("link", { name: /Agent a/ })).toHaveAttribute("href", "/agents/a");
  expect(screen.queryByText("Agent draft")).toBeNull();
});

it("retries figures that could not be read", async () => {
  state.usageError = new Error("down");
  show();
  await userEvent.click(screen.getByRole("button", { name: /retry|try again/i }));
  expect(state.refetch).toHaveBeenCalledOnce();
});

it("lays out today's routines and the week's tasks beside it", () => {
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
  const day = within(screen.getByRole("complementary"));
  expect(day.getByRole("link", { name: /Run early/ })).toHaveAttribute(
    "href",
    "/routines?routine=t1",
  );
  expect(day.getByRole("link", { name: /Run late/ })).toHaveAttribute("href", "/routines");
  expect(day.queryByText("Run tomorrow")).toBeNull();
  expect(day.getByRole("link", { name: /Send it/ })).toHaveTextContent("Today");
  expect(day.getByRole("link", { name: /Read it/ })).toHaveTextContent("Thursday");
  expect(day.getByRole("link", { name: /Read it/ })).toHaveAttribute("href", "/tables");
});
