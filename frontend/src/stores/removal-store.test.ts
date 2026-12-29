import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { isPageLeaving } from "@/lib/page-leaving";

import { REMOVAL_UNDO_MS, useRemovalStore } from "./removal-store";

const store = () => useRemovalStore.getState();

beforeEach(() => {
  vi.useFakeTimers();
});
afterEach(() => {
  store().reset();
  vi.useRealTimers();
});

it("sends a delete once nobody took it back, and forgets it after the list has caught up", async () => {
  const send = vi.fn().mockResolvedValue(undefined);
  store().remove("a", send);
  store().remove("a", send);
  expect(store().phases).toEqual({ a: "held" });
  await vi.advanceTimersByTimeAsync(REMOVAL_UNDO_MS - 1);
  expect(send).not.toHaveBeenCalled();
  await vi.advanceTimersByTimeAsync(1);
  expect(send).toHaveBeenCalledOnce();
  expect(store().phases).toEqual({ a: "sent" });
  // Too late: it is with the server.
  store().undo("a");
  expect(store().phases).toEqual({ a: "sent" });
  await vi.advanceTimersByTimeAsync(3000);
  expect(store().phases).toEqual({});
});

it("sends nothing that was taken back", async () => {
  const send = vi.fn();
  store().remove("a", send);
  store().undo("a");
  await vi.advanceTimersByTimeAsync(REMOVAL_UNDO_MS);
  expect(send).not.toHaveBeenCalled();
  expect(store().phases).toEqual({});
});

it.each([
  ["throws", () => Promise.reject(new Error("no"))],
  ["answers that nothing was deleted", () => Promise.resolve(false)],
])("brings the row back when the delete %s", async (_name, send) => {
  store().remove("a", send);
  await vi.advanceTimersByTimeAsync(REMOVAL_UNDO_MS);
  expect(store().phases).toEqual({});
});

it("sends what is held as the page goes away, in requests that outlive it", () => {
  const send = vi.fn(async () => {
    expect(isPageLeaving()).toBe(true);
  });
  store().remove("a", send);
  window.dispatchEvent(new Event("pagehide"));
  expect(send).toHaveBeenCalledOnce();
  window.dispatchEvent(new Event("pageshow"));
  expect(isPageLeaving()).toBe(false);
});

it("drops what is held for a tenant that was left", async () => {
  const send = vi.fn();
  store().remove("a", send);
  store().reset();
  await vi.advanceTimersByTimeAsync(REMOVAL_UNDO_MS);
  expect(send).not.toHaveBeenCalled();
});
