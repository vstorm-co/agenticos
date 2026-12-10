import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { HousekeepingHistoryList } from "./history-list";
import { apiClient } from "@/lib/api-client";
import type { HousekeepingHistoryItem } from "@/lib/housekeeping-api";
import { useAuthStore } from "@/stores/auth-store";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn() } };
});

const state = vi.hoisted(() => ({ settings: true, tenant: "org-1" as string | null }));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: (perm: string) => perm === "org:settings" && state.settings }),
}));
vi.mock("@/hooks/use-organizations", () => ({ useTenantId: () => state.tenant }));
vi.mock("@/hooks/use-members", () => ({
  useMembers: (orgId: string) => ({
    members:
      orgId === "org-1"
        ? [
            { user_id: "user-olivia", full_name: "Olivia Park", email: "olivia@example.com" },
            { user_id: "user-sam", full_name: null, email: "sam@example.com" },
          ]
        : [],
  }),
}));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const ME = "user-me";
const PLAIN = { skip: "0", limit: "20", own: "false" };

function item(overrides: Partial<HousekeepingHistoryItem> = {}): HousekeepingHistoryItem {
  return {
    id: crypto.randomUUID(),
    at: new Date(Date.now() - 2 * 3600 * 1000).toISOString(),
    kind: "archived",
    actor_user_id: "user-olivia",
    actor_name: "Olivia Park",
    resource_type: "agent",
    resource_id: "agent-1",
    resource_name: "Refund desk",
    reason: "no_real_run",
    days: 61,
    params: { days: 61 },
    fields: [],
    ...overrides,
  };
}

function answer(items: HousekeepingHistoryItem[], total = items.length) {
  vi.mocked(apiClient.get).mockResolvedValue({ items, total });
}

function entry(text: string): HTMLElement {
  return screen.getByText(text).closest("li") as HTMLElement;
}

beforeEach(() => {
  vi.clearAllMocks();
  state.settings = true;
  state.tenant = "org-1";
  useAuthStore.setState({ user: { id: ME } as never });
});

