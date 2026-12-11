import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { toast } from "sonner";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import type {
  HousekeepingFinding,
  HousekeepingKeep,
  HousekeepingMute,
} from "@/lib/housekeeping-api";
import { useAuthStore } from "@/stores/auth-store";
import type { User } from "@/types";
import { HiddenTab } from "./hidden-tab";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() } };
});
vi.mock("@/hooks/use-organizations", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-organizations")>()),
  useTenantId: () => "org-1",
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

function finding(overrides: Partial<HousekeepingFinding>): HousekeepingFinding {
  return {
    id: "f",
    resource_type: "agent",
    resource_id: "a1",
    resource_name: "Quarterly writer",
    rule: "agent_unused",
    reason_key: "no_real_run",
    params: { days: 40 },
    estimated_monthly_usd: null,
    personal: false,
    evidence_as_of: "2026-12-01T00:00:00Z",
    first_seen_at: "2026-11-12T00:00:00Z",
    snoozed_until: "2026-12-30T00:00:00Z",
    ...overrides,
  };
}

function mute(overrides: Partial<HousekeepingMute>): HousekeepingMute {
  return {
    resource_type: "routine",
    resource_id: "r1",
    resource_name: "Ticket triage",
    muted_at: "2026-12-01T00:00:00Z",
    ...overrides,
  };
}

function keep(overrides: Partial<HousekeepingKeep>): HousekeepingKeep {
  return {
    id: "k1",
    resource_type: "knowledge_base",
    resource_id: "kb1",
    resource_name: "Seasonal wiki",
    reason: "seasonal",
    note: "Needed for the year-end close",
    expires_at: null,
    created_at: "2026-12-01T00:00:00Z",
    decided_by_user_id: "ana",
    decided_by_name: "Ana Nowak",
    ...overrides,
  };
}

let reads: {
  findings: HousekeepingFinding[];
  mutes: HousekeepingMute[];
  keeps: HousekeepingKeep[];
  failing: boolean;
};

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function show() {
  render(<HiddenTab />, { wrapper });
}

beforeEach(() => {
  useAuthStore.setState({ user: { id: "me" } as User });
  reads = {
    findings: [
      finding({}),
      finding({ id: "open", resource_name: "Still open", snoozed_until: null }),
    ],
    mutes: [
      mute({ identity: { schedule_kind: "interval", interval_seconds: 3600 } }),
      mute({
        resource_type: "skill_fork",
        resource_id: "fork1",
        resource_name: "",
        parent_id: "s1",
      }),
      mute({ resource_type: "skill_fork", resource_id: "fork2", resource_name: "Loose fork" }),
      mute({ resource_type: "workflow", resource_id: "w1", resource_name: "Old flow" }),
      mute({ resource_type: "watch", resource_id: "wa1", resource_name: "Inbox watch" }),
      mute({ resource_type: "skill", resource_id: "s7", resource_name: "Legacy rules" }),
      mute({ resource_type: "api_key", resource_id: "key9", resource_name: "Muted key" }),
      mute({ resource_type: "channel_bot", resource_id: "b1", resource_name: "Old desk" }),
      mute({ resource_type: "secret", resource_id: "v1", resource_name: "Old token" }),
      mute({ resource_type: "mcp_connection", resource_id: "m1", resource_name: "Old tracker" }),
      mute({ resource_type: "model_profile", resource_id: "mp1", resource_name: "Old model" }),
    ],
    keeps: [
      keep({ owner: { user_id: "ana", name: "Ana Nowak" } }),
      keep({
        id: "k2",
        resource_type: "eval_suite",
        resource_id: "e1",
        resource_name: "Nightly checks",
        parent_id: "a9",
        reason: "other",
        note: null,
        decided_by_user_id: "me",
      }),
      keep({
        id: "k3",
        resource_type: "eval_suite",
        resource_id: "e2",
        resource_name: "Loose suite",
        note: null,
      }),
      keep({
        id: "k4",
        resource_type: "api_key",
        resource_id: "key1",
        resource_name: undefined,
        note: null,
      }),
    ],
    failing: false,
  };
  vi.mocked(apiClient.get).mockImplementation(async (path) => {
    if (reads.failing) throw new Error("down");
    switch (path) {
      case "/housekeeping/findings":
        return { items: reads.findings, total: reads.findings.length, as_of: null, enabled: true };
      case "/housekeeping/mutes":
        return { items: reads.mutes };
      case "/housekeeping/keeps":
        return { items: reads.keeps };
      default:
        throw new Error(`unexpected read ${String(path)}`);
    }
  });
  vi.mocked(apiClient.delete).mockResolvedValue(undefined);
});

afterEach(() => {
  cleanup();
  vi.mocked(apiClient.get).mockReset();
  vi.mocked(apiClient.delete).mockReset();
  vi.mocked(toast.success).mockReset();
  vi.mocked(toast.error).mockReset();
  useAuthStore.setState({ user: null });
});

describe("the Hidden and kept tab", () => {
  it("lists what was snoozed, muted and kept, each where it lives", async () => {
    show();
    const snoozed = await screen.findByRole("region", { name: "Snoozed" });
    expect(within(snoozed).getAllByRole("listitem")).toHaveLength(1);
    expect(within(snoozed).getByRole("link", { name: "Quarterly writer" })).toHaveAttribute(
      "href",
      "/agents/a1",
    );
    expect(within(snoozed).getByText(/^Hidden until/)).toBeVisible();
    expect(screen.queryByText("Still open")).not.toBeInTheDocument();

    const muted = screen.getByRole("region", { name: "Never remind me" });
    expect(within(muted).getByRole("link", { name: "Ticket triage" })).toHaveAttribute(
      "href",
      "/routines?routine=r1",
    );
    expect(within(muted).getByText("Every hour")).toBeVisible();
    expect(within(muted).getByRole("link", { name: "Unnamed resource" })).toHaveAttribute(
      "href",
      "/skills?skill=s1",
    );
    expect(within(muted).getByRole("link", { name: "Loose fork" })).toHaveAttribute(
      "href",
      "/skills",
    );
    expect(within(muted).getByRole("link", { name: "Old flow" })).toHaveAttribute(
      "href",
      "/workflows/w1",
    );
    expect(within(muted).getByRole("link", { name: "Inbox watch" })).toHaveAttribute(
      "href",
      "/routines?watch=wa1",
    );
    expect(within(muted).getByRole("link", { name: "Legacy rules" })).toHaveAttribute(
      "href",
      "/skills?skill=s7",
    );

    const kept = screen.getByRole("region", { name: "Kept" });
    const wiki = within(kept).getByRole("link", { name: "Seasonal wiki" }).closest("li")!;
    expect(within(wiki).getByText("It is needed at certain times")).toBeVisible();
    expect(within(wiki).getByText("Needed for the year-end close")).toBeVisible();
    expect(within(wiki).getByText("Kept by Ana Nowak")).toBeVisible();
    expect(within(wiki).getByText("Owned by Ana Nowak")).toBeInTheDocument();
    expect(within(kept).getByRole("link", { name: "Seasonal wiki" })).toHaveAttribute(
      "href",
      "/rag/kb1",
    );
    expect(within(kept).getByRole("link", { name: "Nightly checks" })).toHaveAttribute(
      "href",
      "/agents/a9?tab=evals",
    );
    expect(within(kept).getByText("Kept by you")).toBeVisible();
    expect(within(kept).getByRole("link", { name: "Loose suite" })).toHaveAttribute(
      "href",
      "/evals/suites",
    );
    expect(within(kept).getByRole("link", { name: "Unnamed resource" })).toHaveAttribute(
      "href",
      "/settings/api-keys",
    );
  });

  it("links a set-aside key, bot, secret or server to its whole list, not its To review filter", async () => {
    reads.findings = [
      finding({
        id: "sk",
        resource_type: "api_key",
        resource_id: "key8",
        resource_name: "Snoozed key",
        params: { days: 100 },
      }),
    ];
    show();
    const snoozed = await screen.findByRole("region", { name: "Snoozed" });
    expect(within(snoozed).getByRole("link", { name: "Snoozed key" })).toHaveAttribute(
      "href",
      "/settings/api-keys",
    );
    const muted = screen.getByRole("region", { name: "Never remind me" });
    for (const [name, href] of [
      ["Muted key", "/settings/api-keys"],
      ["Old desk", "/channels"],
      ["Old token", "/vault"],
      ["Old tracker", "/mcp-servers"],
    ])
      expect(within(muted).getByRole("link", { name })).toHaveAttribute("href", href);
    expect(within(muted).getByRole("link", { name: "Old model" }).getAttribute("href")).not.toMatch(
      /show=review/,
    );
  });

  it("brings a snoozed suggestion back on Remind me now", async () => {
    show();
    const snoozed = await screen.findByRole("region", { name: "Snoozed" });
    await userEvent.click(within(snoozed).getByRole("button", { name: "Remind me now" }));
    expect(apiClient.delete).toHaveBeenCalledWith("/housekeeping/findings/f/snooze");
    expect(toast.success).toHaveBeenCalledWith("You'll be reminded about it again");
  });

  it("reminds about a muted resource again on Undo, and says when that fails", async () => {
    vi.mocked(apiClient.delete).mockRejectedValueOnce(new Error("Not allowed"));
    show();
    const muted = await screen.findByRole("region", { name: "Never remind me" });
    const row = within(muted).getByRole("link", { name: "Ticket triage" }).closest("li")!;
    await userEvent.click(within(row).getByRole("button", { name: "Undo" }));
    expect(apiClient.delete).toHaveBeenCalledWith("/housekeeping/resources/routine/r1/mute");
    expect(toast.error).toHaveBeenCalledWith("Not allowed");
  });

  it("stops a keep", async () => {
    show();
    const kept = await screen.findByRole("region", { name: "Kept" });
    const row = within(kept).getByRole("link", { name: "Seasonal wiki" }).closest("li")!;
    await userEvent.click(within(row).getByRole("button", { name: "Stop keeping" }));
    expect(apiClient.delete).toHaveBeenCalledWith("/housekeeping/keeps/k1");
  });

  it("leaves out an empty part, and says when nothing is set aside", async () => {
    reads.mutes = [];
    reads.keeps = [];
    show();
    expect(await screen.findByRole("region", { name: "Snoozed" })).toBeVisible();
    expect(screen.queryByRole("region", { name: "Kept" })).not.toBeInTheDocument();
    cleanup();

    reads.findings = [];
    show();
    expect(await screen.findByText("Nothing hidden or kept")).toBeVisible();
  });

  it("says when what was set aside could not be read, and reads it again on Retry", async () => {
    reads.failing = true;
    show();
    expect(await screen.findByText("What you set aside could not be loaded.")).toBeVisible();
    reads.failing = false;
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("region", { name: "Kept" })).toBeVisible();
  });
});
