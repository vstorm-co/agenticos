import { describe, expect, it } from "vitest";

import { dayLabel, startsAStretch } from "./day-separator";

const t = (key: "today" | "yesterday") => (key === "today" ? "Today" : "Yesterday");
const NOW = new Date(2026, 9, 13, 15, 0);

describe("dayLabel", () => {
  it("names today and yesterday", () => {
    expect(dayLabel(new Date(2026, 9, 13, 1, 0), NOW, "en", t)).toBe("Today");
    expect(dayLabel(new Date(2026, 9, 12, 23, 0), NOW, "en", t)).toBe("Yesterday");
  });

  it("names an older day by its date, with the year only once it differs", () => {
    expect(dayLabel(new Date(2026, 9, 5), NOW, "en", t)).toBe("Monday, October 5");
    expect(dayLabel(new Date(2025, 11, 31), NOW, "en", t)).toBe("Wednesday, December 31, 2025");
  });
});

describe("startsAStretch", () => {
  const at = (day: number, hour: number, minute = 0) => new Date(2026, 9, day, hour, minute);

  it("is false past the end of the list", () => {
    expect(startsAStretch([], 0)).toBe(false);
  });

  it("says the time above the first message, from today or not", () => {
    expect(startsAStretch([at(13, 9)], 0)).toBe(true);
  });

  it("says it again on a new day and after an hour of quiet, not between replies", () => {
    const times = [at(12, 23, 50), at(13, 0, 5), at(13, 0, 40), at(13, 1, 40)];

    expect(times.map((_, index) => startsAStretch(times, index))).toEqual([
      true,
      true,
      false,
      true,
    ]);
  });

  it("marks the days alone where no pause counts", () => {
    const times = [at(12, 9), at(12, 15), at(13, 9)];

    expect(times.map((_, index) => startsAStretch(times, index, undefined, Infinity))).toEqual([
      true,
      false,
      true,
    ]);
  });
});
