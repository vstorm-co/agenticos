import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { apiClient } from "@/lib/api-client";
import type { ReactNode } from "react";
import { fireEvent, render as renderRaw, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { WorkflowRunRead } from "@/lib/workflows/types";
import { formatDateTime } from "@/lib/utils";

import { RunHistory } from "./run-history";

function render(ui: ReactNode) {
  const client = new QueryClient();
  const result = renderRaw(ui, {
    wrapper: ({ children }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  });
  const filters = screen.queryByRole("button", { name: /^Filters/ });
  if (filters?.getAttribute("aria-expanded") === "false") fireEvent.click(filters);
  return result;
}

vi.mock("@/lib/api-client", () => ({ apiClient: { post: vi.fn() } }));

const push = vi.fn();
vi.mock("next/navigation", async (original) => ({
  ...(await original<typeof import("next/navigation")>()),
  useRouter: () => ({ push }),
}));

const url = vi.hoisted(() => ({ values: {} as Record<string, string | null>, set: vi.fn() }));
const history = vi.hoisted(() => ({
  runs: [] as WorkflowRunRead[],
  total: 0,
  error: null as Error | null,
  refetch: vi.fn(),
  query: vi.fn(),
  isLoading: false,
  isPlaceholderData: false,
}));
vi.mock("@/hooks", () => ({
  useUrlState: (key: string) => [
    url.values[key] ?? null,
    (value: string | null) => url.set(key, value),
  ],
  useRunHistory: (query: unknown) => {
    history.query(query);
    return {
      runs: history.runs,
      total: history.total,
      isLoading: history.isLoading,
      isPlaceholderData: history.isPlaceholderData,
      error: history.error,
      refetch: history.refetch,
    };
  },
  useWorkflows: () => ({ workflows: [{ id: "wf", name: "Lead intake" }] }),
  useNodeCatalog: () => ({ nodes: [{ id: "data.map", name: "Map fields" }] }),
}));

function run(overrides: Partial<WorkflowRunRead> = {}): WorkflowRunRead {
  return {
    id: "r1",
    workflow_id: "wf",
    workflow_version_id: null,
    mode: "test",
    status: "failed",
    triggered_by: "api",
    budget_limit: null,
    spent_cost: 0,
    cost_is_partial: false,
    deadline_at: null,
    paused_reason: null,
    error: null,
    output: null,
    root_run_id: "r1",
    causation_run_id: null,
    retry_of_run_id: null,
    depth: 0,
    can_cancel: false,
    started_at: null,
    ended_at: null,
    created_at: null,
    ...overrides,
  };
}

const viewport = vi.hoisted(() => ({ phone: false }));
vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: () => viewport.phone }));

beforeEach(() => {
  viewport.phone = false;
  url.values = {};
  url.set.mockReset();
  push.mockReset();
  history.runs = [];
  history.isLoading = false;
  history.total = 0;
  history.error = null;
  history.refetch.mockReset();
});

