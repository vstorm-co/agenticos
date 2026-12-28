import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Suspense, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";
import { RUN_HISTORY_PAGE } from "@/lib/workflows/runs-api";
import type { WorkflowDetail } from "@/lib/workflows/types";
import { useWorkflowEditorStore } from "@/stores/workflow-editor-store";
import type { ResourceSharing, Visibility } from "@/types/sharing";

import WorkflowEditorPage from "./page";

/**
 * The editor page's permission gate (#1787): a caller with only `workflows:view`
 * gets a read-only canvas and none of the edit chrome — no Add step, no
 * autosave/publish actions, no property panel, no conflict banner — so no
 * autosave fires to 403. A caller with `workflows:edit` gets the full editor.
 * This is the "not rendered, then 403" rule proven with an integration test, per
 * `.claude/rules/frontend.md`.
 *
 * The child components are mocked to markers so the assertions read the page's
 * composition decision directly; the real store drives the seed effect.
 */

const state = vi.hoisted(() => ({
  canEdit: true,
  status: "draft" as string,
  live: false,
  triggerActive: null as boolean | null,
  debug: null as string | null,
  clearDebug: vi.fn(),
  catalogLoading: false,
  workflowError: null as Error | null,
  catalogError: null as Error | null,
  noWorkflow: false,
  refetchWorkflow: vi.fn(),
  refetchCatalog: vi.fn(),
  finding: null as HousekeepingFinding | null,
  push: vi.fn(),
}));
const exporting = vi.hoisted(() => ({ mutate: vi.fn(), isPending: false }));
const actions = vi.hoisted(() => ({
  update: { mutate: vi.fn() },
  setActive: { mutate: vi.fn(), isPending: false },
  saveSettings: {
    mutate: vi.fn((_input: unknown, options?: { onSuccess?: () => void }) =>
      options?.onSuccess?.(),
    ),
    isPending: false,
  },
  archive: { mutate: vi.fn() },
  remove: {
    mutate: vi.fn((_id: string, options?: { onSuccess?: () => void; onSettled?: () => void }) => {
      options?.onSuccess?.();
      options?.onSettled?.();
    }),
    isPending: false,
  },
}));

vi.mock("next/navigation", async (importOriginal) => ({
  ...(await importOriginal<typeof import("next/navigation")>()),
  useRouter: () => ({ push: state.push }),
  usePathname: () => "/workflows/w1",
  useParams: () => ({ id: "w1" }),
}));

const WORKFLOW: WorkflowDetail = {
  id: "w1",
  slug: "w",
  name: "My Workflow",
  description: null,
  status: "draft",
  visibility: "org",
  owner_user_id: null,
  current_version_id: null,
  live_trigger: null,
  tags: [],
  trigger_active: null,
  draft_revision: 3,
  entry_node: null,
  step_count: 0,
  last_run: null,
  created_at: null,
  updated_at: null,
  draft_graph: null,
  can_edit: true,
  settings: {
    timezone: "UTC",
    default_deadline_seconds: null,
    error_workflow_id: null,
    run_retention_days: null,
    keep_succeeded_runs: true,
    max_concurrent_runs: null,
    run_budget_usd: null,
    monthly_budget_usd: null,
    error_workflow_run_as: null,
  },
};

const SHARING: ResourceSharing = {
  resource_type: "workflow",
  resource_id: WORKFLOW.id,
  owner_user_id: null,
  visibility: "org",
  grants: [],
};

vi.mock("@/lib/api-client", () => ({ apiClient: { get: vi.fn(), patch: vi.fn(), post: vi.fn() } }));

vi.mock("@/hooks/use-housekeeping-findings", async () => ({
  ...(await vi.importActual<typeof import("@/hooks/use-housekeeping-findings")>(
    "@/hooks/use-housekeeping-findings",
  )),
  useHousekeepingFindings: () => ({
    findingFor: (_type: string, id: string) =>
      state.finding?.resource_id === id ? state.finding : undefined,
  }),
  useHousekeepingDecisions: () => ({ snooze: { mutateAsync: vi.fn() } }),
}));
vi.mock("@/components/housekeeping/usage-card", () => ({
  UsageCard: ({ resourceId }: { resourceId: string }) => (
    <div data-testid="usage-card" data-resource={resourceId} />
  ),
}));

