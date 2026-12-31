import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import userEvent from "@testing-library/user-event";
import { render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import RunsPage from "./page";
import { apiClient } from "@/lib/api-client";
import type { WorkflowApprovalRead } from "@/lib/workflows/types";
import type { Permission } from "@/types/permissions";

/**
 * Which tab is open is the page's state and travels in `?tab=` (#934).
 *
 * Two things were wrong, and they were the same thing. `Tabs` was uncontrolled,
 * so the tab was the only piece of this page's state not in the URL - there was
 * no address for the approvals queue, which is why the alert that says a run is
 * parked linked to the agent's Builder page instead (#935). And a focused run
 * outlived the tab that opened it: the detail panel sat beside a queue it has
 * nothing to do with, and below `lg` the focused run *replaces* the list, so the
 * strip was live while every tab's content stayed hidden and clicking Approvals
 * appeared to do nothing at all.
 *
 * The width case is asserted through the class that carries it. jsdom applies no
 * stylesheet, so `hidden lg:block` is not observable as layout; what is
 * observable is whether the page still asks for it, which is the decision under
 * test.
 */

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { ...actual.apiClient, get: vi.fn(), post: vi.fn() } };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

let params = new URLSearchParams();
vi.mock("next/navigation", () => ({
  // The empty Activity window offers to ask an agent (#2075).
  useRouter: () => ({ push: vi.fn() }),
  useSearchParams: () => params,
  usePathname: () => "/runs",
}));

const EMPTY_SPEND = {
  period_days: 30,
  from_date: "2026-07-01T00:00:00Z",
  to_date: null,
  month_to_date_usd: "0.00",
  by_agent: [],
  by_provider: [],
  by_key: [],
  by_day: [],
  cache_by_agent_model: [],
};

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

/** Enough of a run for the detail panel to draw its header. */
const RUN = {
  id: "run-1",
  agent_id: "agent-1",
  agent_version_id: null,
  user_id: null,
  surface: "web",
  surface_name: "web",
  status: "completed",
  model_label: "claude-sonnet-4-5",
  provider: "anthropic",
  input_tokens: 1200,
  output_tokens: 340,
  cost_usd: "0.0182",
  cost_is_partial: false,
  logfire_trace_id: null,
  prev_run_id: null,
  next_run_id: null,
  error: null,
  down_rated: false,
  conversation_id: null,
  started_at: "2026-08-14T09:00:00Z",
  ended_at: "2026-08-14T09:00:04Z",
  parent_run_id: null,
  subagent_task_id: null,
};

const ASSIGNED_STEP: WorkflowApprovalRead = {
  id: "my-approval",
  workflow_id: "wf-1",
  workflow_name: "Shift handoff",
  workflow_run_id: "wf-run-1",
  node_run_id: "step-1",
  title: "Send the handoff?",
  details: null,
  approver_user_ids: ["u-1"],
  status: "pending",
  expires_at: null,
  decided_at: null,
  decided_by_user_id: null,
  note: null,
  created_at: "2026-10-19T10:15:00Z",
  can_decide: true,
  editable: false,
  proposal: null,
  proposal_format: "text",
  proposal_label: null,
  final: null,
  edited: false,
  choices: [],
  choice: null,
};

function serve(
  permissions: Permission[],
  {
    requested = [],
    decided = [],
    queueFailed = false,
    historyFailed = false,
  }: {
    requested?: WorkflowApprovalRead[];
    decided?: WorkflowApprovalRead[];
    queueFailed?: boolean;
    historyFailed?: boolean;
  } = {},
) {
  vi.mocked(apiClient.get).mockImplementation((path, options) => {
    if (path === "/spend") return Promise.resolve(EMPTY_SPEND);
    if (path === "/runs/run-1") return Promise.resolve(RUN);
    if (path === "/me/permissions")
      return Promise.resolve({
        organization_id: "o1",
        role: "operator",
        is_app_admin: false,
        permissions: permissions.map((permission) => ({ permission, scope: "all" })),
      });
    if (path === "/workflow-approvals") {
      if (Array.isArray(options?.params)) {
        if (historyFailed) return Promise.reject(new Error("offline"));
        return Promise.resolve({ items: decided, total: decided.length });
      }
      if (queueFailed) return Promise.reject(new Error("offline"));
      return Promise.resolve({ items: requested, total: requested.length });
    }
    return Promise.resolve({ items: [], total: 0 });
  });
}

/** Arrive at the page with this query string, as a pasted link would. */
function arriveAt(query: string) {
  params = new URLSearchParams(query);
  window.history.replaceState({}, "", `/runs${query ? `?${query}` : ""}`);
}

const tab = (name: RegExp) => screen.getByRole("tab", { name });
const url = () => new URL(window.location.href);

/**
 * The column the tab panels share. Below `lg` it is hidden whenever a run is
 * focused, which is the half of the bug that made switching tabs read as a dead
 * control.
 */
