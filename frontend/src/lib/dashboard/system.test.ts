import { describe, expect, it } from "vitest";

import {
  AREA_FILL_OPACITY,
  BAND_GAP,
  CARD_GAP,
  CARD_STACK,
  HEADING_GAP,
  LINE_WIDTH,
  MARK_CLASS,
  QUIET_SURFACE,
  SERIES_TOKENS,
  seriesColor,
  TRACK_CLASS,
} from "./system";

/**
 * Asserting a constant equals its own literal tests nothing. What is worth
 * holding shut is the *relationship* between them - which is the thing that was
 * actually broken, and the thing a future edit can quietly break again.
 */

/** The number in a Tailwind spacing class, in 4px units (`gap-4` → 4 → 16px). */
const steps = (className: string): number => Number(className.split("-").pop());

describe("the dashboard's rhythm", () => {
  it("puts a band further from its neighbour than a card is from its own", () => {
    // The defect this system exists for: band-to-band was 24px against
    // card-to-card's 16px, so five bands read as one mass. Whatever the values
    // become, the hierarchy has to survive - and by a margin a reader can see,
    // not by the eight pixels it used to be.
    expect(steps(BAND_GAP)).toBeGreaterThanOrEqual(steps(CARD_GAP) * 2);
  });

  it("keeps a card's own contents tighter than the gap between cards", () => {
    // Otherwise two cards read as one, or one card reads as two.
    expect(steps(CARD_STACK)).toBeLessThan(steps(CARD_GAP));
    expect(steps(HEADING_GAP)).toBeLessThan(steps(CARD_GAP));
  });
});

describe("the dashboard's data ink", () => {
  it("draws a mark and its track in different tokens", () => {
    // A bar with the same fill and track has no visible extent.
    expect(MARK_CLASS).not.toBe(TRACK_CLASS);
  });

  it("names a role for every ink, never a palette step or a raw colour", () => {
    // Layer 2 of `globals.css`: a component writes what a colour *means*, so a
    // retheme is one variable. `bg-brand-500` or `bg-[#3581f6]` would pin it.
    for (const ink of [MARK_CLASS, TRACK_CLASS, QUIET_SURFACE]) {
      expect(ink).not.toMatch(/-\d/);
      expect(ink).not.toMatch(/#|\brgb|\bhsl/);
    }
  });

  it("keeps an area a wash rather than a block", () => {
    // A saturated fill under a line is the "thick saturated blocks" anti-pattern.
    // The wash fades to nothing at the baseline, so its strength at the line may
    // be higher than a flat fill's - but never a quarter of the mark.
    expect(AREA_FILL_OPACITY).toBeLessThan(0.25);
    expect(LINE_WIDTH).toBe(2);
  });
});

describe("the categorical ramp", () => {
  it("holds five distinct colours, and no sixth", () => {
    // Five is the count a reader can hold against a key; past it the chart is
    // matched swatch by swatch. A sixth category is "other", not a sixth hue.
    expect(SERIES_TOKENS).toHaveLength(5);
    expect(new Set(SERIES_TOKENS).size).toBe(5);
  });

  it("names a variable for every colour, never a literal", () => {
    // The ramp is themed - each step is a different value in light and dark -
    // so a hex here would ship one theme's palette to both.
    for (const token of SERIES_TOKENS) {
      expect(token).toMatch(/^var\(--series-\d\)$/);
    }
  });

  it("wraps rather than running out, so a sixth segment still gets ink", () => {
    expect(seriesColor(0)).toBe(SERIES_TOKENS[0]);
    expect(seriesColor(SERIES_TOKENS.length)).toBe(SERIES_TOKENS[0]);
    expect(seriesColor(SERIES_TOKENS.length + 2)).toBe(SERIES_TOKENS[2]);
  });
});