vi.mock("@/hooks", async () => ({
  useSharing: (await import("@/hooks/use-sharing")).useSharing,
  useMembers: () => ({ members: [] }),
  useGroups: () => ({ groups: [] }),
  useWorkflowTableDrift: () => undefined,
  useWorkflow: () => ({
    // What the server answers: `can_edit` is this caller's reach to this
    // workflow, and false for an archived one whatever the role.
    workflow: state.noWorkflow
      ? undefined
      : {
          ...WORKFLOW,
          status: state.status,
          can_edit: state.canEdit && state.status !== "archived",
          current_version_id: state.live ? "v1" : null,
          trigger_active: state.triggerActive,
          tags: ["sales"],
        },
    isLoading: false,
    error: state.workflowError,
    refetch: state.refetchWorkflow,
    saveDraft: { mutateAsync: vi.fn() },
    publish: { mutateAsync: vi.fn() },
    restore: { mutateAsync: vi.fn() },
  }),
  useNodeCatalog: () => ({
    nodes: [],
    isLoading: state.catalogLoading,
    error: state.catalogError,
    refetch: state.refetchCatalog,
  }),
  useWorkflowActions: () => actions,
  useWorkflowVersion: () => ({ version: undefined }),
  useWorkflowExport: () => exporting,
  useUrlState: () => [state.debug, state.clearDebug],
}));

vi.mock("@/components/workflows/canvas", () => ({
  WorkflowCanvas: ({ readOnly = false }: { readOnly?: boolean }) => (
    <div data-testid="canvas" data-readonly={String(readOnly)} />
  ),
  LiveRunStop: () => null,
  LiveRun: ({
    runId,
    onClose,
    onContinued,
    children,
  }: {
    runId: string | null;
    onClose: () => void;
    onContinued: (runId: string) => void;
    children: ReactNode;
  }) =>
    runId === null ? (
      children
    ) : (
      <div data-testid="live-run" data-run={runId}>
        <button type="button" onClick={onClose}>
          hide
        </button>
        <button type="button" onClick={() => onContinued("run-2")}>
          continue
        </button>
        {children}
      </div>
    ),
}));
vi.mock("@/components/workflows/node-editor", () => ({
  NodeEditorDialog: ({ readOnly = false }: { readOnly?: boolean }) => (
    <div data-testid="node-editor" data-readonly={String(readOnly)} />
  ),
  StepDataFeed: () => <div data-testid="step-data-feed" />,
}));
vi.mock("@/components/workflows/editor", () => ({
  ConflictBanner: () => <div data-testid="conflict-banner" />,
  WorkflowSettingsForm: ({ onSave }: { onSave: (settings: unknown) => void }) => (
    <button type="button" onClick={() => onSave({ timezone: "Asia/Tokyo" })}>
      save settings
    </button>
  ),
  DebugRun: ({ runId, onDone }: { runId: string; onDone: () => void }) => (
    <button type="button" data-testid="debug-run" data-run={runId} onClick={onDone}>
      debug
    </button>
  ),
  PublishDialog: () => <div data-testid="publish-dialog" />,
  DraftAutosave: () => <div data-testid="draft-autosave" />,
  ChatButton: ({ onStarted }: { onStarted: (runId: string) => void }) => (
    <button type="button" data-testid="chat-button" onClick={() => onStarted("run-chat")}>
      chat
    </button>
  ),
  RunButton: ({ onStarted }: { onStarted: (runId: string) => void }) => (
    <button type="button" data-testid="run-button" onClick={() => onStarted("run-1")}>
      run
    </button>
  ),
  VersionHistory: ({ onRestore }: { onRestore?: unknown }) => (
    <div data-testid="version-history" data-restorable={String(onRestore !== undefined)} />
  ),
  WorkflowSummary: ({ editing }: { editing: boolean }) => (
    <aside data-testid="workflow-summary" data-editing={String(editing)} />
  ),
  useRestoreVersion: () => vi.fn(),
}));

