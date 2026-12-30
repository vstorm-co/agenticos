import { act, render } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { FrameChanges, newWords } from "./frame-changes";

function page() {
  const contentWindow = { postMessage: vi.fn() };
  const frame = { current: { contentWindow } as unknown as HTMLIFrameElement };
  const say = (text: string) => {
    let at = 0;
    const boxes = text.split(" ").map((word, index) => {
      const box = [at, at + word.length, index * 50, 10, 40, 12];
      at += word.length + 1;
      return box;
    });
    const event = new MessageEvent("message", { data: { type: "agenticos:layout", text, boxes } });
    Object.defineProperty(event, "source", { value: contentWindow });
    act(() => void window.dispatchEvent(event));
  };
  return { frame, say, contentWindow };
}

it("lights up the words the next version brought, where they stand", () => {
  const { frame, say, contentWindow } = page();
  const shown = (version: number, flash = true) => (
    <FrameChanges key={version} frame={frame} artifactId="a" version={version} flash={flash} />
  );
  const { container, rerender } = render(shown(1));
  window.dispatchEvent(new MessageEvent("message", { data: "somebody else" }));
  const garbled = new MessageEvent("message", { data: { type: "agenticos:layout" } });
  Object.defineProperty(garbled, "source", { value: contentWindow });
  act(() => void window.dispatchEvent(garbled));
  say("Net 4608 today");
  expect(container.querySelectorAll("[data-app-changed]")).toHaveLength(0);
  rerender(shown(2));
  say("Net 4800 today");
  const [mark, ...rest] = container.querySelectorAll<HTMLElement>("[data-app-changed]");
  expect(rest).toHaveLength(0);
  expect(mark?.style.left).toBe("50px");
  // An answer read later compares nothing out loud.
  rerender(shown(3, false));
  say("Net 5000 today");
  expect(container.querySelectorAll("[data-app-changed]")).toHaveLength(0);
  expect(contentWindow.postMessage).toHaveBeenLastCalledWith(
    { type: "agenticos:measure", enabled: false },
    "*",
  );
});

it("waits for a page there is, and leaves a rewritten one alone", () => {
  render(<FrameChanges frame={{ current: null }} artifactId="b" version={1} flash />);
  const words = (from: number) =>
    Array.from({ length: 40 }, (_, i) => (i % 2 ? "and" : `w${from + i}`)).join(" ");
  expect(newWords(words(0), words(100))).toEqual([]);
  expect(newWords("a ".repeat(3000), "b")).toEqual([]);
});
