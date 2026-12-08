import { describe, expect, it } from "vitest";

import { eventPayloadSampleFields } from "./routine-event-payload";

describe("event payload sample fields", () => {
  it("lists scalar leaves at canonical pointers through objects and arrays", () => {
    expect(
      eventPayloadSampleFields({
        "label/name": ["value", null, { "~amount": 2, ready: false }],
        "": true,
        empty: {},
        ignored: undefined,
      }),
    ).toEqual([
      { path: "/label~1name/0", sampleValue: "value" },
      { path: "/label~1name/1", sampleValue: null },
      { path: "/label~1name/2/~0amount", sampleValue: 2 },
      { path: "/label~1name/2/ready", sampleValue: false },
      { path: "/", sampleValue: true },
    ]);
  });

  it("bounds escaped pointer lengths and counts Unicode characters", () => {
    const permitted = "雪".repeat(255);
    expect(
      eventPayloadSampleFields({
        [permitted]: "fits",
        ["💬".repeat(256)]: "root slash makes this too long",
        ["/".repeat(128)]: "escaping expands this too far",
        "null\x00byte": "database JSON cannot store this key",
        branch: {},
      }),
    ).toEqual([{ path: `/${permitted}`, sampleValue: "fits" }]);
  });

  it("does not offer empty containers as fields", () => {
    expect(eventPayloadSampleFields({ empty: [], nested: { empty: {} } })).toEqual([]);
  });
});
