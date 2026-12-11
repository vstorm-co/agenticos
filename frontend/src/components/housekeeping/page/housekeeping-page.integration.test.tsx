import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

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
  finding({ id: "f2", resource_type: "agent", resource_id: "a1", estimated_monthly_usd: "3" }),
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
      },
      {
        resource_type: "agent",
        count: 1,
        oldest_since: "2026-11-12T00:00:00Z",
        newest_since: "2026-11-12T00:00:00Z",
        estimated_monthly_usd: "3",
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
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function show() {
  return render(<HousekeepingPage />, { wrapper });
}

function figure(label: string) {
  return screen.getByRole("button", { name: new RegExp(label) });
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
    ["an admin", [Perm.orgSettings]],
    ["a member", []],
  ])(
    "counts for %s every planned action due this week that the planned read lists",
    async (_who, permissions) => {
      caller.permissions = new Set(permissions);
      const planned = (id: string, days: number, done = false): PlannedPause => ({
        id,
        kind: "revoke",
        resource_type: "api_key",
        resource_id: id,
        resource_name: `Key ${id}`,
        warned_at: new Date().toISOString(),
        due_at: new Date(Date.now() + days * DAY).toISOString(),
        done_at: done ? new Date().toISOString() : null,
        source_ids: [],
      });
      reads.planned = [
        planned("soon", 2),
        planned("later", 20),
        planned("week", 6),
        planned("done", 1, true),
      ];
      show();

      await waitFor(() =>
        expect(within(figure("Coming up this week")).getByText("2")).toBeVisible(),
      );
      expect(await screen.findByText("2 things happen this week")).toBeVisible();

      await userEvent.click(figure("Coming up this week"));
      const week = await screen.findByRole("region", { name: "This week" });
      expect(within(week).getAllByRole("listitem")).toHaveLength(2);
      expect(
        within(screen.getByRole("region", { name: "Later" })).getAllByRole("listitem"),
      ).toHaveLength(1);
    },
  );

  it("counts what waits, what it saves, what falls due this week and what was set aside", async () => {
    show();
    await waitFor(() => expect(within(figure("Coming up this week")).getByText("1")).toBeVisible());
    expect(within(figure("To review")).getByText("2")).toBeVisible();
    expect(within(figure("Could save / month")).getByText(/15\.50/)).toBeVisible();
    await waitFor(() => expect(within(figure("Hidden and kept")).getByText("3")).toBeVisible());
  });

  it("leaves the saving out for a reader who may not see spending", async () => {
    reads.summary = summary({ money_visible: false });
    show();
    await screen.findByRole("button", { name: /To review/ });
    expect(screen.queryByRole("button", { name: /Could save/ })).not.toBeInTheDocument();
  });

  it("opens a card's own tab", async () => {
    show();
    await userEvent.click(await screen.findByRole("button", { name: /Hidden and kept/ }));
    expect(screen.getByRole("tab", { name: "Hidden and kept" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(figure("Hidden and kept")).toHaveAttribute("aria-pressed", "true");
    expect(figure("To review")).toHaveAttribute("aria-pressed", "false");
    await userEvent.click(figure("To review"));
    expect(screen.getByRole("tab", { name: "To review" })).toHaveAttribute("aria-selected", "true");
  });

  it("opens the tab its link names, and To review for anything else", async () => {
    url.params = new URLSearchParams("tab=coming-up");
    show();
    expect(await screen.findByRole("tab", { name: "Coming up" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    cleanup();
    url.params = new URLSearchParams("tab=nonsense");
    show();
    expect(await screen.findByRole("tab", { name: "To review" })).toHaveAttribute(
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

  it("opens Coming up from the strip naming this week's pauses", async () => {
    show();
    await userEvent.click(await screen.findByRole("button", { name: "See coming up" }));
    expect(screen.getByRole("tab", { name: "Coming up" })).toHaveAttribute("aria-selected", "true");
  });

  it("switches tab from the tab strip", async () => {
    show();
    await userEvent.click(await screen.findByRole("tab", { name: "History" }));
    expect(screen.getByRole("tab", { name: "History" })).toHaveAttribute("aria-selected", "true");
  });

  it("shows a dash for a figure whose read failed, and counts what has no saving as none", async () => {
    reads.failing = ["/housekeeping/planned-actions", "/housekeeping/mutes"];
    reads.summary = summary({
      as_of: null,
      items: [
        {
          resource_type: "skill",
          count: 4,
          oldest_since: "2026-11-12T00:00:00Z",
          newest_since: "2026-11-12T00:00:00Z",
          estimated_monthly_usd: null,
        },
      ],
    });
    org.active = null;
    show();
    await waitFor(() => expect(within(figure("Coming up this week")).getByText("—")).toBeVisible());
    await waitFor(() => expect(within(figure("Hidden and kept")).getByText("—")).toBeVisible());
    expect(within(figure("To review")).getByText("4")).toBeVisible();
    expect(within(figure("Could save / month")).getByText(/0\.00/)).toBeVisible();
    expect(screen.queryByText(/as of/)).not.toBeInTheDocument();
  });

  it("says when the summary could not be read, and reads it again on Retry", async () => {
    reads.summary = new Error("down");
    show();
    expect(await screen.findByText("Housekeeping could not be loaded.")).toBeVisible();
    reads.summary = summary();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("tab", { name: "To review" })).toBeVisible();
  });
});
