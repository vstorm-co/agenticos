import { renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { personBubble, useBubbleVariant } from "./chat-bubble";

let params = new URLSearchParams();
vi.mock("next/navigation", async (importOriginal) => ({
  ...(await importOriginal<typeof import("next/navigation")>()),
  useSearchParams: () => params,
}));

beforeEach(() => {
  params = new URLSearchParams();
  window.sessionStorage.clear();
});

describe("useBubbleVariant", () => {
  it("sets the look the address asks for, keeps it for the tab and takes it off after", () => {
    params = new URLSearchParams("variant=grok");
    const { unmount } = renderHook(() => useBubbleVariant());
    expect(document.documentElement.dataset.bubbles).toBe("grok");
    unmount();
    expect(document.documentElement.dataset.bubbles).toBeUndefined();

    params = new URLSearchParams();
    renderHook(() => useBubbleVariant());
    expect(document.documentElement.dataset.bubbles).toBe("grok");
  });

  it("falls back to the default for a look it does not know", () => {
    params = new URLSearchParams("variant=neon");
    renderHook(() => useBubbleVariant());
    expect(document.documentElement.dataset.bubbles).toBe("tint");
  });
});

describe("personBubble", () => {
  it("draws the reader, a teammate and an unknown speaker apart", () => {
    expect(personBubble({ kind: "self" })).toContain("chat-bubble-self");
    expect(personBubble({ kind: "person" })).toContain("chat-bubble-person");
    expect(personBubble(null)).not.toContain("chat-bubble");
  });
});
