import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import type { PlannedPause } from "@/lib/housekeeping-api";
import { useAuthStore } from "@/stores/auth-store";
import type { User } from "@/types";
import { ComingUpTab } from "./coming-up-tab";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() } };
});
vi.mock("@/hooks/use-organizations", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-organizations")>()),
  useTenantId: () => "org-1",
}));

const DAY = 24 * 60 * 60 * 1000;

function planned(overrides: Partial<PlannedPause>): PlannedPause {
  return {
    id: "p",
    kind: "pause",
    resource_type: "routine",
    resource_id: "r1",
    resource_name: "Ticket triage",
    warned_at: new Date().toISOString(),
    due_at: new Date(Date.now() + 2 * DAY).toISOString(),
    done_at: null,
    source_ids: [],
    ...overrides,
  };
}

let actions: PlannedPause[];
let failing: boolean;

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function part(name: string) {
  return screen.getByRole("region", { name });
}

beforeEach(() => {
  failing = false;
  useAuthStore.setState({ user: { id: "me" } as User });
  actions = [
    planned({
      id: "later",
      resource_type: "knowledge_base",
      resource_id: "kb1",
      resource_name: "Old wiki",
      due_at: new Date(Date.now() + 12 * DAY).toISOString(),
      identity: { source_type: "upload" },
    }),
    planned({
      id: "triage",
      identity: { schedule_kind: "interval", interval_seconds: 3600 },
      owner: { user_id: "ana", name: "Ana Nowak" },
    }),
    planned({
      id: "mine",
      kind: "revoke",
      resource_type: "api_key",
      resource_id: "k1",
      resource_name: "",
      due_at: new Date(Date.now() + 1 * DAY).toISOString(),
      identity: { key_prefix: "sk-mine" },
      owner: { user_id: "me", name: null },
    }),
    planned({
      id: "theirs",
      kind: "revoke",
      resource_type: "api_key",
      resource_id: "k2",
      resource_name: "Bo's key",
      due_at: new Date(Date.now() + 5 * DAY).toISOString(),
      owner: { user_id: "bo", name: "Bo" },
    }),
    planned({ id: "done", resource_name: "Paused already", done_at: new Date().toISOString() }),
  ];
  vi.mocked(apiClient.get).mockImplementation(async (path) => {
    if (path === "/housekeeping/planned-actions") {
      if (failing) throw new Error("down");
      return { items: actions };
    }
    throw new Error(`unexpected read ${String(path)}`);
  });
});

afterEach(() => {
  cleanup();
  vi.mocked(apiClient.get).mockReset();
  useAuthStore.setState({ user: null });
});

describe("the Coming up tab", () => {
  it("lists what housekeeping will do this week and later, soonest first", async () => {
    render(<ComingUpTab />, { wrapper });
    const week = await screen.findByRole("region", { name: "This week" });
    const rows = within(week).getAllByRole("listitem");
    expect(rows.map((row) => within(row).getByRole("link").textContent)).toEqual([
      "Unnamed resource",
      "Ticket triage",
      "Bo's key",
    ]);
    expect(within(part("Later")).getAllByRole("listitem")).toHaveLength(1);
    expect(screen.queryByText("Paused already")).not.toBeInTheDocument();

    expect(within(rows[0]!).getByText("sk-mine")).toBeVisible();
    expect(within(rows[0]!).getByText(/^Revokes /)).toBeVisible();
    expect(within(rows[1]!).getByText("Every hour")).toBeVisible();
    expect(within(rows[1]!).getByText(/^Pauses /)).toBeVisible();
    expect(within(rows[1]!).getByText("Owned by Ana Nowak")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Ticket triage" })).toHaveAttribute(
      "href",
      "/routines?routine=r1",
    );
    expect(screen.getByRole("link", { name: "Old wiki" })).toHaveAttribute("href", "/rag/kb1");
    expect(screen.getByRole("link", { name: "Bo's key" })).toHaveAttribute(
      "href",
      "/settings/api-keys?show=review",
    );
  });

  it.each([
    ["the reader's own key, for them alone", "Unnamed resource", /You aren't asked about it again/],
    ["a member's key, for the organization", "Bo's key", /Nobody in the organization is asked/],
  ])("keeps %s", async (_what, name, description) => {
    render(<ComingUpTab />, { wrapper });
    const row = (await screen.findByRole("link", { name })).closest("li")!;
    await userEvent.click(within(row).getByText(/^Revokes /));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Keep it…" }));
    expect(within(await screen.findByRole("dialog")).getByText(description)).toBeVisible();
  });

  it("says when nothing is planned", async () => {
    actions = [planned({ id: "done", done_at: new Date().toISOString() })];
    render(<ComingUpTab />, { wrapper });
    expect(await screen.findByText("Nothing planned")).toBeVisible();
  });

  it("leaves out This week when nothing falls due before next week", async () => {
    actions = [planned({ due_at: new Date(Date.now() + 9 * DAY).toISOString() })];
    render(<ComingUpTab />, { wrapper });
    expect(await screen.findByRole("region", { name: "Later" })).toBeVisible();
    expect(screen.queryByRole("region", { name: "This week" })).not.toBeInTheDocument();
  });

  it("says when the plan could not be read, and reads it again on Retry", async () => {
    failing = true;
    render(<ComingUpTab />, { wrapper });
    expect(await screen.findByText("What housekeeping plans could not be loaded.")).toBeVisible();
    failing = false;
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("link", { name: "Ticket triage" })).toBeVisible();
  });
});
