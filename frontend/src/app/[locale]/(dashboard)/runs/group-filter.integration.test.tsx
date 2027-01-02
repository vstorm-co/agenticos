import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import RunsPage from "./page";
import { apiClient } from "@/lib/api-client";
import { useOrgStore } from "@/stores";

/**
 * Activity honouring `?group=`, on Runs and on Spend.
 *
 * A card of a group's dashboard links here. The group has to reach the list, the count on
 * its tab and the spend beside it, and stay when the reader moves between the two: a page
 * that dropped it on one of them would show the whole organization's figures and look fine.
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
  useRouter: () => ({ push: vi.fn() }),
  useSearchParams: () => params,
  usePathname: () => "/runs",
}));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const SPEND = {
  period_days: 30,
  from_date: "2026-12-01T00:00:00Z",
  to_date: null,
  window_cost_usd: "12.33",
  month_to_date_usd: null,
  partial_run_count: 0,
  by_agent: [],
  by_provider: [],
  by_key: [],
  by_day: [],
  cache_by_agent_model: [],
};

/** The group each request to `path` asked for, in order. */
function groupsAskedFor(path: string) {
  return vi
    .mocked(apiClient.get)
    .mock.calls.filter(([asked]) => asked === path || (path === "/runs" && asked === "/runs/feed"))
    .map(([, options]) => (options?.params as Record<string, string>).group_id);
}

const WHOLE_QUEUE =
  "This queue is the whole organization's. The group you chose does not narrow it.";
const inAddress = () => new URL(window.location.href).searchParams.get("group");
const groupFilter = () => screen.findByRole("combobox", { name: "Group" });

beforeEach(() => {
  useOrgStore.setState({ activeOrgId: "org-1" });
  params.set("group", "group-1");
  window.history.replaceState(null, "", "/runs?group=group-1");
  vi.mocked(apiClient.get).mockReset();
  vi.mocked(apiClient.get).mockImplementation((path: string) => {
    if (path === "/spend") return Promise.resolve(SPEND);
    if (path.endsWith("/groups"))
      return Promise.resolve({ items: [{ id: "group-1", name: "Sales", icon: null }], total: 1 });
    return Promise.resolve({ items: [], total: 0 });
  });
});
afterEach(() => {
  for (const name of ["group", "status", "org"]) params.delete(name);
  window.history.replaceState(null, "", "/");
  useOrgStore.setState({ activeOrgId: null });
});

