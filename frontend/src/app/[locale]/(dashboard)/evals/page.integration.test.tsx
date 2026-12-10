import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { HousekeepingFinding } from "@/lib/housekeeping-api";
import { evalRun } from "@/test-utils/eval-runs";
import { Perm } from "@/types/permissions";
import EvalRunsPage from "./page";
import EvalSuitesToReviewPage from "./suites/page";

/**
 * `/evals`, where the dashboard's Eval runs card sees all: every run the reader
 * may see, a page at a time, behind `runs:view` like the API it reads - and
 * `/evals/suites`, the scheduled suites housekeeping suggests running on change only.
 */

const { get, patch, granted, push, replace, url } = vi.hoisted(() => ({
  get: vi.fn(),
  patch: vi.fn(),
  granted: { perms: [] as string[] },
  push: vi.fn(),
  replace: vi.fn(),
  url: { search: new URLSearchParams() },
}));
vi.mock("@/lib/api-client", () => ({
  apiClient: { get, post: vi.fn(), patch, put: vi.fn(), delete: vi.fn() },
}));
vi.mock("next/navigation", async (importOriginal) => ({
  ...(await importOriginal<typeof import("next/navigation")>()),
  usePathname: () => "/evals",
  useRouter: () => ({ push, replace }),
  useSearchParams: () => url.search,
}));
vi.mock("@/hooks/use-organizations", () => ({ useTenantId: () => "org-1" }));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({
    can: (perm: string) => granted.perms.includes(perm),
    isLoading: false,
  }),
}));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function answer(runs: { items: unknown[]; total: number }, findings: HousekeepingFinding[] = []) {
  get.mockImplementation((path: string) =>
    Promise.resolve(
      path.startsWith("/eval-runs/recent")
        ? runs
        : path === "/housekeeping/findings"
          ? { items: findings, total: findings.length, as_of: "2026-12-01T00:00:00Z" }
          : path === "/housekeeping/summary"
            ? {
                as_of: "2026-12-01T00:00:00Z",
                money_visible: false,
                items: findings.length
                  ? [
                      {
                        resource_type: "eval_suite",
                        count: findings.length,
                        oldest_since: "2026-11-12T00:00:00Z",
                        newest_since: "2026-11-20T00:00:00Z",
                        estimated_monthly_usd: null,
                      },
                    ]
                  : [],
              }
            : { items: [{ id: "agent-1", name: "Refund desk" }], total: 1 },
    ),
  );
}

function suggestion(overrides: Partial<HousekeepingFinding> = {}): HousekeepingFinding {
  return {
    id: "finding-1",
    resource_type: "eval_suite",
    resource_id: "suite-1",
    resource_name: "Nightly refunds",
    rule: "eval_schedule_unchanged",
    reason_key: "schedule_unchanged",
    params: { runs: 30, changed: 2, unchanged: 28, days: 30, agent_id: "agent-1" },
    estimated_monthly_usd: null,
    personal: false,
    evidence_as_of: "2026-12-01T00:00:00Z",
    first_seen_at: "2026-11-10T00:00:00Z",
    snoozed_until: null,
    ...overrides,
  };
}

