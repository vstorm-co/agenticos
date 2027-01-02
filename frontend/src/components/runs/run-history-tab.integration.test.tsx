import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState, type ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { DEFAULT_RUN_FILTERS } from "@/lib/runs/filter-params";
import { RunHistoryTab } from "./run-history-tab";
import { apiClient } from "@/lib/api-client";
import type { Period } from "@/lib/dashboard/period";
import type { AgentRun } from "@/types/runs";

/**
 * The "rated down" filter on run history, and who is offered it.
 *
 * The filter narrows the list to the answers real people said were wrong - the
 * queue that makes the dashboard's quality number actionable. Two things are
 * proven here: the toggle actually asks the server to narrow (a filter that
 * silently does nothing sends a reader into the whole history), and it is not
 * rendered for a caller who may not read runs (a control that would 403 is not
 * shown - the permission-aware rule this codebase holds).
 */

vi.mock("@/lib/api-client", () => ({
  apiClient: { get: vi.fn(), raw: vi.fn() },
}));
vi.mock("@/lib/file-access", async (original) => ({
  ...(await original<typeof import("@/lib/file-access")>()),
  saveBlob: vi.fn(),
}));

const perm = vi.hoisted(() => ({ canView: true }));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => perm.canView, isLoading: false }),
  // The model facet's options are the window's own labels; these specs are
  // about the other filters, so the window holds none.
  useUsageStats: () => ({ usage: null, isLoading: false, isStale: false, error: null }),
}));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const PERIOD: Period = { preset: "30d", from: "2026-07-16", to: "2026-08-14" };

/** Every `/runs` request made, with its options. */
function runsCalls() {
  return vi.mocked(apiClient.get).mock.calls.filter(([path]) => path === "/runs");
}

beforeEach(() => {
  perm.canView = true;
  vi.mocked(apiClient.get).mockReset();
  vi.mocked(apiClient.get).mockResolvedValue({ items: [], total: 0 });
  vi.mocked(apiClient.raw).mockReset();
  vi.mocked(apiClient.raw).mockResolvedValue({
    blob: async () => new Blob(["run_id\n"], { type: "text/csv" }),
    headers: { get: () => null },
  } as unknown as Response);
});

/**
 * The page owns the filters (they are the URL's since #768), so a spec that
 * drives the bar has to hold them the way the page does - otherwise a select
 * change is announced to a callback nobody wired back in and the tab never
 * re-queries.
 */
function ControlledTab({ agentId = null }: { agentId?: string | null }) {
  const [filters, setFilters] = useState(DEFAULT_RUN_FILTERS);
  return (
    <RunHistoryTab
      agentId={agentId}
      period={PERIOD}
      filters={filters}
      onFiltersChange={setFilters}
      onAgentChange={vi.fn()}
      platformWorkShown={false}
      onPlatformWorkChange={vi.fn()}
      delegatedShown
      onShowDelegated={vi.fn()}
      onFocusRun={vi.fn()}
    />
  );
}

describe("the rated-down filter", () => {
  it("asks the server for only the rated-down runs when narrowed to them", async () => {
    render(<ControlledTab />, { wrapper });
    const filters = screen.queryByRole("button", { name: /^Filters/ });
    if (filters) fireEvent.click(filters);
    await waitFor(() => expect(runsCalls()).not.toHaveLength(0));

    await userEvent.click(screen.getByRole("combobox", { name: "Filter by rating" }));
    await userEvent.click(await screen.findByRole("option", { name: "Rated down" }));

    await waitFor(() =>
      expect(runsCalls().at(-1)?.[1]).toMatchObject({
        params: expect.objectContaining({ rated: "down" }),
      }),
    );
  });

  it("says the list is empty because of the filter, not because nothing ran", async () => {
    render(<ControlledTab />, { wrapper });
    const filters = screen.queryByRole("button", { name: /^Filters/ });
    if (filters) fireEvent.click(filters);
    await userEvent.click(screen.getByRole("combobox", { name: "Filter by rating" }));
    await userEvent.click(await screen.findByRole("option", { name: "Rated down" }));

    expect(await screen.findByText("No runs rated down")).toBeVisible();
  });

  it("is not offered to a caller who may not read runs", async () => {
    perm.canView = false;

    render(<ControlledTab />, { wrapper });
    const filters = screen.queryByRole("button", { name: /^Filters/ });
    if (filters) fireEvent.click(filters);

    expect(screen.queryByRole("combobox", { name: "Filter by rating" })).toBeNull();
  });

  it("blames the window when the unfiltered list is empty, not a filter and not the org", async () => {
    render(<ControlledTab />, { wrapper });
    const filters = screen.queryByRole("button", { name: /^Filters/ });
    if (filters) fireEvent.click(filters);

    expect(await screen.findByText("No runs in this window")).toBeVisible();
    expect(screen.queryByText("No runs rated down")).toBeNull();
    // An empty window offers the next step, not only a filter to widen (#2075).
    await userEvent.click(screen.getByRole("button", { name: "Ask an agent" }));
  });
});

