import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import {
  ANY_HISTORY,
  dayBounds,
  getHousekeepingItem,
  getMemberEstate,
  getHousekeepingSummary,
  listHousekeepingHistory,
  getHousekeepingWeekly,
  getResourceUsage,
  keepResource,
  listHousekeepingFindings,
  revokeKeep,
  snoozeFinding,
  archivedBindingsOf,
  stillApplies,
  unsnoozeFinding,
  removeMember,
  windDownMember,
  type HousekeepingFinding,
} from "./housekeeping-api";

vi.mock("@/lib/api-client", () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), delete: vi.fn() },
}));

function finding(reason_key: string, id = "f"): HousekeepingFinding {
  return {
    id,
    resource_type: "routine",
    resource_id: "r",
    resource_name: "Daily digest",
    rule: reason_key,
    reason_key,
    params: {},
    estimated_monthly_usd: null,
    personal: false,
    evidence_as_of: "2026-12-01T00:00:00Z",
    first_seen_at: "2026-12-01T00:00:00Z",
    snoozed_until: null,
  };
}

beforeEach(() => vi.clearAllMocks());

describe("listing suggestions", () => {
  it("reads every page of one resource type", async () => {
    const first = Array.from({ length: 100 }, (_, index) => finding("output_unread", `a${index}`));
    vi.mocked(apiClient.get)
      .mockResolvedValueOnce({ items: first, total: 101, as_of: null })
      .mockResolvedValueOnce({ items: [finding("paused_long", "last")], total: 101, as_of: null });

    const items = await listHousekeepingFindings("routine");

    expect(items).toHaveLength(101);
    expect(apiClient.get).toHaveBeenNthCalledWith(2, "/housekeeping/findings", {
      params: { resource_type: "routine", skip: "100", limit: "100" },
    });
  });

  it("stops once it has read as many as the total", async () => {
    const page = Array.from({ length: 100 }, (_, index) => finding("output_unread", `a${index}`));
    vi.mocked(apiClient.get).mockResolvedValueOnce({ items: page, total: 100, as_of: null });

    expect(await listHousekeepingFindings("watch")).toHaveLength(100);
    expect(apiClient.get).toHaveBeenCalledOnce();
  });
});

describe("deciding about a suggestion", () => {
  it("calls each endpoint with what it needs", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({});
    vi.mocked(apiClient.post).mockResolvedValue({});

    await getHousekeepingSummary();
    await getHousekeepingWeekly();
    await getResourceUsage("watch", "w1");
    await keepResource({
      resource_type: "routine",
      resource_id: "r1",
      reason: "other",
      duration: "3m",
    });
    await revokeKeep("k1");
    await snoozeFinding("f1", "1w");
    await unsnoozeFinding("f1");

    expect(apiClient.get).toHaveBeenCalledWith("/housekeeping/summary");
    expect(apiClient.get).toHaveBeenCalledWith("/housekeeping/summary/weekly");
    expect(apiClient.get).toHaveBeenCalledWith("/housekeeping/resources/watch/w1/usage");
    expect(apiClient.post).toHaveBeenCalledWith("/housekeeping/keeps", {
      resource_type: "routine",
      resource_id: "r1",
      reason: "other",
      duration: "3m",
    });
    expect(apiClient.delete).toHaveBeenCalledWith("/housekeeping/keeps/k1");
    expect(apiClient.post).toHaveBeenCalledWith("/housekeeping/findings/f1/snooze", {
      duration: "1w",
    });
    expect(apiClient.delete).toHaveBeenCalledWith("/housekeeping/findings/f1/snooze");
  });
});

describe("reading one resource", () => {
  it("asks for its detail panel by type and id", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({});
    await getHousekeepingItem("routine", "r1");
    expect(apiClient.get).toHaveBeenCalledWith("/housekeeping/items/routine/r1");
  });

  it("narrows the history to a resource only together with its type", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [], total: 0 });
    await listHousekeepingHistory(0, 5, false, { ...ANY_HISTORY, resource: "r1" });
    await listHousekeepingHistory(0, 5, false, { ...ANY_HISTORY, type: "routine", resource: "r1" });

    const base = { skip: "0", limit: "5", own: "false" };
    expect(apiClient.get).toHaveBeenNthCalledWith(1, "/housekeeping/history", { params: base });
    expect(apiClient.get).toHaveBeenNthCalledWith(2, "/housekeeping/history", {
      params: { ...base, resource_type: "routine", resource_id: "r1" },
    });
  });
});

describe("an inactive member", () => {
  it("reads their estate and winds items down, answering with each outcome", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [] });
    vi.mocked(apiClient.post).mockResolvedValue({ outcomes: [{ done: true }] });
    await getMemberEstate("m1");
    const outcomes = await windDownMember("m1", [
      { resource_type: "agent", resource_id: "a1", action: "archive" },
    ]);

    expect(apiClient.get).toHaveBeenCalledWith("/housekeeping/members/m1/estate");
    expect(apiClient.post).toHaveBeenCalledWith("/housekeeping/members/m1/wind-down", {
      items: [{ resource_type: "agent", resource_id: "a1", action: "archive" }],
    });
    expect(outcomes).toEqual([{ done: true }]);
  });

  it("bounds the inactivity and removal thresholds as the server does", () => {
    expect(dayBounds("member_inactive")).toEqual({ min: 14, max: 365 });
    expect(dayBounds("member_removal")).toEqual({ min: 30, max: 730 });
  });

  it("removes a reviewed member through their review", async () => {
    vi.mocked(apiClient.post).mockResolvedValue(undefined);

    await removeMember("m1");

    expect(apiClient.post).toHaveBeenCalledWith("/housekeeping/members/m1/remove");
  });
});

describe("whether a suggestion still fits the row", () => {
  it.each([
    ["output_unread", { active: true, archived: false }, true],
    ["output_unread", { active: false, archived: false }, false],
    ["fires_more_than_read", { active: false, archived: false }, false],
    ["paused_long", { active: false, archived: false }, true],
    ["paused_long", { active: true, archived: false }, false],
    ["paused_long", { active: false, archived: true }, false],
    ["archived_long", { active: false, archived: true }, true],
    ["archived_long", { active: false, archived: false }, false],
    ["deactivated_long", { active: false, archived: true }, true],
    ["deactivated_long", { active: true, archived: false }, false],
    ["no_message", { active: true, archived: false }, true],
    ["no_message", { active: false, archived: true }, false],
    ["never_published", { active: true, archived: false, published: false }, true],
    ["never_published", { active: true, archived: false, published: true }, false],
    ["never_published", { active: true, archived: false }, true],
  ])("%s on %o is %s", (reason, state, expected) => {
    expect(stillApplies(finding(reason), state)).toBe(expected);
  });
});

describe("archivedBindingsOf", () => {
  it("reads the bindings a suggestion names and drops any it cannot", () => {
    const named: HousekeepingFinding = {
      ...finding("archived_bindings"),
      params: {
        bindings: [
          { type: "knowledge_base", id: "k1", name: "Handbook" },
          { type: "skill", id: "s1" },
          { type: "workflow", id: "w1", name: "Flow" },
          ["skill", "s2"],
          null,
          "skill",
        ],
      },
    };

    expect(archivedBindingsOf(named)).toEqual([
      { type: "knowledge_base", id: "k1", name: "Handbook" },
    ]);
    expect(archivedBindingsOf(finding("archived_bindings"))).toEqual([]);
  });
});