function listColumn(container: HTMLElement): HTMLElement {
  const panel = container.querySelector<HTMLElement>(
    "[data-tour='activity-runs'], [data-tour='activity-approvals'], [data-tour='activity-spend']",
  );
  if (!panel?.parentElement) throw new Error("no tab panel is mounted");
  return panel.parentElement;
}

beforeEach(() => {
  vi.mocked(apiClient.get).mockReset();
  arriveAt("");
});

describe("the open tab in the URL", () => {
  it("opens the queue for a link that names it", async () => {
    serve(["runs:view", "approvals:decide"]);
    arriveAt("tab=approvals");

    render(<RunsPage />, { wrapper });

    expect(await screen.findByRole("tab", { name: /^Approvals/ })).toHaveAttribute(
      "aria-selected",
      "true",
    );
  });

  it("opens existing RAG links inside Runs and returns to agent runs", async () => {
    serve(["runs:view"]);
    arriveAt("tab=rag");
    render(<RunsPage />, { wrapper });
    expect(await screen.findByRole("button", { name: "RAG & summaries" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(tab(/^Runs/)).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("combobox", { name: "Operation" })).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Agent runs" }));
    expect(url().searchParams.get("tab")).toBeNull();
  });

  it("opens the run history for a link naming a tab the reader may not open", async () => {
    // A blank page under a live strip is what the alternative looks like: a
    // selected value with no trigger and no content.
    serve(["runs:view"]);
    arriveAt("tab=approvals");

    render(<RunsPage />, { wrapper });

    expect(await screen.findByRole("tab", { name: /^Runs/ })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(screen.queryByRole("tab", { name: /Approvals/ })).toBeNull();
    expect(url().searchParams.get("tab")).toBeNull();
  });

  it("keeps a revoked approval link visible until the reader dismisses the notice", async () => {
    serve(["runs:view"]);
    arriveAt("tab=approvals&approval=ap-1&approvalRun=run-1&agent=a-1");

    render(<RunsPage />, { wrapper });

    const dialog = await screen.findByRole("dialog", { name: "Review approval" });
    expect(dialog).toHaveTextContent("This request has expired or is no longer available.");
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Reject" })).toBeNull();
    expect(vi.mocked(apiClient.get).mock.calls.some(([route]) => route === "/approvals")).toBe(
      false,
    );

    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(url().search).toBe("?agent=a-1"));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(tab(/^Runs/)).toHaveAttribute("aria-selected", "true");
    expect(apiClient.post).not.toHaveBeenCalled();
  });

  it("opens a workflow approval directly assigned to a reader without the tool queue permission", async () => {
    serve(["runs:view"], { requested: [ASSIGNED_STEP] });
    arriveAt("tab=approvals");
    render(<RunsPage />, { wrapper });

    expect(await screen.findByText("Send the handoff?")).toBeVisible();
    expect(tab(/^Approvals/)).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("button", { name: "Approve" })).toBeEnabled();
    expect(vi.mocked(apiClient.get).mock.calls.some(([route]) => route === "/approvals")).toBe(
      false,
    );
  });

  it("opens the reader's decisions even when nothing else is assigned", async () => {
    serve(["runs:view"], { decided: [{ ...ASSIGNED_STEP, status: "approved" }] });
    arriveAt("tab=approvals");
    render(<RunsPage />, { wrapper });

    expect(await screen.findByRole("region", { name: "Decided" })).toHaveTextContent(
      "Send the handoff?",
    );
    expect(tab(/^Approvals/)).toHaveAttribute("aria-selected", "true");
  });

  it("keeps a personal approval link open with a retry when the queue is unavailable", async () => {
    serve(["runs:view"], { queueFailed: true });
    arriveAt("tab=approvals");
    render(<RunsPage />, { wrapper });

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The approvals queue could not be read",
    );
    expect(tab(/^Approvals/)).toHaveAttribute("aria-selected", "true");

    serve(["runs:view"], { requested: [ASSIGNED_STEP] });
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Send the handoff?")).toBeVisible();
    expect(tab(/^Approvals/)).toHaveAttribute("aria-selected", "true");
  });

  it("can retry an unavailable personal history from a linked tab", async () => {
    serve(["runs:view"], { historyFailed: true });
    arriveAt("tab=approvals");
    render(<RunsPage />, { wrapper });

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The decided record could not be read.",
    );
    expect(tab(/^Approvals/)).toHaveAttribute("aria-selected", "true");
    expect(screen.queryByText(/0 decided/)).toBeNull();

    serve(["runs:view"], { decided: [{ ...ASSIGNED_STEP, status: "approved" }] });
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("region", { name: "Decided" })).toHaveTextContent(
      "Send the handoff?",
    );
    expect(tab(/^Approvals/)).toHaveAttribute("aria-selected", "true");
  });

  it("opens the run history for a tab name this build does not have", async () => {
    serve(["runs:view", "approvals:decide"]);
    arriveAt("tab=budgets");

    render(<RunsPage />, { wrapper });

    expect(await screen.findByRole("tab", { name: /^Runs/ })).toHaveAttribute(
      "aria-selected",
      "true",
    );
  });

  it("leaves no `tab=runs` behind when a reader switches back", async () => {
    // An unset narrowing writes nothing on this page - that is what makes a
    // pasted link carry only what it actually narrows.
    serve(["runs:view", "approvals:decide"]);
    arriveAt("tab=approvals");

    render(<RunsPage />, { wrapper });
    await userEvent.click(await screen.findByRole("tab", { name: /^Runs/ }));

    expect(url().searchParams.get("tab")).toBeNull();
    expect(tab(/^Runs/)).toHaveAttribute("aria-selected", "true");
  });

  it("writes the tab a reader switches to, so a reload comes back to it", async () => {
    serve(["runs:view", "approvals:decide"]);

    render(<RunsPage />, { wrapper });
    await userEvent.click(await screen.findByRole("tab", { name: /^Spend/ }));

    expect(url().searchParams.get("tab")).toBe("spend");
    expect(tab(/^Spend/)).toHaveAttribute("aria-selected", "true");
  });
});

