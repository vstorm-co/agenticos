import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, render, renderHook, screen, within, waitFor } from "@testing-library/react";
import { renderToString } from "react-dom/server";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { toast } from "sonner";

import {
  FindingActions,
  FindingBadge,
  FindingSlot,
  HiddenByYou,
  HousekeepingBanner,
  PlannedActionMenu,
  UsageCard,
} from "@/components/housekeeping";
import {
  useRecentOwnHistory,
  useDueSoon,
  useHousekeepingFindings,
  useHousekeepingWeekly,
  useRowFindings,
  useRowKeeps,
} from "@/hooks/use-housekeeping-findings";
import { CurrencyProvider } from "@/components/providers/currency-provider";
import { apiClient } from "@/lib/api-client";
import type { CurrencyContext } from "@/lib/currency-api";
import type { HousekeepingFinding, PlannedPause, ResourceUsage } from "@/lib/housekeeping-api";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() } };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
const tenant = vi.hoisted(() => ({ id: "org-1" as string | null }));
const currency = vi.hoisted(() => ({ context: null as CurrencyContext | null }));
vi.mock("@/hooks/use-currencies", () => ({ useCurrencies: () => ({ data: currency.context }) }));
vi.mock("@/hooks/use-organizations", () => ({ useTenantId: () => tenant.id }));
vi.mock("@/stores", () => ({
  useAuthStore: (select: (state: { user: { id: string } }) => unknown) =>
    select({ user: { id: "me" } }),
}));
const hint = vi.hoisted(() => ({
  preferences: { housekeeping_hint_seen: false } as
    { housekeeping_hint_seen?: boolean } | undefined,
  save: vi.fn(),
}));
vi.mock("@/hooks/use-console-experience", () => ({
  useConsoleExperience: () => ({
    data: hint.preferences ? { presentation: { preferences: hint.preferences } } : undefined,
    save: { mutate: hint.save },
  }),
}));
vi.mock("@/hooks/use-members", () => ({
  useMembers: (orgId: string) => ({
    members: orgId ? [{ user_id: "ana", full_name: "Ana Nowak" }] : [],
  }),
}));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function finding(overrides: Partial<HousekeepingFinding> = {}): HousekeepingFinding {
  return {
    id: "f1",
    resource_type: "routine",
    resource_id: "r1",
    resource_name: "Daily digest",
    rule: "routine_cadence",
    reason_key: "fires_more_than_read",
    params: { fires: 30, read_every_days: 7 },
    estimated_monthly_usd: "12.5",
    personal: false,
    evidence_as_of: "2026-12-01T00:00:00Z",
    first_seen_at: "2026-11-12T00:00:00Z",
    snoozed_until: null,
    ...overrides,
  };
}

function usage(overrides: Partial<ResourceUsage> = {}): ResourceUsage {
  return {
    resource_type: "routine",
    resource_id: "r1",
    last_used_at: "2026-11-30T12:00:00Z",
    last_used_by_user_id: "ana",
    unused_since: "2026-11-30T12:00:00Z",
    as_of: "2026-12-01T00:00:00Z",
    keep: null,
    cost_30d_usd: "3.2",
    fires_30d: 30,
    read_days_60d: 4,
    syncs_30d: null,
    dependants: [],
    hidden_dependants: 0,
    ...overrides,
  };
}

/** Picks the keep's reason, which the dialog leaves for the reader to choose. */
async function chooseReason(name = "It is needed at certain times") {
  await userEvent.click(await screen.findByRole("combobox", { name: "Why" }));
  await userEvent.click(await screen.findByRole("option", { name }));
}

const routes: Record<string, unknown> = {};

beforeEach(() => {
  vi.clearAllMocks();
  tenant.id = "org-1";
  hint.preferences = { housekeeping_hint_seen: false };
  for (const key of Object.keys(routes)) delete routes[key];
  vi.mocked(apiClient.get).mockImplementation(async (path: string, options?: unknown) => {
    const type = (options as { params?: { resource_type?: string } } | undefined)?.params
      ?.resource_type;
    const key = type ? `${path}?${type}` : path;
    if (!(key in routes)) throw new Error(`unexpected GET ${key}`);
    return routes[key];
  });
  vi.mocked(apiClient.post).mockResolvedValue({});
  vi.mocked(apiClient.delete).mockResolvedValue(undefined);
});

afterEach(() => window.localStorage.clear());

/** Clicks Undo on the last success toast, as a person would on the toast itself. */
function undoLastToast() {
  const options = vi.mocked(toast.success).mock.lastCall?.[1] as
    { action: { label: string; onClick: () => void } } | undefined;
  expect(options?.action.label).toBe("Undo");
  act(() => options?.action.onClick());
}

describe("the finding badge", () => {
  it.each([
    [{ reason_key: "output_unread" }, "Nobody reads the output"],
    [{ reason_key: "paused_long", params: { days: 41 } }, "Paused 41 days"],
    [{ reason_key: "same_answer", params: { runs: 5 } }, "Same answer 5 times"],
    [{ reason_key: "archived_long", params: { days: 1 } }, "Archived 1 day"],
    [{ reason_key: "never_published" }, "Never published"],
    [{ reason_key: "not_searched", params: { days: 75 } }, "Not searched in 75 days"],
    [{ reason_key: "synced_more_than_searched" }, "Synced more often than searched"],
    [{ reason_key: "syncs_change_nothing" }, "Syncs change nothing"],
    [{ reason_key: "no_real_run", params: { days: 61 } }, "No real run in 61 days"],
    [{ reason_key: "not_called", params: { days: 60 } }, "Not called in 60 days"],
    [{ reason_key: "unused", params: { days: 120 } }, "Unused for 120 days"],
    [{ reason_key: "never_used", params: { days: 31 } }, "Never used in 31 days"],
    [{ reason_key: "unreferenced", params: { days: 45 } }, "Nothing uses it"],
    [
      { reason_key: "schedule_unchanged", params: { runs: 30, changed: 2 } },
      "Ran 30 times, 2 after a change",
    ],
    [{ reason_key: "something_new" }, "To review"],
  ])("names %o in a few words", (overrides, text) => {
    render(<FindingBadge finding={finding(overrides as Partial<HousekeepingFinding>)} />);
    expect(screen.getByText(text)).toBeVisible();
  });

  it("keeps the whole reason on hand when its slot shortens it", () => {
    render(<FindingSlot finding={finding({ reason_key: "no_real_run", params: { days: 61 } })} />);

    const reason = screen.getByText("No real run in 61 days");
    expect(reason).toHaveClass("truncate");
    expect(reason.parentElement).toHaveAttribute("title", "No real run in 61 days");
  });
});

