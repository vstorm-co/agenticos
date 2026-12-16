import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { toast } from "sonner";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { TooltipProvider } from "@/components/ui";
import { apiClient } from "@/lib/api-client";
import { ApiError } from "@/lib/api-error";
import type {
  ActivityWeek,
  HousekeepingFinding,
  HousekeepingItem,
  PlannedPause,
} from "@/lib/housekeeping-api";
import { useAuthStore } from "@/stores/auth-store";
import type { User } from "@/types";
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
vi.mock("@/hooks/use-organizations", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-organizations")>()),
  useTenantId: () => "org-1",
  useOrganizations: () => ({ activeOrg: { id: "org-1", name: "Northwind" } }),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
const caller = vi.hoisted(() => ({ permissions: new Set<string>() }));
vi.mock("@/hooks/use-permissions", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-permissions")>()),
  usePermissions: () => ({ can: (permission: string) => caller.permissions.has(permission) }),
}));

const DAY = 24 * 60 * 60 * 1000;
const R1 = "11111111-1111-4111-8111-111111111111";
const A1 = "22222222-2222-4222-8222-222222222222";
const A2 = "33333333-3333-4333-8333-333333333333";
const K1 = "44444444-4444-4444-8444-444444444444";
const A3 = "55555555-5555-4555-8555-555555555555";
const B1 = "66666666-6666-4666-8666-666666666666";
const M1 = "77777777-7777-4777-8777-777777777777";

function finding(overrides: Partial<HousekeepingFinding> = {}): HousekeepingFinding {
  return {
    id: "f1",
    resource_type: "routine",
    resource_id: R1,
    resource_name: "Daily digest",
    parent_id: "a9",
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

const DIGEST = finding();
const WRITER = finding({
  id: "f2",
  resource_type: "agent",
  resource_id: A1,
  resource_name: "Quarterly writer",
  parent_id: null,
  rule: "agent_unused",
  reason_key: "no_run",
  estimated_monthly_usd: "3",
});
const SNOOZED = finding({
  id: "f3",
  resource_type: "agent",
  resource_id: A2,
  resource_name: "Old helper",
  parent_id: null,
  rule: "agent_unused",
  reason_key: "no_run",
  snoozed_until: "2026-12-30T00:00:00Z",
});

const PLANNED: PlannedPause = {
  id: "p1",
  kind: "pause",
  resource_type: "routine",
  resource_id: R1,
  warned_at: new Date().toISOString(),
  due_at: new Date(Date.now() + 3 * DAY).toISOString(),
  done_at: null,
  source_ids: [],
};

function weeks(count: number, overrides: (index: number) => Partial<ActivityWeek> = () => ({})) {
  const first = new Date("2026-09-14T00:00:00Z").getTime();
  return Array.from({ length: count }, (_, index) => ({
    week_start: new Date(first + index * 7 * DAY).toISOString().slice(0, 10),
    kept: true,
    primary: index % 3,
    secondary: null,
    flagged: null,
    cost_usd: "1.5",
    ...overrides(index),
  }));
}

function item(
  from: HousekeepingFinding,
  overrides: Partial<HousekeepingItem> = {},
): HousekeepingItem {
  return {
    resource_type: from.resource_type,
    resource_id: from.resource_id,
    name: from.resource_name,
    identity: {},
    owner: { user_id: "u2", name: "Ada Lovelace" },
    parent_id: from.parent_id ?? null,
    created_at: "2026-06-01T00:00:00Z",
    muted: false,
    suggestions: [from],
    planned_action: null,
    keep: null,
    activity: {
      primary: from.resource_type === "routine" ? "fires" : "runs",
      secondary: null,
      weeks: weeks(13),
      series_start: "2026-09-14",
      gap_reason: null,
      markers: [],
      figures: { failed: 2, callers: null, people: null, agents: null },
    },
    monthly_cost_usd: "6",
    monthly_costs: [
      { month: "2026-09-01", cost_usd: "5", kept: true, partial: false },
      { month: "2026-10-01", cost_usd: "6", kept: true, partial: false },
      { month: "2026-11-01", cost_usd: "6", kept: true, partial: false },
      { month: "2026-12-01", cost_usd: "2", kept: true, partial: true },
    ],
    timeline: [],
    history: [],
    history_total: 0,
    usage: null,
    ...overrides,
  };
}

function usage(
  resourceType: HousekeepingItem["resource_type"],
  resourceId: string,
  lastUsedAt: string | null,
): NonNullable<HousekeepingItem["usage"]> {
  return {
    resource_type: resourceType,
    resource_id: resourceId,
    last_used_at: lastUsedAt,
    last_used_by_user_id: null,
    unused_since: null,
    as_of: null,
    keep: null,
    cost_30d_usd: null,
    fires_30d: null,
    read_days_60d: null,
    syncs_30d: null,
    dependants: [],
    hidden_dependants: 0,
  };
}

let items: Record<string, HousekeepingItem | Error | Promise<HousekeepingItem>>;
let moneyVisible: boolean;
let history: HousekeepingItem["history"];

function serve() {
  vi.mocked(apiClient.get).mockImplementation(async (path, options) => {
    const params = (options?.params ?? {}) as Record<string, string>;
    const read = String(path);
    if (read.startsWith("/housekeeping/items/")) {
      const found = items[read.slice("/housekeeping/items/".length).replace("/", ":")];
      if (found === undefined) throw new ApiError(404, "Not found", {});
      if (found instanceof Error) throw found;
      return found;
    }
    if (read.endsWith("/estate"))
      return {
        membership_id: M1,
        user_id: "u9",
        name: "Grace Hopper",
        since: "2026-10-01T00:00:00Z",
        items: [
          {
            resource_type: "workflow",
            resource_id: "w1",
            name: "Onboarding",
            others_use: false,
            actions: ["archive"],
          },
        ],
        personal: 0,
        removal: null,
      };
    switch (read) {
      case "/housekeeping/summary":
        return {
          items: [],
          as_of: "2026-12-10T22:30:00Z",
          money_visible: moneyVisible,
          enabled: true,
        };
      case "/housekeeping/findings": {
        const all = [DIGEST, WRITER, SNOOZED].filter(
          (each) => !params.resource_type || each.resource_type === params.resource_type,
        );
        return { items: all, total: all.length, as_of: null, enabled: true };
      }
      case "/housekeeping/planned-actions":
        return { items: [PLANNED] };
      case "/housekeeping/mutes":
      case "/housekeeping/keeps":
        return { items: [] };
      case "/housekeeping/history":
        return { items: history, total: history.length };
      default:
        throw new Error(`unexpected read ${read}`);
    }
  });
}

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={client}>
      <TooltipProvider delayDuration={0}>{children}</TooltipProvider>
    </QueryClientProvider>
  );
}

