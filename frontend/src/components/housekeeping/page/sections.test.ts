import { describe, expect, it } from "vitest";

import type { HousekeepingFinding, HousekeepingSummaryItem } from "@/lib/housekeeping-api";
import { resourceRows, sectionItems, sortRows } from "./sections";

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
    estimated_monthly_reported: amount,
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
        estimated_monthly_usd: "3.50",
        estimated_monthly_reported: "3.50",
        oldest_since: "2026-11-01T00:00:00Z",
        newest_since: "2026-11-03T00:00:00Z",
      },
      item("agent", 2, null, "2026-11-05T00:00:00Z"),
      {
        resource_type: "skill",
        count: 2,
        estimated_monthly_usd: null,
        estimated_monthly_reported: null,
        oldest_since: "2026-11-02T00:00:00Z",
        newest_since: "2026-11-04T00:00:00Z",
      },
    ]);
  });
});

describe("one row per resource", () => {
  it("leads with the largest saving, counts only it, and keeps the soonest planned action", () => {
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
    expect(row!.saving).toBe("2");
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