// The page reads its route params with `use()`, so the first render suspends and
// the tree only exists after that promise settles — awaited here.
async function renderPage(client = new QueryClient()) {
  await act(async () => {
    render(
      <QueryClientProvider client={client}>
        <Suspense fallback={null}>
          <WorkflowEditorPage params={Promise.resolve({ id: "w1" })} />
        </Suspense>
      </QueryClientProvider>,
    );
  });
}

/** History lives in a sheet the header's button opens. */
async function openHistory() {
  await userEvent.click(await screen.findByRole("button", { name: "More" }));
  await userEvent.click(screen.getByRole("menuitem", { name: "Versions" }));
}

beforeEach(() => {
  state.canEdit = true;
  state.status = "draft";
  state.debug = null;
  state.clearDebug.mockReset();
  state.live = false;
  state.triggerActive = null;
  state.catalogLoading = false;
  state.workflowError = null;
  state.catalogError = null;
  state.noWorkflow = false;
  state.finding = null;
  vi.clearAllMocks();
  vi.mocked(apiClient.get)
    .mockReset()
    .mockImplementation(async (path) =>
      path === "/workflow-runs" ? { items: [], total: 0 } : SHARING,
    );
});

afterEach(() => {
  useWorkflowEditorStore.getState().teardown();
});

