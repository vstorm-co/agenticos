import { afterEach, expect, it, vi } from "vitest";

import { pageIsLeaving } from "./page-leaving";

afterEach(() => vi.unstubAllGlobals());

it("waits for nothing where there is no page", () => {
  vi.stubGlobal("window", undefined);
  const last = vi.fn();
  expect(() => pageIsLeaving(last)).not.toThrow();
  expect(last).not.toHaveBeenCalled();
});
