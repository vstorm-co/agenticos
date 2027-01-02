import { act, fireEvent, render, screen } from "@testing-library/react";
import { useRef } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useBackScroll } from "./use-back-scroll";

let height = 2000;

function Page({ path, rows = 1 }: { path: string; rows?: number }) {
  const main = useRef<HTMLElement>(null);
  useBackScroll(main, path);
  return (
    <main ref={main}>
      {Array.from({ length: rows }, (_, row) => (
        <p key={row}>row</p>
      ))}
    </main>
  );
}

function Detached() {
  useBackScroll(useRef<HTMLElement>(null), "/detached");
  return null;
}

/** Scrolls `/list`, opens another page and comes back to it. */
function leaveAndReturn() {
  const view = render(<Page path="/list" />);
  const main = screen.getByRole("main");
  Object.defineProperties(main, {
    scrollHeight: { get: () => height },
    clientHeight: { value: 600 },
  });
  const scrollTo = vi.fn();
  main.scrollTo = scrollTo;
  main.scrollTop = 500;
  fireEvent.scroll(main);
  view.rerender(<Page path="/detail" />);
  return { view, main, scrollTo };
}

const back = () => window.dispatchEvent(new PopStateEvent("popstate"));
const settle = () => act(() => new Promise<void>((resolve) => setTimeout(resolve)));

describe("useBackScroll", () => {
  beforeEach(() => {
    height = 2000;
  });
  afterEach(() => vi.useRealTimers());

  it("returns to the place a page was left at on Back", () => {
    const { view, scrollTo } = leaveAndReturn();
    back();
    view.rerender(<Page path="/list" />);
    expect(scrollTo).toHaveBeenCalledExactlyOnceWith({ top: 500, behavior: "instant" });
  });

  it("opens the same page from its top when it is chosen afresh", () => {
    const { view, scrollTo } = leaveAndReturn();
    view.rerender(<Page path="/list" />);
    expect(scrollTo).not.toHaveBeenCalled();
  });

  it("waits until the list is long enough, keeping the place meanwhile", async () => {
    const { view, main, scrollTo } = leaveAndReturn();
    height = 700;
    back();
    view.rerender(<Page path="/list" />);
    main.scrollTop = 0;
    fireEvent.scroll(main);
    expect(scrollTo).not.toHaveBeenCalled();
    height = 2000;
    view.rerender(<Page path="/list" rows={2} />);
    await settle();
    expect(scrollTo).toHaveBeenCalledExactlyOnceWith({ top: 500, behavior: "instant" });
  });

  it("leaves the page to a reader who has already touched it", async () => {
    const { view, main, scrollTo } = leaveAndReturn();
    height = 700;
    back();
    view.rerender(<Page path="/list" />);
    fireEvent.pointerDown(main);
    height = 2000;
    view.rerender(<Page path="/list" rows={2} />);
    await settle();
    expect(scrollTo).not.toHaveBeenCalled();
  });

  it("leaves a list to the row that was already brought back", async () => {
    const { view, main, scrollTo } = leaveAndReturn();
    main.firstElementChild!.setAttribute("data-resumed", "");
    back();
    view.rerender(<Page path="/list" />);
    await settle();
    expect(scrollTo).not.toHaveBeenCalled();
  });

  it("does nothing without a page to scroll", () => {
    expect(() => render(<Detached />)).not.toThrow();
  });
});
