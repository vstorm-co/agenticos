import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  DEAD_HOLDER_MS,
  MAX_LOCK_HOLD_MS,
  markRefreshed,
  refreshedRecently,
  withAuthLock,
} from "./auth-lock";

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
    const order: string[] = [];
    const hung = withAuthLock(
      (signal) =>
        new Promise<string>((_resolve, reject) => {
          signal?.addEventListener("abort", () => {
            order.push("aborted");
            reject(signal.reason);
          });
        }),
      undefined,
      { cancelOnTimeout: true },
    );
    const rejected = expect(hung).rejects.toMatchObject({ name: "TimeoutError" });
    const waiting = withAuthLock(async () => {
      order.push("next");
      return "next";
    });

    await vi.advanceTimersByTimeAsync(MAX_LOCK_HOLD_MS - 1);
    expect(order).toEqual([]);

    await vi.advanceTimersByTimeAsync(1);
    await rejected;
    await expect(waiting).resolves.toBe("next");
    expect(order).toEqual(["aborted", "next"]);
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
    await expect(
      withAuthLock(async () => "first", undefined, { cancelOnTimeout: true }),
    ).resolves.toBe("first");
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

describe("a holder that died with the lock", () => {
  type Work = () => unknown;
  /** Web Locks as the browser grants them, with `steal`. */
  function stubLocks() {
    let holder: { lose: () => void } | null = null;
    const queue: (() => void)[] = [];
    const next = () => {
      if (!holder) queue.shift()?.();
    };
    const request = vi.fn((_name: string, ...rest: unknown[]) => {
      const callback = rest[rest.length - 1] as Work;
      const steal = rest.length > 1 && (rest[0] as LockOptions).steal;
      return new Promise((resolve, reject) => {
        const grant = () => {
          const mine = { lose: () => reject(new DOMException("stolen", "AbortError")) };
          holder = mine;
          const free = () => {
            if (holder === mine) holder = null;
            next();
          };
          void Promise.resolve(callback()).then(
            (value) => (free(), resolve(value)),
            (error: unknown) => (free(), reject(error as Error)),
          );
        };
        if (steal) {
          holder?.lose();
          grant();
        } else {
          queue.push(grant);
          next();
        }
      });
    });
    vi.stubGlobal("navigator", { locks: { request } });
    return request;
  }

  const takenByFrozenPage = (request: ReturnType<typeof stubLocks>) => {
    localStorage.setItem("agenticos:auth-lock-held-since", String(Date.now()));
    request("agenticos-auth-refresh", () => new Promise(() => {})).catch(() => undefined);
  };

  it("lets the next in the queue run", async () => {
    vi.useFakeTimers();
    takenByFrozenPage(stubLocks());
    const work = vi.fn(async () => "session");
    const waiting = withAuthLock(work, undefined, { cancelOnTimeout: true });

    await vi.advanceTimersByTimeAsync(DEAD_HOLDER_MS - 1);
    expect(work).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1);

    await expect(waiting).resolves.toBe("session");
    expect(vi.getTimerCount()).toBe(0);
  });

  it("looks again when the holder has changed since", async () => {
    vi.useFakeTimers();
    takenByFrozenPage(stubLocks());
    const work = vi.fn(async () => "session");
    const waiting = withAuthLock(work);
    await vi.advanceTimersByTimeAsync(DEAD_HOLDER_MS / 2);
    localStorage.setItem("agenticos:auth-lock-held-since", String(Date.now()));

    await vi.advanceTimersByTimeAsync(DEAD_HOLDER_MS / 2);
    expect(work).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(DEAD_HOLDER_MS);
    await expect(waiting).resolves.toBe("session");
  });

  it("gives the robbed holder its own answer", async () => {
    vi.useFakeTimers();
    const request = stubLocks();
    let answer = (_value: string) => {};
    const holder = withAuthLock(() => new Promise<string>((resolve) => (answer = resolve)));
    await request("agenticos-auth-refresh", { steal: true }, () => undefined);

    answer("signed in");
    await expect(holder).resolves.toBe("signed in");
  });

  it("lets go after the limit even when the request ignores being cancelled", async () => {
    vi.useFakeTimers();
    stubLocks();
    const hung = withAuthLock(() => new Promise<string>(() => {}), undefined, {
      cancelOnTimeout: true,
    });
    const rejected = expect(hung).rejects.toMatchObject({ name: "TimeoutError" });
    const waiting = withAuthLock(async () => "next");

    await vi.advanceTimersByTimeAsync(MAX_LOCK_HOLD_MS);
    await rejected;
    await expect(waiting).resolves.toBe("next");
  });

  it("takes nothing when storage is blocked", async () => {
    vi.useFakeTimers();
    const request = stubLocks();
    const blocked = () => {
      throw new Error("blocked");
    };
    vi.stubGlobal("localStorage", { getItem: blocked, setItem: blocked, removeItem: blocked });
    let release = (_value: string) => {};
    const holder = withAuthLock(() => new Promise<string>((resolve) => (release = resolve)));
    const waiting = withAuthLock(async () => "next");

    await vi.advanceTimersByTimeAsync(DEAD_HOLDER_MS * 2);
    expect(request).toHaveBeenCalledTimes(2);
    release("done");
    await expect(holder).resolves.toBe("done");
    await expect(waiting).resolves.toBe("next");
  });
});

