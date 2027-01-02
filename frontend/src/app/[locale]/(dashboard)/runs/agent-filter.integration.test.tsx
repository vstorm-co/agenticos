import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import RunsPage from "./page";
import { apiClient } from "@/lib/api-client";

/**
 * Activity honouring `?agent=`.
 *
 * This is the Builder's hand-off: its Recent runs panel answers the summary
 * question and links here for the detail. A filter that silently did nothing
 * would send somebody who clicked through from one agent into the whole
 * organization's history - which looks like a working page, so nothing would ever
 * report it.
 */

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can: () => true }) }));

const params = new URLSearchParams();
vi.mock("next/navigation", () => ({
  // The empty Activity window offers to ask an agent (#2075).
  useRouter: () => ({ push: vi.fn() }),
  useSearchParams: () => params,
  // The header's "?" reads the path to decide whether this page has tips.
  usePathname: () => "/runs",
}));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const EMPTY_SPEND = {
  period_days: 30,
  month_to_date_usd: "0.00",
  by_agent: [],
  by_provider: [],
  by_key: [],
  by_day: [],
  cache_by_agent_model: [],
};

beforeEach(() => {
  for (const name of [...params.keys()]) params.delete(name);
  vi.mocked(apiClient.get).mockReset();
  // `/spend` has a shape of its own, and the page reads `.length` off three of
  // its arrays - a blanket `{items, total}` makes the whole page throw.
  vi.mocked(apiClient.get).mockImplementation((path: string) =>
    Promise.resolve(path === "/spend" ? EMPTY_SPEND : { items: [], total: 0 }),
  );
});

/** Every `/runs` request the page made, with its options. */
function runsCalls() {
  return vi
    .mocked(apiClient.get)
    .mock.calls.filter(([path]) => path === "/runs" || path === "/runs/feed");
}

/**
 * Open the Runs tab, which is where run history is asked for.
 *
 * Each tab fetches its own rows, and Radix mounts only the selected one - so the
 * table's request is made when the tab is opened rather than when the page loads.
 * The page still opens on Approvals; what `?agent=` has to do is narrow the
 * table, not decide which tab is in front.
 */
async function openRunHistory() {
  await userEvent.click(await screen.findByRole("tab", { name: "Runs" }));
}

describe("Activity, arriving from the Builder", () => {
  it("asks for one agent's runs when the URL names one", async () => {
    params.set("agent", "agent-42");

    render(<RunsPage />, { wrapper });
    await openRunHistory();

    await waitFor(() => expect(runsCalls()).not.toHaveLength(0));
    // Including what the agent did as somebody's delegate: narrowed to one
    // agent, that is the only record of what it itself cost.
    expect(runsCalls().map((call) => call[1])).toContainEqual({
      params: expect.objectContaining({ agent_id: "agent-42", include_delegations: "true" }),
    });
  });

  it("counts on the tab the same runs the table lists", async () => {
    // The number sits on the tab that holds the table, so one agent's rows under
    // everybody's count would read as rows gone missing.
    params.set("agent", "agent-42");

    render(<RunsPage />, { wrapper });

    await waitFor(() => expect(runsCalls()).not.toHaveLength(0));
    for (const [, options] of runsCalls()) {
      expect(options?.params).toMatchObject({
        agent_id: "agent-42",
        include_delegations: "true",
        include_background: "false",
        started_from: expect.any(String),
        started_to: expect.any(String),
      });
    }
  });

  it("asks for the whole organization when the URL names nobody", async () => {
    render(<RunsPage />, { wrapper });
    await openRunHistory();

    // Unnarrowed to any agent, but always windowed: every request this page
    // makes carries the period control's instants, table included (#760).
    await waitFor(() => {
      const unnarrowed = runsCalls()
        .map((call) => call[1])
        .filter(
          (options) =>
            (options?.params as Record<string, string> | undefined)?.agent_id === undefined,
        );
      expect(unnarrowed.length).toBeGreaterThan(0);
      for (const options of unnarrowed) {
        expect((options?.params as Record<string, string> | undefined)?.started_from).toBeDefined();
        expect((options?.params as Record<string, string> | undefined)?.started_to).toBeDefined();
      }
    });
  });

  it("says the table is narrowed, and offers the way out", async () => {
    // A filtered table that does not mention the filter is one somebody reads as
    // the whole history, and then wonders where the rest of the runs went.
    // The notice lives with the table, and the page opens on Approvals. The way
    // out is an action, not a link: it clears the state the filter bar shares,
    // where a navigation to /runs would rewrite the URL and leave the narrowing.
    params.set("agent", "agent-42");

    render(<RunsPage />, { wrapper });
    await openRunHistory();

    expect(await screen.findByText(/Narrowed to one agent/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Show every agent" }));

    expect(screen.queryByText(/Narrowed to one agent/)).toBeNull();
    await waitFor(() => {
      const widened = runsCalls()
        .map((call) => call[1])
        .filter(
          (options) =>
            (options?.params as Record<string, string> | undefined)?.agent_id === undefined,
        );
      expect(widened.length).toBeGreaterThan(0);
    });
  });

  it("leaves out what the agent did for another one until the reader asks for it", async () => {
    // A row of Spend links here, and that work is in the other agent's row.
    params.set("agent", "agent-42");
    params.set("delegated", "hide");

    render(<RunsPage />, { wrapper });
    await openRunHistory();

    expect(await screen.findByText(/without what it did as somebody's delegate/)).toBeVisible();
    expect(runsCalls()).not.toHaveLength(0);
    for (const [, options] of runsCalls()) {
      expect(options?.params).toMatchObject({ agent_id: "agent-42" });
      expect(options?.params).not.toHaveProperty("include_delegations");
    }

    await userEvent.click(screen.getByRole("button", { name: "Show that too" }));

    expect(screen.getByText(/including what it did as somebody's delegate/)).toBeVisible();
    await waitFor(() =>
      expect(runsCalls().at(-1)?.[1]?.params).toMatchObject({
        agent_id: "agent-42",
        include_delegations: "true",
      }),
    );
  });

  it("forgets that choice with the agent it was made for", async () => {
    params.set("agent", "agent-42");
    params.set("delegated", "hide");
    window.history.replaceState(null, "", `/runs?${params}`);
    render(<RunsPage />, { wrapper });
    await openRunHistory();

    await userEvent.click(await screen.findByRole("button", { name: "Show every agent" }));

    expect(window.location.search).not.toMatch(/agent|delegated/);
  });

  it("says nothing about narrowing when nothing is narrowed", async () => {
    render(<RunsPage />, { wrapper });
    await openRunHistory();

    expect(screen.queryByText(/Narrowed to one agent/)).toBeNull();
  });
});
