import { describe, expect, it } from "vitest";

import { zeroBaseline } from "./trend-chart.impl";

describe("zeroBaseline", () => {
  it("draws one zero baseline for a window where nothing happened", () => {
    expect(
      zeroBaseline([
        { label: "Nov 5", value: 0 },
        { label: "Nov 6", value: 0 },
      ]),
    ).toEqual({ domain: [0, 1], ticks: [0] });
  });

  it("leaves the scale to the data once anything happened", () => {
    expect(
      zeroBaseline([
        { label: "Nov 5", value: 0 },
        { label: "Nov 6", value: 0.004 },
      ]),
    ).toBeUndefined();
  });
});
