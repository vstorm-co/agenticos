import { act, renderHook } from "@testing-library/react";
import { beforeEach, expect, it } from "vitest";

import { useAuthStore } from "@/stores/auth-store";
import { useOrgStore } from "@/stores/org-store";
import { quickRank, useQuickAccess } from "./use-quick-access";

beforeEach(() => {
  useAuthStore.setState({ user: { id: "u1" } as never });
  useOrgStore.setState({ activeOrgId: "o1" });
});

it("pins, unpins and remembers visits per person and organization", () => {
  const { result } = renderHook(() => useQuickAccess());
  act(() => result.current.pin("agent:a"));
  act(() => result.current.visit("app:b"));
  act(() => result.current.visit("agent:c"));
  act(() => result.current.visit("app:b"));
  expect(result.current.pinned).toEqual(["agent:a"]);
  expect(result.current.recent).toEqual(["app:b", "agent:c"]);
  act(() => useOrgStore.setState({ activeOrgId: "o2" }));
  expect(result.current.pinned).toEqual([]);
  act(() => useOrgStore.setState({ activeOrgId: "o1" }));
  act(() => result.current.pin("agent:a"));
  expect(result.current.pinned).toEqual([]);
});

it("keeps nothing for a viewer it cannot name", () => {
  useOrgStore.setState({ activeOrgId: null });
  const { result } = renderHook(() => useQuickAccess());
  act(() => result.current.pin("agent:z"));
  expect(result.current.scope).toBeNull();
  expect(result.current.pinned).toEqual([]);
});

it("ranks pins first, then what was opened last, then the rest", () => {
  const choices = { pinned: ["agent:a" as const], recent: ["app:b" as const] };
  expect(quickRank("agent:a", choices)).toBe(0);
  expect(quickRank("app:b", choices)).toBe(1);
  expect(quickRank("table:c", choices)).toBe(Number.MAX_SAFE_INTEGER);
});
