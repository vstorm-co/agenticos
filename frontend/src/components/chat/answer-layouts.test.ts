import { describe, expect, it } from "vitest";

import { documentTitle, wantsLayout } from "./answer-layouts";

describe("an answer read as a document", () => {
  it("takes its title from the heading it opens with, not one further down", () => {
    expect(documentTitle("## Acme review\n\nSign it.")).toBe("Acme review");
    expect(documentTitle("Sign it after two changes. More.\n\n## What changed\n\nText")).toBe(
      "Sign it after two changes.",
    );
  });

  it("lays out an answer that is long or holds a block, and leaves a short one as text", () => {
    expect(wantsLayout("A short answer.")).toBe(false);
    expect(wantsLayout("x".repeat(701))).toBe(true);
    expect(wantsLayout('```block\n{"type":"callout","tone":"info","text":"Hi"}\n```')).toBe(true);
  });
});
