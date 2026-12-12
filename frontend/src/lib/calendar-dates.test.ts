import { afterEach, describe, expect, it, vi } from "vitest";

import {
  cellDay,
  cellForDay,
  coveredDays,
  dayKey,
  daysBetween,
  fromDayKey,
  localIso,
  rangeOf,
  readerTimeZone,
  shiftCell,
  startOfWeek,
  stepAnchor,
  timeOf,
  visibleDays,
} from "./calendar-dates";

describe("calendar dates", () => {
  it("lays a month out as six whole weeks from the Monday before its first day", () => {
    const days = visibleDays("month", new Date(2026, 11, 17));
    expect(days).toHaveLength(42);
    expect(days[0]).toBe("2026-11-30");
    expect(days[41]).toBe("2027-01-10");
  });

  it("lays a week out from Monday and a day as itself", () => {
    expect(visibleDays("week", new Date(2026, 11, 6))).toEqual([
      "2026-11-30",
      "2026-12-01",
      "2026-12-02",
      "2026-12-03",
      "2026-12-04",
      "2026-12-05",
      "2026-12-06",
    ]);
    expect(visibleDays("day", new Date(2026, 11, 6, 15))).toEqual(["2026-12-06"]);
    expect(dayKey(startOfWeek(new Date(2026, 11, 7)))).toBe("2026-12-07");
  });

  it("steps by a month, a week or a day", () => {
    const anchor = new Date(2026, 11, 31);
    expect(dayKey(stepAnchor("month", anchor, 1))).toBe("2027-01-01");
    expect(dayKey(stepAnchor("month", anchor, -1))).toBe("2026-11-01");
    expect(dayKey(stepAnchor("week", anchor, 1))).toBe("2027-01-07");
    expect(dayKey(stepAnchor("day", anchor, -1))).toBe("2026-12-30");
  });

  it("reads the range from the first midnight to the one after the last day, with the offset", () => {
    const range = rangeOf(["2026-12-01", "2026-12-02"]);
    expect(range.from.startsWith("2026-12-01T00:00:00")).toBe(true);
    expect(range.to.startsWith("2026-12-03T00:00:00")).toBe(true);
    expect(range.from).toMatch(/[+-]\d{2}:\d{2}$/);
    expect(new Date(range.from).getTime()).toBe(fromDayKey("2026-12-01").getTime());
  });

  afterEach(() => vi.restoreAllMocks());

  it("writes the offset west and east of UTC with its sign", () => {
    const date = new Date(2026, 0, 1, 8, 5, 3);
    vi.spyOn(date, "getTimezoneOffset").mockReturnValue(300);
    expect(localIso(date)).toBe("2026-01-01T08:05:03-05:00");
    vi.spyOn(date, "getTimezoneOffset").mockReturnValue(-330);
    expect(localIso(date)).toBe("2026-01-01T08:05:03+05:30");
  });

  it("never shifts a date and places an instant on the local day", () => {
    expect(cellDay("2026-12-05", "date")).toBe("2026-12-05");
    const instant = new Date(2026, 11, 5, 23, 30).toISOString();
    expect(cellDay(instant, "datetime")).toBe("2026-12-05");
  });

  it("moves a date by days and an instant keeping its local clock time", () => {
    expect(shiftCell("2026-12-30", 3, "date")).toBe("2027-01-02");
    const morning = new Date(2026, 2, 27, 9, 0);
    const moved = new Date(shiftCell(morning.toISOString(), 3, "datetime"));
    expect(moved.getHours()).toBe(9);
    expect(dayKey(moved)).toBe("2026-03-30");
    expect(daysBetween("2026-12-30", "2027-01-02")).toBe(3);
    expect(daysBetween("2027-01-02", "2026-12-30")).toBe(-3);
  });

  it("starts a new record on the day, or at nine in its morning", () => {
    expect(cellForDay("2026-12-05", "date")).toBe("2026-12-05");
    const nine = new Date(cellForDay("2026-12-05", "datetime"));
    expect(nine.getHours()).toBe(9);
    expect(dayKey(nine)).toBe("2026-12-05");
  });

  it("shows a time only for an instant", () => {
    expect(timeOf("2026-12-05", "date", "en")).toBe("");
    expect(timeOf(new Date(2026, 11, 5, 9, 5).toISOString(), "datetime", "en-GB")).toBe("09:05");
  });

  it("covers the days from start to end that are on screen", () => {
    const days = ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"];
    expect(coveredDays("2026-11-28", "2026-12-02", "date", days)).toEqual([
      "2026-12-01",
      "2026-12-02",
    ]);
    expect(coveredDays("2026-12-03", null, "date", days)).toEqual(["2026-12-03"]);
    expect(coveredDays("2026-12-03", "2026-12-01", "date", days)).toEqual(["2026-12-03"]);
  });
});

describe("readerTimeZone", () => {
  afterEach(() => vi.restoreAllMocks());

  it("is the browser's own zone, and UTC where the browser names none", () => {
    const resolved = Intl.DateTimeFormat().resolvedOptions();
    const options = vi.spyOn(Intl.DateTimeFormat.prototype, "resolvedOptions");
    options.mockReturnValue({ ...resolved, timeZone: "Europe/Warsaw" });
    expect(readerTimeZone()).toBe("Europe/Warsaw");
    options.mockReturnValue({ ...resolved, timeZone: "" });
    expect(readerTimeZone()).toBe("UTC");
  });
});
