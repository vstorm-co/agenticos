import { describe, expect, it } from "vitest";

import { formatNumber, formatRecordDate } from "./format";

describe("formatNumber", () => {
  it("always groups thousands as the locale does, a four-digit number too", () => {
    expect(formatNumber(8000, "en")).toBe("8,000");
    expect(formatNumber(12000, "en")).toBe("12,000");
    expect(formatNumber(8000, "pl")).toBe("8 000");
    expect(formatNumber(8000, "de")).toBe("8.000");
  });

  it("keeps two fraction digits unless asked for more", () => {
    expect(formatNumber(1234.5678, "en")).toBe("1,234.57");
    expect(formatNumber(0.123456, "en", 6)).toBe("0.123456");
    expect(formatNumber(3, "en")).toBe("3");
  });
});

describe("formatRecordDate", () => {
  it("reads a date as the day it names, in the locale's own words", () => {
    expect(formatRecordDate("2026-10-04", "en", "date")).toBe("Oct 4, 2026");
    expect(formatRecordDate("2026-10-04", "pl", "date")).toBe("4 paź 2026");
  });

  it("gives a date-time its time, and refuses what is not a date", () => {
    expect(formatRecordDate("2026-10-04T12:00:00Z", "en")).toMatch(/^Oct 4, 2026, \d/);
    expect(formatRecordDate("not a date", "en")).toBeNull();
  });
});