describe("the housekeeping history", () => {
  it("says who did what to which resource, when and why", async () => {
    answer([
      item(),
      item({
        kind: "paused_by_policy",
        actor_user_id: null,
        actor_name: null,
        resource_type: "routine",
        resource_name: "Daily digest",
        reason: null,
        days: 45,
        params: {},
      }),
      item({
        kind: "pause_called_off",
        actor_user_id: ME,
        resource_type: "knowledge_base",
        resource_name: "Handbook",
        reason: "kept",
        days: null,
        params: {},
      }),
      item({
        kind: "kept",
        actor_user_id: "user-gone",
        actor_name: null,
        resource_type: "api_key",
        resource_name: null,
        reason: "seasonal",
        days: null,
        params: {},
      }),
      item({
        kind: "settings_updated",
        resource_type: null,
        resource_id: null,
        resource_name: null,
        reason: null,
        days: null,
        params: {},
        fields: ["auto_pause"],
      }),
    ]);

    render(<HousekeepingHistoryList />, { wrapper });

    const archived = (await screen.findByText("Refund desk")).closest("li") as HTMLElement;
    expect(within(archived).getByText("Archived")).toBeInTheDocument();
    expect(within(archived).getByText("Agent")).toBeInTheDocument();
    expect(within(archived).getByText("By Olivia Park")).toBeInTheDocument();
    expect(within(archived).getByText("No real run in 61 days")).toBeInTheDocument();
    expect(within(archived).getByText("2h ago")).toBeInTheDocument();

    const paused = entry("Daily digest");
    expect(within(paused).getByText("Paused by housekeeping")).toBeInTheDocument();
    expect(within(paused).getByText("By housekeeping")).toBeInTheDocument();
    expect(within(paused).getByText("Unused for 45 days")).toBeInTheDocument();

    const calledOff = entry("Handbook");
    expect(within(calledOff).getByText("By you")).toBeInTheDocument();
    expect(within(calledOff).getByText("It was kept")).toBeInTheDocument();

    const kept = entry("Kept");
    expect(within(kept).getByText("API key")).toBeInTheDocument();
    expect(within(kept).getByText("By a former member")).toBeInTheDocument();
    expect(within(kept).getByText("It is needed at certain times")).toBeInTheDocument();

    expect(within(entry("Settings changed")).getByText("By Olivia Park")).toBeInTheDocument();
    expect(apiClient.get).toHaveBeenCalledWith("/housekeeping/history", { params: PLAIN });
  });

  it("pages through the entries", async () => {
    answer([item()], 45);
    render(<HousekeepingHistoryList />, { wrapper });

    expect(await screen.findByText("45 entries")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Next page" }));

    expect(apiClient.get).toHaveBeenLastCalledWith("/housekeeping/history", {
      params: { skip: "20", limit: "20", own: "false" },
    });
  });

  it("narrows to one type and one person, from the first page again", async () => {
    answer([item()], 45);
    render(<HousekeepingHistoryList />, { wrapper });
    await screen.findByText("45 entries");
    await userEvent.click(screen.getByRole("button", { name: "Next page" }));

    await userEvent.click(screen.getByRole("combobox", { name: "Type" }));
    await userEvent.click(await screen.findByRole("option", { name: "Routine" }));
    await userEvent.click(screen.getByRole("combobox", { name: "Person" }));
    expect(await screen.findByRole("option", { name: "sam@example.com" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("option", { name: "Olivia Park" }));

    expect(apiClient.get).toHaveBeenLastCalledWith("/housekeeping/history", {
      params: { ...PLAIN, actor_user_id: "user-olivia", resource_type: "routine" },
    });
    await userEvent.click(screen.getByRole("combobox", { name: "Type" }));
    await userEvent.click(await screen.findByRole("option", { name: "Any type" }));
    await userEvent.click(screen.getByRole("combobox", { name: "Person" }));
    await userEvent.click(await screen.findByRole("option", { name: "Anyone" }));
    expect(apiClient.get).toHaveBeenLastCalledWith("/housekeeping/history", { params: PLAIN });
  });

  it("offers no one to filter by before an organization is chosen", async () => {
    state.tenant = null;
    render(<HousekeepingHistoryList />, { wrapper });

    await userEvent.click(screen.getByRole("combobox", { name: "Person" }));
    expect(await screen.findAllByRole("option")).toHaveLength(1);
  });

  it("offers a member, or anyone reading their own part, no one else to filter by", async () => {
    state.settings = false;
    answer([]);
    const { unmount } = render(<HousekeepingHistoryList />, { wrapper });

    expect(await screen.findByText("Nothing has happened yet.")).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Type" })).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Person" })).toBeNull();
    unmount();

    state.settings = true;
    render(<HousekeepingHistoryList own />, { wrapper });
    await screen.findByText("Nothing has happened yet.");
    expect(screen.queryByRole("combobox", { name: "Person" })).toBeNull();
  });

  it("says when the history could not be read, and reads it again", async () => {
    vi.mocked(apiClient.get).mockRejectedValueOnce(new Error("down"));
    render(<HousekeepingHistoryList />, { wrapper });

    const retry = await screen.findByRole("button", { name: "Retry" });
    answer([item()]);
    await userEvent.click(retry);

    expect(await screen.findByText("Refund desk")).toBeInTheDocument();
  });

  it("leaves out a reason it has no words for", async () => {
    answer([
      item({ kind: "kept", resource_name: "Old key", reason: "mystery" }),
      item({ kind: "pause_called_off", resource_name: "Old base", reason: "mystery" }),
      item({ kind: "revoked_by_policy", resource_name: "CI key", days: null }),
      item({ kind: "deleted", resource_name: "Gone agent", reason: null }),
    ]);
    render(<HousekeepingHistoryList />, { wrapper });

    for (const name of ["Old key", "Old base", "CI key", "Gone agent"]) {
      const row = (await screen.findByText(name)).closest("li") as HTMLElement;
      expect(row.querySelectorAll("div:last-child > span")).toHaveLength(1);
    }
  });
});
