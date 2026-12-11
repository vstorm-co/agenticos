import { describe, expect, it } from "vitest";

import type { HousekeepingFinding, HousekeepingSummaryItem } from "@/lib/housekeeping-api";
import { groupFindings, parseGroupBy, resourceRows, sectionItems, sortRows } from "./sections";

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

describe("grouping the To review tab", () => {
  it("puts routines and watches in one section, and skills with their forks", () => {
    const groups = groupFindings(
      [
        finding({ id: "a", resource_type: "routine" }),
        finding({ id: "b", resource_type: "watch" }),
        finding({ id: "c", resource_type: "skill_fork" }),
        finding({ id: "d", resource_type: "skill" }),
      ],
      "type",
    );
    expect(groups.map((group) => [group.key, group.findings.map((item) => item.id)])).toEqual([
      ["routines", ["a", "b"]],
      ["skills", ["c", "d"]],
    ]);
  });

  it("orders sections by what they save, then the rest in section order", () => {
    const groups = groupFindings(
      [
        finding({ id: "secret", resource_type: "secret" }),
        finding({ id: "kb", resource_type: "knowledge_base", estimated_monthly_usd: "2" }),
        finding({ id: "bot", resource_type: "channel_bot" }),
        finding({ id: "agent", resource_type: "agent" }),
        finding({ id: "routine", resource_type: "routine", estimated_monthly_usd: "9" }),
      ],
      "type",
    );
    expect(groups.map((group) => [group.key, group.saving])).toEqual([
      ["routines", 9],
      ["knowledgeBases", 2],
      ["agents", 0],
      ["channelBots", 0],
      ["vault", 0],
    ]);
  });

  it("counts a resource's alternative suggestions once in a card, at the largest", () => {
    const [routines] = groupFindings(
      [
        finding({ id: "cadence", resource_type: "routine", estimated_monthly_usd: "6" }),
        finding({ id: "unchanged", resource_type: "routine", estimated_monthly_usd: "4" }),
        finding({ resource_type: "routine", resource_id: "s", estimated_monthly_usd: "1" }),
      ],
      "type",
    );
    expect(routines!.saving).toBe(7);
  });

  it("lists the largest saving first in a card, then the oldest", () => {
    const [group] = groupFindings(
      [
        finding({ id: "new", first_seen_at: "2026-12-01T00:00:00Z" }),
        finding({ id: "old", first_seen_at: "2026-10-01T00:00:00Z" }),
        finding({ id: "dear", estimated_monthly_usd: "5" }),
      ],
      "type",
    );
    expect(group!.findings.map((item) => item.id)).toEqual(["dear", "old", "new"]);
  });

  it("groups by owner, with what the organization owns together", () => {
    const groups = groupFindings(
      [
        finding({ id: "a", owner: { user_id: "ana", name: "Ana" } }),
        finding({ id: "b", owner: null }),
        finding({ id: "c" }),
        finding({ id: "d", owner: { user_id: "ana", name: "Ana" } }),
        finding({ id: "e", owner: { user_id: "bo", name: null } }),
      ],
      "owner",
    );
    expect(groups.map((group) => [group.key, group.owner, group.findings.length])).toEqual([
      ["", null, 2],
      ["ana", { user_id: "ana", name: "Ana" }, 2],
      ["bo", { user_id: "bo", name: null }, 1],
    ]);
  });

  it("groups by rule", () => {
    const groups = groupFindings(
      [
        finding({ id: "a", rule: "agent_unused" }),
        finding({ id: "b", rule: "archived_long", estimated_monthly_usd: "1" }),
      ],
      "rule",
    );
    expect(groups.map((group) => group.rule)).toEqual(["archived_long", "agent_unused"]);
  });

  it("reads the grouping from its link, and by type for anything else", () => {
    expect(parseGroupBy("owner")).toBe("owner");
    expect(parseGroupBy("rule")).toBe("rule");
    expect(parseGroupBy(null)).toBe("type");
    expect(parseGroupBy("colour")).toBe("type");
  });
});

function item(
  resource_type: HousekeepingSummaryItem["resource_type"],
  count: number,
  amount: string | null,
  since: string,
): HousekeepingSummaryItem {
  return {
    resource_type,
    count,
    estimated_monthly_usd: amount,
    oldest_since: since,
    newest_since: since,
  };
}

describe("the summary by section", () => {
  it("adds a section's types under its first, most suggestions first", () => {
    expect(
      sectionItems([
        item("agent", 2, null, "2026-11-05T00:00:00Z"),
        item("watch", 1, "2.5", "2026-11-01T00:00:00Z"),
        item("routine", 2, "1", "2026-11-03T00:00:00Z"),
        item("skill_fork", 1, null, "2026-11-04T00:00:00Z"),
        item("skill", 1, null, "2026-11-02T00:00:00Z"),
      ]),
    ).toEqual([
      {
        resource_type: "routine",
        count: 3,
        estimated_monthly_usd: "3.5",
        oldest_since: "2026-11-01T00:00:00Z",
        newest_since: "2026-11-03T00:00:00Z",
      },
      item("agent", 2, null, "2026-11-05T00:00:00Z"),
      {
        resource_type: "skill",
        count: 2,
        estimated_monthly_usd: null,
        oldest_since: "2026-11-02T00:00:00Z",
        newest_since: "2026-11-04T00:00:00Z",
      },
    ]);
  });
});

describe("one row per resource", () => {
  it("leads with the largest saving, adds the savings, and keeps the soonest planned action", () => {
    const plan = (due_at: string) => ({ kind: "pause" as const, warned_at: due_at, due_at });
    const [row] = resourceRows([
      finding({
        id: "a",
        estimated_monthly_usd: "1",
        planned_action: plan("2026-12-20T00:00:00Z"),
      }),
      finding({
        id: "b",
        estimated_monthly_usd: "2",
        planned_action: plan("2026-12-14T00:00:00Z"),
      }),
      finding({ id: "c", first_seen_at: "2026-10-01T00:00:00Z" }),
      finding({ id: "d" }),
    ]);
    expect(row!.primary.id).toBe("b");
    expect(row!.others.map((other) => other.id)).toEqual(["a", "c", "d"]);
    expect(row!.saving).toBe("3");
    expect(row!.planned?.due_at).toBe("2026-12-14T00:00:00Z");
  });

  it("prices nothing when no suggestion has a price", () => {
    expect(resourceRows([finding({})])[0]!.saving).toBeNull();
  });
});

describe("sorting by how long a resource has waited", () => {
  it("dates a resource by its oldest suggestion", () => {
    const rows = resourceRows([
      finding({ id: "a1", resource_id: "a", first_seen_at: "2026-11-05T00:00:00Z" }),
      finding({ id: "a2", resource_id: "a", first_seen_at: "2026-11-20T00:00:00Z" }),
      finding({ id: "b1", resource_id: "b", first_seen_at: "2026-11-10T00:00:00Z" }),
    ]);
    expect(sortRows(rows, "waiting").map((row) => row.primary.id)).toEqual(["a1", "b1"]);
  });
});
