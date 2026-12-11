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
    via: null,
    system: false,
    due_at: null,
    until: null,
    resource_type: "agent",
    resource_id: "agent-1",
    resource_name: "Refund desk",
    reason: "no_real_run",
    days: 61,
    params: { days: 61 },
    fields: [],
    stopped: {},
    settings: [],
    change: null,
    before: null,
    after: null,
    suggested_again_at: null,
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

  it("says what a person changed that settled a suggestion, from before to after", async () => {
    const resolved = { kind: "resolved" as const, days: null, params: {} };
    answer([
      item({
        ...resolved,
        resource_name: "Contract reviewer",
        reason: "expensive_model",
        params: { runs: 12 },
        change: "model",
        before: "Opus",
        after: "Sonnet",
      }),
      item({
        ...resolved,
        resource_type: "knowledge_base",
        resource_name: "Handbook",
        reason: "synced_more_than_searched",
        change: "sync_schedule",
        before: 60,
        after: 10080,
      }),
      item({
        ...resolved,
        resource_type: "knowledge_base",
        resource_name: "Wiki",
        change: "sync_schedule",
        before: 1440,
        after: null,
      }),
      item({
        ...resolved,
        resource_type: "routine",
        resource_name: "Daily digest",
        reason: "fires_more_than_read",
        suggested_again_at: "2027-01-08T09:00:00Z",
        change: "schedule",
        before: { schedule_kind: "interval", interval_seconds: 86400, cron_expression: null },
        after: {
          schedule_kind: "cron",
          interval_seconds: null,
          cron_expression: "0 9 * * 1",
          time_zone: "Europe/Warsaw",
        },
      }),
      item({
        ...resolved,
        resource_type: "routine",
        resource_name: "Odd routine",
        change: "schedule",
        before: "daily",
        after: { schedule_kind: "event" },
      }),
      item({ ...resolved, resource_name: "Old model", change: "model", before: null, after: 3 }),
      item({ ...resolved, resource_type: "watch", resource_name: "Inbox", change: "paused" }),
      item({ ...resolved, resource_name: "Tweaked", change: "routine" }),
      item({ ...resolved, resource_name: "Unsaid", reason: null, change: null }),
      item({
        ...resolved,
        resource_type: "knowledge_base",
        resource_name: "Intranet",
        change: "source_removed",
        before: "Confluence",
      }),
      item({
        kind: "revoked",
        resource_type: "api_key",
        resource_name: "Leaver's key",
        via: { kind: "member_removed", label: null },
      }),
      item({
        kind: "revoked",
        resource_type: "api_key",
        resource_name: "Quitter's key",
        via: { kind: "member_left", label: null },
      }),
      item({
        ...resolved,
        resource_name: "Promoted",
        change: "deployed",
        via: { kind: "promotion", label: null },
      }),
    ]);
    render(<HousekeepingHistoryList />, { wrapper });

    const model = (await screen.findByText("Contract reviewer")).closest("li") as HTMLElement;
    expect(within(model).getByText("Resolved by a change")).toBeInTheDocument();
    expect(within(model).getByText("By Olivia Park")).toBeInTheDocument();
    expect(within(model).getByText("Model: Opus → Sonnet")).toBeInTheDocument();
    expect(
      within(model).getByText("Resolved: Costly model, 12 runs in 30 days"),
    ).toBeInTheDocument();

    const sync = entry("Handbook");
    expect(within(sync).getByText("Sync: Every hour → Weekly")).toBeInTheDocument();
    expect(within(sync).getByText("Resolved: Synced more often than searched")).toBeInTheDocument();
    expect(within(entry("Wiki")).getByText("Sync: Daily → By hand only")).toBeInTheDocument();
    expect(within(entry("Intranet")).getByText("Removed source Confluence")).toBeInTheDocument();
    expect(
      within(entry("Daily digest")).getByText("Suggested again Jan 8, 2027"),
    ).toBeInTheDocument();
    expect(within(sync).queryByText(/Suggested again/)).not.toBeInTheDocument();
    const promoted = entry("Promoted");
    expect(within(promoted).getByText("By Olivia Park")).toBeInTheDocument();
    expect(within(promoted).getByText("via automatic promotion")).toBeInTheDocument();
    expect(
      within(entry("Leaver's key")).getByText("by removing its holder from the organization"),
    ).toBeInTheDocument();
    expect(
      within(entry("Quitter's key")).getByText("by leaving the organization"),
    ).toBeInTheDocument();
    expect(within(promoted).getByText("Deployed a new version")).toBeInTheDocument();

    const routine = entry("Daily digest");
    expect(within(routine).getByText(/^Schedule: Every day → /)).toBeInTheDocument();
    expect(within(routine).getByText(/Europe\/Warsaw/)).toBeInTheDocument();
    expect(
      within(entry("Odd routine")).getByText("Schedule: Unknown → Unknown"),
    ).toBeInTheDocument();
    expect(within(entry("Old model")).getByText("Model: Unknown → Unknown")).toBeInTheDocument();
    expect(within(entry("Inbox")).getByText("Paused it")).toBeInTheDocument();
    expect(within(entry("Tweaked")).getByText("Changed its settings")).toBeInTheDocument();
    expect(entry("Unsaid").querySelectorAll("div:last-child > span")).toHaveLength(1);
  });

  it("says until when a keep was set and when one ran out, with its reason", async () => {
    answer([
      item({
        kind: "keep_expired",
        actor_user_id: null,
        actor_name: null,
        resource_name: "Seasonal agent",
        reason: "seasonal",
        until: "2026-12-01T09:00:00+00:00",
      }),
      item({
        kind: "kept",
        resource_name: "Forever agent",
        reason: "seasonal",
        until: null,
      }),
    ]);
    render(<HousekeepingHistoryList />, { wrapper });

    await screen.findByText("Seasonal agent");
    const ended = entry("Seasonal agent");
    expect(within(ended).getByText("Keep ran out")).toBeInTheDocument();
    expect(within(ended).getByText("By housekeeping")).toBeInTheDocument();
    expect(within(ended).getByText("Until Dec 1, 2026")).toBeInTheDocument();
    expect(within(entry("Forever agent")).queryByText(/^Until /)).not.toBeInTheDocument();
  });

  it("says a pause housekeeping planned or made is why an action counted", async () => {
    answer([
      item({
        kind: "paused",
        resource_type: "routine",
        resource_name: "Planned",
        reason: "pause_planned",
        params: { due_at: "2026-12-17T09:00:00+00:00" },
      }),
      item({
        kind: "archived",
        resource_type: "routine",
        resource_name: "Already paused",
        reason: "paused_by_housekeeping",
      }),
    ]);
    render(<HousekeepingHistoryList />, { wrapper });

    await screen.findByText("Planned");
    expect(
      within(entry("Planned")).getByText("Pause planned for Dec 17, 2026"),
    ).toBeInTheDocument();
    expect(within(entry("Already paused")).getByText("Paused by housekeeping")).toBeInTheDocument();
  });

  it("says what a settings change moved, and names switching housekeeping off or on", async () => {
    const settingsChange = {
      kind: "settings_updated" as const,
      resource_type: null,
      resource_id: null,
      resource_name: null,
      reason: null,
      days: null,
      params: {},
    };
    answer([
      item({
        ...settingsChange,
        actor_name: "Maya Chen",
        settings: [
          { setting: "enabled", value: "enabled", before: true, after: false },
          { setting: "routine_unread", value: "days", before: 30, after: 14 },
          { setting: "auto_pause", value: "enabled", before: false, after: true },
        ],
      }),
      item({
        ...settingsChange,
        actor_name: "Adam Nowak",
        settings: [{ setting: "enabled", value: "enabled", before: false, after: true }],
      }),
      item({
        ...settingsChange,
        actor_name: "Olivia Park",
        settings: [{ setting: "skill", value: "days", before: 2, after: 1 }],
      }),
    ]);

    render(<HousekeepingHistoryList />, { wrapper });

    const off = (await screen.findByText("By Maya Chen")).closest("li") as HTMLElement;
    expect(within(off).getByText("Turned housekeeping off")).toBeInTheDocument();
    expect(
      within(off).getByText("Routine whose results nobody reads: 30 → 14 days"),
    ).toBeInTheDocument();
    expect(
      within(off).getByText("Pause unread routines and unsearched syncs automatically: off → on"),
    ).toBeInTheDocument();
    const on = entry("By Adam Nowak");
    expect(within(on).getByText("Turned housekeeping on")).toBeInTheDocument();
    expect(within(on).queryAllByText(/→/)).toHaveLength(0);
    const tweak = entry("By Olivia Park");
    expect(within(tweak).getByText("Settings changed")).toBeInTheDocument();
    expect(within(tweak).getByText("Skill no agent loads: 2 → 1 day")).toBeInTheDocument();
  });

  it("names what an agent's archive switched off with it", async () => {
    answer([
      item({ stopped: { routine: 3, watch: 1, eval_suite: 2, exposure: 1, task: 0 } }),
      item({ resource_name: "Quiet agent", stopped: {} }),
    ]);

    render(<HousekeepingHistoryList />, { wrapper });

    const archived = (await screen.findByText("Refund desk")).closest("li") as HTMLElement;
    expect(
      within(archived).getByText(
        "Also stopped 3 routines, 1 watch, 2 eval suites, and 1 channel binding",
      ),
    ).toBeInTheDocument();
    expect(within(entry("Quiet agent")).queryByText(/Also stopped/)).toBeNull();
  });

  it("names bringing a resource back", async () => {
    answer([
      item({ kind: "restored", resource_name: "Refund desk" }),
      item({ kind: "resumed", resource_type: "routine", resource_name: "Daily digest" }),
    ]);

    render(<HousekeepingHistoryList />, { wrapper });

    expect(
      within((await screen.findByText("Refund desk")).closest("li") as HTMLElement).getByText(
        "Restored",
      ),
    ).toBeInTheDocument();
    expect(within(entry("Daily digest")).getByText("Resumed")).toBeInTheDocument();
  });

  it("says what a person acted through, and who acted when nobody did", async () => {
    answer([
      item({ resource_name: "Keyed", via: { kind: "api_key", label: "ak_12ab" } }),
      item({ resource_name: "Unlabelled key", via: { kind: "api_key", label: null } }),
      item({ resource_name: "Architect", via: { kind: "assistant", label: "AI Architect" } }),
      item({ resource_name: "Client", via: { kind: "ai_client", label: null } }),
      item({ resource_name: "Fired", via: { kind: "routine", label: "Morning digest" } }),
      item({ resource_name: "Shell", actor_user_id: null, actor_name: null, system: true }),
    ]);

    render(<HousekeepingHistoryList />, { wrapper });

    const keyed = (await screen.findByText("Keyed")).closest("li") as HTMLElement;
    expect(within(keyed).getByText("By Olivia Park")).toBeInTheDocument();
    expect(within(keyed).getByText("via API key ak_12ab…")).toBeInTheDocument();
    expect(within(entry("Unlabelled key")).getByText("via an API key")).toBeInTheDocument();
    expect(within(entry("Architect")).getByText("via AI Architect")).toBeInTheDocument();
    expect(within(entry("Client")).getByText("via an AI client")).toBeInTheDocument();
    expect(within(entry("Fired")).getByText("via routine Morning digest")).toBeInTheDocument();
    expect(within(entry("Shell")).getByText("By the system")).toBeInTheDocument();
  });

  it("dates a planned pause or revocation, and says why one was called off", async () => {
    answer([
      item({
        kind: "pause_planned",
        resource_name: "Digest",
        actor_user_id: null,
        actor_name: null,
        days: 40,
        due_at: "2026-12-18T09:00:00Z",
      }),
      item({ kind: "revocation_withdrawn", resource_name: "Deploy key", reason: "later" }),
      item({ kind: "revocation_withdrawn", resource_name: "Odd key", reason: "unknown" }),
      item({ kind: "pause_called_off", resource_name: "Stale base", reason: "waiting" }),
      item({ kind: "pause_failed", resource_name: "Broken digest", actor_user_id: null }),
      item({ kind: "revoke_failed", resource_name: "Stuck key", actor_user_id: null }),
    ]);

    render(<HousekeepingHistoryList />, { wrapper });

    const planned = (await screen.findByText("Digest")).closest("li") as HTMLElement;
    expect(within(planned).getByText("Pause planned")).toBeInTheDocument();
    expect(within(planned).getByText("By housekeeping")).toBeInTheDocument();
    expect(within(planned).getByText("Due Dec 18, 2026")).toBeInTheDocument();
    expect(within(planned).getByText(/40/)).toBeInTheDocument();
    expect(
      within(entry("Deploy key")).getByText("Its revocation moved more than a week away"),
    ).toBeInTheDocument();
    expect(within(entry("Odd key")).getByText("Revocation called off")).toBeInTheDocument();
    expect(
      within(entry("Stale base")).getByText("Its suggestion no longer applies"),
    ).toBeInTheDocument();
    for (const [name, title] of [
      ["Broken digest", "Couldn't pause"],
      ["Stuck key", "Couldn't revoke"],
    ] as const) {
      expect(within(entry(name)).getByText(title)).toBeInTheDocument();
      expect(
        within(entry(name)).getByText("It will try again on the next nightly pass"),
      ).toBeInTheDocument();
    }
  });

  it("names a reader's own Never, Remind me later and their undo", async () => {
    answer([
      item({ kind: "muted", resource_name: "Old digest" }),
      item({ kind: "unmuted", resource_name: "Old base" }),
      item({ kind: "snoozed", resource_name: "Later key", until: "2027-01-08T09:00:00Z" }),
      item({ kind: "unsnoozed", resource_name: "Back key" }),
    ]);

    render(<HousekeepingHistoryList own />, { wrapper });

    const muted = (await screen.findByText("Old digest")).closest("li") as HTMLElement;
    expect(within(muted).getByText("Chose never to be reminded")).toBeInTheDocument();
    expect(within(entry("Old base")).getByText("Asked to be reminded again")).toBeInTheDocument();
    expect(within(entry("Later key")).getByText("Put off for later")).toBeInTheDocument();
    expect(within(entry("Later key")).getByText("Until Jan 8, 2027")).toBeInTheDocument();
    expect(within(entry("Back key")).getByText("Brought back now")).toBeInTheDocument();
  });
});