describe("the eval runs page", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    granted.perms = [Perm.runsView, Perm.agentsView, Perm.datasetsView];
    url.search = new URLSearchParams();
    window.localStorage.clear();
  });

  it("lists the runs by agent, a page at a time", async () => {
    answer({ items: [evalRun({ id: "run-1" })], total: 45 });
    render(<EvalRunsPage />, { wrapper });

    expect(await screen.findByRole("link", { name: /Refund desk/ })).toHaveAttribute(
      "href",
      "/agents/agent-1/evals/run-1",
    );
    expect(get).toHaveBeenCalledWith("/eval-runs/recent?skip=0&limit=20");
    expect(screen.getByRole("link", { name: "Overview" })).toHaveAttribute("href", "/dashboard");

    await userEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(get).toHaveBeenCalledWith("/eval-runs/recent?skip=20&limit=20");
  });

  it("says what an eval is, and where to start one, when there is none", async () => {
    answer({ items: [], total: 0 });
    render(<EvalRunsPage />, { wrapper });

    expect(await screen.findByText("No eval runs yet")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Open datasets" }));
    expect(push).toHaveBeenCalledWith("/datasets");
  });

  it("keeps the pager on a page past the end, so the reader can get back", async () => {
    answer({ items: [], total: 45 });
    render(<EvalRunsPage />, { wrapper });

    expect(await screen.findByRole("button", { name: "Previous page" })).toBeInTheDocument();
    expect(screen.queryByText("No eval runs yet")).toBeNull();
  });

  it("goes back to the last page when the runs no longer reach the one open", async () => {
    // Another organization, or runs gone out of reach while a later page was open.
    get.mockImplementation((url: string) =>
      Promise.resolve(
        url === "/eval-runs/recent?skip=20&limit=20"
          ? { items: [], total: 5 }
          : url.startsWith("/eval-runs/recent")
            ? { items: [evalRun({ id: "run-1" })], total: 45 }
            : { items: [{ id: "agent-1", name: "Refund desk" }], total: 1 },
      ),
    );
    render(<EvalRunsPage />, { wrapper });
    await userEvent.click(await screen.findByRole("button", { name: "Next page" }));

    expect(await screen.findByRole("link", { name: /Refund desk/ })).toBeInTheDocument();
    expect(get).toHaveBeenLastCalledWith("/eval-runs/recent?skip=0&limit=20");
  });

  it("reads nothing for whoever may not view runs", () => {
    granted.perms = [Perm.agentsView];
    answer({ items: [], total: 0 });
    render(<EvalRunsPage />, { wrapper });

    expect(screen.getByText("You can't see eval runs")).toBeInTheDocument();
    expect(get).not.toHaveBeenCalledWith(expect.stringContaining("/eval-runs/recent"));
  });
  it("does not send a reader to datasets they may not open", async () => {
    granted.perms = [Perm.runsView];
    answer({ items: [], total: 0 });
    render(<EvalRunsPage />, { wrapper });
    expect(await screen.findByText("No eval runs yet")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Open datasets" })).toBeNull();
  });

  it("keeps listing runs from the banner, and opens the suites to review on their own page", async () => {
    answer({ items: [evalRun({ id: "run-1" })], total: 1 }, [suggestion()]);
    render(<EvalRunsPage />, { wrapper });

    const banner = await screen.findByText(/1 eval suite to review since/);
    expect(screen.getByLabelText("Show")).toBeInTheDocument();
    await userEvent.click(
      within(banner.closest("[role=status]") as HTMLElement).getByRole("button", {
        name: "Review",
      }),
    );
    expect(push).toHaveBeenCalledWith("/evals/suites");
    expect(screen.getByRole("link", { name: /Refund desk/ })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Nightly refunds" })).toBeNull();
  });

  it("takes a link from before to the suites to review", async () => {
    url.search = new URLSearchParams("show=review");
    answer({ items: [evalRun({ id: "run-1" })], total: 1 }, [suggestion()]);
    render(<EvalRunsPage />, { wrapper });

    await waitFor(() => expect(replace).toHaveBeenCalledWith("/evals/suites"));
    expect(await screen.findByRole("link", { name: /Refund desk/ })).toBeInTheDocument();
  });

  it("offers no review to whoever may not view runs", () => {
    granted.perms = [Perm.agentsView];
    answer({ items: [], total: 0 }, [suggestion()]);
    render(<EvalRunsPage />, { wrapper });
    render(<EvalSuitesToReviewPage />, { wrapper });

    expect(screen.getAllByText("You can't see eval runs")).toHaveLength(2);
    expect(screen.queryByLabelText("Show")).toBeNull();
    expect(get).not.toHaveBeenCalledWith("/housekeeping/findings", expect.anything());
  });
});

describe("the suites to review", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    granted.perms = [Perm.runsView, Perm.agentsView, Perm.datasetsView];
    url.search = new URLSearchParams();
    window.localStorage.clear();
  });

  it("lists them linked to their agent, counts them, and runs one on change only", async () => {
    patch.mockResolvedValue({});
    answer({ items: [evalRun({ id: "run-1" })], total: 45 }, [
      suggestion(),
      suggestion({ id: "finding-2", resource_id: "suite-9", params: { runs: 4 } }),
    ]);
    render(<EvalSuitesToReviewPage />, { wrapper });

    const suite = await screen.findByRole("link", { name: "Nightly refunds" });
    expect(suite).toHaveAttribute("href", "/agents/agent-1?tab=evals");
    expect(screen.getByText("1 suite")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Eval runs" })).toHaveAttribute("href", "/evals");
    const row = suite.closest("li") as HTMLElement;
    expect(within(row).getByText("Refund desk")).toBeInTheDocument();
    expect(within(row).getByText("Ran 30 times, 2 after a change")).toBeInTheDocument();
    expect(within(row.closest("ul") as HTMLElement).getAllByRole("listitem")).toHaveLength(1);
    expect(get).not.toHaveBeenCalledWith(expect.stringMatching(/^\/eval-runs\/recent/));

    await userEvent.click(within(row).getByRole("button", { name: "Review" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Run on change only" }));
    expect(patch).toHaveBeenCalledWith("/agents/agent-1/eval-suites/suite-1", {
      schedule: null,
      on_promotion: true,
      on_dependency_change: true,
    });
  });

  it("pauses a suite to review", async () => {
    patch.mockResolvedValue({});
    answer({ items: [], total: 0 }, [suggestion()]);
    render(<EvalSuitesToReviewPage />, { wrapper });

    const row = (await screen.findByRole("link", { name: "Nightly refunds" })).closest("li");
    await userEvent.click(within(row as HTMLElement).getByRole("button", { name: "Review" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Pause" }));
    expect(patch).toHaveBeenCalledWith("/agents/agent-1/eval-suites/suite-1", {
      is_active: false,
    });
  });

  it("says when no suite waits for review, and goes back to the runs", async () => {
    answer({ items: [evalRun({ id: "run-1" })], total: 1 });
    render(<EvalSuitesToReviewPage />, { wrapper });

    expect(await screen.findByText("Nothing to review")).toBeInTheDocument();
    expect(screen.getByText("0 suites")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show runs" }));
    expect(push).toHaveBeenCalledWith("/evals");
  });

  it("says when the suites to review could not be read, and reads them again", async () => {
    answer({ items: [], total: 0 }, [suggestion({ params: { agent_id: "agent-gone" } })]);
    const listed = get.getMockImplementation()!;
    let refused = true;
    get.mockImplementation((path: string, options?: unknown) =>
      path === "/housekeeping/findings" && refused
        ? Promise.reject(new Error("nope"))
        : listed(path, options),
    );
    render(<EvalSuitesToReviewPage />, { wrapper });

    expect(await screen.findByRole("button", { name: "Retry" })).toBeInTheDocument();
    refused = false;
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    const suite = await screen.findByRole("link", { name: "Nightly refunds" });
    expect(suite).toHaveAttribute("href", "/agents/agent-gone?tab=evals");
    expect(within(suite.closest("li") as HTMLElement).queryByText("Refund desk")).toBeNull();
  });
});
