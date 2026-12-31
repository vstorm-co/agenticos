import { describe, expect, it } from "vitest";

import { CONSOLE_CONTRACT, speaksTo } from "./console-contract";

describe("speaksTo", () => {
  it("accepts a server on the same contract", () => {
    expect(speaksTo({ contract: CONSOLE_CONTRACT, config: {} })).toBe(true);
  });

  it.each([
    null,
    "maintenance",
    {},
    { contract: CONSOLE_CONTRACT + 1, config: {} },
    { contract: CONSOLE_CONTRACT },
    { contract: CONSOLE_CONTRACT, config: null },
    { contract: CONSOLE_CONTRACT, config: "none" },
  ])("sends the app to the server's own console for %j", (start) => {
    expect(speaksTo(start)).toBe(false);
  });
});
