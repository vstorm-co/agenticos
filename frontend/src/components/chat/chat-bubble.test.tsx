import { describe, expect, it } from "vitest";

import { personBubble } from "./chat-bubble";

describe("personBubble", () => {
  it("draws the reader, a teammate and an unknown speaker apart", () => {
    expect(personBubble({ kind: "self" })).toContain("chat-bubble-self");
    expect(personBubble({ kind: "person" })).toContain("chat-bubble-person");
    expect(personBubble(null)).not.toContain("chat-bubble");
  });
});