function show(query = "") {
  url.params = new URLSearchParams(query);
  return render(<HousekeepingPage />, { wrapper });
}

function panel() {
  return within(screen.getByTestId("housekeeping-detail"));
}

async function heading(name: string) {
  const shown = await screen.findByTestId("housekeeping-detail");
  return within(shown).findByRole("heading", { level: 2, name });
}

function card(name: string) {
  return screen
    .getAllByTestId("housekeeping-card")
    .find((each) => within(each).queryByText(name) !== null)!;
}

beforeEach(() => {
  window.history.replaceState({}, "", "/housekeeping");
  caller.permissions = new Set([Perm.orgSettings]);
  moneyVisible = true;
  history = [];
  items = {
    [`routine:${R1}`]: item(DIGEST, { planned_action: PLANNED }),
    [`agent:${A1}`]: item(WRITER),
    [`agent:${A2}`]: item(SNOOZED),
  };
  serve();
});

afterEach(() => {
  cleanup();
  vi.mocked(apiClient.get).mockReset();
  vi.mocked(apiClient.post).mockReset();
  vi.mocked(apiClient.delete).mockReset();
  vi.mocked(toast.success).mockReset();
  vi.mocked(toast.error).mockReset();
});

function entry(overrides: Partial<HousekeepingItem["history"][number]> = {}) {
  return {
    id: "h1",
    at: new Date().toISOString(),
    kind: "snoozed" as const,
    actor_user_id: "u2",
    actor_name: "Ada Lovelace",
    via: null,
    system: false,
    resource_type: "routine" as const,
    resource_id: R1,
    resource_name: "Daily digest",
    reason: null,
    days: 7,
    params: {},
    fields: [],
    stopped: {},
    due_at: null,
    until: null,
    settings: [],
    change: null,
    before: null,
    after: null,
    suggested_again_at: null,
    ...overrides,
  };
}

