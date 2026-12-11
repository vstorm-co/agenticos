import { describe, expect, it } from "vitest";

import { holdsFileRef, keptInput, triggerPin } from "./test-input";

const REF = { kind: "file", file_id: "f1", content_type: "text/plain", byte_size: 3 };

describe("triggerPin", () => {
  it("is what the trigger hands on for a run the console starts", () => {
    expect(triggerPin({ email: "a@b.co" })).toEqual({
      payload: { email: "a@b.co" },
      triggered_by: "api",
    });
  });
});

describe("keptInput", () => {
  it("reads the payload back out of the pin the console writes", () => {
    expect(keptInput(triggerPin({ a: 1 }))).toEqual({ a: 1 });
  });

  it("reads an empty payload as an empty input", () => {
    expect(keptInput({ payload: {}, triggered_by: "api" })).toEqual({});
  });

  it("is null for a pin that is not a payload object, or not there", () => {
    for (const pin of [
      null,
      undefined,
      {},
      { id: 1 },
      { payload: "x" },
      { payload: [1] },
      { payload: null },
    ]) {
      expect(keptInput(pin)).toBeNull();
    }
  });
});

describe("holdsFileRef", () => {
  it("finds a file reference anywhere in the value", () => {
    expect(holdsFileRef({ doc: REF })).toBe(true);
    expect(holdsFileRef({ docs: [REF] })).toBe(true);
    expect(holdsFileRef({ deep: { list: [{ x: REF }] } })).toBe(true);
  });

  it("does not mistake other data for one", () => {
    expect(holdsFileRef({ kind: "file" })).toBe(false);
    expect(holdsFileRef({ file_id: "f1" })).toBe(false);
    expect(holdsFileRef({ a: [1, "x", null], b: { c: true } })).toBe(false);
    expect(holdsFileRef(null)).toBe(false);
  });
});
