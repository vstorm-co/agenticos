import { describe, expect, it } from "vitest";

import { formatMs } from "./format";

describe("dashboard formatters", () => {
  it("write durations in the app's language, not the browser's", () => {
    expect(formatMs(2400, "en")).toBe("2.4 s");
    expect(formatMs(2400, "pl")).toBe("2,4 s");
  });

  it("keep sub-second latency in milliseconds and a missing figure as a dash", () => {
    expect(formatMs(850, "en")).toBe("850 ms");
    expect(formatMs(null, "en")).toBe("—");
  });

  it("switch to seconds when the milliseconds round up to a whole second", () => {
    expect(formatMs(999.4, "en")).toBe("999 ms");
    expect(formatMs(999.6, "en")).toBe("1 s");
  });
});
