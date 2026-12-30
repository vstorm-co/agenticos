import { act, render, renderHook, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { DayOpener, useDayOpener } from "./day-opener";

const waiting = vi.hoisted(() => ({ count: 0, isLoading: false }));
vi.mock("@/hooks/use-waiting-inbox", () => ({
  useWaitingInbox: () => ({ ...waiting, inbox: {} }),
}));
vi.mock("./waiting-rows", () => ({ WaitingRows: () => <p>the one thing</p> }));

beforeEach(() => {
  Object.assign(waiting, { count: 0, isLoading: false });
  window.localStorage.clear();
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

it("opens once a day, and only where it is asked to", () => {
  expect(renderHook(() => useDayOpener(false)).result.current.opening).toBe(false);
  const first = renderHook(() => useDayOpener(true));
  expect(first.result.current.opening).toBe(true);
  act(() => first.result.current.close());
  expect(first.result.current.opening).toBe(false);
  expect(renderHook(() => useDayOpener(true)).result.current.opening).toBe(false);
});

it("never opens where the day cannot be remembered", () => {
  vi.spyOn(window.localStorage, "getItem").mockImplementation(() => {
    throw new Error("blocked");
  });
  expect(renderHook(() => useDayOpener(true)).result.current.opening).toBe(false);
});

it("shows the page's own loading until it knows, and nothing when nothing waits", () => {
  waiting.isLoading = true;
  const onClose = vi.fn();
  const props = { fallback: <p>loading</p>, onClose };
  const { rerender } = render(<DayOpener {...props} />);
  expect(screen.getByText("loading")).toBeVisible();
  waiting.isLoading = false;
  rerender(<DayOpener {...props} />);
  expect(onClose).toHaveBeenCalledOnce();
});

it("shows one thing, how many more wait, and moves on by itself once it is settled", () => {
  vi.useFakeTimers();
  waiting.count = 3;
  const onClose = vi.fn();
  const { rerender } = render(<DayOpener fallback={null} onClose={onClose} />);
  expect(screen.getByText("the one thing")).toBeVisible();
  expect(screen.getByRole("link", { name: "2 more in your Inbox" })).toHaveAttribute(
    "href",
    "/inbox",
  );
  screen.getByRole("button", { name: "Go to dashboard" }).click();
  expect(onClose).toHaveBeenCalledOnce();

  waiting.count = 2;
  rerender(<DayOpener fallback={null} onClose={onClose} />);
  expect(screen.queryByText("the one thing")).toBeNull();
  act(() => vi.advanceTimersByTime(1000));
  expect(onClose).toHaveBeenCalledTimes(2);
});
