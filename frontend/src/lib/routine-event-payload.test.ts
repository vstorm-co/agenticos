import { describe, expect, it } from "vitest";

import { eventPayloadSampleFields } from "./routine-event-payload";

describe("event payload sample fields", () => {
  it("lists readable references to scalar leaves through objects and arrays", () => {
    expect(
      eventPayloadSampleFields({
        "label/name": ["value", null, { "~amount": 2, ready: false }],
        "": true,
        issue: { title: "Triage", 0: "Object key", 'with "}} and spaces ': "Quoted" },
        empty: {},
        ignored: undefined,
      }),
    ).toEqual([
      { reference: '["label/name"][0]', sampleValue: "value" },
      { reference: '["label/name"][1]', sampleValue: null },
      { reference: '["label/name"][2]["~amount"]', sampleValue: 2 },
      { reference: '["label/name"][2].ready', sampleValue: false },
      { reference: '[""]', sampleValue: true },
      { reference: 'issue["0"]', sampleValue: "Object key" },
      { reference: "issue.title", sampleValue: "Triage" },
      { reference: 'issue["with \\"}} and spaces "]', sampleValue: "Quoted" },
    ]);
  });

  it("bounds rendered reference lengths and counts Unicode characters", () => {
    const permitted = "雪".repeat(252);
    expect(
      eventPayloadSampleFields({
        [permitted]: "fits",
        ["💬".repeat(253)]: "brackets and quotes make this too long",
        ['"'.repeat(128)]: "escaping expands this too far",
        "null\x00byte": "database JSON cannot store this key",
        branch: {},
      }),
    ).toEqual([{ reference: `["${permitted}"]`, sampleValue: "fits" }]);
  });

  it("does not offer empty containers as fields", () => {
    expect(eventPayloadSampleFields({ empty: [], nested: { empty: {} } })).toEqual([]);
  });
});