function aRun(id: string, modelLabel: string): AgentRun {
  return {
    id,
    agent_id: "agent-1",
    agent_version_id: "version-1",
    user_id: "user-1",
    surface: "web",
    surface_name: "web",
    status: "completed",
    model_label: modelLabel,
    input_tokens: 1000,
    output_tokens: 100,
    cost_usd: "1.000000",
    cost_is_partial: false,
    logfire_trace_id: null,
    error: null,
    started_at: "2026-08-04T09:00:00Z",
    ended_at: "2026-08-04T09:00:30Z",
    parent_run_id: null,
    subagent_task_id: null,
    modality: "text",
    voice_chain: null,
    down_rated: false,
    conversation_id: null,
    provider: null,
  };
}

describe("the source filter", () => {
  it("loads the chosen source's rows and count, and all of them again without one", async () => {
    const conversation = aRun("run-1", "chat-model");
    const evaluation = aRun("run-2", "eval-model");
    vi.mocked(apiClient.get).mockImplementation(async (path, options) => {
      if (path !== "/runs") return { items: [], total: 0 };
      return new URLSearchParams(options?.params).get("source") === "evaluation"
        ? { items: [evaluation], total: 60 }
        : { items: [conversation, evaluation], total: 120 };
    });
    render(<ControlledTab />, { wrapper });
    const filters = screen.queryByRole("button", { name: /^Filters/ });
    if (filters) fireEvent.click(filters);
    expect(await screen.findByText("chat-model")).toBeVisible();
    expect(screen.getByText("1–50 of 120")).toBeVisible();

    await userEvent.click(screen.getByRole("combobox", { name: "Filter by source" }));
    await userEvent.click(await screen.findByRole("option", { name: "Improve and evals" }));

    expect(await screen.findByText("1–50 of 60")).toBeVisible();
    expect(screen.queryByText("chat-model")).toBeNull();
    expect(runsCalls().at(-1)?.[1]).toMatchObject({
      params: expect.objectContaining({ source: "evaluation" }),
    });

    await userEvent.click(screen.getByRole("combobox", { name: "Filter by source" }));
    await userEvent.click(await screen.findByRole("option", { name: "Any source" }));

    expect(await screen.findByText("chat-model")).toBeVisible();
    expect(screen.getByText("1–50 of 120")).toBeVisible();
  });
});

describe("the export beside the filters", () => {
  it("carries exactly the filters on screen, so the file is the table (#763)", async () => {
    render(<ControlledTab />, { wrapper });
    const filters = screen.queryByRole("button", { name: /^Filters/ });
    if (filters) fireEvent.click(filters);

    await userEvent.click(screen.getByRole("combobox", { name: "Filter by status" }));
    await userEvent.click(await screen.findByRole("option", { name: "Failed" }));
    await userEvent.click(screen.getByRole("combobox", { name: "Filter by surface" }));
    await userEvent.click(await screen.findByRole("option", { name: "Slack" }));

    await userEvent.click(screen.getByRole("button", { name: "Export CSV" }));

    await waitFor(() => expect(apiClient.raw).toHaveBeenCalledTimes(1));
    const call = vi.mocked(apiClient.raw).mock.calls.at(-1);
    const params = (call?.[1] as { params: Record<string, string> }).params;
    expect(params.status).toBe("failed");
    expect(params.surface).toBe("slack");
    expect(params.started_from).toBe("2026-07-16T00:00:00.000Z");
    expect(params.started_to).toBe("2026-08-14T23:59:59.999Z");
    expect(params.include_background).toBe("false");
  });

  it("sends the problems narrowing as the statuses it stands for", async () => {
    render(<ControlledTab />, { wrapper });
    const filters = screen.queryByRole("button", { name: /^Filters/ });
    if (filters) fireEvent.click(filters);

    await userEvent.click(screen.getByRole("combobox", { name: "Filter by status" }));
    await userEvent.click(await screen.findByRole("option", { name: "Problems" }));

    await userEvent.click(screen.getByRole("button", { name: "Export CSV" }));

    await waitFor(() => expect(apiClient.raw).toHaveBeenCalledTimes(1));
    const call = vi.mocked(apiClient.raw).mock.calls.at(-1);
    const params = (call?.[1] as { params: Record<string, string> }).params;
    expect(params.status).toBe("failed,budget_exceeded,guardrail_blocked,loop_stopped");
  });
});
