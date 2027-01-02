import { describe, expect, it } from "vitest";

import { AVATAR_COLOR_COUNT } from "@/lib/avatar-color";

import { BLOBBY_CAST, faceOf, LINES_PER_VOICE, pickLine, voiceOf } from "./blobby-cast";

describe("the cast", () => {
  it("is six distinct creatures, each in a colour of its own", () => {
    expect(new Set(BLOBBY_CAST.map((m) => m.id)).size).toBe(BLOBBY_CAST.length);
    expect(BLOBBY_CAST.length).toBeGreaterThanOrEqual(6);
    expect(new Set(BLOBBY_CAST.map((m) => m.color_slot)).size).toBe(BLOBBY_CAST.length);
    for (const member of BLOBBY_CAST) {
      expect(member.color_slot).toBeGreaterThanOrEqual(1);
      expect(member.color_slot).toBeLessThanOrEqual(AVATAR_COLOR_COUNT);
    }
  });
});

describe("faceOf", () => {
  it("gives a cast member its colour", () => {
    const [first, second] = BLOBBY_CAST;
    expect(faceOf({ kind: "cast", id: second!.id })).toEqual({
      seed: second!.id,
      colorSlot: second!.color_slot,
    });
    expect(faceOf({ kind: "cast", id: "from-a-newer-shell" }).seed).toBe(first!.id);
  });

  it("draws an agent from its handle in its colour, as AgentAvatar does", () => {
    expect(
      faceOf({ kind: "agent", agent_id: "a1", slug: "support", name: "Support", color_slot: 3 }),
    ).toEqual({ seed: "support", colorSlot: 3 });
  });

  it("draws a face of your own from its name", () => {
    expect(faceOf({ kind: "custom", seed: "kacper", color_slot: null })).toEqual({
      seed: "kacper",
      colorSlot: null,
    });
  });
});

describe("voiceOf and pickLine", () => {
  it("gives the cast their own lines and everyone else a shared set", () => {
    expect(voiceOf({ kind: "cast", id: "mochi" })).toBe("mochi");
    expect(voiceOf({ kind: "cast", id: "nobody" })).toBe("anyone");
    expect(voiceOf({ kind: "custom", seed: "x", color_slot: null })).toBe("anyone");
  });

  it("never says the line it said last", () => {
    for (let last = 0; last < LINES_PER_VOICE; last++) {
      for (const roll of [0, 0.5, 0.99]) {
        expect(pickLine(() => roll, last)).not.toBe(last);
      }
    }
    expect(pickLine(() => 0, null)).toBe(0);
  });
});
