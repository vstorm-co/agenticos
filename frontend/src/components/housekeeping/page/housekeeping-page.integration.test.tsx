import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { TooltipProvider } from "@/components/ui";
import { apiClient } from "@/lib/api-client";
import type {
  HousekeepingFinding,
  HousekeepingSummary,
  PlannedPause,
} from "@/lib/housekeeping-api";
import { Perm } from "@/types/permissions";
import { HousekeepingPage } from "./housekeeping-page";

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
const org = vi.hoisted(() => ({
  active: { id: "org-1", name: "Northwind" } as { id: string; name: string } | null,
}));
vi.mock("@/hooks/use-organizations", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-organizations")>()),
  useTenantId: () => "org-1",
  useOrganizations: () => ({ activeOrg: org.active }),
}));
const caller = vi.hoisted(() => ({ permissions: new Set<string>() }));
vi.mock("@/hooks/use-permissions", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-permissions")>()),
  usePermissions: () => ({ can: (permission: string) => caller.permissions.has(permission) }),
}));

const DAY = 24 * 60 * 60 * 1000;

function finding(overrides: Partial<HousekeepingFinding> = {}): HousekeepingFinding {
  return {
    id: "f1",
    resource_type: "routine",
    resource_id: "r1",
    resource_name: "Daily digest",
    rule: "routine_unread",
    reason_key: "output_unread",
    params: {},
    estimated_monthly_usd: "12.5",
    personal: false,
    evidence_as_of: "2026-12-01T00:00:00Z",
    first_seen_at: "2026-11-12T00:00:00Z",
    snoozed_until: null,
    ...overrides,
  };
}

const FINDINGS = [
  finding(),
  finding({ id: "f1b", rule: "routine_cadence", reason_key: "fires_more_than_read" }),
  finding({
    id: "f2",
    resource_type: "agent",
    resource_id: "a1",
    resource_name: "Quarterly writer",
    estimated_monthly_usd: "3",
  }),
  finding({
    id: "f3",
    resource_type: "agent",
    resource_id: "a2",
    snoozed_until: "2026-12-30T00:00:00Z",
  }),
];

function summary(overrides: Partial<HousekeepingSummary> = {}): HousekeepingSummary {
  return {
    items: [
      {
        resource_type: "routine",
        count: 1,
        oldest_since: "2026-11-12T00:00:00Z",
        newest_since: "2026-11-12T00:00:00Z",
        estimated_monthly_usd: "12.5",
        estimated_monthly_reported: "12.5",
      },
      {
        resource_type: "agent",
        count: 1,
        oldest_since: "2026-11-12T00:00:00Z",
        newest_since: "2026-11-12T00:00:00Z",
        estimated_monthly_usd: "3",
        estimated_monthly_reported: "3",
      },
    ],
    as_of: "2026-12-10T22:30:00Z",
    money_visible: true,
    enabled: true,
    ...overrides,
  };
}

const PLANNED: PlannedPause[] = [
  {
    id: "p1",
    kind: "pause",
    resource_type: "routine",
    resource_id: "r1",
    warned_at: new Date().toISOString(),
    due_at: new Date(Date.now() + 3 * DAY).toISOString(),
    done_at: null,
    source_ids: [],
  },
];

let reads: { summary: HousekeepingSummary | Error; failing: string[]; planned: PlannedPause[] };

function serve() {
  vi.mocked(apiClient.get).mockImplementation(async (path, options) => {
    const params = (options?.params ?? {}) as Record<string, string>;
    if (reads.failing.includes(String(path))) throw new Error("down");
    switch (path) {
      case "/housekeeping/summary":
        if (reads.summary instanceof Error) throw reads.summary;
        return reads.summary;
      case "/housekeeping/findings": {
        const items = FINDINGS.filter(
          (item) => !params.resource_type || item.resource_type === params.resource_type,
        );
        return { items, total: items.length, as_of: null, enabled: true };
      }
      case "/housekeeping/planned-actions":
        return { items: reads.planned };
      case "/housekeeping/mutes":
        return {
          items: [{ resource_type: "skill", resource_id: "s1", resource_name: "x", muted_at: "" }],
        };
      case "/housekeeping/keeps":
        return {
          items: [
            {
              id: "k1",
              resource_type: "agent",
              resource_id: "a3",
              resource_name: "Kept agent",
              reason: "seasonal",
              note: null,
              expires_at: null,
              created_at: "2026-12-01T00:00:00Z",
              decided_by_user_id: null,
              decided_by_name: null,
            },
          ],
        };
      case "/housekeeping/history":
        return { items: [], total: 0 };
      default:
        throw new Error(`unexpected read ${String(path)}`);
    }
  });
}

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={client}>
      <TooltipProvider>{children}</TooltipProvider>
    </QueryClientProvider>
  );
}

