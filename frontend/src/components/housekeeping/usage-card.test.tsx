import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { toast } from "sonner";

import { apiClient } from "@/lib/api-client";
import type { HousekeepingFinding, ResourceUsage } from "@/lib/housekeeping-api";
import { UsageCard } from "./usage-card";

/**
 * The Usage card speaks in the housekeeping notice's warning tone, with the Review
 * menu in its action column, only while something concerns the resource: a keep, or
 * a suggestion or planned pause the page hands it. It never prints a zero amount.
 */

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() } };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/hooks/use-organizations", () => ({ useTenantId: () => "org-1" }));
vi.mock("@/stores", () => ({
  useAuthStore: (select: (state: { user: { id: string } }) => unknown) =>
    select({ user: { id: "me" } }),
}));
vi.mock("@/hooks/use-members", () => ({ useMembers: () => ({ members: [] }) }));

function usage(overrides: Partial<ResourceUsage> = {}): ResourceUsage {
  return {
    resource_type: "agent",
    resource_id: "a1",
    last_used_at: "2026-08-22T10:00:00Z",
    last_used_by_user_id: "me",
    unused_since: null,
    as_of: "2026-12-10T00:00:00Z",
    keep: null,
    cost_30d_usd: "0.00",
    fires_30d: null,
    read_days_60d: null,
    syncs_30d: null,
    dependants: [],
    hidden_dependants: 0,
    ...overrides,
  };
}

const FINDING: HousekeepingFinding = {
  id: "f1",
  resource_type: "agent",
  resource_id: "a1",
  resource_name: "Price Watcher",
  rule: "agent_idle",
  reason_key: "no_real_run",
  params: { days: 100 },
  estimated_monthly_usd: null,
  personal: false,
  evidence_as_of: "2026-12-01T00:00:00Z",
  first_seen_at: "2026-11-01T00:00:00Z",
  snoozed_until: null,
};

let served: ResourceUsage | null;
let findings: HousekeepingFinding[];

beforeEach(() => {
  vi.clearAllMocks();
  served = usage();
  findings = [];
  vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
    if (path === "/housekeeping/resources/agent/a1/usage") {
      if (served === null) throw new Error("Usage unavailable");
      return served;
    }
    if (path === "/housekeeping/findings") return { items: findings, total: findings.length };
    throw new Error(`unexpected GET ${path}`);
  });
  vi.mocked(apiClient.delete).mockResolvedValue(undefined);
});

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

async function card() {
  return screen.findByRole("region", { name: "Usage" });
}

