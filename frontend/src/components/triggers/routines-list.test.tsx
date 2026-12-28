import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { RoutinesList } from "./routines-list";

const state = vi.hoisted(() => ({
  error: null as Error | null,
  loading: false,
  empty: false,
  watchError: null as Error | null,
  refetchTasks: vi.fn(),
  refetchWatches: vi.fn(),
  archived: false,
  archiveWatch: vi.fn(),
  unarchiveWatch: vi.fn(),
  updateWatch: vi.fn(),
  removeWatch: vi.fn(),
  hookArgs: [] as unknown[],
  findings: {} as Record<string, { id: string; reason_key: string }>,
  findingsLoading: false,
  findingsError: null as Error | null,
  refetchFindings: vi.fn(),
  orgEnabled: vi.fn(),
  agentQuery: vi.fn(),
}));
const layout = vi.hoisted(() => ({ phone: false }));
vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: () => layout.phone }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(window.location.search),
}));
vi.mock("@/hooks/use-org-triggers", () => ({
  useOrgTriggers: (...args: unknown[]) => {
    state.hookArgs = args;
    state.orgEnabled(args[0] ?? true);
    return {
      triggers: state.empty
        ? []
        : [
            { id: "task", name: "Weekly report", prompt: "Summarize invoices" },
            ...(state.archived
              ? [{ id: "old", name: "Old report", prompt: "x", archived_at: "2026-12-01" }]
              : []),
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
      archived:
        agentId === "support"
          ? [{ id: "retired", name: "Retired handoff", archived_at: "2026-12-01" }]
          : [],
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
            is_active: true,
          },
          ...(state.archived
            ? [{ id: "gone", title: "Old mail", instructions: "x", archived_at: "2026-12-01" }]
            : []),
        ],
    archive: state.archiveWatch,
    unarchive: state.unarchiveWatch,
    update: state.updateWatch,
    remove: state.removeWatch,
    refetch: state.refetchWatches,
    isLoading: false,
    error: state.watchError,
  }),
}));
vi.mock("@/hooks", () => ({ useMcpConnections: () => ({ connections: [] }) }));
vi.mock("@/hooks/use-housekeeping-findings", () => ({
  useRowFindings: () => (_type: string, row: { id: string }) => state.findings[row.id],
  usePlannedPauses: () => (id: string) => (id === "task" ? { id: "pause-1" } : undefined),
  useHousekeepingFindings: () => ({
    isLoading: state.findingsLoading,
    error: state.findingsError,
    refetch: state.refetchFindings,
  }),
  useHousekeepingSummary: () => ({ data: undefined }),
}));
vi.mock("@/components/housekeeping", async () => ({
  ReviewFilter: (
    await vi.importActual<typeof import("@/components/housekeeping/review-filter")>(
      "@/components/housekeeping/review-filter",
    )
  ).ReviewFilter,
  HousekeepingBanner: ({ onReview }: { onReview: () => void }) =>
    Object.keys(state.findings).length > 0 ? (
      <button type="button" onClick={onReview}>
        review suggestions
      </button>
    ) : null,
  FindingBadge: ({ finding }: { finding: { reason_key: string } }) => (
    <span>badge {finding.reason_key}</span>
  ),
  FindingActions: ({
    actions,
  }: {
    actions: { key: string; label: string; onSelect: () => void }[];
  }) => (
    <>
      {actions.map((action) => (
        <button key={action.key} type="button" onClick={action.onSelect}>
          {action.label}
        </button>
      ))}
    </>
  ),
}));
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
  TriggerRow: ({
    trigger,
    plannedPause,
  }: {
    trigger: { name: string };
    plannedPause?: { id: string };
  }) => <span data-pause={plannedPause?.id}>{trigger.name}</span>,
}));
vi.mock("@/components/watches/watches-card", () => ({
  WatchRow: ({
    watch,
    onArchive,
    onRestore,
    onEdit,
    review,
  }: {
    watch: { title: string };
    onArchive: () => void;
    onRestore: () => void;
    onEdit: () => void;
    review?: React.ReactNode;
  }) => (
    <li>
      {watch.title}
      {review}
      <button type="button" onClick={onEdit}>
        edit {watch.title}
      </button>
      <button type="button" onClick={onArchive}>
        archive {watch.title}
      </button>
      <button type="button" onClick={onRestore}>
        restore {watch.title}
      </button>
    </li>
  ),
}));
vi.mock("@/components/watches/watch-dialog", () => ({
  WatchDialog: ({
    review,
  }: {
    review?: {
      finding: { reason_key: string };
      actions: { label: string; onSelect: () => void }[];
    };
  }) => (
    <div role="dialog">
      {review ? `reviews ${review.finding.reason_key}` : "no review"}
      {review?.actions.map((action) => (
        <button key={action.label} type="button" onClick={action.onSelect}>
          dialog {action.label}
        </button>
      ))}
    </div>
  ),
}));
beforeEach(() => {
  layout.phone = false;
  state.error = null;
  state.loading = false;
  state.empty = false;
  state.watchError = null;
  state.archived = false;
  state.archiveWatch.mockReset();
  state.unarchiveWatch.mockReset();
  state.updateWatch.mockReset();
  state.removeWatch.mockReset();
  state.findings = {};
  state.findingsLoading = false;
  state.findingsError = null;
  state.refetchFindings.mockClear();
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

it("reads archived routines once and shows them only under the Archived filter", async () => {
  state.archived = true;
  render(<RoutinesList />);
  expect(state.hookArgs).toEqual([true, true]);
  expect(screen.getByText("Weekly report")).toBeVisible();
  expect(screen.queryByText("Old report")).toBeNull();
  expect(screen.queryByText("Old mail")).toBeNull();

  await userEvent.click(screen.getByRole("combobox", { name: "Show routines" }));
  await userEvent.click(await screen.findByRole("option", { name: "Archived" }));

  expect(screen.getByText("Old report")).toBeVisible();
  expect(screen.getByText("Old mail")).toBeVisible();
  expect(screen.queryByText("Weekly report")).toBeNull();
});

it("keeps the view in the Filters sheet on a phone, whose button counts it and holds the tour", async () => {
  layout.phone = true;
  state.archived = true;
  render(<RoutinesList />);
  expect(screen.queryByRole("combobox", { name: "Show routines" })).toBeNull();
  const filters = screen.getByRole("button", { name: "Filters" });
  expect(document.querySelector('[data-tour="routines-archived"]')).toBe(filters);

  await userEvent.click(filters);
  const sheet = await screen.findByRole("dialog", { name: "Filters" });
  await userEvent.click(within(sheet).getByRole("combobox", { name: "Show routines" }));
  await userEvent.click(await screen.findByRole("option", { name: "Archived" }));
  await userEvent.click(within(sheet).getByRole("button", { name: "Done" }));

  expect(await screen.findByRole("button", { name: "Filters 1" })).toHaveAttribute(
    "data-filters-active",
  );
  expect(screen.getByText("Old report")).toBeInTheDocument();
  expect(screen.queryByText("Weekly report")).toBeNull();
});

it("says there is nothing archived, without offering to start a routine", async () => {
  render(<RoutinesList emptyAction={{ label: "Run on a schedule", onClick: vi.fn() }} />);
  await userEvent.click(screen.getByRole("combobox", { name: "Show routines" }));
  await userEvent.click(await screen.findByRole("option", { name: "Archived" }));

  expect(screen.getByText("No archived routines")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Run on a schedule" })).toBeNull();
});

it("archives and restores a watch from its row", async () => {
  state.archiveWatch.mockResolvedValue({});
  state.unarchiveWatch.mockResolvedValue({});
  render(<RoutinesList />);

  await userEvent.click(screen.getByRole("button", { name: "archive Client mail" }));
  await userEvent.click(screen.getByRole("button", { name: "restore Client mail" }));

  expect(state.archiveWatch).toHaveBeenCalledWith("monitor");
  expect(state.unarchiveWatch).toHaveBeenCalledWith("monitor");
});

it("lists scheduled tasks and monitoring in the same searchable list", async () => {
  render(<RoutinesList />);
  expect(screen.getByText("Weekly report")).toBeVisible();
  expect(screen.getByText("Weekly report")).toHaveAttribute("data-pause", "pause-1");
  expect(screen.getByText("Client mail")).toBeVisible();
  expect(screen.getByText("2 routines")).toBeVisible();
  // Readiness is asked for the scheduled tasks on screen, never for a monitor.
  expect(readiness).toHaveBeenLastCalledWith(["task"]);
  await userEvent.type(screen.getByPlaceholderText("Search routines"), "urgent");
  expect(screen.getByText("Client mail")).toBeVisible();
  expect(screen.queryByText("Weekly report")).toBeNull();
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

it("shows only the linked watch and can clear its URL filter", async () => {
  window.history.replaceState(null, "", "/routines?watch=monitor");
  const { rerender } = render(<RoutinesList />);
  expect(screen.getByText("Client mail")).toBeVisible();
  expect(screen.queryByText("Weekly report")).toBeNull();
  expect(screen.getByText("1 routine")).toBeVisible();

  await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
  expect(window.location.search).toBe("");
  rerender(<RoutinesList />);
  expect(screen.getByText("Weekly report")).toBeVisible();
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

it("lists the chosen agent's archived routines under the Archived filter", () => {
  window.history.replaceState(null, "", "/routines?agent=support&show=archived");
  render(<RoutinesList />);

  expect(screen.getByText("Retired handoff")).toBeVisible();
  expect(screen.queryByText("Morning handoff")).toBeNull();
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

it("shows only what housekeeping suggests reviewing, and keeps the choice in the URL", async () => {
  state.findings = { task: { id: "f1", reason_key: "output_unread" } };
  render(<RoutinesList />);
  expect(screen.getByText("Client mail")).toBeVisible();

  await userEvent.click(screen.getByRole("button", { name: "review suggestions" }));

  expect(screen.getByText("Weekly report")).toBeVisible();
  expect(screen.queryByText("Client mail")).toBeNull();
  expect(new URLSearchParams(window.location.search).get("show")).toBe("review");
});

it("loads the review view until the suggestions are read", () => {
  window.history.replaceState(null, "", "/?show=review");
  state.findingsLoading = true;
  render(<RoutinesList />);

  expect(screen.getByRole("status", { name: "Loading" })).toBeVisible();
  expect(screen.queryByText("Nothing to review")).toBeNull();
});

it("shows a failed suggestions read in the review view, and retries it", async () => {
  window.history.replaceState(null, "", "/?show=review");
  state.findingsError = new Error("Unavailable");
  render(<RoutinesList />);

  expect(screen.queryByText("Nothing to review")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(state.refetchFindings).toHaveBeenCalledOnce();
});

it("keeps the full list when only the suggestions read fails", () => {
  state.findingsError = new Error("Unavailable");
  state.findingsLoading = true;
  render(<RoutinesList />);

  expect(screen.getByText("Weekly report")).toBeVisible();
  expect(screen.getByText("Client mail")).toBeVisible();
});

it("says there is nothing to review when no suggestion is open", async () => {
  window.history.replaceState(null, "", "/?show=review");
  render(<RoutinesList emptyAction={{ label: "Run on a schedule", onClick: vi.fn() }} />);

  expect(screen.getByText("Nothing to review")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Run on a schedule" })).toBeNull();
});

it("pauses and archives a watch from its review menu", async () => {
  state.findings = { monitor: { id: "f2", reason_key: "output_unread" } };
  state.updateWatch.mockResolvedValue(undefined);
  state.archiveWatch.mockResolvedValue(undefined);
  render(<RoutinesList />);

  expect(screen.getByText("badge output_unread")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Pause" }));
  await userEvent.click(screen.getByRole("button", { name: "Archive" }));

  expect(state.updateWatch).toHaveBeenCalledWith({ id: "monitor", changes: { is_active: false } });
  expect(state.archiveWatch).toHaveBeenCalledWith("monitor");
});

it("hands a watch's dialog its suggestion and the row's Review menu", async () => {
  state.findings = { monitor: { id: "f2", reason_key: "output_unread" } };
  state.archiveWatch.mockResolvedValue(undefined);
  render(<RoutinesList />);

  await userEvent.click(screen.getByRole("button", { name: /^edit / }));
  const dialog = screen.getByRole("dialog");
  expect(dialog).toHaveTextContent("reviews output_unread");
  await userEvent.click(screen.getByRole("button", { name: "dialog Archive" }));
  expect(state.archiveWatch).toHaveBeenCalledWith("monitor");
});

it("opens a watch with nothing suggested without a Review menu", async () => {
  render(<RoutinesList />);

  await userEvent.click(screen.getByRole("button", { name: /^edit / }));
  expect(screen.getByRole("dialog")).toHaveTextContent("no review");
});

it("deletes a long-archived watch after a plain confirmation", async () => {
  state.archived = true;
  state.findings = { gone: { id: "f3", reason_key: "archived_long" } };
  state.removeWatch.mockResolvedValue(undefined);
  window.history.replaceState(null, "", "/?show=archived");
  render(<RoutinesList />);

  await userEvent.click(screen.getByRole("button", { name: "Delete…" }));
  const confirm = await screen.findByRole("button", { name: "Delete" });
  expect(screen.queryByRole("textbox")).toBeNull();
  await userEvent.click(confirm);

  expect(state.removeWatch).toHaveBeenCalledWith("gone");
});
