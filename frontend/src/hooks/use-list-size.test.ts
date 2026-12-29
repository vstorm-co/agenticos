import { createElement } from "react";
import { renderHook } from "@testing-library/react";
import { renderToString } from "react-dom/server";
import { afterEach, expect, it, vi } from "vitest";

import { useListSize } from "./use-list-size";

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
});

const size = (count?: number) => renderHook(() => useListSize("app", count)).result.current;

it("loads a list with as many cards as it held last time", () => {
  expect(size()).toBe(6);
  size(3);
  expect(size()).toBe(3);
  size(40);
  expect(size()).toBe(9);
});

it("keeps the last size while the list is unknown or empty", () => {
  size(4);
  size(0);
  size(undefined);
  expect(size()).toBe(4);
});

it("falls back to one screen where the browser refuses storage", () => {
  const refuse = () => {
    throw new Error("blocked");
  };
  vi.spyOn(localStorage, "getItem").mockImplementation(refuse);
  vi.spyOn(localStorage, "setItem").mockImplementation(refuse);
  expect(size(3)).toBe(6);
});

it("is one screen on the server, which cannot know what this browser saw", () => {
  size(3);
  const Rows = () => String(useListSize("app", undefined));
  expect(renderToString(createElement(Rows))).toBe("6");
});
