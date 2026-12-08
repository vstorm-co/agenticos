import { describe, expect, it } from "vitest";

import { contextWindowDenominator } from "./context-window";

describe("contextWindowDenominator", () => {
  it("uses a smaller explicit compaction window", () => {
    expect(contextWindowDenominator(1_000_000, 200_000)).toBe(200_000);
  });

  it("uses the picked model when its window is smaller", () => {
    expect(contextWindowDenominator(128_000, 200_000)).toBe(128_000);
  });

  it("uses the picked model's full window without an explicit override", () => {
    expect(contextWindowDenominator(1_000_000, null)).toBe(1_000_000);
  });

  it("draws no share when a picked profile recorded no window", () => {
    expect(contextWindowDenominator(null, 200_000)).toBeNull();
    expect(contextWindowDenominator(null, null)).toBeNull();
  });
});