describe("the Usage card", () => {
  it("stays neutral with nothing to review, and never says it spent nothing as an amount", async () => {
    render(<UsageCard resourceType="agent" resourceId="a1" />, { wrapper });

    const region = await card();
    expect(within(region).getByText("No spend in 30 days")).toBeVisible();
    expect(within(region).queryByText(/\$0/)).toBeNull();
    expect(region).toHaveAttribute("data-tone", "neutral");
    expect(within(region).queryByRole("button")).toBeNull();
  });

  it("says what was spent when there was spend", async () => {
    served = usage({ cost_30d_usd: "16.78" });
    render(<UsageCard resourceType="agent" resourceId="a1" />, { wrapper });

    expect(within(await card()).getByText(/16\.78 spent in 30 days/)).toBeVisible();
  });

  it("says an agent that never ran never ran, rather than when nobody last ran it", async () => {
    served = usage({
      last_used_at: null,
      last_used_by_user_id: null,
      unused_since: "2026-09-06T00:00:00Z",
      never_used: true,
    });
    render(<UsageCard resourceType="agent" resourceId="a1" />, { wrapper });

    expect(await screen.findByText(/^Never run · created Sep 6, 2026$/)).toBeVisible();
    expect(screen.queryByText(/Nobody has run it since/)).toBeNull();
  });

  it("names what evals cost apart from what real runs cost", async () => {
    served = usage({ cost_30d_usd: "0.00", eval_cost_30d_usd: "2.94" });
    render(<UsageCard resourceType="agent" resourceId="a1" />, { wrapper });

    expect(await screen.findByText("No spend in 30 days")).toBeVisible();
    expect(screen.getByText("$2.94 on evals in 30 days")).toBeVisible();
  });

  it("shows the day housekeeping revokes a key beside its suggestion", async () => {
    render(
      <UsageCard
        resourceType="agent"
        resourceId="a1"
        review={{
          finding: {
            ...FINDING,
            planned_action: {
              kind: "revoke",
              warned_at: "2026-12-03T00:00:00Z",
              due_at: "2026-12-10T12:00:00Z",
            },
          },
          actions: [],
        }}
      />,
      { wrapper },
    );

    expect(await screen.findByTestId("planned-pause")).toHaveTextContent("Revokes Dec 10");
  });

  it("announces no pause where the page says there is none, whatever the suggestion carries", async () => {
    render(
      <UsageCard
        resourceType="knowledge_base"
        resourceId="kb1"
        review={{
          finding: {
            ...FINDING,
            planned_action: {
              kind: "pause",
              warned_at: "2026-12-03T00:00:00Z",
              due_at: "2026-12-10T12:00:00Z",
            },
          },
          plannedPause: null,
          actions: [],
        }}
      />,
      { wrapper },
    );

    expect(await screen.findByRole("region", { name: "Usage" })).toBeInTheDocument();
    expect(screen.queryByTestId("planned-pause")).not.toBeInTheDocument();
  });

  it("turns to the warning tone with the Review menu beside a suggestion", async () => {
    render(
      <UsageCard resourceType="agent" resourceId="a1" review={{ finding: FINDING, actions: [] }} />,
      { wrapper },
    );

    const region = await card();
    expect(await within(region).findByText("No spend in 30 days")).toBeVisible();
    expect(within(region).getByText("No real run in 100 days")).toBeVisible();
    expect(region).toHaveAttribute("data-tone", "warning");
    await userEvent.click(within(region).getByRole("button", { name: "Review" }));
    expect(await screen.findByRole("menuitem", { name: "Keep it…" })).toBeVisible();
  });

  it("reports usage alone, with no Review menu, where the page reviews elsewhere", async () => {
    findings = [FINDING];
    render(<UsageCard resourceType="agent" resourceId="a1" />, { wrapper });

    const region = await card();
    expect(region).toHaveAttribute("data-tone", "neutral");
    expect(within(region).queryByRole("button", { name: "Review" })).toBeNull();
  });

  it("offers a planned pause's menu, and pausing now, when there is no suggestion", async () => {
    const onPauseNow = vi.fn();
    render(
      <UsageCard
        resourceType="agent"
        resourceId="a1"
        review={{
          plannedPause: {
            id: "p1",
            resource_type: "routine",
            resource_id: "a1",
            warned_at: "2026-12-01T00:00:00Z",
            due_at: "2026-12-15T00:00:00Z",
            done_at: null,
            source_ids: [],
          },
          actions: [],
          onPauseNow,
        }}
      />,
      { wrapper },
    );

    const region = await card();
    expect(region).toHaveAttribute("data-tone", "warning");
    await userEvent.click(within(region).getByTestId("planned-pause"));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Pause now" }));
    expect(onPauseNow).toHaveBeenCalled();
  });

  it("keeps the suggestion and its menu when the usage cannot be read", async () => {
    served = null;
    render(
      <UsageCard resourceType="agent" resourceId="a1" review={{ finding: FINDING, actions: [] }} />,
      { wrapper },
    );

    const region = await card();
    expect(await within(region).findByRole("button", { name: "Review" })).toBeVisible();
    expect(within(region).queryByText(/Last run/)).toBeNull();
  });

  it("says who keeps it and until when, in the warning tone, and stops keeping it", async () => {
    served = usage({
      keep: {
        id: "k1",
        resource_type: "agent",
        resource_id: "a1",
        reason: "seasonal",
        note: "Back for the spring sale",
        expires_at: "2026-12-15T10:00:00Z",
        created_at: "2026-09-16T10:00:00Z",
        decided_by_user_id: "u2",
        decided_by_name: "Adam Admin",
      },
    });
    render(<UsageCard resourceType="agent" resourceId="a1" />, { wrapper });

    const region = await card();
    expect(region).toHaveAttribute("data-tone", "warning");
    expect(within(region).getByText(/Adam Admin/)).toBeVisible();
    expect(within(region).getByText("Back for the spring sale")).toBeVisible();
    await userEvent.click(within(region).getByRole("button", { name: "Stop keeping" }));
    expect(apiClient.delete).toHaveBeenCalledWith("/housekeeping/keeps/k1");
  });

  it("says the caller chose never to be reminded, and reminds them again on Undo", async () => {
    served = usage({ muted: true });
    render(<UsageCard resourceType="agent" resourceId="a1" />, { wrapper });

    const region = await card();
    expect(within(region).getByText("You chose never to be reminded about it")).toBeVisible();
    expect(region).toHaveAttribute("data-tone", "neutral");
    await userEvent.click(within(region).getByRole("button", { name: "Undo" }));
    expect(apiClient.delete).toHaveBeenCalledWith("/housekeeping/resources/agent/a1/mute");
    expect(toast.success).toHaveBeenCalledWith("You'll be reminded about it again");
  });

  it("says so when reminding again is refused", async () => {
    served = usage({ muted: true });
    vi.mocked(apiClient.delete).mockRejectedValueOnce(new Error("nope"));
    render(<UsageCard resourceType="agent" resourceId="a1" />, { wrapper });

    await userEvent.click(within(await card()).getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
  });
});
