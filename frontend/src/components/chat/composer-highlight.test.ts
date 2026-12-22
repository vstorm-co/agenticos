import { waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { highlightComposer, highlightDictation } from "./composer-highlight";

afterEach(() => {
  vi.unstubAllGlobals();
});

it.each(["```", "~~~~", "````"])(
  "highlights %s code without editing the draft or clearing another composer's ranges",
  async (fence) => {
    const highlights = new Map<string, Set<Range>>();
    vi.stubGlobal("CSS", { highlights });
    vi.stubGlobal("Highlight", Set);
    const draft = document.createElement("div");
    draft.append("Review this\n" + fence + "python\n", "def total(x):\n    return x + 2\n" + fence);
    expect(draft.childNodes).toHaveLength(2);
    const original = draft.innerHTML;
    const clear = highlightComposer(draft);
    const unknown = document.createElement("div");
    unknown.textContent = "```unrecognised\ndef total";
    const clearUnknown = highlightComposer(unknown);
    await waitFor(() => {
      expect([...(highlights.get("composer-hljs-keyword") ?? [])].map(String)).toEqual([
        "def",
        "return",
      ]);
    });
    expect(draft.innerHTML).toBe(original);
    clear?.();
    expect(highlights.size).toBe(1);
    expect(highlights.get("composer-fence")?.size).toBe(1);
    clearUnknown?.();
    expect(highlights.size).toBe(0);
  },
);

it("does not paint an abandoned draft after grammars finish loading", async () => {
  const highlights = new Map<string, Set<Range>>();
  vi.stubGlobal("CSS", { highlights });
  vi.stubGlobal("Highlight", Set);
  const draft = document.createElement("div");
  draft.textContent = "```js\nconst flag = true";
  highlightComposer(draft)?.();
  await Promise.resolve();
  expect(highlights.size).toBe(0);
});

it("fades recognised words in place without touching carets or other editors", () => {
  vi.useFakeTimers();
  try {
    const highlights = new Map<string, Set<Range>>();
    vi.stubGlobal("CSS", { highlights });
    vi.stubGlobal("Highlight", Set);
    const editor = document.createElement("div");
    editor.append("Say ", "hello world");
    const { firstChild } = editor;
    const original = editor.innerHTML;
    const cleanup = highlightDictation(editor, 4, 15, 2);
    const ranges = () => Array.from(highlights.get("composer-transcript") ?? [], String);
    expect(ranges()).toEqual(["hello", "world"]);
    vi.advanceTimersByTime(95);
    expect(ranges()).toEqual(["world"]);
    const second = highlightDictation(editor, 4, 15, 1);
    cleanup?.();
    expect(ranges()).toEqual(["world"]);
    second?.();
    expect(highlights.size).toBe(0);
    expect(editor.innerHTML).toBe(original);
    expect(editor.firstChild).toBe(firstChild);
  } finally {
    vi.useRealTimers();
  }
});
