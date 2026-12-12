import { describe, expect, it } from "vitest";

import { statusPresets, statusProblem } from "./status-presets";

// Every time here is in the machine's own zone: the presets follow the person's clock.
const at = (day: number, hour: number, minute = 0) => new Date(2026, 11, day, hour, minute);

describe("statusPresets", () => {
  it("offers an hour of focus and away until nine tomorrow", () => {
    expect(statusPresets(at(9, 10, 15))).toEqual([
      { id: "focusHour", state: "focus", until: at(9, 11, 15) },
      { id: "awayTomorrow", state: "away", until: at(10, 9) },
    ]);
  });

  it("offers the same two at any hour, so the menu does not change through the day", () => {
    // A preset tied to the end of the working day offered sixteen hours of focus at 2 a.m.
    for (const hour of [2, 12, 23]) {
      expect(statusPresets(at(9, hour)).map((preset) => preset.id)).toEqual([
        "focusHour",
        "awayTomorrow",
      ]);
    }
  });

  it("means the next calendar day by tomorrow, even after midnight", () => {
    const away = statusPresets(at(10, 1)).find((preset) => preset.id === "awayTomorrow");

    expect(away?.until).toEqual(at(11, 9));
  });

  it("crosses into the next month", () => {
    const away = statusPresets(at(31, 22)).find((preset) => preset.id === "awayTomorrow");

    expect(away?.until).toEqual(new Date(2027, 0, 1, 9));
  });
});

describe("statusProblem", () => {
  const now = at(9, 12);

  it("accepts focus for up to a day and away for up to thirty days", () => {
    expect(statusProblem("focus", at(10, 12), now)).toBeNull();
    expect(statusProblem("away", new Date(2027, 0, 8, 12), now)).toBeNull();
  });

  it("refuses an end that is missing or not a time", () => {
    expect(statusProblem("focus", undefined, now)).toBe("invalid");
    expect(statusProblem("focus", new Date("not a time"), now)).toBe("invalid");
  });

  it("refuses an end that has already passed", () => {
    expect(statusProblem("away", now, now)).toBe("past");
    expect(statusProblem("away", at(9, 11), now)).toBe("past");
  });

  it("refuses focus past a day and away past thirty days, as the server does", () => {
    expect(statusProblem("focus", at(10, 12, 1), now)).toBe("focusTooLong");
    expect(statusProblem("away", new Date(2027, 0, 8, 12, 1), now)).toBe("awayTooLong");
  });
});
