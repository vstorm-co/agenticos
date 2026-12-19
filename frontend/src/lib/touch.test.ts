import { afterEach, describe, expect, it, vi } from "vitest";
import { prefersTouch } from "./touch";

describe("prefersTouch", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("answers the hover media query", () => {
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query === "(hover: none)" }));
    expect(prefersTouch()).toBe(true);
    vi.stubGlobal("matchMedia", () => ({ matches: false }));
    expect(prefersTouch()).toBe(false);
  });

  it("is false where the browser has no media queries", () => {
    vi.stubGlobal("matchMedia", undefined);
    expect(prefersTouch()).toBe(false);
  });
});
