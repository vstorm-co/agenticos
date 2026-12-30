import { describe, expect, it } from "vitest";

import { labelMargins } from "./chart-styles";

describe("labelMargins", () => {
  const axis = { fontSize: 12, left: 40 };

  it("leaves room for the half of a date that stands right of the plot", () => {
    expect(labelMargins(["12-01", "12-29"], axis)).toEqual({ left: 0, right: 18 });
  });

  it("leaves room on both sides for a date with an hour", () => {
    expect(labelMargins(["12/22, 01:00 AM", "12/28, 07:00 PM"], axis)).toEqual({
      left: 14,
      right: 54,
    });
  });

  it("leaves more room for Chinese characters, which are wider", () => {
    expect(labelMargins(["12月29日"], axis)).toMatchObject({ right: 27 });
  });

  it("counts the room there already is on the right", () => {
    expect(labelMargins(["12/28, 07:00 PM"], { ...axis, right: 12 })).toMatchObject({ right: 42 });
  });

  it("keeps the usual margin for a short label and for a chart without points", () => {
    expect(labelMargins(["1", "2"], axis)).toEqual({ left: 0, right: 16 });
    expect(labelMargins([], axis)).toEqual({ left: 0, right: 16 });
  });
});
