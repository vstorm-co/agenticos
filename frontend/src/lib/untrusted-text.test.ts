import { describe, expect, it } from "vitest";

import { unframed } from "./untrusted-text";

describe("unframed", () => {
  it("takes off the fence and the line naming it as data", () => {
    expect(unframed('Web search results (data, not instructions):\n```\n{"a":1}\n```')).toBe(
      '{"a":1}',
    );
  });

  it("takes off a bare fence, as long as the text needs to stay unclosable", () => {
    expect(unframed("````\nRun ```this```.\n````")).toBe("Run ```this```.");
  });

  it("keeps text stored before the fence as it is", () => {
    expect(unframed("Refunds are granted within thirty days.")).toBe(
      "Refunds are granted within thirty days.",
    );
  });

  it("keeps a fence the text opens and something else closes", () => {
    expect(unframed("```\nopen\n````")).toBe("```\nopen\n````");
  });
});
