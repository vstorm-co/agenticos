import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import messages from "../../../../messages/en.json";
import { WorkflowLogsWidget } from "./workflow-logs";
import type { Period } from "@/lib/dashboard/period";
import type { WorkflowRecentLogs } from "@/lib/workflows/types";

const useLogsMock = vi.fn();

vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => true }),
}));
vi.mock("@/hooks/use-agents", () => ({ useAgents: () => ({ agents: [] }) }));
vi.mock("@/hooks", () => ({
  useRecentWorkflowLogs: (...args: unknown[]) => useLogsMock(...args),
}));

const PERIOD: Period = { preset: "7d", from: "2026-10-05", to: "2026-10-11" };

const LINE = {
  workflow_id: "wf-1",
  node_instance_id: "n-1",
  status: "succeeded",
  is_test: false,
  is_pinned: false,
};

const BUSY: WorkflowRecentLogs = {
  counts: { out: 9, error: 3 },
  items: [
    {
      ...LINE,
      id: "e-1",
      run_id: "run-1",
      step_label: "Send the mail",
      outcome: "out",
      message: "Mailed the reply",
      created_at: new Date().toISOString(),
      workflow_name: "Inbox triage",
    },
    {
      ...LINE,
      id: "e-2",
      run_id: "run-2",
      step_label: "Charge",
      outcome: "error",
      message: "Card declined",
      created_at: new Date(Date.now() - 3 * 3600 * 1000).toISOString(),
      workflow_name: "Refunds",
      workflow_id: "wf-2",
    },
  ],
};

function renderWidget(
  logs: WorkflowRecentLogs | null,
  overrides: Partial<ReturnType<typeof useLogsMock>> = {},
) {
  useLogsMock.mockReturnValue({
    logs,
    isLoading: false,
    error: null,
    refetch: vi.fn(),
    ...overrides,
  });
  render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <WorkflowLogsWidget title="Workflow logs" period={PERIOD} />
    </NextIntlClientProvider>,
  );
}

beforeEach(() => {
  useLogsMock.mockReset();
});

describe("the workflow logs widget", () => {
  it("reads the last lines and counts the errors of the last day", () => {
    renderWidget(BUSY);

    expect(useLogsMock).toHaveBeenCalledWith(4);
    expect(screen.getByText("3 errors")).toBeVisible();
  });

  it("says nothing of errors when none of the lines left by error", () => {
    renderWidget({ ...BUSY, counts: { out: 2 } });

    expect(screen.queryByText(/\d errors?/)).toBeNull();
  });

  it("links each line to its run and names its workflow and step", () => {
    renderWidget(BUSY);

    expect(screen.getByRole("link", { name: /Mailed the reply/ })).toHaveAttribute(
      "href",
      "/workflows/wf-1/runs/run-1",
    );
    expect(screen.getByText("Inbox triage · Send the mail · just now")).toBeVisible();
    expect(screen.getByText("Refunds · Charge · 3h ago")).toBeVisible();
  });

  it("shows its empty state when no workflow has logged a line", () => {
    renderWidget({ items: [], counts: {} });

    expect(screen.getByText("No workflow has written a log yet")).toBeVisible();
  });

  it("draws a placeholder while the lines are being read", () => {
    renderWidget(null, { isLoading: true });

    expect(screen.getByRole("status", { name: "Loading" })).toBeVisible();
    expect(screen.queryByText("No workflow has written a log yet")).not.toBeInTheDocument();
  });

  it("offers a retry when the request fails", async () => {
    const refetch = vi.fn();
    renderWidget(null, { error: new Error("boom"), refetch });

    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(refetch).toHaveBeenCalledOnce();
  });
});

it("renders the catalog name of a default-labeled recent log row", () => {
  renderWidget({
    ...BUSY,
    items: BUSY.items.map((line) => ({
      ...line,
      step_label: "Server default",
      step_definition_id: "core.input",
    })),
  });
  expect(screen.getAllByText(/· API request ·/)).toHaveLength(2);
  expect(screen.queryByText("· Server default ·")).toBeNull();
});
