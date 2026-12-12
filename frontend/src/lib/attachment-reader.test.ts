import { describe, expect, it } from "vitest";

import { readerChoiceOf, readerOfChoice } from "./attachment-reader";

describe("the attachment reader as one select value", () => {
  it("round-trips every kind", () => {
    for (const reader of [
      { kind: "builtin", connectionId: null },
      { kind: "none", connectionId: null },
      { kind: "connection", connectionId: "c-1" },
    ] as const) {
      expect(readerOfChoice(readerChoiceOf(reader.kind, reader.connectionId))).toEqual(reader);
    }
  });

  it("drops a connection from a kind that takes none", () => {
    expect(readerChoiceOf("builtin", "c-1")).toBe("builtin");
  });
});
