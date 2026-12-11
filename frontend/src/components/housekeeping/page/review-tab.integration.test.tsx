import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import type { HousekeepingFinding, PlannedPause } from "@/lib/housekeeping-api";
import { ReviewTab } from "./review-tab";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() } };
});
const url = vi.hoisted(() => ({ params: new URLSearchParams() }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => url.params,
  usePathname: () => "/housekeeping",
}));
vi.mock("@/hooks/use-organizations", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-organizations")>()),
  useTenantId: () => "org-1",
}));
// The Review menu is the dashboard card's, tested there; here it is enough that each
// row carries one, opening where the resource lives.
vi.mock("@/components/dashboard/widgets/housekeeping-row-actions", () => ({
  HousekeepingRowActions: ({
    finding,
    open,
  }: {
    finding: HousekeepingFinding;
    open: { href: string };
  }) => <a href={open.href}>{`review ${finding.id}`}</a>,
}));

const DAY = 24 * 60 * 60 * 1000;

function finding(overrides: Partial<HousekeepingFinding>): HousekeepingFinding {
  return {
    id: "f",
    resource_type: "agent",
    resource_id: "r",
    resource_name: "Name",
    rule: "agent_unused",
    reason_key: "no_real_run",
    params: {},
    estimated_monthly_usd: null,
    personal: false,
    evidence_as_of: "2026-12-01T00:00:00Z",
    first_seen_at: "2026-11-12T00:00:00Z",
    snoozed_until: null,
    ...overrides,
  };
}

let findings: HousekeepingFinding[];
let planned: PlannedPause[];
let failing: boolean;

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function show(moneyVisible = true, onSeeComingUp = vi.fn()) {
  render(<ReviewTab moneyVisible={moneyVisible} onSeeComingUp={onSeeComingUp} />, { wrapper });
  return onSeeComingUp;
}

beforeEach(() => {
  url.params = new URLSearchParams();
  failing = false;
  planned = [];
  findings = [
    finding({
      id: "agent",
      resource_id: "a1",
      resource_name: "Quarterly writer",
      estimated_monthly_usd: "3",
      owner: { user_id: "ana", name: "Ana Nowak" },
      identity: { agent_slug: "quarterly-writer", has_avatar: false, color_slot: 2 },
    }),
    finding({
      id: "routine",
      resource_type: "routine",
      resource_id: "r1",
      resource_name: "Ticket triage",
      rule: "routine_cadence",
      reason_key: "fires_more_than_read",
      params: { fires: 28, read_days: 6 },
      estimated_monthly_usd: "5.79",
      identity: {
        schedule_kind: "interval",
        interval_seconds: 6 * 3600,
        cron_expression: null,
        paused: false,
      },
    }),
    finding({
      id: "paused",
      resource_type: "routine",
      resource_id: "r2",
      resource_name: "KPI pull",
      rule: "routine_paused",
      reason_key: "paused_long",
      params: { days: 45 },
      identity: { paused: true },
    }),
    ...["k1", "k2", "k3", "k4", "k5"].map((id, index) =>
      finding({
        id,
        resource_type: "api_key",
        resource_id: id,
        resource_name: `Key ${index + 1}`,
        rule: "api_key_unused",
        reason_key: "unused",
        params: { days: 100 },
        identity: { key_prefix: `sk-${id}` },
        owner: { user_id: "bo", name: null },
      }),
    ),
    finding({
      id: "bot",
      resource_type: "channel_bot",
      resource_id: "b1",
      resource_name: "Help desk",
      rule: "bot_unused",
      reason_key: "no_message",
      identity: { platform: "telegram" },
    }),
    finding({ id: "snoozed", resource_name: "Snoozed one", snoozed_until: "2026-12-30T00:00:00Z" }),
    finding({
      id: "nameless",
      resource_type: "routine",
      resource_id: "r3",
      resource_name: "",
      rule: "routine_unread",
      reason_key: "output_unread",
    }),
  ];
  vi.mocked(apiClient.get).mockImplementation(async (path, options) => {
    const params = (options?.params ?? {}) as Record<string, string>;
    if (path === "/housekeeping/findings") {
      if (failing) throw new Error("down");
      const items = findings.filter(
        (item) => !params.resource_type || item.resource_type === params.resource_type,
      );
      return { items, total: items.length, as_of: null, enabled: true };
    }
    if (path === "/housekeeping/planned-actions") return { items: planned };
    throw new Error(`unexpected read ${String(path)}`);
  });
});

afterEach(() => {
  cleanup();
  vi.mocked(apiClient.get).mockReset();
});

