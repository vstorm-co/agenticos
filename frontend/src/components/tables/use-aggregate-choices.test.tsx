import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useAggregateChoices } from "./use-aggregate-choices";

const KEY = "agenticos:table-aggregates:t1:v1";

beforeEach(() => localStorage.clear());
afterEach(() => vi.restoreAllMocks());

describe("useAggregateChoices", () => {
  it("remembers a choice per table and view, and forgets it on None", () => {
    const { result, rerender } = renderHook(({ view }) => useAggregateChoices("t1", view), {
      initialProps: { view: "v1" },
    });
    expect(result.current.choices).toEqual({});

    act(() => result.current.choose("c1", "sum"));
    act(() => result.current.choose("c2", "count"));
    expect(result.current.choices).toEqual({ c1: "sum", c2: "count" });
    expect(JSON.parse(localStorage.getItem(KEY) ?? "")).toEqual({ c1: "sum", c2: "count" });

    rerender({ view: "v2" });
    expect(result.current.choices).toEqual({});
    rerender({ view: "v1" });
    expect(result.current.choices).toEqual({ c1: "sum", c2: "count" });

    act(() => result.current.choose("c1", null));
    expect(result.current.choices).toEqual({ c2: "count" });
  });

  it("reads only the kinds it knows from what is stored", () => {
    localStorage.setItem(KEY, JSON.stringify({ c1: "max", c2: "median", c3: 4 }));
    const { result } = renderHook(() => useAggregateChoices("t1", "v1"));
    expect(result.current.choices).toEqual({ c1: "max" });
  });

  it.each([["[]"], ["null"], ["{"]])("starts empty from a stored %s", (stored) => {
    localStorage.setItem(KEY, stored);
    const { result } = renderHook(() => useAggregateChoices("t1", "v1"));
    expect(result.current.choices).toEqual({});
  });

  it("keeps a choice for the page's life when storage refuses it", () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("quota", "QuotaExceededError");
    });
    const { result } = renderHook(() => useAggregateChoices("t1", "v1"));
    act(() => result.current.choose("c1", "average"));
    expect(result.current.choices).toEqual({ c1: "average" });
  });
});