describe("the workflow editor page permission gate", () => {
  it("draws no canvas until the step catalog it is drawn from has loaded", async () => {
    state.catalogLoading = true;
    await renderPage();
    expect(screen.queryByTestId("canvas")).toBeNull();
  });

  it.each(["workflow", "catalog"] as const)(
    "offers recovery when the %s cannot load",
    async (kind) => {
      if (kind === "workflow") {
        state.noWorkflow = true;
        state.workflowError = new Error("Workflow unavailable");
      } else {
        state.catalogError = new Error("Catalog unavailable");
      }
      await renderPage();
      expect(screen.queryByTestId("canvas")).toBeNull();
      expect(
        screen.getByText(kind === "workflow" ? "Workflow unavailable" : "Catalog unavailable"),
      ).toBeVisible();
      await userEvent.click(screen.getByRole("button", { name: "Retry" }));
      expect(state.refetchWorkflow).toHaveBeenCalledOnce();
      expect(state.refetchCatalog).toHaveBeenCalledOnce();
    },
  );

  it("keeps the cached canvas mounted after a background workflow read fails", async () => {
    state.workflowError = new Error("Refresh failed");
    await renderPage();
    expect(screen.getByTestId("canvas")).toBeVisible();
    expect(screen.getByText("Refresh failed")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(state.refetchWorkflow).toHaveBeenCalledOnce();
  });

  it("gives an editor the full editor", async () => {
    state.canEdit = true;
    await renderPage();

    const canvas = await screen.findByTestId("canvas");
    expect(canvas).toHaveAttribute("data-readonly", "false");
    expect(screen.getByTestId("publish-dialog")).toBeInTheDocument();
    expect(screen.getByTestId("draft-autosave")).toBeInTheDocument();
    expect(screen.getByTestId("run-button")).toBeInTheDocument();
    expect(screen.getByTestId("node-editor")).toHaveAttribute("data-readonly", "false");
    expect(screen.getByTestId("conflict-banner")).toBeInTheDocument();
    await openHistory();
    expect(screen.getByTestId("version-history")).toHaveAttribute("data-restorable", "true");
  });

  it("puts the summary beside the canvas, in the editor's own row, so the canvas narrows for it", async () => {
    state.canEdit = true;
    await renderPage();

    const summary = await screen.findByTestId("workflow-summary");
    expect(summary).toHaveAttribute("data-editing", "true");
    const editor = summary.parentElement;
    expect(editor).toHaveAttribute("data-workflow-editor");
    expect(editor?.firstElementChild).toContainElement(screen.getByTestId("canvas"));
  });

  it("lets a starter choose an external run after an initially empty page", async () => {
    state.canEdit = false;
    const first = {
      id: "first-external",
      workflow_id: "w1",
      status: "running",
      can_cancel: true,
      triggered_by: "webhook",
      retry_of_run_id: null,
    };
    const second = { ...first, id: "second-external", triggered_by: "schedule" };
    vi.mocked(apiClient.get)
      .mockResolvedValueOnce({ items: [], total: 0 })
      .mockResolvedValue({ items: [first, second], total: 2 });
    vi.mocked(apiClient.post).mockResolvedValue({ ...second, status: "cancelled" });
    await renderPage();

    expect(screen.queryByTestId("live-run")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Active runs" })).not.toBeInTheDocument();
    await userEvent.click(
      await screen.findByRole("button", { name: "Active runs" }, { timeout: 3000 }),
    );
    const scheduled = screen.getByRole("link", { name: "second-e" }).closest("li")!;
    expect(within(scheduled).getByText("Schedule")).toBeInTheDocument();
    await userEvent.click(within(scheduled).getByRole("button", { name: "Cancel run" }));
    expect(apiClient.post).toHaveBeenCalledExactlyOnceWith("/workflow-runs/second-external/cancel");
    expect(screen.queryByTestId("live-run")).not.toBeInTheDocument();
  });

  it("finds a cancellable run beyond the first page of active runs", async () => {
    const starterRun = {
      id: "starter-run",
      workflow_id: "w1",
      status: "waiting_approval",
      triggered_by: "api",
      retry_of_run_id: null,
      can_cancel: true,
    };
    const firstPage = Array.from({ length: RUN_HISTORY_PAGE }, (_, index) => ({
      ...starterRun,
      id: `other-${index}`,
      can_cancel: false,
    }));
    vi.mocked(apiClient.get).mockImplementation(async (path, options) => {
      if (path !== "/workflow-runs") return SHARING;
      const skip = new URLSearchParams(options?.params).get("skip");
      return { items: skip === "0" ? firstPage : [starterRun], total: RUN_HISTORY_PAGE + 1 };
    });
    vi.mocked(apiClient.post).mockResolvedValue({ ...starterRun, status: "cancelled" });
    await renderPage();
    const user = userEvent.setup();
    const activeRuns = await screen.findByRole("button", { name: "Active runs" });
    await user.click(activeRuns);
    expect(screen.getByText("No runs on this page can be cancelled.")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Next page" }));
    expect(await screen.findByRole("button", { name: "Cancel run" })).toBeVisible();
    await user.keyboard("{Escape}");
    await user.click(activeRuns);
    expect(screen.getByText("No runs on this page can be cancelled.")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Next page" }));
    await user.click(await screen.findByRole("button", { name: "Cancel run" }));
    expect(apiClient.post).toHaveBeenCalledExactlyOnceWith("/workflow-runs/starter-run/cancel");
  });

  it("identifies the only active run before cancelling while the canvas shows a finished run", async () => {
    const earlier = {
      id: "run-1",
      workflow_id: "w1",
      status: "running",
      triggered_by: "api",
      retry_of_run_id: null,
      can_cancel: true,
    };
    const scheduled = { ...earlier, id: "scheduled-run", triggered_by: "schedule" };
    let active = earlier;
    vi.mocked(apiClient.get).mockImplementation(async (path) =>
      path === "/workflow-runs" ? { items: [active], total: 1 } : SHARING,
    );
    vi.mocked(apiClient.post).mockResolvedValue({ ...scheduled, status: "cancelled" });
    const client = new QueryClient();
    await renderPage(client);
    await userEvent.click(await screen.findByTestId("run-button"));
    await screen.findByRole("button", { name: "Active runs" });

    active = scheduled;
    await act(async () => {
      client.setQueryData(qk.workflows.run(earlier.id), { ...earlier, status: "succeeded" });
      await client.invalidateQueries({ queryKey: qk.workflows.runs("w1") });
    });
    expect(screen.getByTestId("live-run")).toHaveAttribute("data-run", earlier.id);
    expect(screen.queryByRole("button", { name: "Cancel run" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Active runs" }));
    const row = (await screen.findByRole("link", { name: "schedule" })).closest("li")!;
    expect(within(row).getByText("Schedule")).toBeVisible();
    expect(apiClient.post).not.toHaveBeenCalled();
    await userEvent.click(within(row).getByRole("button", { name: "Cancel run" }));
    expect(apiClient.post).toHaveBeenCalledExactlyOnceWith("/workflow-runs/scheduled-run/cancel");
  });

  it("shows a run started from Run on the canvas until it is hidden", async () => {
    const live = {
      id: "run-1",
      workflow_id: "w1",
      status: "running",
      triggered_by: "api",
      retry_of_run_id: null,
      can_cancel: true,
    };
    vi.mocked(apiClient.get).mockResolvedValue({ items: [live], total: 1 });
    vi.mocked(apiClient.post).mockResolvedValue({ ...live, status: "cancelled" });
    await renderPage();
    await userEvent.click(await screen.findByTestId("run-button"));
    expect(screen.getByTestId("live-run")).toHaveAttribute("data-run", "run-1");
    expect(screen.getByTestId("canvas")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "hide" }));
    expect(screen.queryByTestId("live-run")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Active runs" }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel run" }));
    expect(apiClient.post).toHaveBeenCalledExactlyOnceWith("/workflow-runs/run-1/cancel");
  });

  it("shows the run a Continue started in place of the one it continued", async () => {
    state.canEdit = true;
    await renderPage();
    await userEvent.click(await screen.findByTestId("run-button"));
    await userEvent.click(screen.getByRole("button", { name: "continue" }));

    expect(screen.getByTestId("live-run")).toHaveAttribute("data-run", "run-2");
  });

  it("lets an editor switch to the read-only editor and back", async () => {
    state.canEdit = true;
    await renderPage();

    await userEvent.click(await screen.findByRole("button", { name: "More" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Switch to view only" }));
    expect(screen.getByTestId("canvas")).toHaveAttribute("data-readonly", "true");
    expect(screen.getByTestId("node-editor")).toHaveAttribute("data-readonly", "true");
    expect(screen.queryByTestId("publish-dialog")).not.toBeInTheDocument();
    expect(screen.queryByTestId("run-button")).not.toBeInTheDocument();
    expect(screen.queryByTestId("chat-button")).not.toBeInTheDocument();
    // An edit still being saved is not dropped by looking.
    expect(screen.getByTestId("draft-autosave")).toBeInTheDocument();
    expect(screen.getByTestId("conflict-banner")).toBeInTheDocument();
    await openHistory();
    expect(screen.getByTestId("version-history")).toHaveAttribute("data-restorable", "false");
    await userEvent.click(screen.getByRole("button", { name: /close/i }));

    await userEvent.click(screen.getByRole("button", { name: "More" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Switch to editing" }));
    expect(screen.getByTestId("canvas")).toHaveAttribute("data-readonly", "false");
    expect(screen.getByTestId("publish-dialog")).toBeInTheDocument();
  });

  it("gives a view-only caller a read-only editor with no edit chrome", async () => {
    state.canEdit = false;
    await renderPage();
    // Already read-only: nothing to switch.
    expect(screen.queryByRole("button", { name: "Switch to view only" })).not.toBeInTheDocument();

    const canvas = await screen.findByTestId("canvas");
    expect(canvas).toHaveAttribute("data-readonly", "true");
    // No autosave/publish and no conflict banner; a step's settings open read-only.
    expect(screen.queryByTestId("publish-dialog")).not.toBeInTheDocument();
    expect(screen.queryByTestId("draft-autosave")).not.toBeInTheDocument();
    expect(screen.getByTestId("node-editor")).toHaveAttribute("data-readonly", "true");
    expect(screen.queryByTestId("conflict-banner")).not.toBeInTheDocument();
    // The summary still describes the workflow, with no checklist to keep.
    expect(screen.getByTestId("workflow-summary")).toHaveAttribute("data-editing", "false");
    // History stays readable, but a version cannot be restored over the draft.
    await openHistory();
    expect(screen.getByTestId("version-history")).toHaveAttribute("data-restorable", "false");
  });

  it("renders an archived workflow read-only even for a caller who could edit it", async () => {
    // The backend's `_ensure_editable` rejects every write to an archived
    // workflow, so an editor-role caller still takes the read-only path — Add step,
    // actions, autosave and publish must not mount to 403 (#1787).
    state.canEdit = true;
    state.status = "archived";
    await renderPage();

    const canvas = await screen.findByTestId("canvas");
    expect(canvas).toHaveAttribute("data-readonly", "true");
    expect(screen.queryByTestId("publish-dialog")).not.toBeInTheDocument();
    expect(screen.queryByTestId("draft-autosave")).not.toBeInTheDocument();
    expect(screen.getByTestId("node-editor")).toHaveAttribute("data-readonly", "true");
    expect(screen.queryByTestId("conflict-banner")).not.toBeInTheDocument();
    await openHistory();
    expect(screen.getByTestId("version-history")).toHaveAttribute("data-restorable", "false");
  });

  it("closes the history sheet again", async () => {
    await renderPage();
    await openHistory();
    await userEvent.click(screen.getByRole("button", { name: /close/i }));
    expect(screen.queryByTestId("version-history")).not.toBeInTheDocument();
  });
});

describe("the workflow editor page header", () => {
  it("exports the workflow as a file named by its handle", async () => {
    await renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "More" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Export an older workflow file" }));
    expect(exporting.mutate).toHaveBeenCalledWith({ id: "w1", slug: "w" });
  });

  it("opens the workflow's log from More", async () => {
    await renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "More" }));
    expect(screen.getByRole("menuitem", { name: "Logs" })).toHaveAttribute(
      "href",
      "/workflows/w1/logs",
    );
  });

  it("keeps how it starts one click away, in More", async () => {
    await renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "More" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Trigger" }));
    expect(await screen.findByRole("heading", { name: "Trigger" })).toBeInTheDocument();
  });

  it("keeps the header focused on the canvas and edits the name and description in Settings", async () => {
    await renderPage();
    expect(await screen.findByRole("heading", { name: "My Workflow" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Tag" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "More" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Settings" }));
    const name = screen.getByRole("textbox", { name: "Workflow name" });
    fireEvent.change(name, { target: { value: "Lead intake" } });
    fireEvent.blur(name);
    expect(actions.update.mutate).toHaveBeenCalledWith(
      {
        id: "w1",
        update: { name: "Lead intake" },
      },
      expect.anything(),
    );
    const description = screen.getByRole("textbox", { name: "Description" });
    fireEvent.change(description, { target: { value: "Scores new leads" } });
    fireEvent.blur(description);
    expect(actions.update.mutate).toHaveBeenCalledWith({
      id: "w1",
      update: { description: "Scores new leads" },
    });
  });

  it("offers a reader no description where there is none", async () => {
    state.canEdit = false;
    await renderPage();
    await screen.findByTestId("canvas");
    expect(screen.queryByText("Add a description")).not.toBeInTheDocument();
  });

  it("tags the workflow and takes a tag off", async () => {
    await renderPage();
    await userEvent.click(screen.getByRole("button", { name: "More" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Settings" }));

    await userEvent.click(await screen.findByRole("button", { name: "Remove sales" }));
    expect(actions.update.mutate).toHaveBeenCalledWith({ id: "w1", update: { tags: [] } });

    await userEvent.click(screen.getByRole("button", { name: "Tag" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Tag" }), "  Nightly {Enter}");
    expect(actions.update.mutate).toHaveBeenLastCalledWith({
      id: "w1",
      update: { tags: ["sales", "nightly"] },
    });
  });

  it("switches a live workflow's trigger from the header", async () => {
    state.live = true;
    state.triggerActive = true;
    await renderPage();

    await userEvent.click(await screen.findByRole("switch"));

    expect(actions.setActive.mutate).toHaveBeenCalledWith({ id: "w1", active: false });
  });

  it("shows a reader the trigger's state without a switch, a name they cannot edit", async () => {
    state.canEdit = false;
    state.live = true;
    state.triggerActive = false;
    await renderPage();

    expect(await screen.findByText("Paused")).toBeInTheDocument();
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "My Workflow" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove sales" })).not.toBeInTheDocument();
  });
});

describe("debugging a past run in the editor", () => {
  it("brings the run's data in when an editor opens it with ?debug=, and drops the request", async () => {
    state.debug = "run-9";
    await renderPage();

    const debug = screen.getByTestId("debug-run");
    expect(debug).toHaveAttribute("data-run", "run-9");
    await userEvent.click(debug);
    expect(state.clearDebug).toHaveBeenCalledWith(null);
  });

  it("does nothing for a caller who cannot edit", async () => {
    state.debug = "run-9";
    state.canEdit = false;
    await renderPage();

    expect(screen.queryByTestId("debug-run")).toBeNull();
  });
});

describe("a workflow's settings", () => {
  it("explains an empty name without pretending it was autosaved", async () => {
    await renderPage();
    await userEvent.click(screen.getByRole("button", { name: "More" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Settings" }));
    const name = screen.getByRole("textbox", { name: "Workflow name" });
    fireEvent.change(name, { target: { value: "   " } });
    fireEvent.blur(name);
    expect(name).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByText("Enter a name for this workflow.")).toBeVisible();
    expect(actions.update.mutate).not.toHaveBeenCalled();
    fireEvent.change(name, { target: { value: "Renamed" } });
    fireEvent.blur(name);
    expect(name).not.toHaveAttribute("aria-invalid", "true");
    expect(actions.update.mutate).toHaveBeenCalledWith(
      { id: "w1", update: { name: "Renamed" } },
      expect.anything(),
    );
  });

  async function openSettings() {
    await userEvent.click(screen.getByRole("button", { name: "More" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Settings" }));
  }

  beforeEach(() => {
    vi.mocked(apiClient.get).mockImplementation(async (path) =>
      path === "/workflow-runs" ? { items: [], total: 0 } : SHARING,
    );
  });

  it("opens from the header and saves what the form hands over, then closes", async () => {
    await renderPage();
    await openSettings();
    await userEvent.click(screen.getByRole("button", { name: "save settings" }));

    expect(actions.saveSettings.mutate).toHaveBeenCalledWith(
      { id: "w1", settings: { timezone: "Asia/Tokyo" } },
      expect.anything(),
    );
    expect(screen.queryByRole("button", { name: "save settings" })).toBeNull();
  });

  it("changes general access in both directions without saving workflow settings", async () => {
    const client = new QueryClient();
    const detail = qk.workflows.detail(WORKFLOW.id);
    const list = qk.workflows.list();
    client.setQueryData(detail, WORKFLOW);
    client.setQueryData(list, [WORKFLOW]);
    const catalog = [...qk.workflows.all(), "nodes"];
    client.setQueryData(catalog, ["unrelated node catalog"]);

    let sharing = SHARING;
    vi.mocked(apiClient.get).mockImplementation(async (path) =>
      path === "/workflow-runs" ? { items: [], total: 0 } : sharing,
    );
    vi.mocked(apiClient.patch).mockImplementation(async (_path, body) => {
      sharing = { ...sharing, visibility: (body as { visibility: Visibility }).visibility };
      return sharing;
    });

    await renderPage(client);
    expect(apiClient.get).not.toHaveBeenCalledWith("/workflows/w1/sharing");
    await openSettings();
    expect(screen.getByRole("region", { name: "Access" })).toBeInTheDocument();

    const select = await screen.findByRole("combobox", { name: "General access" });
    expect(select).toHaveTextContent("Everyone in the organization");
    expect(apiClient.get).toHaveBeenCalledWith("/workflows/w1/sharing");

    async function chooseAccess(label: string) {
      await waitFor(() => expect(select).toBeEnabled());
      await userEvent.click(select);
      await userEvent.click(await screen.findByRole("option", { name: label }));
    }

    await chooseAccess("Only people with access");
    expect(await screen.findByText(/roles that can access all workflows/)).toBeInTheDocument();
    expect(client.getQueryState(detail)?.isInvalidated).toBe(true);
    expect(client.getQueryState(list)?.isInvalidated).toBe(true);
    expect(client.getQueryState(catalog)?.isInvalidated).toBe(false);

    await chooseAccess("Everyone in the organization");
    expect(
      await screen.findByText("Everyone in the organization who can view workflows at all."),
    ).toBeInTheDocument();
    expect(vi.mocked(apiClient.patch).mock.calls).toEqual([
      ["/workflows/w1/sharing/visibility", { visibility: "private" }],
      ["/workflows/w1/sharing/visibility", { visibility: "org" }],
    ]);
    expect(actions.update.mutate).not.toHaveBeenCalled();
    expect(actions.saveSettings.mutate).not.toHaveBeenCalled();
  });

  it("shows access without sharing controls to a viewer", async () => {
    state.canEdit = false;
    await renderPage();
    await openSettings();

    expect(await screen.findByRole("combobox", { name: "General access" })).toBeDisabled();
    expect(
      screen.queryByRole("combobox", { name: "Add a person or group" }),
    ).not.toBeInTheDocument();
    expect(apiClient.patch).not.toHaveBeenCalled();
  });
});

function suggestion(reason: string): HousekeepingFinding {
  return {
    id: "f1",
    resource_type: "workflow",
    resource_id: "w1",
    resource_name: "My Workflow",
    rule: reason,
    reason_key: reason,
    params: { days: 74 },
    estimated_monthly_usd: null,
    personal: false,
    evidence_as_of: "2026-12-01T00:00:00Z",
    first_seen_at: "2026-11-01T00:00:00Z",
    snoozed_until: null,
  };
}

describe("housekeeping on the workflow editor", () => {
  it("badges a workflow nothing starts and archives it from the review menu", async () => {
    state.live = true;
    state.status = "published";
    state.finding = suggestion("no_run");
    await renderPage();

    expect(await screen.findByText("No run in 74 days")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Review" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Archive" }));

    expect(actions.archive.mutate).toHaveBeenCalledWith("w1");
  });

  it("deletes a draft nobody published after a plain confirmation, then leaves for the list", async () => {
    state.finding = suggestion("never_published");
    await renderPage();

    await userEvent.click(await screen.findByRole("button", { name: "Review" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Delete…" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).queryByRole("textbox")).toBeNull();
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));

    expect(actions.remove.mutate).toHaveBeenCalledWith("w1", expect.anything());
    expect(state.push).toHaveBeenCalledWith("/workflows");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("closes the delete confirmation without deleting", async () => {
    state.finding = suggestion("never_published");
    await renderPage();

    await userEvent.click(await screen.findByRole("button", { name: "Review" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Delete…" }));
    await userEvent.click(await screen.findByRole("button", { name: "Cancel" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(actions.remove.mutate).not.toHaveBeenCalled();
  });

  it("shows no suggestion to a caller who may not edit it", async () => {
    state.canEdit = false;
    state.finding = suggestion("never_published");
    await renderPage();

    await screen.findByRole("heading", { name: "My Workflow" });
    expect(screen.queryByText("Never published")).toBeNull();
    expect(screen.queryByRole("button", { name: "Review" })).toBeNull();
  });

  it("drops a suggestion to delete once the workflow is restored", async () => {
    state.finding = suggestion("archived_long");
    await renderPage();

    await screen.findByRole("heading", { name: "My Workflow" });
    expect(screen.queryByRole("button", { name: "Review" })).toBeNull();
  });

  it("shows an editor the Usage card in Settings", async () => {
    vi.mocked(apiClient.get).mockResolvedValue(SHARING);
    await renderPage();
    await userEvent.click(screen.getByRole("button", { name: "More" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Settings" }));

    expect(await screen.findByTestId("usage-card")).toHaveAttribute("data-resource", "w1");
  });

  it("shows a reader no Usage card in Settings", async () => {
    vi.mocked(apiClient.get).mockResolvedValue(SHARING);
    state.canEdit = false;
    await renderPage();
    await userEvent.click(screen.getByRole("button", { name: "More" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Settings" }));

    await screen.findByRole("combobox", { name: "General access" });
    expect(screen.queryByTestId("usage-card")).toBeNull();
  });
});
