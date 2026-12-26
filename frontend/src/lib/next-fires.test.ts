import { describe, expect, it } from "vitest";

import { nextFires } from "./next-fires";

const base = {
  next_fire_at: "2026-12-28T07:00:00Z",
  ends_at: null,
  schedule_kind: "cron" as const,
  interval_seconds: null,
  cron_expression: "0 8 * * 1,4",
  time_zone: "Europe/Warsaw",
};
const days = (trigger: Parameters<typeof nextFires>[0]) =>
  nextFires(trigger).map((fire) =>
    fire.kind === "day"
      ? `${fire.day.toISOString().slice(0, 10)} ${fire.time}`
      : fire.at.toISOString(),
  );

describe("the next runs of a schedule", () => {
  it("counts weekdays on from the run the server announced", () => {
    expect(days(base)).toEqual(["2026-12-28 08:00", "2026-12-31 08:00", "2027-01-04 08:00"]);
  });

  it("skips the months without the chosen day", () => {
    expect(
      days({ ...base, cron_expression: "0 8 31 * *", next_fire_at: "2027-01-31T07:00:00Z" }),
    ).toEqual(["2027-01-31 08:00", "2027-03-31 08:00", "2027-05-31 08:00"]);
  });

  it("keeps the clock time over a daylight saving change", () => {
    expect(
      days({ ...base, cron_expression: "0 8 * * *", next_fire_at: "2027-03-27T07:00:00Z" }),
    ).toEqual(["2027-03-27 08:00", "2027-03-28 08:00", "2027-03-29 08:00"]);
  });

  it("stops at the schedule's end", () => {
    expect(days({ ...base, ends_at: "2026-12-30T00:00:00Z" })).toEqual(["2026-12-28 08:00"]);
  });

  it("leaves out a run later on the day the schedule ends", () => {
    const daily = { ...base, cron_expression: "0 18 * * *", next_fire_at: "2026-12-28T17:00:00Z" };
    expect(days({ ...daily, ends_at: "2026-12-29T16:59:00Z" })).toEqual(["2026-12-28 18:00"]);
    expect(days({ ...daily, ends_at: "2026-12-29T17:00:00Z" })).toHaveLength(2);
    // 18:00 in Warsaw is an hour earlier in UTC once the clocks have changed.
    const spring = { ...daily, next_fire_at: "2027-03-27T17:00:00Z" };
    expect(days({ ...spring, ends_at: "2027-03-28T16:00:00Z" })).toHaveLength(2);
    expect(days({ ...spring, ends_at: "2027-03-28T15:59:00Z" })).toHaveLength(1);
  });

  it("adds up an interval and invents nothing for a hand-written expression", () => {
    expect(days({ ...base, schedule_kind: "interval", interval_seconds: 3600 })).toEqual([
      "2026-12-28T07:00:00.000Z",
      "2026-12-28T08:00:00.000Z",
      "2026-12-28T09:00:00.000Z",
    ]);
    expect(days({ ...base, cron_expression: "*/7 8-10 * 2 1" })).toEqual([
      "2026-12-28T07:00:00.000Z",
    ]);
    expect(days({ ...base, next_fire_at: null })).toEqual([]);
  });
});