describe("a wait deadline", () => {
  function heldLock() {
    let release = () => {};
    const holder = withAuthLock(
      () =>
        new Promise<void>((resolve) => {
          release = resolve;
        }),
    );
    return { holder, release: () => release() };
  }

  it("gives up a queued wait without running its work", async () => {
    vi.stubGlobal("navigator", {});
    const lock = heldLock();
    const deadline = new AbortController();
    const work = vi.fn(async () => "too late");
    const queued = withAuthLock(work, undefined, { waitDeadline: deadline.signal });
    const reason = new DOMException("Timed out", "TimeoutError");

    deadline.abort(reason);
    await expect(queued).rejects.toBe(reason);
    lock.release();
    await lock.holder;
    expect(work).not.toHaveBeenCalled();
  });

  it("leaves work that has started to answer, and never hands it the deadline", async () => {
    vi.stubGlobal("navigator", {});
    const deadline = new AbortController();
    let answer: (value: string) => void = () => {};
    const work = vi.fn(
      (_signal?: AbortSignal) =>
        new Promise<string>((resolve) => {
          answer = resolve;
        }),
    );
    const running = withAuthLock(work, undefined, { waitDeadline: deadline.signal });
    await vi.waitFor(() => expect(work).toHaveBeenCalled());

    deadline.abort(new DOMException("Timed out", "TimeoutError"));
    answer("cookies set");
    await expect(running).resolves.toBe("cookies set");
    expect(work).toHaveBeenCalledWith(undefined);
  });

  it("refuses at once when the caller or the deadline has already given up", async () => {
    vi.stubGlobal("navigator", {});
    const work = vi.fn(async () => "never");
    const cancelled = new AbortController();
    cancelled.abort(new DOMException("Cancelled", "AbortError"));
    const expired = new AbortController();
    expired.abort(new DOMException("Timed out", "TimeoutError"));

    await expect(
      withAuthLock(work, cancelled.signal, { waitDeadline: new AbortController().signal }),
    ).rejects.toBe(cancelled.signal.reason);
    await expect(
      withAuthLock(work, new AbortController().signal, { waitDeadline: expired.signal }),
    ).rejects.toBe(expired.signal.reason);
    expect(work).not.toHaveBeenCalled();
  });

  it("asks Web Locks to stop waiting when either the caller or the deadline gives up", async () => {
    const request = vi.fn(
      (_name: string, options: { signal: AbortSignal }, fn: () => Promise<string>) =>
        new Promise<string>((resolve, reject) => {
          options.signal.addEventListener("abort", () => reject(options.signal.reason), {
            once: true,
          });
          void Promise.resolve().then(() => {
            if (!options.signal.aborted) void fn().then(resolve, reject);
          });
        }),
    );
    vi.stubGlobal("navigator", { ...navigator, locks: { request } });
    const caller = new AbortController();
    const deadline = new AbortController();
    const reason = new DOMException("Timed out", "TimeoutError");
    const work = vi.fn(async () => "too late");

    const queued = withAuthLock(work, caller.signal, { waitDeadline: deadline.signal });
    deadline.abort(reason);

    await expect(queued).rejects.toBe(reason);
    expect(work).not.toHaveBeenCalled();
    await expect(
      withAuthLock(async () => "done", caller.signal, {
        waitDeadline: new AbortController().signal,
      }),
    ).resolves.toBe("done");
  });
});
