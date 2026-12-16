import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { toast } from "sonner";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { TooltipProvider } from "@/components/ui";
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
  return (
    <QueryClientProvider client={client}>
      <TooltipProvider>{children}</TooltipProvider>
    </QueryClientProvider>
  );
}

function show() {
  render(<HiddenTab />, { wrapper });
}

/** The card a resource's name links from. */
function card(name: string) {
  return screen
    .getByRole("link", { name })
    .closest("[data-testid='housekeeping-card']") as HTMLElement;
}

function names() {
  return screen
    .getAllByTestId("housekeeping-card")
    .map((each) => within(each).getAllByRole("link")[0]!.textContent);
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
  it("draws what was snoozed, muted and kept as cards, each linking where it lives", async () => {
    show();
    await screen.findByText("Quarterly writer");
    expect(screen.getAllByTestId("housekeeping-card")).toHaveLength(16);
    expect(screen.queryByText("Still open")).not.toBeInTheDocument();
    for (const [name, href] of [
      ["Quarterly writer", "/agents/a1"],
      ["Ticket triage", "/routines?routine=r1"],
      ["Unnamed resource", "/skills?skill=s1"],
      ["Loose fork", "/skills"],
      ["Old flow", "/workflows/w1"],
      ["Inbox watch", "/routines?watch=wa1"],
      ["Legacy rules", "/skills?skill=s7"],
      ["Seasonal wiki", "/rag/kb1"],
      ["Nightly checks", "/agents/a9?tab=evals"],
      ["Loose suite", "/evals/suites"],
      ["Muted key", "/settings/api-keys"],
      ["Old desk", "/channels"],
      ["Old token", "/vault"],
      ["Old tracker", "/mcp-servers"],
    ])
      expect(screen.getAllByRole("link", { name })[0]).toHaveAttribute("href", href);
    expect(screen.getByRole("link", { name: "Old model" }).getAttribute("href")).not.toMatch(
      /show=review/,
    );
  });

  it("says when a snoozed suggestion comes back, and why it was raised", async () => {
    reads.findings = [
      finding({
        planned_action: {
          kind: "pause",
          warned_at: "2026-12-01T00:00:00Z",
          due_at: "2026-12-20T00:00:00Z",
        },
      }),
    ];
    show();
    const writer = (await screen.findByText("Quarterly writer")).closest(
      "[data-testid='housekeeping-card']",
    ) as HTMLElement;
    expect(within(writer).getByText("Snoozed")).toBeVisible();
    expect(within(writer).getByText(/^Comes back on /)).toBeVisible();
    expect(within(writer).getByText(/^Nobody has run it for 40 days/)).toBeVisible();
    expect(within(writer).getByTestId("planned-pause")).toBeVisible();
    expect(within(writer).getByText(/^The pause on .+ still happens\.$/)).toBeVisible();
  });

  it("dates a mute and says what it means", async () => {
    show();
    await screen.findByText("Ticket triage");
    const triage = card("Ticket triage");
    expect(within(triage).getByText("Never remind me")).toBeVisible();
    expect(within(triage).getByText(/^Since /)).toBeVisible();
    expect(within(triage).getByText("You chose never to be reminded about it")).toBeVisible();
    expect(within(triage).getByText(/Every hour/)).toBeVisible();
  });

  it("says until when a resource is kept, by whom, and why", async () => {
    show();
    await screen.findByText("Seasonal wiki");
    const wiki = card("Seasonal wiki");
    expect(within(wiki).getByText("Until somebody stops it · by Ana Nowak")).toBeVisible();
    expect(
      within(wiki).getByText("It is needed at certain times · “Needed for the year-end close”"),
    ).toBeVisible();
    const nightly = card("Nightly checks");
    expect(within(nightly).getByText(/· by you$/)).toBeVisible();
    expect(within(nightly).getByText("Another reason")).toBeVisible();
    reads.keeps = [
      keep({ expires_at: "2027-03-01T00:00:00Z", decided_by_user_id: null, decided_by_name: null }),
    ];
    cleanup();
    show();
    expect(await screen.findByText(/^Until Mar 1, 2027$/)).toBeVisible();
  });

  it("names owners only when the cards have more than one", async () => {
    show();
    await screen.findByText("Seasonal wiki");
    expect(within(card("Seasonal wiki")).getByText("Ana")).toBeVisible();
    cleanup();
    reads = { ...reads, findings: [], mutes: [], keeps: [keep({})] };
    show();
    await screen.findByText("Seasonal wiki");
    expect(screen.queryByText("The organization")).not.toBeInTheDocument();
  });

  it("steps through a resource both muted and kept once", async () => {
    const onOrder = vi.fn();
    reads = {
      ...reads,
      findings: [],
      mutes: [mute({ resource_type: "knowledge_base", resource_id: "kb1" }), mute({})],
      keeps: [keep({})],
    };
    render(<HiddenTab onOrder={onOrder} />, { wrapper });
    await screen.findByText("Seasonal wiki");

    expect(onOrder).toHaveBeenLastCalledWith(
      ["knowledge_base:kb1", "routine:r1"],
      "Hidden and kept",
    );
  });

  it("filters by state with counts, and searches by name", async () => {
    show();
    await screen.findByText("Quarterly writer");
    const filter = screen.getByRole("group", { name: "Show" });
    expect(
      within(filter)
        .getAllByRole("button")
        .map((button) => button.textContent),
    ).toEqual(["All16", "Snoozed1", "Never remind me11", "Kept4"]);
    await userEvent.click(within(filter).getByRole("button", { name: /^Kept/ }));
    expect(names()).toEqual(["Seasonal wiki", "Nightly checks", "Loose suite", "Unnamed resource"]);
    await userEvent.type(screen.getByRole("textbox"), "loose");
    expect(names()).toEqual(["Loose suite"]);
    await userEvent.type(screen.getByRole("textbox"), "zzz");
    expect(screen.getByText("Nothing set aside matches")).toBeVisible();
  });

  it("brings a snoozed suggestion back on Remind me now", async () => {
    show();
    await screen.findByText("Quarterly writer");
    await userEvent.click(
      within(card("Quarterly writer")).getByRole("button", { name: "Remind me now" }),
    );
    expect(apiClient.delete).toHaveBeenCalledWith("/housekeeping/findings/f/snooze");
    expect(toast.success).toHaveBeenCalledWith("You'll be reminded about it again");
  });

  it("reminds about a muted resource again on Undo, and says when that fails", async () => {
    vi.mocked(apiClient.delete).mockRejectedValueOnce(new Error("Not allowed"));
    show();
    await screen.findByText("Ticket triage");
    await userEvent.click(within(card("Ticket triage")).getByRole("button", { name: "Undo" }));
    expect(apiClient.delete).toHaveBeenCalledWith("/housekeeping/resources/routine/r1/mute");
    expect(toast.error).toHaveBeenCalledWith("Not allowed");
  });

  it("stops a keep", async () => {
    show();
    await screen.findByText("Seasonal wiki");
    await userEvent.click(
      within(card("Seasonal wiki")).getByRole("button", { name: "Stop keeping" }),
    );
    expect(apiClient.delete).toHaveBeenCalledWith("/housekeeping/keeps/k1");
    expect(toast.success).toHaveBeenCalledWith("No longer kept");
  });

  it("says when nothing is set aside", async () => {
    reads = { ...reads, findings: [], mutes: [], keeps: [] };
    show();
    expect(await screen.findByText("Nothing hidden or kept")).toBeVisible();
  });

  it("says when what was set aside could not be read, and reads it again on Retry", async () => {
    reads.failing = true;
    show();
    expect(await screen.findByText("What you set aside could not be loaded.")).toBeVisible();
    reads.failing = false;
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Seasonal wiki")).toBeVisible();
  });
});
