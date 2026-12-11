import { describe, expect, it } from "vitest";

import type { ActivityWeek, HousekeepingActivity } from "@/lib/housekeeping-api";
import { chartModel, zoneOf } from "./detail-chart";

function week(start: string, overrides: Partial<ActivityWeek> = {}): ActivityWeek {
  return {
    week_start: start,
    kept: true,
    primary: 0,
    secondary: null,
    flagged: null,
    cost_usd: null,
    ...overrides,
  };
}

function activity(overrides: Partial<HousekeepingActivity> = {}): HousekeepingActivity {
  return {
    primary: "runs",
    secondary: null,
    weeks: [
      week("2026-11-16", { primary: 4 }),
      week("2026-11-23", { primary: 10 }),
      week("2026-11-30", { primary: 1 }),
    ],
    series_start: "2026-11-16",
    gap_reason: null,
    top_agents: null,
    markers: [],
    figures: { failed: null, callers: null, people: null },
    ...overrides,
  };
}

describe("chartModel", () => {
  it("draws one series, teal where it is what the resource spends on", () => {
    const model = chartModel("agent", activity());
    expect(model.form).toBe("single");
    expect(model.ticks).toEqual([0, 5, 10]);
    expect(model.columns.map((column) => column.segments[0]!.share)).toEqual([0.4, 1, 0.1]);
    expect(model.columns[0]!.segments[0]!.tone).toBe("teal");
    expect(model.totals).toEqual([{ measure: "runs", tone: "teal", total: 15 }]);
    expect(model.empty).toBe(false);
  });

  it("draws a series that counts use in indigo", () => {
    const model = chartModel("skill", activity({ primary: "uses" }));
    expect(model.totals[0]!.tone).toBe("indigo");
  });

  it("marks only the last week as the one still running", () => {
    const model = chartModel("agent", activity());
    expect(model.columns.map((column) => column.current)).toEqual([false, false, true]);
  });

  it("pairs a second series beside the first", () => {
    const model = chartModel(
      "knowledge_base",
      activity({
        primary: "syncs",
        secondary: "search_days",
        weeks: [week("2026-11-23", { primary: 3, secondary: 6 }), week("2026-11-30")],
      }),
    );
    expect(model.form).toBe("paired");
    expect(model.ticks).toEqual([0, 3, 6]);
    expect(model.columns[0]!.segments.map((segment) => [segment.measure, segment.tone])).toEqual([
      ["syncs", "teal"],
      ["search_days", "indigo"],
    ]);
    expect(model.totals.map((total) => total.total)).toEqual([3, 6]);
  });

  it("splits an agent's runs into the flagged model and the rest", () => {
    const model = chartModel(
      "agent",
      activity({
        weeks: [
          week("2026-11-23", { primary: 12, flagged: 9 }),
          week("2026-11-30", { primary: 2, flagged: null }),
        ],
      }),
    );
    expect(model.form).toBe("stacked");
    expect(model.columns[0]!.segments.map((segment) => [segment.measure, segment.value])).toEqual([
      ["flagged", 9],
      ["other", 3],
    ]);
    expect(model.ticks).toEqual([0, 6, 12]);
    expect(model.totals.map((total) => total.total)).toEqual([9, 5]);
  });

  it("draws a week the platform no longer holds as not kept, never as zero", () => {
    const model = chartModel(
      "routine",
      activity({
        primary: "fires",
        weeks: [week("2026-11-23", { kept: false, primary: null }), week("2026-11-30")],
      }),
    );
    expect(model.columns[0]).toMatchObject({ kept: false, segments: [] });
    expect(model.columns[1]!.segments[0]!.value).toBe(0);
    expect(model.ticks).toEqual([0, 1, 2]);
    expect(model.empty).toBe(true);
  });

  it("places markers on their week, after the last one on it, or before the window", () => {
    const model = chartModel(
      "agent",
      activity({
        markers: [
          { kind: "last_used", at: "2026-11-25T10:00:00Z", model_label: null },
          { kind: "model_change", at: "2026-10-01T10:00:00Z", model_label: "Haiku" },
          { kind: "last_used", at: "2027-01-20T10:00:00Z", model_label: null },
        ],
      }),
    );
    expect(model.markers.map((placed) => placed.column)).toEqual([1, null, 2]);
  });

  it("places a marker by its date in the member's zone, not a fixed week length", () => {
    const sundayNight = { kind: "last_used", at: "2026-11-22T23:30:00Z", model_label: null };
    const markers = activity({ markers: [sundayNight] as HousekeepingActivity["markers"] });

    expect(chartModel("agent", markers).markers[0]!.column).toBe(0);
    expect(chartModel("agent", markers, "Europe/Warsaw").markers[0]!.column).toBe(1);
    expect(chartModel("agent", markers, "America/New_York").markers[0]!.column).toBe(0);
  });
});

describe("zoneOf", () => {
  it.each([
    ["Europe/Warsaw", "Europe/Warsaw"],
    [null, "UTC"],
    [undefined, "UTC"],
    ["", "UTC"],
    ["Mars/Olympus", "UTC"],
  ])("reads %s as %s", (name, zone) => {
    expect(zoneOf(name)).toBe(zone);
  });

  it("rounds the scale up to a top that halves evenly", () => {
    const model = chartModel(
      "agent",
      activity({ weeks: [week("2026-11-23", { primary: 137 }), week("2026-11-30")] }),
    );
    expect(model.ticks).toEqual([0, 70, 140]);
  });
});
