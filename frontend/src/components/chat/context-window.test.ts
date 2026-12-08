import { describe, expect, it } from "vitest";

import { contextWindowDenominator } from "./context-window";

describe("contextWindowDenominator", () => {
  it("divides by the agent's window when that ceiling is tighter than the picked model", () => {
    // Long conversations set to 200k, a saved pick whose model accepts 1M.
    // The ring used to measure the model's full length and stay near empty
    // while compaction already fired at 180k.
    expect(contextWindowDenominator(200_000, true, 1_000_000)).toBe(200_000);
  });

  it("divides by the picked model when that model accepts less than the agent allows", () => {
    expect(contextWindowDenominator(200_000, true, 128_000)).toBe(128_000);
    expect(contextWindowDenominator(200_000, true, 200_000)).toBe(200_000);
  });

  it("keeps the agent's window when nobody has picked a model", () => {
    expect(contextWindowDenominator(200_000, false, null)).toBe(200_000);
  });

  it("uses the picked model's window when the agent lists none", () => {
    expect(contextWindowDenominator(null, true, 1_000_000)).toBe(1_000_000);
  });

  it("draws no share when a picked profile recorded no window", () => {
    expect(contextWindowDenominator(200_000, true, null)).toBeNull();
  });

  it("draws no share when neither the agent nor a pick can say", () => {
    expect(contextWindowDenominator(null, false, null)).toBeNull();
    expect(contextWindowDenominator(null, true, null)).toBeNull();
  });
});
