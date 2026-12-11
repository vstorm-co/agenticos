import { describe, expect, it } from "vitest";

import { firstUnknownReference, quickLogReferences, refusedQuickLogReference } from "./quick-log";

describe("references", () => {
  it("lists them with their path, in order", () => {
    expect(quickLogReferences("a {{ step }} {{error.code}} {{x.y}} {{ }} {{9}}")).toEqual([
      ["step"],
      ["error", "code"],
      ["x", "y"],
    ]);
  });

  it.each([
    [["error", "code"], false],
    [["error", "details"], true],
    [["error"], false],
    [["output"], false],
    [["detail", "error"], false],
  ])("refuses %j: %s", (path, refused) => {
    expect(refusedQuickLogReference(path)).toBe(refused);
  });
});

describe("firstUnknownReference", () => {
  const known = ["to", "result", "result.id"];

  it("is null when everything is reserved or known", () => {
    expect(
      firstUnknownReference("{{step}} {{output}} {{error}} {{to}} {{result.id.x}}", known),
    ).toBeNull();
  });

  it("checks output.<path> against the output fields and bare paths as before", () => {
    expect(firstUnknownReference("{{output.to}} {{output.result.id.x}}", known)).toBeNull();
    expect(firstUnknownReference("{{output.nope}}", known)).toBe("{{output.nope}}");
  });

  it("checks input.<path> against the input fields, and anything when they are not known", () => {
    const input = ["subject", "meta", "meta.id"];
    expect(
      firstUnknownReference("{{input}} {{input.subject}} {{input.meta.id.x}}", known, input),
    ).toBeNull();
    expect(firstUnknownReference("{{input.nope}}", known, input)).toBe("{{input.nope}}");
    expect(firstUnknownReference("{{input.anything}}", known, null)).toBeNull();
    expect(firstUnknownReference("{{input.anything}}", known)).toBeNull();
  });

  it("returns the first reference naming nothing, as written", () => {
    expect(firstUnknownReference("{{to}} {{ nope }} {{other}}", known)).toBe("{{ nope }}");
  });

  it("flags a refused error reference whatever the step has", () => {
    expect(firstUnknownReference("{{error.details}}", null)).toBe("{{error.details}}");
  });

  it("never flags a field when the step's fields are not known", () => {
    expect(firstUnknownReference("{{anything}}", null)).toBeNull();
  });
});