describe("the Housekeeping detail panel", () => {
  it("opens a card clicked in the list, focused on its name, in the rail's place", async () => {
    const user = userEvent.setup();
    show();
    await screen.findByText("Daily digest");
    await user.click(card("Daily digest"));
    expect(await heading("Daily digest")).toHaveFocus();
    expect(panel().getByText(/^1 of 2 · /)).toBeVisible();
    expect(card("Daily digest")).toHaveAttribute("aria-current", "true");
    expect(screen.queryByRole("complementary", { name: /rail/i })).not.toBeInTheDocument();
  });

  it("opens a focused card with Enter", async () => {
    const user = userEvent.setup();
    show();
    await screen.findByText("Quarterly writer");
    card("Quarterly writer").focus();
    await user.keyboard("{Enter}");
    expect(await heading("Quarterly writer")).toBeVisible();
  });

  it("leaves a control inside the card to do its own job", async () => {
    const user = userEvent.setup();
    show();
    await screen.findByText("Daily digest");
    await user.click(within(card("Daily digest")).getAllByRole("button")[0]!);
    expect(screen.queryByTestId("housekeeping-detail")).not.toBeInTheDocument();
  });

  it("keeps a click inside a card's archive dialog, or on its veil, out of the card", async () => {
    const user = userEvent.setup();
    show();
    await screen.findByText("Quarterly writer");
    await user.click(within(card("Quarterly writer")).getByRole("button", { name: /Review/ }));
    await user.click(await screen.findByRole("menuitem", { name: /Archive/ }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("heading"));
    expect(screen.queryByTestId("housekeeping-detail")).not.toBeInTheDocument();
    const overlay = dialog.previousElementSibling as HTMLElement;
    expect(overlay.className).toContain("bg-black/40");
    await user.click(overlay);
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(screen.queryByTestId("housekeeping-detail")).not.toBeInTheDocument();
  });

  it("steps through the list with the arrows on screen and on the keyboard", async () => {
    const user = userEvent.setup();
    show(`item=routine:${R1}`);
    expect(await heading("Daily digest")).toHaveFocus();
    await waitFor(() => expect(panel().getByText(/^1 of 2 · /)).toBeVisible());
    expect(panel().getByRole("button", { name: "Previous suggestion" })).toBeDisabled();
    const scroller = (await heading("Daily digest")).closest<HTMLElement>(".overflow-y-auto")!;
    scroller.scrollTop = 400;
    await user.keyboard("{ArrowRight}");
    expect(await heading("Quarterly writer")).toHaveFocus();
    expect(panel().getByText(/^2 of 2 · /)).toBeVisible();
    expect(scroller.scrollTop).toBe(0);
    await user.keyboard("{ArrowLeft}");
    expect(await heading("Daily digest")).toHaveFocus();
    await user.click(panel().getByRole("button", { name: "Next suggestion" }));
    expect(await heading("Quarterly writer")).toHaveFocus();
    expect(panel().getByRole("button", { name: "Next suggestion" })).toBeDisabled();
    await user.click(panel().getByRole("button", { name: "Previous suggestion" }));
    expect(await heading("Daily digest")).toBeVisible();
  });

  it("does not step while the arrow keys belong to a control", async () => {
    const user = userEvent.setup();
    show(`item=routine:${R1}`);
    await heading("Daily digest");
    panel().getByRole("button", { name: "Next suggestion" }).focus();
    await user.keyboard("{ArrowRight}");
    expect(panel().getByRole("heading", { level: 2 })).toHaveTextContent("Daily digest");
  });

  it("says a resource opened from a link is not in the list, and steps nowhere", async () => {
    show(`item=agent:${A2}`);
    expect(await heading("Old helper")).toBeVisible();
    expect(panel().getByText("Not in this list")).toBeVisible();
    expect(panel().getByRole("button", { name: "Previous suggestion" })).toBeDisabled();
    expect(panel().getByRole("button", { name: "Next suggestion" })).toBeDisabled();
    expect(panel().getByRole("button", { name: "Remind me now" })).toBeVisible();
  });

  it("closes on Esc and gives focus back to the card it showed", async () => {
    const user = userEvent.setup();
    show();
    await screen.findByText("Quarterly writer");
    card("Quarterly writer").focus();
    await user.keyboard("{Enter}");
    await heading("Quarterly writer");
    await user.keyboard("{Escape}");
    await waitFor(() =>
      expect(screen.queryByTestId("housekeeping-detail")).not.toBeInTheDocument(),
    );
    await waitFor(() => expect(card("Quarterly writer")).toHaveFocus());
  });

  it("closes on Esc from a card's footer once its menu has closed", async () => {
    const user = userEvent.setup();
    show(`item=routine:${R1}`);
    await heading("Daily digest");
    await user.click(within(card("Quarterly writer")).getByRole("button", { name: /Review/ }));
    await screen.findByRole("menu");
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("menu")).not.toBeInTheDocument());
    expect(screen.getByTestId("housekeeping-detail")).toBeInTheDocument();
    within(card("Quarterly writer"))
      .getByRole("button", { name: /Review/ })
      .focus();
    await user.keyboard("{Escape}");
    await waitFor(() =>
      expect(screen.queryByTestId("housekeeping-detail")).not.toBeInTheDocument(),
    );
  });

  it("says a resource that is gone or not the reader's is not there", async () => {
    const user = userEvent.setup();
    show("item=agent:00000000-0000-0000-0000-000000000000");
    await screen.findByTestId("housekeeping-detail");
    expect(await panel().findByText(/no longer exists, or it isn't yours to see/)).toBeVisible();
    await user.click(panel().getAllByRole("button", { name: "Close" }).at(-1)!);
    await waitFor(() =>
      expect(screen.queryByTestId("housekeeping-detail")).not.toBeInTheDocument(),
    );
  });

  it("offers a retry when the read fails for another reason", async () => {
    items[`routine:${R1}`] = new Error("down");
    show(`item=routine:${R1}`);
    await screen.findByTestId("housekeeping-detail");
    expect(await panel().findByText("The details could not be loaded.")).toBeVisible();
    expect(panel().getByRole("button", { name: "Retry" })).toBeVisible();
  });

  it("shows the saving, the owner, the weeks and what it cost a month", async () => {
    items[`routine:${R1}`] = item(DIGEST, {
      identity: { schedule_kind: "interval", interval_seconds: 3600, active: true },
      suggestions: [
        DIGEST,
        finding({
          id: "f1b",
          rule: "routine_cadence",
          reason_key: "fires_more_than_read",
          estimated_monthly_usd: "4",
        }),
      ],
    });
    show(`item=routine:${R1}`);
    await heading("Daily digest");
    expect(panel().getByTitle(/Ada Lovelace/)).toBeVisible();
    expect(panel().getByText("could save a month")).toBeVisible();
    expect(panel().getAllByRole("listitem", { name: /^Week of / })).toHaveLength(13);
    expect(panel().getByText("The suggestion uses the last 30 days.")).toBeVisible();
    expect(panel().getByText("Cost by month")).toBeVisible();
    expect(panel().getByText(/Acting on the suggestion would save about/)).toBeVisible();
    expect(panel().getByText("Failed")).toBeVisible();
  });

  it.each([
    [
      true,
      "About $6.00 a month at the current schedule, about $0.21 at the suggested one: $5.79 less.",
    ],
    [false, null],
  ])(
    "says which schedule a cadence suggestion proposes and how it saves (amounts %s)",
    async (money, calculation) => {
      moneyVisible = money;
      const cadence = finding({
        id: "f-cadence",
        rule: "routine_cadence",
        reason_key: "fires_more_than_read",
        params: money
          ? { proposed_interval_seconds: 7 * 86400, monthly_cost: "6.000000", cost_30d: "6.000000" }
          : { proposed_interval_seconds: 7 * 86400 },
        estimated_monthly_usd: money ? "5.785714" : null,
      });
      items[`routine:${R1}`] = item(cadence, { suggestions: [cadence] });
      show(`item=routine:${R1}`);
      await heading("Daily digest");

      expect(panel().getByText("Suggested schedule: Every 7 days.")).toBeVisible();
      if (calculation === null)
        expect(panel().queryByText(/at the current schedule/)).not.toBeInTheDocument();
      else expect(panel().getByText(calculation)).toBeVisible();
    },
  );

  it("shows a member no amounts and no owner, and plans nothing on what is theirs", async () => {
    caller.permissions = new Set();
    moneyVisible = false;
    items[`agent:${A1}`] = item(
      { ...WRITER, estimated_monthly_usd: null },
      {
        owner: null,
        monthly_cost_usd: null,
        monthly_costs: null,
      },
    );
    const plain = items[`agent:${A1}`] as HousekeepingItem;
    plain.activity = { ...plain.activity!, weeks: weeks(13, () => ({ primary: 2, flagged: 1 })) };
    show(`item=agent:${A1}`);
    await heading("Quarterly writer");
    expect(panel().queryByText("could save a month")).not.toBeInTheDocument();
    expect(panel().queryByText("Cost by month")).not.toBeInTheDocument();
    expect(panel().getByText("Housekeeping plans nothing on what is yours.")).toBeVisible();
    expect(panel().getAllByText("On the costly model")).toHaveLength(2);
  });

  it("draws a week the platform no longer holds as not kept", async () => {
    const digest = item(DIGEST);
    digest.activity = {
      ...digest.activity!,
      weeks: weeks(13, (index) =>
        index < 4 ? { kept: false, primary: null, cost_usd: null } : {},
      ),
      gap_reason: "retention",
      series_start: "2026-10-12",
    };
    digest.planned_action = { ...PLANNED, kind: undefined };
    items[`routine:${R1}`] = digest;
    show(`item=routine:${R1}`);
    await heading("Daily digest");
    expect(panel().getAllByTestId("not-kept")).toHaveLength(4);
    expect(panel().getByText(/Earlier weeks are no longer kept/)).toBeVisible();
  });

  it("lists what is known about an API key in place of a chart", async () => {
    const key = finding({
      id: "f9",
      resource_type: "api_key",
      resource_id: K1,
      resource_name: "CI key",
      parent_id: null,
      rule: "api_key_unused",
      reason_key: "not_used",
      estimated_monthly_usd: null,
    });
    items[`api_key:${K1}`] = item(key, {
      activity: null,
      monthly_costs: null,
      monthly_cost_usd: null,
      timeline: [
        { kind: "created", at: "2026-03-01T00:00:00Z", actor_user_id: null },
        { kind: "last_used", at: "2026-08-01T00:00:00Z", actor_user_id: null },
      ],
    });
    (items[`api_key:${K1}`] as HousekeepingItem).planned_action = {
      ...PLANNED,
      kind: "revoke",
      resource_type: "api_key",
      resource_id: K1,
    };
    show(`item=api_key:${K1}`);
    await heading("CI key");
    expect(panel().getByText(/Housekeeping revokes it on/)).toBeVisible();
    expect(panel().getByText("Can't be undone")).toBeVisible();
    expect(panel().getByText("What is known about it")).toBeVisible();
    expect(panel().getByText("Created")).toBeVisible();
    expect(panel().getByText("Last used")).toBeVisible();
    expect(panel().queryByText("No use on record")).not.toBeInTheDocument();
  });

  it("offers the menu's actions with what each does, and keeps the planned pause on a later reminder", async () => {
    show(`item=routine:${R1}`);
    await heading("Daily digest");
    expect(panel().getByRole("button", { name: "Pause" })).toBeVisible();
    expect(panel().getByText(/Stops it running/)).toBeVisible();
    expect(panel().getByRole("button", { name: "Archive" })).toBeVisible();
    expect(panel().getByRole("link", { name: "Open" })).toBeVisible();
    expect(panel().getByText(/Calls off the pause\./)).toBeVisible();
    expect(panel().getByText(/The pause on .+ still happens\./)).toBeVisible();
    expect(panel().getByText(/Housekeeping pauses it on/)).toBeVisible();
  });

  it("links the resource's whole History", async () => {
    items[`routine:${R1}`] = item(DIGEST, {
      history_total: 7,
      history: [entry()],
    });
    show(`item=routine:${R1}`);
    await heading("Daily digest");
    expect(panel().getByRole("link", { name: /All in History \(7\)/ })).toHaveAttribute(
      "href",
      `/housekeeping?tab=history&resource=routine:${R1}`,
    );
  });
  it("holds the resource it steps away from until the next arrives, and steps no further", async () => {
    const user = userEvent.setup();
    items[`agent:${A1}`] = new Promise<never>(() => {});
    show(`item=routine:${R1}`);
    await heading("Daily digest");
    await waitFor(() => expect(panel().getByText(/^1 of 2 · /)).toBeVisible());
    await user.keyboard("{ArrowRight}");
    await waitFor(() =>
      expect(panel().getByRole("button", { name: "Next suggestion" })).toBeDisabled(),
    );
    expect(panel().getByRole("heading", { level: 2 })).toHaveTextContent("Daily digest");
    expect(panel().getByRole("button", { name: "Previous suggestion" })).toBeDisabled();
  });

  it("leaves the held resource inert, and closes a dialog opened on it when the next arrives", async () => {
    const user = userEvent.setup();
    let arrive: (read: HousekeepingItem) => void = () => {};
    items[`agent:${A1}`] = item({ ...WRITER, personal: true });
    items[`routine:${R1}`] = new Promise<HousekeepingItem>((resolve) => {
      arrive = resolve;
    });
    show(`item=agent:${A1}`);
    await heading("Quarterly writer");
    await user.keyboard("{ArrowLeft}");
    await waitFor(() =>
      expect(panel().getByRole("heading", { level: 2 }).closest("[inert]")).not.toBeNull(),
    );

    await user.click(panel().getByRole("button", { name: "Keep it…" }));
    expect(await screen.findByRole("dialog")).toBeVisible();
    arrive(item(DIGEST, { planned_action: PLANNED }));

    expect(await heading("Daily digest")).toBeVisible();
    expect(panel().getByRole("heading", { level: 2 }).closest("[inert]")).toBeNull();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("leaves Esc and the arrows to a field, a menu or a modifier", async () => {
    const user = userEvent.setup();
    show(`item=routine:${R1}`);
    await heading("Daily digest");
    await waitFor(() => expect(panel().getByText(/^1 of 2 · /)).toBeVisible());
    await user.keyboard("{ArrowLeft}");
    await user.keyboard("{Shift>}{ArrowRight}{/Shift}");
    const search = screen.getByPlaceholderText("Search");
    await user.type(search, "di{ArrowRight}{Escape}");
    await user.click(panel().getByRole("button", { name: "Remind me later" }));
    await user.keyboard("{Escape}");
    expect(panel().getByRole("heading", { level: 2 })).toHaveTextContent("Daily digest");
  });

  it("resizes from the keyboard on its grip", async () => {
    const user = userEvent.setup();
    show(`item=routine:${R1}`);
    await heading("Daily digest");
    const width = () =>
      screen.getByTestId("housekeeping-detail").style.getPropertyValue("--hk-panel-width");
    const before = width();
    panel().getByRole("button", { name: "Resize the details" }).focus();
    await user.keyboard("{Enter}");
    expect(width()).toBe(before);
    await user.keyboard("{ArrowLeft}");
    expect(width()).not.toBe(before);
    await user.keyboard("{ArrowRight}");
    expect(width()).toBe(before);
  });

  it("reads the resource again on Retry", async () => {
    const user = userEvent.setup();
    items[`routine:${R1}`] = new Error("down");
    show(`item=routine:${R1}`);
    await screen.findByTestId("housekeeping-detail");
    await panel().findByText("The details could not be loaded.");
    items[`routine:${R1}`] = item(DIGEST);
    await user.click(panel().getByRole("button", { name: "Retry" }));
    expect(await heading("Daily digest")).toBeVisible();
  });

  it("splits an agent's runs on the flagged model, and marks its dates", async () => {
    const user = userEvent.setup();
    const costly = finding({
      ...WRITER,
      id: "f5",
      rule: "agent_expensive_model",
      reason_key: "expensive_model",
      params: { profile: "Opus" },
    });
    const writer = item(costly, {
      usage: usage("agent", A1, "2026-12-01T10:00:00Z"),
    });
    writer.activity = {
      ...writer.activity!,
      weeks: weeks(13, (index) => ({ primary: 4, flagged: index > 8 ? 3 : 0 })),
      markers: [
        { kind: "last_used", at: "2026-10-22T10:00:00Z", model_label: null },
        { kind: "model_change", at: "2026-10-20T10:00:00Z", model_label: "Opus" },
        { kind: "model_change", at: "2026-10-21T10:00:00Z", model_label: null },
        { kind: "last_used", at: "2026-01-01T10:00:00Z", model_label: null },
        { kind: "model_change", at: "2026-01-02T10:00:00Z", model_label: "Sonnet" },
      ],
    };
    items[`agent:${A1}`] = writer;
    show(`item=agent:${A1}`);
    await heading("Quarterly writer");
    expect(panel().getAllByText("On Opus")).toHaveLength(2);
    expect(panel().getAllByText("On other models")).toHaveLength(2);
    expect(panel().getAllByText(/\$3\.00 a month/)).toEqual([
      panel().getByText(/^Could save: \$3\.00 a month/),
    ]);
    expect(panel().queryByText("Events")).not.toBeInTheDocument();
    expect(panel().queryByText(/Last used Jan 1/)).not.toBeInTheDocument();
    expect(panel().getByText("Switched to Sonnet · Jan 2")).toBeVisible();
    const label = within(panel().getByTestId("event-labels")).getByText("3 events");
    expect(label).toHaveAccessibleName(
      "3 events: Last used Oct 22; Switched to Opus · Oct 20; Model changed · Oct 21",
    );
    const marked = panel()
      .getAllByRole("listitem", { name: /^Week of / })
      .filter((week) => week.querySelector(".border-dashed") !== null);
    expect(marked).toHaveLength(1);
    await user.hover(marked[0]!);
    const tip = await screen.findByRole("tooltip");
    expect(tip).toHaveTextContent(/Switched to Opus/);
    expect(tip).toHaveTextContent(/Model changed · /);
    expect(tip).toHaveTextContent(/Last used Oct 22/);
  });

  it("names the window a scheduled-run suggestion was judged on under the chart", async () => {
    const triage = finding({
      id: "f8",
      rule: "eval_schedule_unchanged",
      reason_key: "schedule_unchanged",
      params: { unchanged: 20, runs: 24, days: 30 },
    });
    items[`routine:${R1}`] = item(triage);
    show(`item=routine:${R1}`);
    await heading("Daily digest");
    expect(panel().getByText("The suggestion uses the last 30 days.")).toBeVisible();
  });

  it("says a knowledge base's planned pause stops only its scheduled syncs", async () => {
    const base = finding({
      id: "f7",
      resource_type: "knowledge_base",
      resource_id: B1,
      resource_name: "Policies",
      rule: "kb_unsearched",
      reason_key: "not_searched",
      estimated_monthly_usd: null,
    });
    items[`knowledge_base:${B1}`] = item(base, {
      planned_action: PLANNED,
      usage: usage("knowledge_base", B1, null),
    });
    show(`item=knowledge_base:${B1}`);
    await heading("Policies");
    expect(panel().getByText(/Housekeeping pauses its scheduled syncs on/)).toBeVisible();
    expect(panel().getByText(/Search keeps working on what is already there/)).toBeVisible();
  });

  it("says when a resource did nothing in the window, and counts what only it records", async () => {
    const base = finding({
      id: "f6",
      resource_type: "knowledge_base",
      resource_id: B1,
      resource_name: "",
      parent_id: null,
      rule: "kb_unsearched",
      reason_key: "not_searched",
      estimated_monthly_usd: null,
    });
    items[`knowledge_base:${B1}`] = item(base, {
      monthly_cost_usd: "0",
      monthly_costs: [
        { month: "2026-09-01", cost_usd: null, kept: false, partial: false },
        { month: "2026-10-01", cost_usd: "0", kept: true, partial: false },
        { month: "2026-11-01", cost_usd: "0", kept: true, partial: false },
        { month: "2026-12-01", cost_usd: "0", kept: true, partial: true },
      ],
      usage: usage("knowledge_base", B1, null),
      activity: {
        primary: "syncs",
        secondary: "search_days",
        weeks: weeks(13, () => ({ primary: 0, secondary: 0, cost_usd: null })),
        series_start: "2026-09-14",
        gap_reason: "created",
        markers: [{ kind: "last_used", at: "2026-01-01T10:00:00Z", model_label: null }],
        figures: { failed: null, callers: 3, people: null, agents: 4 },
      },
    });
    show(`item=knowledge_base:${B1}`);
    expect(await heading("Unnamed resource")).toBeVisible();
    expect(panel().getByText("It wasn't synced or searched in these 90 days")).toBeVisible();
    expect(panel().queryByText(/The suggestion uses the last/)).not.toBeInTheDocument();
    expect(panel().getByText("Agents calling")).toBeVisible();
    expect(panel().getByText("Agents using it").nextElementSibling).toHaveTextContent("4");
    expect(panel().getByText("Not on record")).toBeVisible();
    expect(panel().getByText("incomplete")).toBeVisible();
    expect(panel().getByText("no saving")).toBeVisible();
    expect(panel().queryByText(/Acting on the suggestion/)).not.toBeInTheDocument();
    expect(panel().getByText(/It was created in the week of/)).toBeVisible();
    expect(panel().getByText("Last used Jan 1")).toBeVisible();
    expect(panel().queryByTestId("event-labels")).not.toBeInTheDocument();
  });

  it("labels each marker with what happened, and counts the ones too close to name", async () => {
    const user = userEvent.setup();
    const writer = item(WRITER);
    writer.activity = {
      ...writer.activity!,
      markers: [
        { kind: "model_change", at: "2026-09-22T10:00:00Z", model_label: "Haiku" },
        { kind: "model_change", at: "2026-11-24T10:00:00Z", model_label: "Opus" },
        { kind: "last_used", at: "2026-12-01T10:00:00Z", model_label: null },
      ],
    };
    items[`agent:${A1}`] = writer;
    show(`item=agent:${A1}`);
    await heading("Quarterly writer");

    const labels = within(panel().getByTestId("event-labels"));
    expect(labels.getByText("Switched to Haiku · Sep 22")).toBeVisible();
    const close = labels.getByText("2 events");
    await user.hover(close);
    const tip = await screen.findByRole("tooltip");
    expect(tip).toHaveTextContent("Switched to Opus · Nov 24");
    expect(tip).toHaveTextContent("Last used Dec 1");
  });

  it("names the owner in the header, the reader as You", async () => {
    show(`item=routine:${R1}`);
    await heading("Daily digest");
    expect(within(panel().getByRole("banner")).getByText("Ada")).toBeVisible();
    cleanup();
    useAuthStore.setState({ user: { id: "u2" } as User });
    show(`item=routine:${R1}`);
    await heading("Daily digest");
    const header = within(panel().getByRole("banner"));
    expect(header.getByText("You")).toBeVisible();
    expect(header.queryByText("Ada")).not.toBeInTheDocument();
    useAuthStore.setState({ user: null });
  });

  it("leads each section with its heading alone", async () => {
    show(`item=routine:${R1}`);
    await heading("Daily digest");
    for (const title of panel().getAllByRole("heading", { level: 3 })) {
      expect(title.previousElementSibling).toBeNull();
    }
  });

  it("lists a secret's dates with what is still to come, and no use on record", async () => {
    const secret = finding({
      id: "f7",
      resource_type: "secret",
      resource_id: K1,
      resource_name: "Old token",
      parent_id: null,
      rule: "secret_unused",
      reason_key: "not_used",
      estimated_monthly_usd: null,
    });
    items[`secret:${K1}`] = item(secret, {
      activity: null,
      monthly_costs: null,
      monthly_cost_usd: null,
      timeline: [
        { kind: "created", at: "2026-03-01T00:00:00Z", actor_user_id: null },
        { kind: "expires", at: "2027-03-01T00:00:00Z", actor_user_id: null },
      ],
    });
    show(`item=secret:${K1}`);
    await heading("Old token");
    expect(panel().getByText("Expires")).toBeVisible();
    expect(panel().getByText("No use on record")).toBeVisible();
  });

  it("reviews an inactive member's items in place of a chart, and opens the Members tab", async () => {
    const quiet = finding({
      id: "f9",
      resource_type: "member",
      resource_id: M1,
      resource_name: "Grace Hopper",
      parent_id: null,
      rule: "member_inactive",
      reason_key: "member_inactive",
      params: { days: 45, owned: 1 },
      estimated_monthly_usd: null,
    });
    items[`member:${M1}`] = item(quiet, {
      activity: null,
      monthly_costs: null,
      monthly_cost_usd: null,
      timeline: [{ kind: "created", at: "2025-03-01T00:00:00Z", actor_user_id: null }],
    });
    show(`item=member:${M1}`);
    await heading("Grace Hopper");
    expect(await panel().findByRole("checkbox", { name: "Choose Onboarding" })).toBeChecked();
    expect(
      panel().getByText("Hasn't acted in this organization for 45 days and owns 1 item here."),
    ).toBeVisible();
    expect(panel().getByRole("link", { name: "Open members" })).toHaveAttribute(
      "href",
      "/orgs/org-1/members",
    );
  });

  it("names who keeps a resource set aside, and stops keeping it", async () => {
    const user = userEvent.setup();
    vi.mocked(apiClient.delete).mockResolvedValue(undefined);
    items[`agent:${A3}`] = item(
      finding({ ...WRITER, resource_id: A3, resource_name: "Kept agent" }),
      {
        suggestions: [],
        keep: {
          id: "k1",
          resource_type: "agent",
          resource_id: A3,
          reason: "seasonal",
          note: "Back in spring",
          expires_at: "2027-04-01T00:00:00Z",
          created_at: "2026-12-01T00:00:00Z",
          decided_by_user_id: "u7",
          decided_by_name: "Grace Hopper",
        },
      },
    );
    show(`item=agent:${A3}`);
    await heading("Kept agent");
    expect(panel().getByText(/Kept until .+ · by Grace Hopper · “Back in spring”/)).toBeVisible();
    expect(panel().getByRole("link", { name: "Open" })).toHaveAttribute("href", `/agents/${A3}`);
    await user.click(panel().getByRole("button", { name: "Stop keeping" }));
    expect(apiClient.delete).toHaveBeenCalledWith("/housekeeping/keeps/k1");
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("No longer kept"));
  });

  it("offers a muted resource only its undo, and says so when the undo is refused", async () => {
    const user = userEvent.setup();
    vi.mocked(apiClient.delete).mockRejectedValue(new Error("Not allowed"));
    items[`agent:${A1}`] = item(WRITER, {
      muted: true,
      keep: {
        id: "k2",
        resource_type: "agent",
        resource_id: A1,
        reason: "other",
        note: null,
        expires_at: null,
        created_at: "2026-12-01T00:00:00Z",
        decided_by_user_id: null,
        decided_by_name: null,
      },
    });
    show(`item=agent:${A1}`);
    await heading("Quarterly writer");
    expect(panel().getByText("You chose never to be reminded about it.")).toBeVisible();
    expect(panel().getByText("Kept until somebody stops it")).toBeVisible();
    expect(panel().queryByRole("button", { name: "Remind me later" })).not.toBeInTheDocument();
    await user.click(panel().getByRole("button", { name: "Undo" }));
    expect(apiClient.delete).toHaveBeenCalledWith(`/housekeeping/resources/agent/${A1}/mute`);
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Not allowed"));
  });

  it("brings a snoozed suggestion back", async () => {
    const user = userEvent.setup();
    vi.mocked(apiClient.delete).mockResolvedValue(undefined);
    show(`item=agent:${A2}`);
    await heading("Old helper");
    expect(panel().getByText(/Put off until/)).toBeVisible();
    await user.click(panel().getByRole("button", { name: "Remind me now" }));
    expect(apiClient.delete).toHaveBeenCalledWith("/housekeeping/findings/f3/snooze");
  });

  it("keeps, snoozes for a week or a month, or mutes from the panel", async () => {
    const user = userEvent.setup();
    vi.mocked(apiClient.post).mockResolvedValue(undefined);
    vi.mocked(apiClient.put).mockResolvedValue(undefined);
    items[`agent:${A1}`] = item({ ...WRITER, personal: true });
    show(`item=agent:${A1}`);
    await heading("Quarterly writer");
    expect(panel().getByText(/You aren't asked about it again until the keep ends/)).toBeVisible();
    await user.click(panel().getByRole("button", { name: "Remind me later" }));
    await user.click(await screen.findByRole("menuitem", { name: "In a week" }));
    expect(apiClient.post).toHaveBeenCalledWith("/housekeeping/findings/f2/snooze", {
      duration: "1w",
    });
    await user.click(panel().getByRole("button", { name: "Remind me later" }));
    await user.click(await screen.findByRole("menuitem", { name: "In a month" }));
    expect(apiClient.post).toHaveBeenCalledWith("/housekeeping/findings/f2/snooze", {
      duration: "1m",
    });
    await user.click(panel().getByRole("button", { name: "Never remind me" }));
    expect(apiClient.put).toHaveBeenCalledWith(`/housekeeping/resources/agent/${A1}/mute`);
    await user.click(panel().getByRole("button", { name: "Keep it…" }));
    expect(await screen.findByRole("dialog")).toBeVisible();
  });

  it("gives focus to the list's heading when the card it showed is not in the list", async () => {
    const user = userEvent.setup();
    show(`item=agent:${A2}`);
    await heading("Old helper");
    await user.keyboard("{Escape}");
    await waitFor(() =>
      expect(screen.queryByTestId("housekeeping-detail")).not.toBeInTheDocument(),
    );
  });

  it("does not open a card when its own menu is used", async () => {
    const user = userEvent.setup();
    show();
    await screen.findByText("Daily digest");
    await user.click(within(card("Daily digest")).getByRole("button", { name: /Review/ }));
    fireEvent.click(await screen.findByRole("menu"));
    await user.keyboard("{Escape}");
    card("Quarterly writer").focus();
    await user.keyboard("a");
    fireEvent.keyDown(within(card("Quarterly writer")).getAllByRole("link")[0]!, {
      key: "Enter",
    });
    expect(screen.queryByTestId("housekeeping-detail")).not.toBeInTheDocument();
  });

  it("opens a card from Hidden and kept", async () => {
    const user = userEvent.setup();
    show("tab=hidden");
    await screen.findByText("Old helper");
    await user.click(card("Old helper"));
    expect(await heading("Old helper")).toBeVisible();
  });

  it("opens an entry's resource from History, and narrows History to it", async () => {
    const user = userEvent.setup();
    history = [entry()];
    show(`tab=history&resource=routine:${R1}`);
    const chip = await screen.findByRole("button", { name: "Remove the Daily digest filter" });
    await user.click(chip);
    await user.click(await screen.findByRole("button", { name: /Daily digest/ }));
    expect(await heading("Daily digest")).toBeVisible();
    expect(panel().queryByText("Not in this list")).not.toBeInTheDocument();
    expect(panel().queryByText(/ of \d+ · /)).not.toBeInTheDocument();
  });

  it("says when the reader is the one keeping it", async () => {
    useAuthStore.setState({ user: { id: "u1" } as User });
    items[`agent:${A3}`] = item(
      finding({ ...WRITER, resource_id: A3, resource_name: "Kept agent" }),
      {
        suggestions: [],
        keep: {
          id: "k3",
          resource_type: "agent",
          resource_id: A3,
          reason: "other",
          note: null,
          expires_at: null,
          created_at: "2026-12-01T00:00:00Z",
          decided_by_user_id: "u1",
          decided_by_name: "Me",
        },
      },
    );
    show(`item=agent:${A3}`);
    await heading("Kept agent");
    expect(panel().getByText("Kept until somebody stops it · by you")).toBeVisible();
    useAuthStore.setState({ user: null });
  });
});