describe("the To review tab", () => {
  it("groups the suggestions into sections, the largest saving first", async () => {
    show();
    await screen.findByText("Ticket triage");
    const headings = screen
      .getAllByRole("button", { expanded: true })
      .concat(screen.getAllByRole("button", { expanded: false }))
      .map((button) => button.textContent);
    expect(headings[0]).toMatch(/^Routines3 suggestions · \$5\.79\/mo/);
    expect(headings[1]).toMatch(/^Agents1 suggestion · \$3\.00\/mo/);
    expect(screen.getByRole("link", { name: "Open Routines" })).toHaveAttribute(
      "href",
      "/routines?show=review",
    );
    expect(screen.queryByText("Snoozed one")).not.toBeInTheDocument();
  });

  it("folds a section that saves nothing until it is opened, and shows three rows, then more", async () => {
    show();
    const keys = await screen.findByRole("button", { name: /^API keys/ });
    expect(keys).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("Key 1")).not.toBeInTheDocument();

    await userEvent.click(keys);
    expect(screen.getByText("Key 1")).toBeVisible();
    expect(screen.queryByText("Key 4")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show 2 more" }));
    expect(screen.getByText("Key 5")).toBeVisible();
    expect(screen.queryByRole("button", { name: /Show \d more/ })).not.toBeInTheDocument();
  });

  it("opens every section for a reader who may not see spending, and shows no amounts", async () => {
    show(false);
    await screen.findByText("Key 1");
    expect(screen.queryByRole("button", { expanded: false })).not.toBeInTheDocument();
    expect(screen.queryByText(/\/mo/)).not.toBeInTheDocument();
  });

  it("draws each resource as it looks where it lives", async () => {
    show(false);
    const routine = (await screen.findByText("Ticket triage")).closest("li")!;
    expect(within(routine).getByText("Every 6 hours")).toBeVisible();
    expect(within(screen.getByText("KPI pull").closest("li")!).getByText("Paused")).toBeVisible();
    expect(within(screen.getByText("Key 1").closest("li")!).getByText("sk-k1")).toBeVisible();
    const agent = screen.getByText("Quarterly writer").closest("li")!;
    expect(agent.querySelector("[data-agent-avatar='a1']")).not.toBeNull();
    expect(within(agent).getByText("Owned by Ana Nowak")).toBeInTheDocument();
    expect(
      within(screen.getByText("Key 1").closest("li")!).getByText("Owned by Member"),
    ).toBeInTheDocument();
    expect(screen.getByText("Quarterly writer")).toHaveAttribute("href", "/agents/a1");
    expect(within(agent).getByRole("link", { name: "review agent" })).toHaveAttribute(
      "href",
      "/agents/a1",
    );
  });

  it("names a routine nobody named, and marks it as saving nothing", async () => {
    show();
    const row = (await screen.findByText("Unnamed routine")).closest("li")!;
    expect(within(row).getByText("—")).toBeVisible();
  });

  it("dates each reason by when it was first seen", async () => {
    show();
    const row = (await screen.findByText("Quarterly writer")).closest("li")!;
    expect(within(row).getByTitle(/first seen/)).toBeInTheDocument();
  });

  it.each([
    ["owner", ["Ana Nowak", "Member", "The organization"]],
    ["rule", ["Routine runs more often than it is read", "Agent nobody uses"]],
  ])("groups by %s from the control, and keeps the choice in the link", async (by, titles) => {
    show();
    await screen.findByText("Ticket triage");
    await userEvent.click(screen.getByRole("button", { name: by === "owner" ? "Owner" : "Rule" }));
    for (const title of titles)
      expect(screen.getByRole("button", { name: new RegExp(`^${title}`) })).toBeVisible();
    expect(window.location.search).toContain(`group=${by}`);
    await userEvent.click(screen.getByRole("button", { name: "Type" }));
    expect(screen.getByRole("button", { name: /^Routines/ })).toBeVisible();
  });

  it("names what falls due this week above the list, and opens Coming up", async () => {
    planned = [
      {
        id: "p1",
        kind: "pause",
        resource_type: "routine",
        resource_id: "r1",
        resource_name: "Ticket triage",
        warned_at: new Date().toISOString(),
        due_at: new Date(Date.now() + 2 * DAY).toISOString(),
        done_at: null,
        source_ids: [],
      },
      {
        id: "p2",
        kind: "revoke",
        resource_type: "api_key",
        resource_id: "k1",
        resource_name: "",
        warned_at: new Date().toISOString(),
        due_at: new Date(Date.now() + 5 * DAY).toISOString(),
        done_at: null,
        source_ids: [],
      },
    ];
    const onSee = show();
    expect(await screen.findByText("2 things happen this week")).toBeVisible();
    expect(
      screen.getByText(/Ticket triage pauses on .* · Unnamed resource is revoked on/),
    ).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "See coming up" }));
    expect(onSee).toHaveBeenCalledOnce();
  });

  it("says when nothing waits for review", async () => {
    findings = [finding({ id: "snoozed", snoozed_until: "2026-12-30T00:00:00Z" })];
    show();
    expect(await screen.findByText("Nothing to review")).toBeVisible();
  });

  it("says when the suggestions could not be read, and reads them again on Retry", async () => {
    failing = true;
    show();
    expect(await screen.findByText("The suggestions could not be loaded.")).toBeVisible();
    failing = false;
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Ticket triage")).toBeVisible();
  });
});