describe("the review menu", () => {
  async function open(subject = finding(), onSelect = vi.fn()) {
    render(
      <FindingActions
        finding={subject}
        actions={[
          { key: "frequency", label: "Change frequency", onSelect },
          { key: "delete", label: "Delete…", onSelect: vi.fn(), destructive: true },
        ]}
      />,
      { wrapper },
    );
    await userEvent.click(screen.getByRole("button", { name: "Review" }));
    return onSelect;
  }

  it("states the evidence and the saving, then runs the row's own action", async () => {
    const onSelect = await open();

    expect(
      screen.getByText("Ran 30 times in 30 days; its results are read about every 7 days."),
    ).toBeVisible();
    expect(screen.getByText(/Saves about/)).toBeVisible();
    await userEvent.click(screen.getByRole("menuitem", { name: "Change frequency" }));
    expect(onSelect).toHaveBeenCalledOnce();
  });

  it("never opens the row it sits on, through its menu or its dialog", async () => {
    const opened = vi.fn();
    render(
      <div
        role="button"
        tabIndex={0}
        onClick={opened}
        onKeyDown={(event) => (event.key === "Enter" || event.key === " ") && opened()}
      >
        <FindingActions
          finding={finding()}
          actions={[]}
          plannedPause={{
            id: "p1",
            resource_type: "routine",
            resource_id: "r1",
            warned_at: "2026-12-01T00:00:00Z",
            due_at: "2026-12-08T12:00:00Z",
            done_at: null,
            source_ids: [],
          }}
        />
        <PlannedActionMenu
          planned={{
            id: "p2",
            resource_type: "knowledge_base",
            resource_id: "kb1",
            warned_at: "2026-12-01T00:00:00Z",
            due_at: "2026-12-08T12:00:00Z",
            done_at: null,
            source_ids: [],
          }}
        />
      </div>,
      { wrapper },
    );

    await userEvent.click(screen.getByRole("button", { name: "Review" }));
    expect(screen.getByRole("menu")).toHaveAttribute("data-align", "start");
    await userEvent.click(screen.getByRole("menuitem", { name: "Keep it…" }));
    await chooseReason();
    await userEvent.click(screen.getByRole("button", { name: "Keep" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await userEvent.click(screen.getByRole("button", { name: "Syncs pause Dec 8" }));
    await userEvent.keyboard("{Escape}");
    await userEvent.click(screen.getByRole("button", { name: "Review" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Keep it…" }));
    const overlay = (await screen.findByRole("dialog")).previousElementSibling as HTMLElement;
    expect(overlay.className).toContain("bg-black/40");
    await userEvent.click(overlay);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    screen.getByRole("button", { name: "Review" }).focus();
    await userEvent.keyboard("{Enter}");
    (await screen.findByRole("menuitem", { name: "Keep it…" })).focus();
    await userEvent.keyboard("{Enter}");
    await screen.findByRole("dialog");
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());

    expect(opened).not.toHaveBeenCalled();
  });

  it("says when housekeeping revokes a key, from the suggestion itself", async () => {
    await open(
      finding({
        resource_type: "api_key",
        reason_key: "unused",
        params: { days: 85 },
        planned_action: {
          kind: "revoke",
          warned_at: "2026-12-03T00:00:00Z",
          due_at: "2026-12-10T12:00:00Z",
        },
      }),
    );

    expect(
      screen.getByText(
        "Housekeeping will revoke this key on Dec 10, 2026. Keep it to stop this; Remind me later doesn't.",
      ),
    ).toBeVisible();
  });

  it("says what an unread routine costs rather than what acting saves", async () => {
    await open(finding({ reason_key: "output_unread", params: { days: 31 } }));

    expect(screen.getByText("Nobody has opened its results for 31 days.")).toBeVisible();
    expect(screen.getByText(/Costs about/)).toBeVisible();
  });

  it("says what an unsearched knowledge base costs while its syncs keep running", async () => {
    await open(
      finding({
        resource_type: "knowledge_base",
        reason_key: "not_searched",
        params: { days: 75 },
      }),
    );

    expect(
      screen.getByText("Nobody has searched it for 75 days, and its scheduled syncs keep running."),
    ).toBeVisible();
    expect(screen.getByText(/Costs about/)).toBeVisible();
  });

  it("names the schedule a sync suggestion proposes, and the syncs it avoids", async () => {
    await open(
      finding({
        resource_type: "knowledge_base",
        reason_key: "synced_more_than_searched",
        params: {
          syncs: 720,
          search_days: 3,
          proposed_schedule_minutes: 10080,
          syncs_avoided: 716,
        },
      }),
    );
    expect(
      screen.getByText(
        "Synced 720 times in 30 days and searched on 3 days. Syncing weekly avoids about 716 syncs.",
      ),
    ).toBeVisible();
    expect(screen.getByText(/Saves about/)).toBeVisible();
  });

  it("counts the syncs that changed nothing, and falls back for a schedule it cannot name", async () => {
    await open(
      finding({
        resource_type: "knowledge_base",
        reason_key: "syncs_change_nothing",
        params: { syncs: 120, unchanged: 118, proposed_schedule_minutes: 45, syncs_avoided: 1 },
      }),
    );
    expect(
      screen.getByText(
        "118 of 120 syncs in 30 days changed nothing. Syncing less often avoids about 1 sync.",
      ),
    ).toBeVisible();
  });

  it("counts the scheduled suite runs that followed no change, and what they cost", async () => {
    await open(
      finding({
        reason_key: "schedule_unchanged",
        params: { runs: 30, changed: 2, unchanged: 28, days: 30 },
      }),
    );

    expect(
      screen.getByText(
        "28 of 30 scheduled runs in 30 days followed no change to the agent or what it reads. Run on change only checks each change once.",
      ),
    ).toBeVisible();
    expect(screen.getByText(/Saves about/)).toBeVisible();
  });

  it("names no reason it does not know, and no amount without money", async () => {
    await open(finding({ reason_key: "something_new", estimated_monthly_usd: null }));

    expect(screen.queryByText(/about/)).toBeNull();
  });

  it("hides a suggestion from the caller for a week", async () => {
    await open();
    await userEvent.click(screen.getByRole("menuitem", { name: "Remind me later" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "In a week" }));

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/housekeeping/findings/f1/snooze", {
        duration: "1w",
      }),
    );
    expect(toast.success).toHaveBeenCalledWith("Hidden for you until then", expect.anything());
    undoLastToast();
    await waitFor(() =>
      expect(apiClient.delete).toHaveBeenCalledWith("/housekeeping/findings/f1/snooze"),
    );
  });

  it("says so when a snooze is refused", async () => {
    vi.mocked(apiClient.post).mockRejectedValueOnce(new Error("nope"));
    await open();
    await userEvent.click(screen.getByRole("menuitem", { name: "Remind me later" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "In a month" }));

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(apiClient.post).toHaveBeenCalledWith("/housekeeping/findings/f1/snooze", {
      duration: "1m",
    });
  });

  it("never reminds the caller about the resource again, whichever rule flags it", async () => {
    await open();
    await userEvent.click(screen.getByRole("menuitem", { name: "Remind me later" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Never" }));

    await waitFor(() =>
      expect(apiClient.put).toHaveBeenCalledWith("/housekeeping/resources/routine/r1/mute"),
    );
    expect(toast.success).toHaveBeenCalledWith(
      "You won't be reminded about it again",
      expect.anything(),
    );
    undoLastToast();
    await waitFor(() =>
      expect(apiClient.delete).toHaveBeenCalledWith("/housekeeping/resources/routine/r1/mute"),
    );
  });

  it("says so when an undo is refused", async () => {
    vi.mocked(apiClient.delete).mockRejectedValueOnce(new Error("nope"));
    await open();
    await userEvent.click(screen.getByRole("menuitem", { name: "Remind me later" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Never" }));
    await waitFor(() => expect(toast.success).toHaveBeenCalled());

    undoLastToast();

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
  });

  it("says so when never reminding is refused", async () => {
    vi.mocked(apiClient.put).mockRejectedValueOnce(new Error("nope"));
    await open();
    await userEvent.click(screen.getByRole("menuitem", { name: "Remind me later" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Never" }));

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
  });

  it("keeps the resource for the organization with a reason, a duration and a note", async () => {
    vi.mocked(apiClient.post).mockResolvedValueOnce({ id: "k9" });
    await open();
    await userEvent.click(screen.getByRole("menuitem", { name: "Keep it…" }));
    await userEvent.click(await screen.findByRole("combobox", { name: "Why" }));
    await userEvent.click(
      await screen.findByRole("option", { name: "It is used outside the console" }),
    );
    await userEvent.click(screen.getByRole("combobox", { name: "For how long" }));
    await userEvent.click(await screen.findByRole("option", { name: "Until somebody stops it" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Note (optional)" }), "  Quarterly  ");
    await userEvent.click(screen.getByRole("button", { name: "Keep" }));

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/housekeeping/keeps", {
        resource_type: "routine",
        resource_id: "r1",
        reason: "used_outside_platform",
        duration: "never",
        note: "Quarterly",
      }),
    );
    expect(toast.success).toHaveBeenCalledWith("Kept", expect.anything());
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    undoLastToast();
    await waitFor(() => expect(apiClient.delete).toHaveBeenCalledWith("/housekeeping/keeps/k9"));
  });

  it("says so when undoing a keep is refused", async () => {
    vi.mocked(apiClient.post).mockResolvedValueOnce({ id: "k9" });
    vi.mocked(apiClient.delete).mockRejectedValueOnce(new Error("nope"));
    await open();
    await userEvent.click(screen.getByRole("menuitem", { name: "Keep it…" }));
    await chooseReason();
    await userEvent.click(screen.getByRole("button", { name: "Keep" }));
    await waitFor(() => expect(toast.success).toHaveBeenCalled());

    undoLastToast();

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
  });

  it("speaks to the owner when keeping their own resource", async () => {
    await open(finding({ personal: true }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Keep it…" }));

    expect(
      await screen.findByText("You aren't asked about it again until the keep ends."),
    ).toBeVisible();
    expect(screen.getByRole("textbox", { name: "Note (optional)" })).toHaveAttribute(
      "placeholder",
      "What you want to remember about it",
    );
    await userEvent.click(screen.getByRole("combobox", { name: "For how long" }));
    expect(await screen.findByRole("option", { name: "Until you stop it" })).toBeVisible();
    expect(screen.queryByText(/Nobody in the organization/)).toBeNull();
  });

  it("leaves the keep dialog open on a refusal, and closes it on cancel", async () => {
    vi.mocked(apiClient.post).mockRejectedValueOnce(new Error("nope"));
    await open();
    await userEvent.click(screen.getByRole("menuitem", { name: "Keep it…" }));
    expect(await screen.findByRole("button", { name: "Keep" })).toBeDisabled();
    expect(screen.getByRole("combobox", { name: "Why" })).toHaveTextContent("Choose a reason");
    await chooseReason();
    await userEvent.click(screen.getByRole("button", { name: "Keep" }));

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(apiClient.post).toHaveBeenCalledWith(
      "/housekeeping/keeps",
      expect.objectContaining({ reason: "seasonal", duration: "3m", note: null }),
    );
    expect(screen.getByRole("dialog")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("closes the keep dialog on Escape without keeping anything", async () => {
    await open();
    await userEvent.click(screen.getByRole("menuitem", { name: "Keep it…" }));
    await screen.findByRole("dialog");
    await userEvent.keyboard("{Escape}");

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(apiClient.post).not.toHaveBeenCalled();
  });
});

describe("the usage card", () => {
  const PATH = "/housekeeping/resources/routine/r1/usage";

  it("says when the output was last read, by whom, and what it ran and cost", async () => {
    routes[PATH] = usage();
    render(<UsageCard resourceType="routine" resourceId="r1" />, { wrapper });

    expect(await screen.findByText(/by Ana Nowak/)).toBeVisible();
    expect(screen.getByText(/30 runs in 30 days/)).toBeVisible();
    expect(screen.getByText(/read on 4 days in 60 days/)).toBeVisible();
    expect(screen.getByText(/spent in 30 days/)).toBeVisible();
  });

  it("names the caller as you, and leaves out a reader it cannot name", async () => {
    routes[PATH] = usage({ last_used_by_user_id: "me", fires_30d: null, cost_30d_usd: null });
    const { unmount } = render(<UsageCard resourceType="routine" resourceId="r1" />, { wrapper });
    expect(await screen.findByText(/by you/)).toBeVisible();
    expect(screen.queryByText(/runs in 30 days/)).toBeNull();
    expect(screen.queryByText(/spent/)).toBeNull();
    unmount();

    routes[PATH] = usage({ last_used_by_user_id: "gone", read_days_60d: null });
    render(<UsageCard resourceType="routine" resourceId="r1" />, { wrapper });
    expect(await screen.findByText(/^Results last read/)).not.toHaveTextContent(" by ");
    expect(screen.queryByText(/read on/)).toBeNull();
  });

  it("speaks of runs, not of reading, for an agent", async () => {
    const agentPath = "/housekeeping/resources/agent/a1/usage";
    routes[agentPath] = usage({ resource_type: "agent", resource_id: "a1", fires_30d: null });
    const { unmount } = render(<UsageCard resourceType="agent" resourceId="a1" />, { wrapper });
    expect(await screen.findByText(/^Last run .* by Ana Nowak$/)).toBeVisible();
    unmount();

    routes[agentPath] = usage({ last_used_by_user_id: "gone" });
    const { unmount: gone } = render(<UsageCard resourceType="agent" resourceId="a1" />, {
      wrapper,
    });
    expect(await screen.findByText(/^Last run/)).not.toHaveTextContent(" by ");
    gone();

    routes[agentPath] = usage({ last_used_at: null, last_used_by_user_id: null });
    render(<UsageCard resourceType="agent" resourceId="a1" />, { wrapper });
    expect(await screen.findByText("Nobody has run it since Nov 30, 2026")).toBeVisible();
  });

  it("links the agents that delegate to an agent, and nothing else it holds", async () => {
    const agentPath = "/housekeeping/resources/agent/a1/usage";
    routes[agentPath] = usage({
      resource_type: "agent",
      resource_id: "a1",
      dependants: [
        { resource_type: "routine", resource_id: "r1", name: "Weekly report" },
        { resource_type: "agent", resource_id: "lead", name: "Lead" },
      ],
    });
    const { unmount } = render(<UsageCard resourceType="agent" resourceId="a1" />, { wrapper });
    expect(await screen.findByText(/^Agents that delegate to it:/)).toHaveTextContent(
      "Agents that delegate to it: Lead",
    );
    expect(screen.getByRole("link", { name: "Lead" })).toHaveAttribute("href", "/agents/lead");
    expect(screen.queryByText(/Weekly report/)).toBeNull();
    unmount();

    routes[agentPath] = usage({ resource_type: "agent", resource_id: "a1" });
    render(<UsageCard resourceType="agent" resourceId="a1" />, { wrapper });
    expect(await screen.findByText(/^Last run/)).toBeVisible();
    expect(screen.queryByText(/delegate to it/)).toBeNull();
  });

  it("says since when nobody has read it", async () => {
    routes[PATH] = usage({ last_used_at: null, last_used_by_user_id: null });
    const { unmount } = render(<UsageCard resourceType="routine" resourceId="r1" />, { wrapper });
    expect(await screen.findByText(/Nobody has read its results since Nov 30, 2026/)).toBeVisible();
    unmount();

    routes[PATH] = usage({ last_used_at: null, last_used_by_user_id: null, unused_since: null });
    render(<UsageCard resourceType="routine" resourceId="r1" />, { wrapper });
    expect(await screen.findByText("Nobody has read its results since —")).toBeVisible();
  });

  it("speaks of loads, with the agents binding it, for a skill", async () => {
    const skillPath = "/housekeeping/resources/skill/s1/usage";
    routes[skillPath] = usage({
      resource_type: "skill",
      resource_id: "s1",
      fires_30d: null,
      read_days_60d: null,
      cost_30d_usd: null,
      dependants: [{ resource_type: "agent", resource_id: "a1", name: "Support" }],
    });
    const { unmount } = render(<UsageCard resourceType="skill" resourceId="s1" />, { wrapper });
    expect(await screen.findByText(/^Last loaded .* by Ana Nowak$/)).toBeVisible();
    expect(screen.getByText("Used by Support")).toBeVisible();
    expect(screen.queryByText(/spent/)).toBeNull();
    unmount();

    routes[skillPath] = usage({ last_used_at: null, last_used_by_user_id: null });
    render(<UsageCard resourceType="skill" resourceId="s1" />, { wrapper });
    expect(await screen.findByText("No run has loaded it since Nov 30, 2026")).toBeVisible();
  });

  it("speaks of calls, health checks and outage alerts for an MCP server", async () => {
    const serverPath = "/housekeeping/resources/mcp_connection/c1/usage";
    routes[serverPath] = usage({
      resource_type: "mcp_connection",
      resource_id: "c1",
      fires_30d: null,
      read_days_60d: null,
      cost_30d_usd: null,
      dependants: [{ resource_type: "agent", resource_id: "a1", name: "Support" }],
      mcp: { checks_per_day: 96, outage_alerts_30d: 2, routines: 1, watches: 0, workflows: 2 },
    });
    const { unmount } = render(<UsageCard resourceType="mcp_connection" resourceId="c1" />, {
      wrapper,
    });
    expect(await screen.findByText(/^Last called .* by Ana Nowak$/)).toBeVisible();
    expect(screen.getByText("Used by Support")).toBeVisible();
    expect(screen.getByText("Checked up to 96 times a day")).toBeVisible();
    expect(screen.getByText("2 outage alerts in 30 days")).toBeVisible();
    expect(
      screen.getByText("Also used by 1 routine, no watch and 2 published workflows"),
    ).toBeVisible();
    unmount();

    routes[serverPath] = usage({
      resource_type: "mcp_connection",
      resource_id: "c1",
      last_used_at: null,
      last_used_by_user_id: null,
      mcp: { checks_per_day: 0, outage_alerts_30d: 0, routines: 0, watches: 0, workflows: 0 },
    });
    render(<UsageCard resourceType="mcp_connection" resourceId="c1" />, { wrapper });
    expect(
      await screen.findByText("No agent has called its tools since Nov 30, 2026"),
    ).toBeVisible();
    expect(screen.getByText("Not checked while switched off")).toBeVisible();
    expect(screen.getByText("no outage alert in 30 days")).toBeVisible();
    expect(screen.queryByText(/Also used by/)).toBeNull();
  });

  it("counts an eval suite's runs, those after a change, and the agent it checks", async () => {
    const suitePath = "/housekeeping/resources/eval_suite/e1/usage";
    routes[suitePath] = usage({
      resource_type: "eval_suite",
      resource_id: "e1",
      fires_30d: null,
      read_days_60d: null,
      dependants: [{ resource_type: "agent", resource_id: "a1", name: "Support" }],
      eval_suite: { runs_30d: 31, scheduled_30d: 30, after_change_30d: 2 },
    });
    const { unmount } = render(<UsageCard resourceType="eval_suite" resourceId="e1" />, {
      wrapper,
    });
    expect(await screen.findByText(/^Last ran/)).not.toHaveTextContent(" by ");
    expect(screen.getByText("Checks Support")).toBeVisible();
    expect(screen.getByText("31 runs in 30 days")).toBeVisible();
    expect(screen.getByText("2 of 30 scheduled runs after a change")).toBeVisible();
    expect(screen.getByText(/spent in 30 days/)).toBeVisible();
    expect(screen.queryByText(/Used by/)).toBeNull();
    unmount();

    routes[suitePath] = usage({
      resource_type: "eval_suite",
      resource_id: "e1",
      last_used_at: null,
      last_used_by_user_id: null,
      dependants: [],
      hidden_dependants: 1,
      eval_suite: { runs_30d: 0, scheduled_30d: 0, after_change_30d: 0 },
    });
    render(<UsageCard resourceType="eval_suite" resourceId="e1" />, { wrapper });
    expect(await screen.findByText("Not run since Nov 30, 2026")).toBeVisible();
    expect(screen.getByText("Checks an agent you cannot see")).toBeVisible();
    expect(screen.getByText("No run in 30 days")).toBeVisible();
    expect(screen.getByText("0 of 0 scheduled runs after a change")).toBeVisible();
  });

  it("counts a workflow's runs, what started the last, and the agents and tables it uses", async () => {
    const flowPath = "/housekeeping/resources/workflow/w1/usage";
    routes[flowPath] = usage({
      resource_type: "workflow",
      resource_id: "w1",
      last_used_by_user_id: null,
      fires_30d: null,
      read_days_60d: null,
      dependants: [
        { resource_type: "agent", resource_id: "a1", name: "Support" },
        { resource_type: "table", resource_id: "t1", name: "Invoices" },
      ],
      hidden_dependants: 1,
      workflow: { runs_30d: 12, last_trigger: "webhook" },
    });
    const { unmount } = render(<UsageCard resourceType="workflow" resourceId="w1" />, {
      wrapper,
    });
    expect(await screen.findByText(/^Last run/)).not.toHaveTextContent(" by ");
    expect(screen.getByText("12 runs in 30 days")).toBeVisible();
    expect(screen.getByText("last started by: Webhook")).toBeVisible();
    expect(screen.getByText("Uses Support, Invoices and 1 more you cannot see")).toBeVisible();
    unmount();

    routes[flowPath] = usage({
      resource_type: "workflow",
      resource_id: "w1",
      last_used_at: null,
      last_used_by_user_id: null,
      unused_since: null,
      fires_30d: null,
      read_days_60d: null,
      workflow: { runs_30d: 0, last_trigger: null },
    });
    render(<UsageCard resourceType="workflow" resourceId="w1" />, { wrapper });
    expect(await screen.findByText("Nobody has run it since —")).toBeVisible();
    expect(screen.getByText("No run in 30 days")).toBeVisible();
    expect(screen.getByText("Uses no agent or table")).toBeVisible();
  });

  describe("of a knowledge base", () => {
    const KB_PATH = "/housekeeping/resources/knowledge_base/kb1/usage";
    const kbUsage = (overrides: Partial<ResourceUsage> = {}) =>
      usage({
        resource_type: "knowledge_base",
        resource_id: "kb1",
        fires_30d: null,
        syncs_30d: 120,
        read_days_60d: 2,
        ...overrides,
      });

    it("says when it was last searched, by whom, how often it synced, and which agents use it", async () => {
      routes[KB_PATH] = kbUsage({
        dependants: [{ resource_type: "agent", resource_id: "a1", name: "Support" }],
        hidden_dependants: 2,
      });
      render(<UsageCard resourceType="knowledge_base" resourceId="kb1" />, { wrapper });

      expect(await screen.findByText(/^Last searched .* by Ana Nowak$/)).toBeVisible();
      expect(screen.getByText("120 syncs in 30 days")).toBeVisible();
      expect(screen.getByText("searched on 2 days in 60")).toBeVisible();
      expect(screen.getByText("Used by Support and 2 agents you cannot see")).toBeVisible();
      expect(screen.queryByText(/runs in 30 days/)).toBeNull();
    });

    it("counts agents the caller cannot see without naming them, and says when none uses it", async () => {
      routes[KB_PATH] = kbUsage({ hidden_dependants: 1, last_used_by_user_id: "gone" });
      const { unmount } = render(<UsageCard resourceType="knowledge_base" resourceId="kb1" />, {
        wrapper,
      });
      expect(await screen.findByText("Used by 1 agent you cannot see")).toBeVisible();
      expect(screen.getByText(/^Last searched/)).not.toHaveTextContent(" by ");
      unmount();

      routes[KB_PATH] = kbUsage({ last_used_at: null, last_used_by_user_id: null });
      render(<UsageCard resourceType="knowledge_base" resourceId="kb1" />, { wrapper });
      expect(await screen.findByText("Nobody has searched it since Nov 30, 2026")).toBeVisible();
      expect(screen.getByText("No agent uses it")).toBeVisible();
    });

    it("counts search days as none when the read has no figure", async () => {
      routes[KB_PATH] = kbUsage({ read_days_60d: null });
      render(<UsageCard resourceType="knowledge_base" resourceId="kb1" />, { wrapper });

      expect(await screen.findByText("120 syncs in 30 days")).toBeVisible();
      expect(screen.getByText("searched on 0 days in 60")).toBeVisible();
    });
  });

  it("shows the keep and withdraws it", async () => {
    routes[PATH] = usage({
      keep: {
        id: "k1",
        resource_type: "routine",
        resource_id: "r1",
        reason: "seasonal",
        note: null,
        expires_at: "2027-03-01T00:00:00Z",
        created_at: "2026-12-01T00:00:00Z",
        decided_by_user_id: "me",
        decided_by_name: "Me",
      },
    });
    render(<UsageCard resourceType="routine" resourceId="r1" />, { wrapper });

    expect(await screen.findByText("Kept until Mar 1, 2027")).toBeVisible();
    expect(
      screen.getByText("It is needed at certain times. Kept by you on Dec 1, 2026."),
    ).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Stop keeping" }));
    await waitFor(() => expect(apiClient.delete).toHaveBeenCalledWith("/housekeeping/keeps/k1"));
    expect(toast.success).toHaveBeenCalledWith("No longer kept");
  });

  it("says who kept it, why and when, with the note left for the next person", async () => {
    const keep = {
      id: "k1",
      resource_type: "routine" as const,
      resource_id: "r1",
      reason: "used_outside_platform" as const,
      note: "Finance pulls this by hand",
      expires_at: null,
      created_at: "2026-12-01T00:00:00Z",
      decided_by_user_id: "u2",
      decided_by_name: "Ada Lovelace",
    };
    routes[PATH] = usage({ keep });
    const { unmount } = render(<UsageCard resourceType="routine" resourceId="r1" />, {
      wrapper,
    });

    expect(
      await screen.findByText(
        "It is used outside the console. Kept by Ada Lovelace on Dec 1, 2026.",
      ),
    ).toBeVisible();
    expect(screen.getByText("Finance pulls this by hand")).toBeVisible();
    unmount();

    routes[PATH] = usage({
      keep: { ...keep, note: null, decided_by_user_id: null, decided_by_name: null },
    });
    render(<UsageCard resourceType="routine" resourceId="r1" />, { wrapper });
    expect(
      await screen.findByText("It is used outside the console. Kept on Dec 1, 2026."),
    ).toBeVisible();
  });

  it("says so when withdrawing a keep is refused", async () => {
    vi.mocked(apiClient.delete).mockRejectedValueOnce(new Error("nope"));
    routes[PATH] = usage({
      keep: {
        id: "k1",
        resource_type: "routine",
        resource_id: "r1",
        reason: "other",
        note: null,
        expires_at: null,
        created_at: "2026-12-01T00:00:00Z",
        decided_by_user_id: "me",
        decided_by_name: "Me",
      },
    });
    render(<UsageCard resourceType="routine" resourceId="r1" />, { wrapper });

    expect(await screen.findByText("Kept until somebody stops it")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Stop keeping" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
  });
});

describe("the review banner", () => {
  const SUMMARY = "/housekeeping/summary";

  function summary(
    asOf: string | null = "2026-12-01T00:00:00Z",
    moneyVisible = true,
    newest = "2026-11-30T00:00:00Z",
  ) {
    return {
      as_of: asOf,
      money_visible: moneyVisible,
      items: [
        {
          resource_type: "routine",
          count: 2,
          oldest_since: "2026-11-12T00:00:00Z",
          newest_since: newest,
          estimated_monthly_usd: "10" as string | null,
          estimated_monthly_reported: "10.00" as string | null,
        },
        {
          resource_type: "watch",
          count: 1,
          oldest_since: "2026-11-20T00:00:00Z",
          newest_since: "2026-11-25T00:00:00Z",
          estimated_monthly_usd: null,
          estimated_monthly_reported: null,
        },
        {
          resource_type: "agent",
          count: 4,
          oldest_since: "2026-10-01T00:00:00Z",
          newest_since: "2026-12-01T00:00:00Z",
          estimated_monthly_usd: "99",
          estimated_monthly_reported: "99.00",
        },
      ],
    };
  }

  function banner(onReview = vi.fn()) {
    render(
      <HousekeepingBanner
        list="routines"
        resourceTypes={["routine", "watch"]}
        onReview={onReview}
      />,
      { wrapper },
    );
    return onReview;
  }

  it("counts this list's suggestions, since the oldest, with what they cost", async () => {
    routes[SUMMARY] = summary();
    const onReview = banner();

    expect(await screen.findByText(/3 routines to review since Nov 12, 2026/)).toBeVisible();
    expect(screen.getByText(/· could save about \$10\.00 a month/)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Review" }));
    expect(onReview).toHaveBeenCalledOnce();
  });

  it("totals the saving in the reporting currency as the sum of the type amounts shown", async () => {
    currency.context = {
      currency: "EUR",
      default_currency: "EUR",
      inherited: false,
      reporting_units_per_usd: "0.92",
      rates: { USD: "1", EUR: "0.92" },
    };
    const priced = summary();
    priced.items[0]!.estimated_monthly_reported = "9.30";
    priced.items[1]!.estimated_monthly_usd = "10.10";
    priced.items[1]!.estimated_monthly_reported = "9.30";
    routes[SUMMARY] = priced;
    render(
      <HousekeepingBanner
        list="routines"
        resourceTypes={["routine", "watch"]}
        onReview={vi.fn()}
      />,
      {
        wrapper: ({ children }) =>
          wrapper({ children: <CurrencyProvider>{children}</CurrencyProvider> }),
      },
    );

    expect(await screen.findByText(/· could save about EUR\s18\.60 a month/)).toBeVisible();
    currency.context = null;
  });

  it("counts the knowledge bases on the Knowledge list, under its own tour anchor", async () => {
    routes[SUMMARY] = {
      as_of: "2026-12-01T00:00:00Z",
      money_visible: true,
      items: [
        {
          resource_type: "knowledge_base",
          count: 1,
          oldest_since: "2026-11-12T00:00:00Z",
          newest_since: "2026-11-12T00:00:00Z",
          estimated_monthly_usd: null,
        },
      ],
    };
    render(
      <HousekeepingBanner list="knowledge" resourceTypes={["knowledge_base"]} onReview={vi.fn()} />,
      { wrapper },
    );

    const text = await screen.findByText(/1 knowledge base to review since Nov 12, 2026/);
    expect(text.closest("[data-tour]")).toHaveAttribute("data-tour", "knowledge-review-banner");
  });

  it("counts integrations on the Integrations list, anchored for its tour stop", async () => {
    routes[SUMMARY] = {
      as_of: "2026-12-01T00:00:00Z",
      money_visible: true,
      items: [
        {
          resource_type: "mcp_connection",
          count: 3,
          oldest_since: "2026-11-12T00:00:00Z",
          newest_since: "2026-11-20T00:00:00Z",
          estimated_monthly_usd: null,
        },
      ],
    };
    render(
      <HousekeepingBanner list="mcp" resourceTypes={["mcp_connection"]} onReview={vi.fn()} />,
      { wrapper },
    );

    const text = await screen.findByText(/3 integrations to review since Nov 12, 2026/);
    expect(text.closest("[data-tour]")).toHaveAttribute("data-tour", "mcp-review-banner");
  });

  it("counts eval suites on the eval runs list, anchored for its tour stop", async () => {
    routes[SUMMARY] = {
      as_of: "2026-12-01T00:00:00Z",
      money_visible: true,
      items: [
        {
          resource_type: "eval_suite",
          count: 2,
          oldest_since: "2026-11-12T00:00:00Z",
          newest_since: "2026-11-20T00:00:00Z",
          estimated_monthly_usd: null,
        },
      ],
    };
    render(<HousekeepingBanner list="evals" resourceTypes={["eval_suite"]} onReview={vi.fn()} />, {
      wrapper,
    });

    const text = await screen.findByText(/2 eval suites to review since Nov 12, 2026/);
    expect(text.closest("[data-tour]")).toHaveAttribute("data-tour", "evals-review-banner");
  });

  it("counts agents on the agents list, anchored for its tour stop", async () => {
    routes[SUMMARY] = summary();
    render(<HousekeepingBanner list="agents" resourceTypes={["agent"]} onReview={vi.fn()} />, {
      wrapper,
    });

    const text = await screen.findByText(/4 agents to review since Oct 1, 2026/);
    expect(text.closest("[data-tour]")).toHaveAttribute("data-tour", "agents-review-banner");
  });

  it("counts skills and forks together on the skills list, anchored for its tour stop", async () => {
    routes[SUMMARY] = {
      as_of: "2026-12-01T00:00:00Z",
      money_visible: true,
      items: ["skill", "skill_fork"].map((resource_type) => ({
        resource_type,
        count: 1,
        oldest_since: "2026-11-12T00:00:00Z",
        newest_since: "2026-11-12T00:00:00Z",
        estimated_monthly_usd: null,
      })),
    };
    render(
      <HousekeepingBanner
        list="skills"
        resourceTypes={["skill", "skill_fork"]}
        onReview={vi.fn()}
      />,
      { wrapper },
    );

    const text = await screen.findByText(/1 skill and 1 fork to review since Nov 12, 2026/);
    expect(text.closest("[data-tour]")).toHaveAttribute("data-tour", "skills-review-banner");
  });

  it.each([
    [{ skill: 3 }, "3 skills to review"],
    [{ skill_fork: 2 }, "2 forks to review"],
    [{ skill: 2, skill_fork: 1 }, "2 skills and 1 fork to review"],
  ])("names only the kinds a split list holds: %o", async (counts, words) => {
    routes["/housekeeping/summary"] = {
      as_of: "2026-12-01T00:00:00Z",
      money_visible: false,
      items: Object.entries(counts).map(([resource_type, count]) => ({
        resource_type,
        count,
        oldest_since: "2026-11-12T00:00:00Z",
        newest_since: "2026-11-12T00:00:00Z",
        estimated_monthly_usd: null,
      })),
    };
    render(
      <HousekeepingBanner
        list="skills"
        resourceTypes={["skill", "skill_fork"]}
        onReview={vi.fn()}
      />,
      { wrapper },
    );

    expect(await screen.findByText(new RegExp(`^${words} since`))).toBeVisible();
  });

  it.each([
    ["api-keys", "api_key", /2 API keys to review since Oct 1, 2026/],
    ["secrets", "secret", /2 keys to review since Oct 1, 2026/],
  ] as const)("counts the %s list under its own tour anchor", async (list, type, text) => {
    routes[SUMMARY] = {
      as_of: "2026-12-01T00:00:00Z",
      money_visible: true,
      items: [
        {
          resource_type: type,
          count: 2,
          oldest_since: "2026-10-01T00:00:00Z",
          newest_since: "2026-11-01T00:00:00Z",
          estimated_monthly_usd: null,
        },
      ],
    };
    render(<HousekeepingBanner list={list} resourceTypes={[type]} onReview={vi.fn()} />, {
      wrapper,
    });

    const shown = await screen.findByText(text);
    expect(shown.closest("[data-tour]")).toHaveAttribute("data-tour", `${list}-review-banner`);
  });

  it("leaves the amount out for somebody who may not see spending", async () => {
    routes[SUMMARY] = summary(undefined, false);
    banner();

    expect(await screen.findByText(/3 routines to review/)).toBeVisible();
    expect(screen.queryByText(/a month/)).toBeNull();
  });

  it("stays dismissed until a new suggestion", async () => {
    hint.preferences = { housekeeping_hint_seen: true };
    routes[SUMMARY] = summary();
    banner();
    await userEvent.click(await screen.findByRole("button", { name: "Dismiss" }));
    expect(screen.queryByText(/to review/)).toBeNull();
    expect(window.localStorage.getItem("housekeeping.banner.org-1.routines")).toBe(
      "2026-11-30T00:00:00Z",
    );
    cleanup();

    routes[SUMMARY] = summary("2026-12-02T00:00:00Z");
    banner();
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledTimes(2));
    expect(screen.queryByRole("status")).toBeNull();
    cleanup();

    routes[SUMMARY] = summary("2026-12-03T00:00:00Z", true, "2026-12-03T00:00:00Z");
    banner();
    expect(await screen.findByText(/3 routines to review/)).toBeVisible();
    expect(screen.queryByText(/nightly look/)).toBeNull();
    expect(hint.save).not.toHaveBeenCalled();
  });

  it("stays dismissed when the newest suggestion is resolved and an older one leads", async () => {
    hint.preferences = { housekeeping_hint_seen: true };
    routes[SUMMARY] = summary();
    banner();
    await userEvent.click(await screen.findByRole("button", { name: "Dismiss" }));
    cleanup();

    routes[SUMMARY] = summary("2026-12-02T00:00:00Z", true, "2026-11-28T00:00:00Z");
    banner();
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledTimes(2));
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("holds a dismissal for the visit the same way where storage is refused", async () => {
    hint.preferences = { housekeeping_hint_seen: true };
    const getItem = vi.spyOn(window.localStorage, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    const setItem = vi.spyOn(window.localStorage, "setItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    routes[SUMMARY] = summary();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <HousekeepingBanner
          list="routines"
          resourceTypes={["routine", "watch"]}
          onReview={vi.fn()}
        />
      </QueryClientProvider>,
    );
    await userEvent.click(await screen.findByRole("button", { name: "Dismiss" }));

    routes[SUMMARY] = summary("2026-12-02T00:00:00Z", true, "2026-11-28T00:00:00Z");
    await act(() => client.invalidateQueries());
    expect(screen.queryByRole("status")).toBeNull();

    routes[SUMMARY] = summary("2026-12-03T00:00:00Z", true, "2026-12-03T00:00:00Z");
    await act(() => client.invalidateQueries());
    expect(await screen.findByText(/3 routines to review/)).toBeVisible();
    getItem.mockRestore();
    setItem.mockRestore();
  });

  it("explains itself for one visit, recorded as seen on the server when it shows", async () => {
    routes[SUMMARY] = summary();
    const { rerender } = render(
      <HousekeepingBanner list="routines" resourceTypes={["routine"]} onReview={vi.fn()} />,
      { wrapper },
    );

    expect(await screen.findByText(/nightly look/)).toBeVisible();
    expect(hint.save).toHaveBeenCalledWith({ console: { housekeeping_hint_seen: true } });
    hint.preferences = { housekeeping_hint_seen: true };
    rerender(
      <HousekeepingBanner
        list="routines"
        resourceTypes={["watch", "routine"]}
        onReview={vi.fn()}
      />,
    );
    expect(screen.getByText(/nightly look/)).toBeVisible();

    await userEvent.click(screen.getByRole("button", { name: "Got it" }));
    expect(screen.queryByText(/nightly look/)).toBeNull();
  });

  it.each([
    [false, false, /Nothing changes until you act/],
    [true, false, /Planned pauses and key revocations happen on their date/],
    [false, true, /Planned pauses and key revocations happen on their date/],
  ])(
    "promises nothing changes on its own only while both automatic actions are off (pause %s, revoke %s)",
    async (pause, revoke, sentence) => {
      routes[SUMMARY] = summary();
      routes["/housekeeping/settings"] = {
        auto_pause: { enabled: pause },
        key_auto_revoke_policy: { enabled: revoke, days: 90 },
      };
      banner();

      expect(await screen.findByText(sentence)).toBeVisible();
    },
  );

  it("links the banner to every suggestion on the Housekeeping page", async () => {
    routes[SUMMARY] = summary();
    banner();

    const status = await screen.findByRole("status");
    expect(within(status).getByRole("link", { name: "All suggestions" })).toHaveAttribute(
      "href",
      "/housekeeping",
    );
  });

  it("links a banner holding its rows below them, outside the summary that names it", async () => {
    routes[SUMMARY] = summary();
    render(
      <HousekeepingBanner list="routines" resourceTypes={["routine", "watch"]}>
        <p>Row one</p>
      </HousekeepingBanner>,
      { wrapper },
    );

    const region = await screen.findByRole("region", { name: /^3 routines to review/ });
    const link = within(region).getByRole("link", { name: "All suggestions" });
    expect(link).toHaveAttribute("href", "/housekeeping");
    expect(region).not.toHaveAccessibleName(/All suggestions/);
    expect(
      within(region).getByText("Row one").compareDocumentPosition(link) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
  });

  it("takes the hint away with the banner it came on", async () => {
    routes[SUMMARY] = summary();
    banner();

    await userEvent.click(await screen.findByRole("button", { name: "Dismiss" }));
    expect(hint.save).toHaveBeenCalledWith({ console: { housekeeping_hint_seen: true } });
  });

  it("holds the hint back until the member's preferences are read", async () => {
    hint.preferences = undefined;
    routes[SUMMARY] = summary();
    banner();

    expect(await screen.findByText(/3 routines to review/)).toBeVisible();
    expect(screen.queryByText(/nightly look/)).toBeNull();
  });

  it("draws nothing with no suggestion, or before the first nightly pass", async () => {
    routes[SUMMARY] = { as_of: "2026-12-01T00:00:00Z", money_visible: true, items: [] };
    const { unmount } = render(
      <HousekeepingBanner list="routines" resourceTypes={["routine"]} onReview={vi.fn()} />,
      { wrapper },
    );
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith(SUMMARY));
    expect(screen.queryByRole("status")).toBeNull();
    unmount();

    routes[SUMMARY] = summary(null);
    banner();
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledTimes(2));
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("leaves the amount out when no suggestion carries one", async () => {
    const withoutMoney = summary();
    withoutMoney.items[0]!.estimated_monthly_usd = null;
    withoutMoney.items[0]!.estimated_monthly_reported = null;
    routes[SUMMARY] = withoutMoney;
    banner();

    expect(await screen.findByText(/3 routines to review/)).toBeVisible();
    expect(screen.queryByText(/a month/)).toBeNull();
  });

  it("renders nothing on the server, where no dismissal can be read", () => {
    expect(
      renderToString(
        wrapper({
          children: (
            <HousekeepingBanner list="routines" resourceTypes={["routine"]} onReview={vi.fn()} />
          ),
        }),
      ),
    ).toBe("");
  });

  it("still shows and closes where the browser refuses storage", async () => {
    routes[SUMMARY] = summary();
    const getItem = vi.spyOn(window.localStorage, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    const setItem = vi.spyOn(window.localStorage, "setItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    banner();

    expect(await screen.findByText(/3 routines to review/)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(setItem).toHaveBeenCalled();
    expect(screen.queryByText(/to review/)).toBeNull();
    getItem.mockRestore();
    setItem.mockRestore();
  });
});

describe("the caller's own history of the last week", () => {
  function entry(daysAgo: number) {
    return {
      id: `h${daysAgo}`,
      at: new Date(Date.now() - daysAgo * 86_400_000).toISOString(),
      kind: "revoked_by_policy",
      actor_user_id: null,
      actor_name: null,
      resource_type: "api_key",
      resource_id: "k1",
      resource_name: "CI key",
      reason: null,
      days: 90,
      params: {},
      fields: [],
    };
  }

  it.each([
    [2, true],
    [9, false],
  ])("counts an entry %i days old as recent: %s", async (daysAgo, recent) => {
    routes["/housekeeping/history"] = { items: [entry(daysAgo)], total: 1 };
    const { result } = renderHook(() => useRecentOwnHistory(true), { wrapper });

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.recent).toBe(recent);
    expect(vi.mocked(apiClient.get)).toHaveBeenCalledWith("/housekeeping/history", {
      params: { skip: "0", limit: "20", own: "true" },
    });
  });

  it("reads nothing until asked", () => {
    const { result } = renderHook(() => useRecentOwnHistory(false), { wrapper });
    expect(result.current.recent).toBe(false);
    expect(apiClient.get).not.toHaveBeenCalled();
  });
});

describe("what falls due this week", () => {
  function planned(id: string, overrides: Partial<PlannedPause> = {}): PlannedPause {
    return {
      id,
      kind: "pause",
      resource_type: "routine",
      resource_id: id,
      warned_at: new Date(Date.now() - 86_400_000).toISOString(),
      due_at: new Date(Date.now() + 2 * 86_400_000).toISOString(),
      done_at: null,
      source_ids: [],
      ...overrides,
    };
  }

  function listed(type: string, items: HousekeepingFinding[]) {
    routes[`/housekeeping/findings?${type}`] = { items, total: items.length, as_of: null };
  }

  it("counts what is not done yet, falls due within a week and its To review list shows", async () => {
    routes["/housekeeping/planned-actions"] = {
      items: [
        planned("soon"),
        planned("made", { done_at: new Date().toISOString() }),
        planned("later", { due_at: new Date(Date.now() + 9 * 86_400_000).toISOString() }),
        planned("snoozed"),
        planned("muted"),
        planned("key", { kind: "revoke", resource_type: "api_key" }),
      ],
    };
    listed("routine", [
      finding({ id: "a", resource_id: "soon" }),
      finding({ id: "b", resource_id: "made" }),
      finding({ id: "c", resource_id: "later" }),
      finding({ id: "d", resource_id: "snoozed", snoozed_until: "2026-12-20T00:00:00Z" }),
    ]);
    listed("knowledge_base", []);
    listed("api_key", [finding({ id: "k", resource_type: "api_key", resource_id: "key" })]);
    const { result } = renderHook(
      () => ({ due: useDueSoon(true), list: useHousekeepingFindings(["routine", "api_key"]) }),
      { wrapper },
    );

    await waitFor(() => expect(result.current.due.isLoading).toBe(false));
    expect(result.current.due.due.map((action) => action.id)).toEqual(["soon", "key"]);
    for (const action of result.current.due.due)
      expect(
        result.current.list.findingFor(action.resource_type, action.resource_id),
      ).toBeDefined();
  });

  it.each([
    ["the planned actions", "/housekeeping/planned-actions", "/housekeeping/findings"],
    ["the suggestions", "/housekeeping/findings?api_key", "/housekeeping/planned-actions"],
  ])("reports a failed read of %s and reads only that again", async (_, failing, kept) => {
    const ready = () => {
      routes["/housekeeping/planned-actions"] = { items: [planned("soon")] };
      listed("routine", [finding({ resource_id: "soon" })]);
      listed("knowledge_base", []);
      listed("api_key", []);
    };
    ready();
    delete routes[failing];
    const { result } = renderHook(() => useDueSoon(true), { wrapper });

    await waitFor(() => expect(result.current.error).not.toBeNull());
    const before = vi.mocked(apiClient.get).mock.calls.filter(([path]) => path === kept).length;
    ready();
    act(() => result.current.refetch());
    await waitFor(() => expect(result.current.due.map((action) => action.id)).toEqual(["soon"]));
    expect(vi.mocked(apiClient.get).mock.calls.filter(([path]) => path === kept)).toHaveLength(
      before,
    );
  });

  it("asks for no planned actions until asked", () => {
    renderHook(() => useDueSoon(false), { wrapper });
    expect(
      vi
        .mocked(apiClient.get)
        .mock.calls.some(([path]) => path === "/housekeeping/planned-actions"),
    ).toBe(false);
  });
});

describe("reading suggestions for a list", () => {
  it("leaves out what the caller snoozed and what no longer fits the row", async () => {
    routes["/housekeeping/findings?routine"] = {
      items: [
        finding({ id: "a", resource_id: "r1", reason_key: "output_unread" }),
        finding({ id: "b", resource_id: "r2", snoozed_until: "2026-12-09T00:00:00Z" }),
      ],
      total: 2,
      as_of: null,
    };
    const { result } = renderHook(
      () => ({ list: useHousekeepingFindings(["routine"]), row: useRowFindings(["routine"]) }),
      { wrapper },
    );

    await waitFor(() => expect(result.current.list.isLoading).toBe(false));
    expect(result.current.list.findings.map((item) => item.id)).toEqual(["a"]);
    expect(result.current.list.findingFor("routine", "r2")).toBeUndefined();
    expect(result.current.row("routine", { id: "r1", is_active: true })?.id).toBe("a");
    expect(result.current.row("routine", { id: "r1", is_active: false })).toBeUndefined();
  });

  it("reports a failed read and reads again on request", async () => {
    vi.mocked(apiClient.get).mockRejectedValueOnce(new Error("Unavailable"));
    const { result } = renderHook(() => useHousekeepingFindings(["routine"]), { wrapper });

    await waitFor(() => expect(result.current.error?.message).toBe("Unavailable"));
    expect(result.current.findings).toEqual([]);
    routes["/housekeeping/findings?routine"] = { items: [finding()], total: 1, as_of: null };
    result.current.refetch();
    await waitFor(() => expect(result.current.error).toBeNull());
    expect(result.current.findings.map((item) => item.id)).toEqual(["f1"]);
  });

  it("reads the weekly series for the active organization", async () => {
    routes["/housekeeping/summary/weekly"] = { weeks: [], money_visible: false };
    const { result } = renderHook(() => useHousekeepingWeekly(), { wrapper });

    await waitFor(() => expect(result.current.data).toEqual({ weeks: [], money_visible: false }));
  });

  it("finds the keep on each row of a type", async () => {
    routes["/housekeeping/keeps?agent"] = {
      items: [
        {
          id: "k1",
          resource_type: "agent",
          resource_id: "a1",
          reason: "seasonal",
          note: null,
          expires_at: null,
          created_at: "2026-12-01T00:00:00Z",
          decided_by_user_id: null,
          decided_by_name: null,
        },
      ],
    };
    const { result } = renderHook(() => useRowKeeps("agent"), { wrapper });

    await waitFor(() => expect(result.current("a1")?.id).toBe("k1"));
    expect(result.current("a2")).toBeUndefined();
  });

  it("reads nothing without an active organization", () => {
    tenant.id = null;
    const { result } = renderHook(() => useHousekeepingFindings(["routine"]), { wrapper });

    expect(result.current.findings).toEqual([]);
    expect(apiClient.get).not.toHaveBeenCalled();
  });
});

describe("what the caller hid", () => {
  it("lists a snoozed suggestion with its return day and a muted resource, each undone in place", async () => {
    routes["/housekeeping/findings?skill"] = {
      items: [
        finding({ id: "shown", resource_type: "skill", resource_name: "Still listed" }),
        finding({
          id: "later",
          resource_type: "skill",
          resource_id: "s1",
          resource_name: "Tone guide",
          snoozed_until: "2027-01-09T12:00:00Z",
        }),
      ],
      total: 2,
      as_of: null,
    };
    routes["/housekeeping/mutes?skill"] = {
      items: [
        {
          resource_type: "skill",
          resource_id: "s2",
          resource_name: "Old glossary",
          muted_at: "2026-12-01T00:00:00Z",
        },
      ],
    };
    render(<HiddenByYou resourceTypes={["skill"]} />, { wrapper });

    const region = await screen.findByRole("region", { name: "Hidden by you" });
    expect(region).toHaveTextContent("Tone guide");
    expect(region).toHaveTextContent(/Hidden until .*2027/);
    expect(region).toHaveTextContent("Old glossary");
    expect(region).not.toHaveTextContent("Still listed");

    await userEvent.click(screen.getByRole("button", { name: "Remind me now" }));
    expect(apiClient.delete).toHaveBeenCalledWith("/housekeeping/findings/later/snooze");
    await userEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(apiClient.delete).toHaveBeenCalledWith("/housekeeping/resources/skill/s2/mute");
    expect(toast.success).toHaveBeenCalledWith("You'll be reminded about it again");
  });

  it("says nothing is hidden, and offers a retry when the read fails", async () => {
    routes["/housekeeping/findings?agent"] = { items: [], total: 0, as_of: null };
    routes["/housekeeping/mutes?agent"] = { items: [] };
    render(<HiddenByYou resourceTypes={["agent"]} />, { wrapper });
    expect(await screen.findByText("Nothing hidden by you")).toBeVisible();
    cleanup();

    routes["/housekeeping/findings?agent"] = { items: [], total: 0, as_of: null };
    delete routes["/housekeeping/mutes?agent"];
    render(<HiddenByYou resourceTypes={["agent"]} />, { wrapper });
    routes["/housekeeping/mutes?agent"] = { items: [] };
    await userEvent.click(await screen.findByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Nothing hidden by you")).toBeVisible();
  });

  it("tells the caller when undoing fails", async () => {
    routes["/housekeeping/findings?agent"] = { items: [], total: 0, as_of: null };
    routes["/housekeeping/mutes?agent"] = {
      items: [
        {
          resource_type: "agent",
          resource_id: "a1",
          resource_name: "Bot",
          muted_at: "2026-12-01T00:00:00Z",
        },
      ],
    };
    vi.mocked(apiClient.delete).mockRejectedValueOnce(new Error("offline"));
    render(<HiddenByYou resourceTypes={["agent"]} />, { wrapper });
    await userEvent.click(await screen.findByRole("button", { name: "Undo" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledOnce());
  });
});

describe("the planned pause menu", () => {
  const pause: PlannedPause = {
    id: "p1",
    resource_type: "knowledge_base",
    resource_id: "kb1",
    warned_at: "2026-12-01T00:00:00Z",
    due_at: "2026-12-08T12:00:00Z",
    done_at: null,
    source_ids: [],
  };

  it("keeps the resource from the badge's menu, which calls the pause off", async () => {
    vi.mocked(apiClient.post).mockResolvedValueOnce({});
    render(<PlannedActionMenu planned={pause} />, { wrapper });

    await userEvent.click(screen.getByRole("button", { name: "Syncs pause Dec 8" }));
    expect(
      await screen.findByText(
        "Housekeeping will pause this base's scheduled syncs on Dec 8, 2026. Keep it to stop this; Remind me later doesn't.",
      ),
    ).toBeVisible();
    expect(screen.queryByRole("menuitem", { name: "Pause now" })).toBeNull();
    await userEvent.click(screen.getByRole("menuitem", { name: "Keep it…" }));
    await chooseReason();
    await userEvent.click(screen.getByRole("button", { name: "Keep" }));

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith(
        "/housekeeping/keeps",
        expect.objectContaining({ resource_type: "knowledge_base", resource_id: "kb1" }),
      ),
    );
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });
});