describe("the slice of the bill in the URL", () => {
  const slice = (name: string) => screen.findByRole("radio", { name });

  it("opens the people for a link that names them", async () => {
    serve(["runs:view"]);
    arriveAt("tab=spend&by=person");

    render(<RunsPage />, { wrapper });

    expect(await slice("By person")).toBeChecked();
  });

  it("writes the slice a reader picks, and nothing for the first one", async () => {
    serve(["runs:view"]);
    arriveAt("tab=spend");

    render(<RunsPage />, { wrapper });
    await userEvent.click(await slice("By provider"));
    expect(url().searchParams.get("by")).toBe("provider");
    expect(await slice("By provider")).toBeChecked();

    await userEvent.click(await slice("By agent"));
    expect(url().searchParams.get("by")).toBeNull();
  });

  it("leaves with the tab it belongs to", async () => {
    serve(["runs:view"]);
    arriveAt("tab=spend&by=person");

    render(<RunsPage />, { wrapper });
    await userEvent.click(await screen.findByRole("tab", { name: /^Runs/ }));

    expect(url().searchParams.get("by")).toBeNull();
  });
});

describe("a focused run and a tab switch", () => {
  it("closes the panel and gives the list back its column", async () => {
    serve(["runs:view", "approvals:decide"]);
    arriveAt("run=run-1");

    const { container } = render(<RunsPage />, { wrapper });

    expect(await screen.findByRole("complementary", { name: "Run detail" })).toBeVisible();
    // The half that makes it read as a dead control below `lg`: with a run
    // focused, every tab's content is hidden.
    expect(listColumn(container)).toHaveClass("hidden");

    await userEvent.click(tab(/^Approvals/));

    expect(screen.queryByRole("complementary", { name: "Run detail" })).toBeNull();
    expect(listColumn(container)).not.toHaveClass("hidden");
    expect(tab(/^Approvals/)).toHaveAttribute("aria-selected", "true");
  });

  it("closes with a link that changes the tab and does not name the run", async () => {
    // Radix does not call `onValueChange` for a prop-driven change, so this
    // could look like the panel outliving the switch again. It does not: the
    // navigation replaces the whole query string, and `useUrlState` resets a
    // value whose parameter changed under it. There is nothing to clear.
    serve(["runs:view", "approvals:decide"]);
    arriveAt("run=run-1");

    const { rerender } = render(<RunsPage />, { wrapper });
    expect(await screen.findByRole("complementary", { name: "Run detail" })).toBeVisible();

    arriveAt("tab=approvals");
    rerender(<RunsPage />);

    await waitFor(() =>
      expect(screen.queryByRole("complementary", { name: "Run detail" })).toBeNull(),
    );
    expect(tab(/^Approvals/)).toHaveAttribute("aria-selected", "true");
  });

  it("honours a link that names both, because that link is asking for both", async () => {
    serve(["runs:view", "approvals:decide"]);
    arriveAt("tab=approvals&run=run-1");

    render(<RunsPage />, { wrapper });

    expect(await screen.findByRole("complementary", { name: "Run detail" })).toBeVisible();
    expect(tab(/^Approvals/)).toHaveAttribute("aria-selected", "true");
  });

  it("takes the run out of the URL with it", async () => {
    serve(["runs:view", "approvals:decide"]);
    arriveAt("run=run-1");

    render(<RunsPage />, { wrapper });
    await userEvent.click(await screen.findByRole("tab", { name: /^Approvals/ }));

    // Left behind, a reload would reopen a panel on a tab that never had it.
    expect(url().searchParams.get("run")).toBeNull();
    expect(url().searchParams.get("tab")).toBe("approvals");
  });
});