describe("Activity, arriving from a group's dashboard", () => {
  it("narrows the list, its count and the spend beside it to the group", async () => {
    render(<RunsPage />, { wrapper });

    expect(await screen.findByText("$12.33")).toBeVisible();
    expect(new Set(groupsAskedFor("/runs"))).toEqual(new Set(["group-1"]));
    expect(new Set(groupsAskedFor("/spend"))).toEqual(new Set(["group-1"]));
  });

  it("stays with the group from one tab to the other, until it is taken off", async () => {
    render(<RunsPage />, { wrapper });
    await userEvent.click(await screen.findByRole("tab", { name: /^Spend/ }));

    expect(await groupFilter()).toHaveTextContent("Sales");
    expect(inAddress()).toBe("group-1");

    vi.mocked(apiClient.get).mockClear();
    await userEvent.click(await groupFilter());
    await userEvent.click(screen.getByRole("option", { name: "Every group" }));

    expect(inAddress()).toBeNull();
    await waitFor(() => expect(groupsAskedFor("/spend")).toEqual([undefined]));
    await userEvent.click(screen.getByRole("tab", { name: /^Runs/ }));
    await waitFor(() => expect(groupsAskedFor("/runs")).not.toEqual([]));
    expect(new Set(groupsAskedFor("/runs"))).toEqual(new Set([undefined]));
  });

  it("names the group beside the closed filters, and takes it off there", async () => {
    render(<RunsPage />, { wrapper });
    const chosen = await screen.findByRole("button", { name: "Remove the filter Sales" });
    expect(chosen).toHaveTextContent("Sales");
    expect(screen.getByRole("button", { name: /^Filters/ })).toHaveAttribute(
      "aria-expanded",
      "false",
    );

    vi.mocked(apiClient.get).mockClear();
    await userEvent.click(chosen);

    expect(inAddress()).toBeNull();
    expect(chosen).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Filters/ })).toHaveFocus();
    await waitFor(() => expect(groupsAskedFor("/runs")).toContain(undefined));
  });

  it("says that the approvals waiting are not the group's", async () => {
    const answer = vi.mocked(apiClient.get).getMockImplementation()!;
    vi.mocked(apiClient.get).mockImplementation((path: string, options) =>
      path === "/approvals" ? Promise.resolve({ items: [], total: 4 }) : answer(path, options),
    );
    const page = render(<RunsPage />, { wrapper });
    const tab = await screen.findByRole("tab", { name: /^Approvals/ });
    await userEvent.click(tab);
    expect(await screen.findByText(WHOLE_QUEUE)).toBeVisible();
    expect(tab).toHaveTextContent(/^Approvals$/);

    params.delete("group");
    page.rerender(<RunsPage />);

    await waitFor(() => expect(tab).toHaveTextContent("Approvals4"));
    expect(screen.queryByText(WHOLE_QUEUE)).toBeNull();
  });

  it("follows an address that no longer names the group", async () => {
    const page = render(<RunsPage />, { wrapper });
    await screen.findByText("$12.33");

    vi.mocked(apiClient.get).mockClear();
    params.delete("group");
    page.rerender(<RunsPage />);

    await waitFor(() => expect(groupsAskedFor("/runs")).not.toEqual([]));
    expect(new Set(groupsAskedFor("/runs"))).toEqual(new Set([undefined]));
    expect(new Set(groupsAskedFor("/spend"))).toEqual(new Set([undefined]));
  });

  it("dims the organization's count on the tab until the group's arrives", async () => {
    params.delete("group");
    let groupAnswered = (_: unknown) => {};
    vi.mocked(apiClient.get).mockImplementation((path: string, options) => {
      if (path === "/spend") return Promise.resolve(SPEND);
      if (path !== "/runs" && path !== "/runs/feed")
        return Promise.resolve({ items: [], total: 0 });
      if (!(options?.params as Record<string, string>).group_id)
        return Promise.resolve({ items: [], total: 41 });
      return new Promise((resolve) => (groupAnswered = resolve));
    });
    const page = render(<RunsPage />, { wrapper });
    expect(await screen.findByText("41")).not.toHaveAttribute("aria-busy");

    params.set("group", "group-1");
    page.rerender(<RunsPage />);
    await waitFor(() => expect(screen.getByText("41")).toHaveAttribute("aria-busy", "true"));

    groupAnswered({ items: [], total: 7 });
    expect(await screen.findByText("7")).not.toHaveAttribute("aria-busy");
  });

  it("keeps the other filters when a group is chosen on Spend", async () => {
    params.delete("group");
    params.set("status", "failed");
    window.history.replaceState(null, "", "/runs?status=failed");
    render(<RunsPage />, { wrapper });

    await userEvent.click(await screen.findByRole("tab", { name: /^Spend/ }));
    await userEvent.click(await groupFilter());
    await userEvent.click(screen.getByRole("option", { name: "Sales" }));

    const address = Object.fromEntries(new URL(window.location.href).searchParams);
    expect(address).toMatchObject({ status: "failed", group: "group-1", tab: "spend" });
  });

  it("leaves the group behind when the reader goes to another organization", async () => {
    useOrgStore.setState({ activeOrgId: null });
    render(<RunsPage />, { wrapper });
    await screen.findByText("$12.33");

    act(() => useOrgStore.setState({ activeOrgId: "org-1" }));
    expect(inAddress()).toBe("group-1");

    vi.mocked(apiClient.get).mockClear();
    act(() => useOrgStore.setState({ activeOrgId: "org-2" }));

    expect(inAddress()).toBeNull();
    await waitFor(() => expect(groupsAskedFor("/spend").at(-1)).toBeUndefined());
    expect(groupsAskedFor("/runs").at(-1)).toBeUndefined();
  });

  it("keeps the group on the way to the organization the address names with it", async () => {
    const named = "5f0c6a2e-7f0b-4c55-9f5e-0c3f4a1b2c3d";
    params.set("org", named);
    window.history.replaceState(null, "", `/runs?org=${named}&group=group-1`);
    render(<RunsPage />, { wrapper });
    await screen.findByText("$12.33");

    act(() => useOrgStore.setState({ activeOrgId: named }));
    expect(inAddress()).toBe("group-1");

    act(() => useOrgStore.setState({ activeOrgId: "org-1" }));
    expect(inAddress()).toBeNull();
  });
});
