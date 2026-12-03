import { act, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { useScrolledTitle } from "./use-scrolled-title";

afterEach(() => {
  document.body.innerHTML = "";
  vi.restoreAllMocks();
});

function page(title: string) {
  const main = document.createElement("main");
  main.id = "main";
  const heading = document.createElement("h1");
  heading.textContent = title;
  main.append(heading);
  document.body.append(main);
  return { main, heading };
}

function watching() {
  const observers: IntersectionObserver[] = [];
  const Real = global.IntersectionObserver;
  vi.spyOn(global, "IntersectionObserver").mockImplementation(function (this: unknown, ...args) {
    const observer = new Real(...args);
    observers.push(observer);
    return observer;
  });
  const scroll = (target: Element, isIntersecting: boolean) => {
    const observer = observers.at(-1)!;
    const callback = (observer as unknown as { callback: IntersectionObserverCallback }).callback;
    act(() => callback([{ target, isIntersecting } as IntersectionObserverEntry], observer));
  };
  return { observers, scroll };
}

it("hands the title to the bar once it scrolls out of view, and takes it back", () => {
  const { heading } = page("Agents");
  const { scroll } = watching();
  const { result } = renderHook(() => useScrolledTitle("/agents", true));
  expect(result.current).toBeNull();

  scroll(heading, false);
  expect(result.current).toBe("Agents");

  scroll(heading, true);
  expect(result.current).toBeNull();
});

it("follows a heading the page replaces as it loads", async () => {
  const { main, heading } = page("Loading");
  const { observers, scroll } = watching();
  const { result } = renderHook(() => useScrolledTitle("/agents/a", true));
  const loaded = document.createElement("h1");
  loaded.textContent = "Support agent";
  await act(async () => {
    heading.replaceWith(loaded);
    await Promise.resolve();
  });
  expect(observers.at(-1)!.observe).toHaveBeenLastCalledWith(loaded);

  scroll(heading, false);
  expect(result.current).toBeNull();
  scroll(loaded, false);
  expect(result.current).toBe("Support agent");
  expect(main.contains(loaded)).toBe(true);
});

it("takes the heading's own short form when it holds more than its words", () => {
  const { heading } = page("Thursday, December 3Good evening, Ada");
  heading.dataset.compactTitle = "Good evening, Ada";
  const { scroll } = watching();
  const { result } = renderHook(() => useScrolledTitle("/dashboard", true));
  scroll(heading, false);
  expect(result.current).toBe("Good evening, Ada");
});

it("watches nothing where the bar is not drawn", () => {
  page("Chat");
  const { observers } = watching();
  const { result } = renderHook(() => useScrolledTitle("/chat", false));
  expect(observers).toHaveLength(0);
  expect(result.current).toBeNull();
});
