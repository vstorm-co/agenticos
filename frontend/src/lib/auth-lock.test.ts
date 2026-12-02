import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { MAX_LOCK_HOLD_MS, markRefreshed, refreshedRecently, withAuthLock } from "./auth-lock";

beforeEach(() => localStorage.clear());

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("withAuthLock", () => {
  it("runs the work under the one named lock every tab shares", async () => {
    const request = vi.fn((_name: string, fn: () => Promise<string>) => fn());
    vi.stubGlobal("navigator", { ...navigator, locks: { request } });

    await expect(withAuthLock(() => Promise.resolve("done"))).resolves.toBe("done");
    expect(request).toHaveBeenCalledWith("agenticos-auth-refresh", expect.any(Function));
  });

  it("runs the work through this tab where the browser has no Web Locks", async () => {
    // Plain HTTP is not a secure context, and `navigator.locks` is absent there.
    vi.stubGlobal("navigator", { userAgent: "test" });

    await expect(withAuthLock(() => Promise.resolve("done"))).resolves.toBe("done");
  });

  it("runs the work outside a browser, where there is no navigator at all", async () => {
    vi.stubGlobal("navigator", undefined);

    await expect(withAuthLock(() => Promise.resolve("done"))).resolves.toBe("done");
  });
});

describe("the recent-refresh marker", () => {
  it("is recent right after a refresh, and not before one", () => {
    expect(refreshedRecently()).toBe(false);

    markRefreshed();

    expect(refreshedRecently()).toBe(true);
  });

  it("goes stale after a few seconds", () => {
    vi.useFakeTimers();
    markRefreshed();

    vi.advanceTimersByTime(10_001);

    expect(refreshedRecently()).toBe(false);
  });

  it("does not count a refresh stamped ahead of the clock", () => {
    // A clock set back, or another tab's clock ahead: read as recent, every 401
    // until time caught up would retry the expired cookies instead of refreshing.
    localStorage.setItem("agenticos:auth-refreshed-at", String(Date.now() + 60_000));

    expect(refreshedRecently()).toBe(false);
  });

  it("ignores a value that is not a time", () => {
    localStorage.setItem("agenticos:auth-refreshed-at", "garbage");

    expect(refreshedRecently()).toBe(false);
  });

  it("does without storage when the browser blocks it", () => {
    const blocked = () => {
      throw new Error("blocked");
    };
    vi.stubGlobal("localStorage", { getItem: blocked, setItem: blocked });

    expect(() => markRefreshed()).not.toThrow();
    expect(refreshedRecently()).toBe(false);
  });
});

it("serializes same-tab cookie work without Web Locks and releases a failed holder", async () => {
  vi.stubGlobal("navigator", {});
  let release = () => {};
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  const order: string[] = [];
  const first = withAuthLock(async () => {
    order.push("first");
    await gate;
    throw new Error("offline");
  }).catch(() => undefined);
  const second = withAuthLock(async () => {
    order.push("second");
  });
  await vi.waitFor(() => expect(order).toEqual(["first"]));
  release();
  await Promise.all([first, second]);
  expect(order).toEqual(["first", "second"]);
});

it("does not acquire a lock or start work after its caller already cancelled", async () => {
  const controller = new AbortController();
  const reason = new DOMException("Sign-in deadline expired", "TimeoutError");
  controller.abort(reason);
  const request = vi.fn();
  const work = vi.fn(async () => "unsafe");
  vi.stubGlobal("navigator", { locks: { request } });
  await expect(withAuthLock(work, controller.signal)).rejects.toBe(reason);
  expect(request).not.toHaveBeenCalled();
  expect(work).not.toHaveBeenCalled();
});

describe("a holder whose request never answers", () => {
  // A minimal Web Locks: one holder at a time, the next waiter granted when the
  // callback's promise settles - which is the part the bug turned on.
  function stubLocks() {
    let tail: Promise<unknown> = Promise.resolve();
    const request = vi.fn((_name: string, ...rest: unknown[]) => {
      const callback = rest[rest.length - 1] as () => Promise<unknown>;
      const granted = tail.then(callback);
      tail = granted.catch(() => undefined);
      return granted;
    });
    vi.stubGlobal("navigator", { locks: { request } });
  }

  it.each([
    ["across tabs", stubLocks],
    ["within a tab without Web Locks", () => vi.stubGlobal("navigator", {})],
  ])("releases the lock %s after the hold limit", async (_where, stub) => {
    vi.useFakeTimers();
    stub();
    const hung = withAuthLock(() => new Promise<string>(() => {}));
    const next = vi.fn(async () => "next");
    const waiting = withAuthLock(next);

    await vi.advanceTimersByTimeAsync(MAX_LOCK_HOLD_MS - 1);
    expect(next).not.toHaveBeenCalled();

    await vi.advanceTimersByTimeAsync(1);
    await expect(waiting).resolves.toBe("next");
    void hung;
  });

  it("still answers its own caller when the answer lands after the release", async () => {
    vi.useFakeTimers();
    stubLocks();
    let answer = (_value: string) => {};
    const slow = withAuthLock(
      () =>
        new Promise<string>((resolve) => {
          answer = resolve;
        }),
    );

    await vi.advanceTimersByTimeAsync(MAX_LOCK_HOLD_MS);
    answer("late");

    await expect(slow).resolves.toBe("late");
  });

  it.each([
    ["across tabs", stubLocks],
    ["within a tab without Web Locks", () => vi.stubGlobal("navigator", {})],
  ])("keeps the lock %s past the limit for a session writer", async (_where, stub) => {
    vi.useFakeTimers();
    stub();
    let answer = (_value: string) => {};
    const writer = withAuthLock(
      () =>
        new Promise<string>((resolve) => {
          answer = resolve;
        }),
      undefined,
      { untilSettled: true },
    );
    const next = vi.fn(async () => "next");
    const waiting = withAuthLock(next);

    await vi.advanceTimersByTimeAsync(MAX_LOCK_HOLD_MS * 3);
    expect(next).not.toHaveBeenCalled();

    answer("signed in");
    await expect(writer).resolves.toBe("signed in");
    await expect(waiting).resolves.toBe("next");
  });

  it("keeps the lock no longer than the work when the work is quick", async () => {
    vi.useFakeTimers();
    stubLocks();
    await expect(withAuthLock(async () => "first")).resolves.toBe("first");
    await expect(withAuthLock(async () => "second")).resolves.toBe("second");
    expect(vi.getTimerCount()).toBe(0);
  });

  it("rejects a caller cancelled while still queued, without running its work", async () => {
    vi.stubGlobal("navigator", {});
    let release = () => {};
    const holder = withAuthLock(
      () =>
        new Promise<void>((resolve) => {
          release = resolve;
        }),
    );
    const controller = new AbortController();
    const work = vi.fn(async () => "unsafe");
    const queued = withAuthLock(work, controller.signal);
    const reason = new DOMException("gone", "AbortError");

    controller.abort(reason);
    await expect(queued).rejects.toBe(reason);
    release();
    await holder;
    expect(work).not.toHaveBeenCalled();
  });
});

it("answers a caller that kept its signal, without Web Locks", async () => {
  vi.stubGlobal("navigator", {});
  const controller = new AbortController();

  await expect(withAuthLock(async () => "done", controller.signal)).resolves.toBe("done");
});
