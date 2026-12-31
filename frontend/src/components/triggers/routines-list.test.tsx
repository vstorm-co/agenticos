import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useAuthStore } from "@/stores";
import type { User } from "@/types/auth";
import type { OthersWatch } from "@/lib/watches-api";
import { RoutinesList } from "./routines-list";

const state = vi.hoisted(() => ({
  error: null as Error | null,
  loading: false,
  empty: false,
  watchError: null as Error | null,
  refetchTasks: vi.fn(),
  refetchWatches: vi.fn(),
  orgEnabled: vi.fn(),
  agentQuery: vi.fn(),
  readsRuns: false,
  others: [] as OthersWatch[],
  othersError: null as Error | null,
  othersEnabled: vi.fn(),
  refetchOthers: vi.fn(),
  phone: false,
}));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(window.location.search),
}));
vi.mock("@/hooks/use-org-triggers", () => ({
  useOrgTriggers: (enabled = true) => {
    state.orgEnabled(enabled);
    return {
      triggers: state.empty
        ? []
        : [
            {
              id: "task",
              name: "Weekly report",
              prompt: "Summarize invoices",
              created_by_user_id: "ana",
              created_by_name: "Ana Reyes",
              is_active: true,
              trigger_type: "event",
              event_source: "webhook",
            },
          ],
      refetch: state.refetchTasks,
      error: state.error,
      isLoading: state.loading,
    };
  },
}));
vi.mock("@/hooks/use-triggers", () => ({
  useTriggers: (agentId: string | null) => {
    state.agentQuery(agentId);
    return {
      triggers: agentId === "support" ? [{ id: "handoff", name: "Morning handoff" }] : [],
      refetch: state.refetchTasks,
      error: null,
      isLoading: false,
    };
  },
}));
vi.mock("@/hooks/use-watches", () => ({
  useWatches: () => ({
    watches: state.empty
      ? []
      : [
          {
            id: "monitor",
            agent_id: "sales",
            title: "Client mail",
            instructions: "Find urgent mail",
          },
        ],
    refetch: state.refetchWatches,
    isLoading: false,
    error: state.watchError,
  }),
  useWatchesOfOthers: ({ enabled }: { enabled: boolean }) => {
    state.othersEnabled(enabled);
    return {
      watches: state.others,
      isLoading: false,
      error: state.othersError,
      refetch: state.refetchOthers,
    };
  },
}));
vi.mock("@/hooks", () => ({
  useMcpConnections: () => ({ connections: [] }),
  useOrganizations: () => ({ activeOrg: { proactive_watches_enabled: true } }),
  usePermissions: () => ({
    can: (permission: string) => permission === "runs:view" && state.readsRuns,
  }),
}));
vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: () => state.phone }));
// One readiness read for the routines shown; the rows themselves are stubbed here.
const readiness = vi.hoisted(() => vi.fn());
vi.mock("@/hooks/use-routine-readiness", () => ({
  useRoutinesReadiness: (triggers: { id: string }[]) => {
    readiness(triggers.map((trigger) => trigger.id));
    return () => [];
  },
}));
vi.mock("./trigger-row", () => ({
  TriggerMark: () => null,
  TriggerRow: ({ trigger }: { trigger: { name: string } }) => <span>{trigger.name}</span>,
}));
vi.mock("@/components/watches/watches-card", () => ({
  WatchRow: ({ watch }: { watch: { title: string } }) => <li>{watch.title}</li>,
}));
vi.mock("@/components/watches/watch-dialog", () => ({ WatchDialog: () => null }));
beforeEach(() => {
  state.error = null;
  state.loading = false;
  state.empty = false;
  state.watchError = null;
  state.readsRuns = false;
  state.others = [];
  state.othersError = null;
  state.phone = false;
  state.refetchOthers.mockClear();
  state.refetchTasks.mockClear();
  state.refetchWatches.mockClear();
});
afterEach(() => window.history.replaceState(null, "", "/"));
it("offers the way to start a routine inside the empty list", async () => {
  state.empty = true;
  const onClick = vi.fn();
  render(<RoutinesList emptyAction={{ label: "Run on a schedule", onClick }} />);
  expect(screen.getByText("No agent routines yet")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Run on a schedule" }));
  expect(onClick).toHaveBeenCalledOnce();
});
it("offers nothing in the empty list to somebody who may not start a routine", () => {
  state.empty = true;
  render(<RoutinesList />);
  expect(screen.getByText("No agent routines yet")).toBeVisible();
  expect(screen.queryByRole("button")).toBeNull();
});

it("lists scheduled tasks and monitoring in the same searchable list", async () => {
  render(<RoutinesList />);
  expect(screen.getByText("Weekly report")).toBeVisible();
  expect(screen.getByText("Client mail")).toBeVisible();
  expect(screen.getByText("2 routines")).toBeVisible();
  // Readiness is asked for the scheduled tasks on screen, never for a monitor.
  expect(readiness).toHaveBeenLastCalledWith(["task"]);
  await userEvent.type(screen.getByPlaceholderText("Search routines"), "urgent");
  expect(screen.getByText("Client mail")).toBeVisible();
  expect(screen.queryByText("Weekly report")).toBeNull();
});

it("finds a routine by whose it is", async () => {
  render(<RoutinesList />);
  await userEvent.type(screen.getByRole("textbox"), "reyes");
  expect(screen.getByText("Weekly report")).toBeVisible();
  expect(screen.queryByText("Client mail")).toBeNull();
});
it("says on a phone whose routine it is, apart from how it stands", () => {
  state.phone = true;
  render(<RoutinesList />);
  const row = within(screen.getByRole("button", { name: /Weekly report/ }));
  expect(row.getByText("Owner: Ana Reyes")).toBeVisible();
});
it("shows only the linked routine and can clear its URL filter", async () => {
  window.history.replaceState(null, "", "/routines?routine=task");
  const { rerender } = render(<RoutinesList />);
  expect(screen.getByText("Weekly report")).toBeVisible();
  expect(screen.queryByText("Client mail")).toBeNull();
  expect(screen.getByText("1 routine")).toBeVisible();

  await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
  expect(window.location.search).toBe("");
  rerender(<RoutinesList />);
  expect(screen.getByText("Client mail")).toBeVisible();
});

it("looks up the chosen agent without requesting the organization-wide list", () => {
  window.history.replaceState(null, "", "/routines?agent=support");
  state.error = new Error("Cannot list organization triggers");
  render(<RoutinesList />);

  expect(state.orgEnabled).toHaveBeenLastCalledWith(false);
  expect(state.agentQuery).toHaveBeenLastCalledWith("support");
  expect(screen.getByText("Morning handoff")).toBeVisible();
  expect(screen.queryByText("Client mail")).toBeNull();
  expect(screen.getByText("1 routine")).toBeVisible();
});

it("does not show a watch or other routine when the linked routine is unavailable", () => {
  window.history.replaceState(null, "", "/routines?routine=monitor");
  render(<RoutinesList />);
  expect(screen.getByText("No routine matches that.")).toBeVisible();
  expect(screen.queryByText("Weekly report")).toBeNull();
  expect(screen.queryByText("Client mail")).toBeNull();
});

it("keeps a linked routine visible when the unrelated watches read fails", () => {
  window.history.replaceState(null, "", "/routines?routine=task");
  state.watchError = new Error("Watches unavailable");
  render(<RoutinesList />);
  expect(screen.getByText("Weekly report")).toBeVisible();
});

it("retries only the tasks read after the linked routine fails to load", async () => {
  window.history.replaceState(null, "", "/routines?routine=task");
  state.error = new Error("Unavailable");
  render(<RoutinesList />);
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(state.refetchTasks).toHaveBeenCalledOnce();
  expect(state.refetchWatches).not.toHaveBeenCalled();
});
it("shows a read failure instead of presenting an incomplete list as complete", () => {
  state.error = new Error("Unavailable");
  render(<RoutinesList />);
  expect(screen.queryByText("Client mail")).toBeNull();
  expect(screen.queryByText("2 routines")).toBeNull();
});

it("loads as routine rows instead of a table with an unrelated header", () => {
  state.loading = true;
  render(<RoutinesList />);
  const loading = screen.getByRole("status", { name: "Loading" });
  expect(loading).toBeVisible();
  expect(loading.querySelector("table")).toBeNull();
  expect(loading.children).toHaveLength(4);
  expect(loading.querySelectorAll(".rounded-xl")).toHaveLength(4);
  expect(screen.queryByText("Weekly report")).not.toBeInTheDocument();
});

it("clears an empty search and restores both kinds of routine", async () => {
  render(<RoutinesList />);
  await userEvent.type(screen.getByPlaceholderText("Search routines"), "nothing-matches");
  expect(screen.getByText("No routine matches that.")).toBeVisible();
  expect(screen.queryByText(/0 of 2 routines/)).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
  expect(screen.getByPlaceholderText("Search routines")).toHaveValue("");
  expect(screen.getByText("Weekly report")).toBeVisible();
  expect(screen.getByText("Client mail")).toBeVisible();
});

it("retries both reads after the combined list fails", async () => {
  state.error = new Error("Unavailable");
  render(<RoutinesList />);
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(state.refetchTasks).toHaveBeenCalledTimes(1);
  expect(state.refetchWatches).toHaveBeenCalledTimes(1);
});

it("keeps search mounted and editable through a cold list load", async () => {
  state.empty = true;
  state.loading = true;
  const user = userEvent.setup();
  const { rerender } = render(<RoutinesList />);
  const search = screen.getByPlaceholderText("Search routines");
  await user.type(search, "report");
  expect(screen.getByRole("status", { name: "Loading" })).toBeVisible();
  state.empty = false;
  state.loading = false;
  rerender(<RoutinesList />);
  expect(screen.getByPlaceholderText("Search routines")).toBe(search);
  expect(search).toHaveValue("report");
  expect(screen.getByText("Weekly report")).toBeVisible();
  expect(screen.queryByText("Client mail")).not.toBeInTheDocument();
});

const REVIEWS: OthersWatch = {
  id: "w-ana",
  owner_user_id: "ana",
  owner_name: "Ana Example",
  agent_id: "support",
  agent_name: "Monitor",
  title: "Late payments",
  instructions: "Mail about an overdue invoice",
  interval_minutes: 60,
  is_active: true,
  last_run_at: null,
  created_at: "2026-12-01T09:00:00Z",
};

describe("everybody else's watches", () => {
  beforeEach(() => {
    state.readsRuns = true;
    state.others = [REVIEWS, { ...REVIEWS, id: "w-unnamed", title: null, instructions: null }];
    useAuthStore.setState({ user: { id: "bo" } as User });
  });

  it("stand in the list with their owner and without a control", async () => {
    render(<RoutinesList />);
    expect(screen.getByText("4 routines")).toBeVisible();
    const row = screen.getByText("Late payments").closest("li")!;
    expect(row).toHaveTextContent("Owner: Ana Example");
    expect(row).toHaveTextContent("Only its owner can change or stop it.");
    expect(within(row).queryByRole("button")).toBeNull();
    expect(within(row).queryByRole("switch")).toBeNull();
    expect(screen.getByText("Watch")).toBeVisible();

    await userEvent.type(screen.getByPlaceholderText("Search routines"), "ana example");
    expect(screen.getByText("Late payments")).toBeVisible();
    expect(screen.queryByText("Client mail")).toBeNull();
  });

  it("are not asked for without the right to read runs", () => {
    state.readsRuns = false;
    render(<RoutinesList />);
    expect(state.othersEnabled).toHaveBeenLastCalledWith(false);
    expect(screen.getByText("2 routines")).toBeVisible();
  });

  it("leave the list with other people's routines once it shows only mine", async () => {
    render(<RoutinesList />);
    await userEvent.click(screen.getByRole("combobox", { name: "Whose routines" }));
    await userEvent.click(screen.getByRole("option", { name: "Mine" }));

    expect(window.location.search).toBe("?whose=mine");
    expect(state.othersEnabled).toHaveBeenLastCalledWith(false);
    expect(screen.getByText("Client mail")).toBeVisible();
    expect(screen.queryByText("Late payments")).toBeNull();
    expect(screen.queryByText("Weekly report")).toBeNull();
    expect(screen.getByText("1 routine")).toBeVisible();

    await userEvent.click(screen.getByRole("combobox", { name: "Whose routines" }));
    await userEvent.click(screen.getByRole("option", { name: "Everyone" }));
    expect(window.location.search).toBe("");
    expect(screen.getByText("Late payments")).toBeVisible();
  });

  it("keeps the reader's own routine among mine", () => {
    useAuthStore.setState({ user: { id: "ana" } as User });
    window.history.replaceState(null, "", "/routines?whose=mine");
    render(<RoutinesList />);
    expect(screen.getByText("Weekly report")).toBeVisible();
    expect(screen.getByText("Client mail")).toBeVisible();
  });

  it("says nothing matches, not that there are no routines, when none is mine", async () => {
    state.empty = true;
    window.history.replaceState(null, "", "/routines?whose=mine");
    render(<RoutinesList emptyAction={{ label: "Run on a schedule", onClick: vi.fn() }} />);
    expect(screen.getByText("No routine matches that.")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Run on a schedule" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(screen.getByText("Late payments")).toBeVisible();
  });

  it("follow the agent a link narrows the list to, and leave a linked routine alone", () => {
    state.others = [REVIEWS, { ...REVIEWS, id: "w-sales", agent_id: "sales", title: "Deals" }];
    window.history.replaceState(null, "", "/routines?agent=support");
    const { unmount } = render(<RoutinesList />);
    expect(screen.getByText("Late payments")).toBeVisible();
    expect(screen.queryByText("Deals")).toBeNull();
    unmount();

    window.history.replaceState(null, "", "/routines?routine=task&whose=mine");
    render(<RoutinesList />);
    expect(screen.getByText("Weekly report")).toBeVisible();
    expect(screen.queryByText("Late payments")).toBeNull();
    expect(screen.queryByRole("combobox", { name: "Whose routines" })).toBeNull();
  });

  it("are read again after they fail to load", async () => {
    state.othersError = new Error("Unavailable");
    render(<RoutinesList />);
    expect(screen.queryByText("Client mail")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(state.refetchOthers).toHaveBeenCalledOnce();

    await userEvent.click(screen.getByRole("combobox", { name: "Whose routines" }));
    await userEvent.click(screen.getByRole("option", { name: "Mine" }));
    expect(screen.getByText("Client mail")).toBeVisible();
  });

  it("open as details on a phone, named after their owner", async () => {
    state.phone = true;
    state.others = [REVIEWS, { ...REVIEWS, id: "w-paused", title: "Deals", is_active: false }];
    render(<RoutinesList />);
    const paused = within(screen.getByRole("button", { name: /Deals/ }));
    expect(paused.getByText("Paused")).toBeVisible();
    expect(paused.getByText("Owner: Ana Example")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: /Late payments/ }));
    const details = screen.getByRole("dialog");
    expect(details).toHaveTextContent("Mail about an overdue invoice");
    expect(details).toHaveTextContent("Owner: Ana Example");
  });
});
