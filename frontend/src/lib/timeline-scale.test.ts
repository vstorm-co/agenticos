import { describe, expect, it } from "vitest";

import {
  TIMELINE_SCALES,
  dayOffset,
  headerCells,
  headerTicks,
  stepTimeline,
  timelineWindow,
  windowDays,
} from "./timeline-scale";

const ANCHOR = new Date(2026, 11, 9, 10);

describe("timelineWindow", () => {
  it("shows twelve weeks from the Monday two weeks before on the week scale", () => {
    expect(timelineWindow("week", ANCHOR)).toEqual({ first: "2026-11-23", count: 84 });
  });

  it("shows six months from the month before on the month scale", () => {
    expect(timelineWindow("month", ANCHOR)).toEqual({ first: "2026-11-01", count: 181 });
  });

  it("shows the four quarters from the anchor's own on the quarter scale", () => {
    expect(timelineWindow("quarter", ANCHOR)).toEqual({ first: "2026-10-01", count: 365 });
  });

  it("stays within the 400 days one read may cover", () => {
    for (const scale of ["week", "month", "quarter"] as const)
      expect(timelineWindow(scale, ANCHOR).count).toBeLessThanOrEqual(400);
  });
});

describe("stepTimeline", () => {
  it("steps months from a month's end without overflowing into the next", () => {
    const end = new Date(2026, 0, 31);
    expect(stepTimeline("month", end, 1)).toEqual(new Date(2026, 3, 30));
    expect(stepTimeline("quarter", end, -1)).toEqual(new Date(2025, 9, 31));
    expect(timelineWindow("month", stepTimeline("month", end, 1)).first).toBe("2026-03-01");
  });

  it("steps four weeks on the week scale and three months otherwise", () => {
    expect(stepTimeline("week", ANCHOR, 1)).toEqual(new Date(2027, 0, 6, 10));
    expect(stepTimeline("month", ANCHOR, -1)).toEqual(new Date(2026, 8, 9));
    expect(stepTimeline("quarter", ANCHOR, 1)).toEqual(new Date(2027, 2, 9));
  });
});

describe("headerCells", () => {
  it("starts a week cell on each Monday, the first one where the window starts", () => {
    const cells = headerCells("week", timelineWindow("week", ANCHOR), "en-GB");

    expect(cells).toHaveLength(12);
    expect(cells[0]).toEqual({ key: "2026-11-23", label: "23 Nov", offset: 0, length: 7 });
    expect(cells[1]?.offset).toBe(7);
  });

  it("names months on the month scale and quarters on the quarter scale", () => {
    const months = headerCells("month", timelineWindow("month", ANCHOR), "en-GB");
    const quarters = headerCells("quarter", timelineWindow("quarter", ANCHOR), "en-GB");

    expect(months.map((cell) => cell.label)).toEqual([
      "November 2026",
      "December 2026",
      "January 2027",
      "February 2027",
      "March 2027",
      "April 2027",
    ]);
    expect(quarters.map((cell) => [cell.label, cell.length])).toEqual([
      ["Q4 2026", 92],
      ["Q1 2027", 90],
      ["Q2 2027", 91],
      ["Q3 2027", 92],
    ]);
  });
});

describe("headerTicks", () => {
  it("marks each day on the week scale, its weekends shaded", () => {
    const ticks = headerTicks("week", timelineWindow("week", ANCHOR), "en-GB");

    expect(ticks).toHaveLength(84);
    expect(ticks.slice(0, 7).map((tick) => [tick.label, tick.weekend])).toEqual([
      ["23", false],
      ["24", false],
      ["25", false],
      ["26", false],
      ["27", false],
      ["28", true],
      ["29", true],
    ]);
  });

  it("marks weeks by their Monday on the month scale and months on the quarter scale", () => {
    const weeks = headerTicks("month", timelineWindow("month", ANCHOR), "en-GB");
    const months = headerTicks("quarter", timelineWindow("quarter", ANCHOR), "en-GB");

    // November 2026 opens on a Sunday: one day, then the weeks from Monday the 2nd.
    expect(weeks.slice(0, 3).map((tick) => [tick.label, tick.length])).toEqual([
      ["1", 1],
      ["2", 7],
      ["9", 7],
    ]);
    expect(months.map((tick) => tick.label).slice(0, 4)).toEqual(["Oct", "Nov", "Dec", "Jan"]);
    expect(months.every((tick) => !tick.weekend)).toBe(true);
  });
});

describe("windowDays and dayOffset", () => {
  it("lists the window's days and places a day by its distance from the first", () => {
    const window = { first: "2026-12-30", count: 4 };

    expect(windowDays(window)).toEqual(["2026-12-30", "2026-12-31", "2027-01-01", "2027-01-02"]);
    expect(dayOffset(window, "2027-01-01")).toBe(2);
    expect(dayOffset(window, "2026-12-01")).toBe(-29);
  });

  it("moves a bar a day, a week or a month a step", () => {
    expect(Object.values(TIMELINE_SCALES).map((scale) => scale.unit)).toEqual([1, 7, 30]);
  });
});