function show() {
  return render(<HousekeepingPage />, { wrapper });
}

function tab(name: string) {
  return screen.getByRole("tab", { name: new RegExp(`^${name}`) });
}

function cards() {
  return screen.queryAllByTestId("housekeeping-card");
}

beforeEach(() => {
  url.params = new URLSearchParams();
  caller.permissions = new Set();
  org.active = { id: "org-1", name: "Northwind" };
  reads = { summary: summary(), failing: [], planned: PLANNED };
  serve();
});

afterEach(() => {
  cleanup();
  vi.mocked(apiClient.get).mockReset();
});

describe("the Housekeeping page", () => {
  it("names the organization and when the suggestions were worked out", async () => {
    show();
    expect(await screen.findByRole("heading", { name: "Housekeeping" })).toBeInTheDocument();
    expect(screen.getByText(/What's unused across Northwind, and what happens next/)).toBeVisible();
    expect(await screen.findByText(/as of/)).toBeVisible();
  });

  it.each([
    ["links whoever may change them to the rules", [Perm.orgSettings], true],
    ["shows nobody else the rules", [] as string[], false],
  ])("%s", async (_case, permissions, shown) => {
    caller.permissions = new Set(permissions);
    show();
    await screen.findByRole("tab", { name: /^To review/ });
    const rules = screen.queryByRole("link", { name: "Rules and switches" });
    if (shown)
      expect(rules).toHaveAttribute(
        "href",
        "/orgs/org-1/members?tab=governance#housekeeping-rules",
      );
    else expect(rules).not.toBeInTheDocument();
  });

  it("counts on To review's tab the cards it draws, one per resource", async () => {
    show();
    await screen.findByText("Daily digest");
    await waitFor(() => expect(within(tab("To review")).getByText("2")).toBeVisible());
    expect(cards()).toHaveLength(2);
    await waitFor(() => expect(within(tab("Hidden and kept")).getByText("3")).toBeVisible());
    expect(tab("History").textContent).toBe("History");
  });

  it("draws no count on a tab whose read failed", async () => {
    reads.failing = ["/housekeeping/findings", "/housekeeping/mutes"];
    show();
    expect(await screen.findByText("The suggestions could not be loaded.")).toBeVisible();
    expect(tab("To review").textContent).toBe("To review");
    await waitFor(() =>
      expect(screen.getByText("What you set aside could not be loaded.")).toBeVisible(),
    );
    expect(tab("Hidden and kept").textContent).toBe("Hidden and kept");
  });

  it("filters To review from the rail's bars, from any tab, and keeps the grid", async () => {
    url.params = new URLSearchParams("tab=history");
    show();
    await userEvent.click(await screen.findByRole("button", { name: /^Agents · 1/ }));
    expect(tab("To review")).toHaveAttribute("aria-selected", "true");
    expect(window.location.search).toContain("type=agent");
    await waitFor(() => expect(cards()).toHaveLength(1));
    expect(screen.getByRole("button", { name: "Remove the Agents filter" })).toBeVisible();
  });

  it("names Other by the rail's own fold, for the measure it shows", async () => {
    const item = (resource_type: HousekeepingSummary["items"][number]["resource_type"]) => ({
      resource_type,
      count: 1,
      oldest_since: "2026-11-12T00:00:00Z",
      newest_since: "2026-11-12T00:00:00Z",
      estimated_monthly_usd: null,
      estimated_monthly_reported: null,
    });
    reads.summary = summary({
      items: [
        ...summary().items,
        ...(
          ["workflow", "knowledge_base", "skill", "channel_bot", "eval_suite", "api_key"] as const
        ).map(item),
        item("secret"),
      ],
    });
    show();
    await userEvent.click(await screen.findByRole("button", { name: "Count" }));
    await userEvent.click(screen.getByRole("button", { name: /^Other/ }));
    expect(await screen.findByText("No suggestion matches these filters")).toBeVisible();
    expect(screen.getByRole("heading", { name: /^Other/ })).toBeVisible();
  });

  it("shows in the list what falls due this week", async () => {
    show();
    await userEvent.click(await screen.findByRole("button", { name: "Show in list" }));
    expect(
      await screen.findByRole("button", { name: "Remove the Falls due this week filter" }),
    ).toBeVisible();
  });

  it("lands a Coming up link on To review, filtered to what falls due this week", async () => {
    url.params = new URLSearchParams("tab=coming-up");
    show();
    expect(
      await screen.findByRole("button", { name: "Remove the Falls due this week filter" }),
    ).toBeVisible();
    expect(tab("To review")).toHaveAttribute("aria-selected", "true");
  });

  it("opens an older grouped link as the plain card list", async () => {
    url.params = new URLSearchParams("group=owner");
    show();
    expect(await screen.findAllByTestId("housekeeping-card")).not.toHaveLength(0);
    expect(tab("To review")).toHaveAttribute("aria-selected", "true");
    expect(screen.queryByRole("button", { name: /^Remove the / })).not.toBeInTheDocument();
  });

  it("opens Hidden and kept from the rail", async () => {
    show();
    await userEvent.click(await screen.findByRole("button", { name: "Open" }));
    expect(tab("Hidden and kept")).toHaveAttribute("aria-selected", "true");
  });

  it("opens the tab its link names, and To review for anything else", async () => {
    url.params = new URLSearchParams("tab=hidden");
    show();
    expect(await screen.findByRole("tab", { name: /^Hidden and kept/ })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    cleanup();
    url.params = new URLSearchParams("tab=nonsense");
    show();
    expect(await screen.findByRole("tab", { name: /^To review/ })).toHaveAttribute(
      "aria-selected",
      "true",
    );
  });

  it.each([
    ["a member reads their own part", [] as string[], "true"],
    ["whoever holds org:settings reads all of it", [Perm.orgSettings], "false"],
  ])("lists the history: %s", async (_case, permissions, own) => {
    caller.permissions = new Set(permissions);
    url.params = new URLSearchParams("tab=history");
    show();
    await waitFor(() =>
      expect(apiClient.get).toHaveBeenCalledWith("/housekeeping/history", {
        params: expect.objectContaining({ own }),
      }),
    );
  });

  it.each([
    ["points whoever may switch it on to the setting", [Perm.orgSettings], true],
    ["only says so to anyone else", [] as string[], false],
  ])("says housekeeping is off, and %s", async (_case, permissions, linked) => {
    caller.permissions = new Set(permissions);
    reads.summary = summary({ enabled: false, items: [] });
    show();
    expect(await screen.findByText(/Housekeeping is off/)).toBeVisible();
    const link = screen.queryByRole("link", { name: "Switch it on" });
    if (linked) expect(link).toHaveAttribute("href", "/orgs/org-1/members?tab=governance");
    else expect(link).not.toBeInTheDocument();
  });

  it("switches tab from the tab strip, and keeps the rail", async () => {
    show();
    await userEvent.click(await screen.findByRole("tab", { name: "History" }));
    expect(tab("History")).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("Could save")).toBeVisible();
  });

  it("leaves the saving out for a reader who may not see spending", async () => {
    reads.summary = summary({ money_visible: false });
    org.active = null;
    show();
    await screen.findByText("Daily digest");
    expect(screen.queryByText("Could save")).not.toBeInTheDocument();
    expect(screen.queryByText(/\$/)).not.toBeInTheDocument();
  });

  it("says when the summary could not be read, and reads it again on Retry", async () => {
    reads.summary = new Error("down");
    show();
    expect(await screen.findByText("Housekeeping could not be loaded.")).toBeVisible();
    reads.summary = summary();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("tab", { name: /^To review/ })).toBeVisible();
  });
});