describe("RunHistory", () => {
  it("uses the short run ID when the workflow or continued step is unavailable", () => {
    viewport.phone = true;
    const started = "2026-10-28T13:15:00Z";
    const id = "12345678-1234-4321-afed-123456789abc";
    history.runs = [
      run({
        id,
        workflow_id: "missing",
        started_at: started,
        retry_of_run_id: "old",
        tested_step: { node_id: "n1", definition_id: null, label: null, continued: true },
      }),
    ];
    history.total = 1;
    const view = renderRaw(<RunHistory />);
    const link = screen.getByRole("link", { name: /Run 12345678.*Failed/ });
    expect(link).toHaveTextContent("Draft (test) · continued");
    expect(link).toHaveTextContent(formatDateTime(started, "en"));
    expect(link).toHaveAttribute("href", `/workflows/missing/runs/${id}`);
    expect(screen.getByText("retry")).toBeVisible();
    expect(screen.getByRole("link", { name: "Run old" })).toHaveAttribute(
      "href",
      "/workflows/missing/runs/old",
    );

    view.rerender(<RunHistory workflowId="missing" />);
    expect(screen.queryByText("Run 12345678")).toBeNull();
    expect(screen.getByText(formatDateTime(started, "en"))).toBeVisible();
  });

  it("keeps a pending history separate from an empty one and shows the start time on arrival", () => {
    history.isLoading = true;
    const view = render(<RunHistory />);
    expect(screen.getByRole("table")).toHaveAttribute("aria-busy", "true");
    expect(screen.queryByText("No runs yet")).toBeNull();

    const started = "2026-10-28T13:15:00Z";
    history.isLoading = false;
    history.runs = [run({ workflow_id: "missing", started_at: started })];
    history.total = 1;
    view.rerender(<RunHistory />);
    expect(screen.getByText(formatDateTime(started, "en"))).toBeVisible();
    expect(screen.getByRole("cell", { name: /Workflow.*—/ })).toBeVisible();
  });

  it("uses compact links for all workflows on a phone and cards for an individual history", async () => {
    viewport.phone = true;
    const id = "12345678-1234-4321-afed-123456789abc";
    history.runs = [run({ id })];
    history.total = 1;
    const user = userEvent.setup();
    const view = renderRaw(<RunHistory />);
    expect(screen.getByRole("link", { name: /Lead intake/ })).toHaveAttribute(
      "href",
      "/workflows/wf/runs/" + id,
    );
    await user.click(screen.getByRole("button", { name: "Copy full ID for run 12345678" }));
    expect(await navigator.clipboard.readText()).toBe(id);
    expect(push).not.toHaveBeenCalled();
    view.rerender(<RunHistory workflowId="wf" />);
    expect(screen.queryByRole("columnheader")).toBeNull();
    expect(screen.queryByText("Lead intake")).toBeNull();
    expect(screen.getByRole("button", { name: "Copied to clipboard" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /12345678.*Failed/i })).toHaveAttribute(
      "href",
      "/workflows/wf/runs/" + id,
    );
  });

  it("lists every workflow's runs with the workflow each belongs to, and opens one", async () => {
    history.runs = [run(), run({ id: "r2", retry_of_run_id: "r1", status: "succeeded" })];
    history.total = 2;
    render(<RunHistory />);
    expect(screen.queryByRole("button", { name: "Full screen" })).not.toBeInTheDocument();

    expect(screen.getAllByText("Lead intake")).toHaveLength(2);
    expect(screen.getByText("retry")).toBeTruthy();
    await userEvent.click(screen.getAllByText("Lead intake")[0] as HTMLElement);
    expect(push).toHaveBeenCalledWith("/workflows/wf/runs/r1");
  });

  it.each([undefined, "wf"])(
    "cancels the chosen live row without opening it (%s)",
    async (workflowId) => {
      const selected = run({ id: "selected", status: "waiting_for_user", can_cancel: true });
      history.runs = [
        run({ id: "other", status: "running", can_cancel: true }),
        selected,
        run({ id: "denied", status: "running" }),
        run({ id: "ended", can_cancel: true }),
      ];
      history.total = 4;
      vi.mocked(apiClient.post)
        .mockClear()
        .mockResolvedValue({ ...selected, status: "cancelled" });
      render(<RunHistory workflowId={workflowId} />);
      expect(screen.getAllByRole("button", { name: "Cancel run" })).toHaveLength(2);
      const cancelButtonForRun = (runId: string) =>
        within(
          screen.getByText(runId, { selector: "code" }).closest("tr") as HTMLElement,
        ).getByRole("button", {
          name: "Cancel run",
        });

      const user = userEvent.setup();
      cancelButtonForRun("selected").focus();
      await user.keyboard(workflowId === undefined ? "{Enter}" : " ");
      expect(apiClient.post).toHaveBeenCalledExactlyOnceWith("/workflow-runs/selected/cancel");
      expect(push).not.toHaveBeenCalled();
      await user.click(cancelButtonForRun("other"));
      expect(apiClient.post).toHaveBeenLastCalledWith("/workflow-runs/other/cancel");
      expect(push).not.toHaveBeenCalled();
    },
  );

  it("offers no cancellation on the previous rows while a new filter or page loads", () => {
    history.runs = [run({ id: "live", status: "running", can_cancel: true })];
    history.total = 1;
    history.isPlaceholderData = true;
    try {
      render(<RunHistory workflowId="wf" />);
      expect(screen.queryByRole("button", { name: "Cancel run" })).not.toBeInTheDocument();
    } finally {
      history.isPlaceholderData = false;
    }
  });

  it("shows an eight-character run ID and copies the full UUID without activating the row", async () => {
    const id = "12345678-1234-4321-afed-123456789abc";
    history.runs = [run({ id })];
    const user = userEvent.setup();
    render(<RunHistory workflowId="wf" />);

    expect(screen.getByRole("columnheader", { name: "Run ID" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "12345678" })).toHaveAttribute(
      "href",
      `/workflows/wf/runs/${id}`,
    );
    await user.click(screen.getByRole("button", { name: "Copy full ID for run 12345678" }));

    expect(await navigator.clipboard.readText()).toBe(id);
    expect(push).not.toHaveBeenCalled();
  });

  it("links to the originating workflow run without activating the child row", async () => {
    const parent = "abcdef01-1234-4321-afed-123456789abc";
    history.runs = [
      run({
        triggered_by: "workflow_call",
        causation_run_id: parent,
        causing_run: { run_id: parent, workflow_id: "caller", workflow_name: "Contact intake" },
      }),
    ];
    render(<RunHistory />);

    const source = screen.getByRole("link", { name: "Contact intake · abcdef01" });
    expect(source).toHaveAttribute("href", `/workflows/caller/runs/${parent}`);
    expect(source.closest("td")).toHaveTextContent("Called by Contact intake");
    const click = new MouseEvent("click", { bubbles: true, cancelable: true });
    click.preventDefault();
    fireEvent(source, click);
    expect(push).not.toHaveBeenCalled();
  });

  it("distinguishes trigger types, unavailable origins and retried runs", () => {
    history.runs = [
      run({
        id: "failure-child",
        triggered_by: "workflow_failed",
        causation_run_id: "failed-run",
        causing_run: { run_id: "failed-run", workflow_id: "caller", workflow_name: "Intake" },
      }),
      run({ id: "missing", triggered_by: "workflow_call", causation_run_id: "hidden" }),
      run({
        id: "hidden",
        triggered_by: "workflow_failed",
        causation_run_id: "private-run",
        causing_run: null,
      }),
      run({
        id: "table-change",
        triggered_by: "table_updated",
        causation_run_id: "table-write",
        causing_run: { run_id: "table-write", workflow_id: "table", workflow_name: "Update table" },
      }),
      run({ id: "retry", triggered_by: "workflow_call", retry_of_run_id: "old" }),
    ];
    render(<RunHistory workflowId="wf" />);

    const failure = screen.getByRole("link", { name: "Intake · failed-r" });
    expect(failure.closest("td")).toHaveTextContent("Started by the failure of Intake");
    const tableSource = screen.getByRole("link", { name: "Update table · table-wr" });
    expect(tableSource.closest("td")).toHaveTextContent("Record changed · Update table");
    expect(screen.getByText("Another workflow")).toBeInTheDocument();
    expect(screen.getByText("A failed run")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /private/ })).not.toBeInTheDocument();

    const retryLink = screen.getByRole("link", { name: "Run old" });
    const retryRow = retryLink.closest("tr") as HTMLElement;
    expect(retryLink).toHaveAttribute("href", "/workflows/wf/runs/old");
    expect(retryRow).toHaveTextContent("Retry of Run old");
    expect(within(retryRow).queryByText("Another workflow")).not.toBeInTheDocument();
  });

  it("asks the server for what the address filters on, from the first page when one changes", async () => {
    url.values = { status: "failed", mode: "test", trigger: "webhook", page: "2" };
    render(<RunHistory workflowId="wf" />);

    expect(history.query).toHaveBeenLastCalledWith({
      workflowId: "wf",
      status: "failed",
      mode: "test",
      stepTest: false,
      triggeredBy: "webhook",
      page: 2,
    });
    expect(screen.queryByText("Workflow")).toBeNull();
    expect(screen.getByText("No runs match")).toBeTruthy();

    await userEvent.click(screen.getByRole("combobox", { name: "Status" }));
    await userEvent.click(screen.getByRole("option", { name: "Any status" }));
    expect(url.set).toHaveBeenCalledWith("status", null);
    expect(url.set).toHaveBeenCalledWith("page", null);
  });

  it("names a continued run as a test run, never a step test", () => {
    history.runs = [
      run({
        id: "c1",
        tested_step: {
          node_id: "n1",
          label: "Shape the answer",
          definition_id: "data.map",
          continued: true,
        },
      }),
    ];
    render(<RunHistory workflowId="wf" />);

    expect(screen.getByText("Draft (test) · continued from Shape the answer")).toBeTruthy();
    expect(screen.queryByText(/Step test/)).toBeNull();
  });

  it("names the step a step test ran, apart from a test of the whole draft", () => {
    const step = (label: string | null, definition_id: string | null) => ({
      node_id: "n1",
      label,
      definition_id,
    });
    history.runs = [
      run({ id: "r1", tested_step: step("Shape the answer", "data.map") }),
      run({ id: "r2", tested_step: step(null, "data.map") }),
      run({ id: "r3", tested_step: step(null, null) }),
      run({ id: "blank", tested_step: step("   ", "data.map") }),
      run({ id: "r4" }),
      run({ id: "r5", mode: "real" }),
    ];
    render(<RunHistory workflowId="wf" />);

    expect(screen.getByText("Step test · Shape the answer")).toBeTruthy();
    expect(screen.getAllByText("Step test · Map fields")).toHaveLength(2);
    expect(screen.getByText("Step test")).toBeTruthy();
    expect(screen.getByText("Draft (test)")).toBeTruthy();
    expect(screen.getByText("Published")).toBeTruthy();
  });

  it("filters to step tests alone, and leaves a version it does not know unfiltered", async () => {
    url.values = { mode: "step" };
    const { unmount } = render(<RunHistory workflowId="wf" />);
    expect(history.query).toHaveBeenLastCalledWith(
      expect.objectContaining({ mode: "test", stepTest: true }),
    );
    expect(screen.getByText("No runs match")).toBeTruthy();

    await userEvent.click(screen.getByRole("combobox", { name: "Version" }));
    await userEvent.click(screen.getByRole("option", { name: "Published" }));
    expect(url.set).toHaveBeenCalledWith("mode", "real");
    unmount();

    url.values = { mode: "draft" };
    render(<RunHistory workflowId="wf" />);
    const query = history.query.mock.lastCall?.[0] as Record<string, unknown>;
    expect(query.mode).toBeUndefined();
    expect(query.stepTest).toBeUndefined();
    expect(screen.getByText("No runs yet")).toBeTruthy();
  });

  it("narrows to runs started within a window counted back from now", async () => {
    const now = Date.parse("2026-09-30T12:00:00Z");
    vi.spyOn(Date, "now").mockReturnValue(now);
    url.values = { since: "24h" };
    render(<RunHistory workflowId="wf" />);

    expect(history.query).toHaveBeenLastCalledWith(
      expect.objectContaining({ createdAfter: "2026-09-29T12:00:00.000Z" }),
    );
    expect(screen.getByText("No runs match")).toBeTruthy();

    await userEvent.click(screen.getByRole("combobox", { name: "Started by" }));
    expect(screen.getByRole("option", { name: "Another workflow" })).toBeTruthy();
    expect(screen.getByRole("option", { name: "A failed run" })).toBeTruthy();
    await userEvent.keyboard("{Escape}");

    await userEvent.click(screen.getByRole("combobox", { name: "Started" }));
    await userEvent.click(screen.getByRole("option", { name: "Last 7 days" }));
    expect(url.set).toHaveBeenCalledWith("since", "7d");
    expect(url.set).toHaveBeenCalledWith("page", null);
    vi.restoreAllMocks();
  });

  it("ignores a window the address names that it does not know", () => {
    url.values = { since: "forever" };
    render(<RunHistory workflowId="wf" />);
    expect(history.query).toHaveBeenLastCalledWith(
      expect.objectContaining({ createdAfter: undefined }),
    );
    expect(screen.getByText("No runs yet")).toBeTruthy();
  });

  it("says the history could not load, and reads it again from Retry", async () => {
    history.error = new Error("boom");
    render(<RunHistory />);

    expect(screen.queryByText("No runs match")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));

    expect(history.refetch).toHaveBeenCalledOnce();
  });

  it("says when a workflow has not run yet", () => {
    render(<RunHistory workflowId="wf" />);
    expect(screen.getByText("No runs yet")).toBeTruthy();
  });

  it("pages through the rest, the first page kept out of the address", async () => {
    history.runs = [run()];
    history.total = 60;
    url.values = { page: "1" };
    render(<RunHistory workflowId="wf" />);

    await userEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(url.set).toHaveBeenLastCalledWith("page", "2");
    await userEvent.click(screen.getByRole("button", { name: "Previous page" }));
    expect(url.set).toHaveBeenLastCalledWith("page", null);
  });
});
