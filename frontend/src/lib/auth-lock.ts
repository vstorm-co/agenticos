/**
 * One refresh at a time across every tab of this browser.
 *
 * The refresh cookie is shared by all tabs, and the backend rotates it on each
 * use: a second tab presenting it a moment after the first presents a token
 * that was just spent. Two paths can spend it - `/api/auth/refresh` after a 401,
 * and `/api/auth/me`, which refreshes on the server once the 15-minute access
 * cookie is gone - and a laptop waking from sleep fires every tab's timer at
 * once. The Web Locks API serializes them: the tab that waits sends its request
 * after the first tab's `Set-Cookie` has landed, so it carries the new cookie.
 *
 * `navigator.locks` exists only in a secure context. A deployment served over
 * plain HTTP uses a queue in this tab only. Ordering across tabs requires a
 * secure context with Web Locks; the local queue cannot observe another tab.
 */

const LOCK_NAME = "agenticos-auth-refresh";
const REFRESHED_AT_KEY = "agenticos:auth-refreshed-at";

// A refresh another tab finished this recently has already rotated the cookies
// this tab is about to send, so this tab's own refresh would only spend them again.
const RECENT_REFRESH_MS = 10_000;

// Keep sign-in checks from holding the lock indefinitely. If the server already
// rotated the refresh token, the next request can recover it within the backend's
// refresh-reuse grace window.
export const MAX_LOCK_HOLD_MS = 20_000;

let localQueue: Promise<void> = Promise.resolve();

interface AuthLockOptions {
  /** Abort the work's request once it has held the lock for `MAX_LOCK_HOLD_MS`. */
  cancelOnTimeout?: boolean;
  /**
   * Give up waiting for the lock when this aborts. It never reaches the work: a
   * request that has gone out may already have changed the session, and
   * abandoning it would drop the cookies and the answer it brings back.
   */
  waitDeadline?: AbortSignal;
}

/** One signal for the queue: aborts with whichever of the two aborts first. */
function queueSignal(
  signal: AbortSignal | undefined,
  waitDeadline: AbortSignal | undefined,
): { queue: AbortSignal | undefined; release: () => void } {
  if (!waitDeadline) return { queue: signal, release: () => {} };
  if (!signal) return { queue: waitDeadline, release: () => {} };
  const controller = new AbortController();
  const fromSignal = () => controller.abort(signal.reason);
  const fromDeadline = () => controller.abort(waitDeadline.reason);
  if (signal.aborted) fromSignal();
  else if (waitDeadline.aborted) fromDeadline();
  signal.addEventListener("abort", fromSignal, { once: true });
  waitDeadline.addEventListener("abort", fromDeadline, { once: true });
  return {
    queue: controller.signal,
    release: () => {
      signal.removeEventListener("abort", fromSignal);
      waitDeadline.removeEventListener("abort", fromDeadline);
    },
  };
}

/**
 * Run under the auth lock. Sign-in checks and refreshes opt into a deadline by
 * passing the callback's signal to their request. A timed-out request must abort
 * before the next holder starts: these responses can also write session cookies.
 */
export function withAuthLock<T>(
  fn: (requestSignal?: AbortSignal) => Promise<T>,
  signal?: AbortSignal,
  { cancelOnTimeout = false, waitDeadline }: AuthLockOptions = {},
): Promise<T> {
  const { queue, release } = queueSignal(signal, waitDeadline);
  if (queue?.aborted) {
    release();
    return Promise.reject(queue.reason);
  }
  let started = false;
  const run = async () => {
    started = true;
    release();
    queue?.throwIfAborted();
    if (!cancelOnTimeout) return fn(signal);

    const controller = new AbortController();
    const abort = () => controller.abort(signal?.reason);
    signal?.addEventListener("abort", abort, { once: true });
    const timer = setTimeout(
      () => controller.abort(new DOMException(undefined, "TimeoutError")),
      MAX_LOCK_HOLD_MS,
    );
    try {
      return await fn(controller.signal);
    } finally {
      clearTimeout(timer);
      signal?.removeEventListener("abort", abort);
    }
  };
  if (typeof navigator !== "undefined" && "locks" in navigator && navigator.locks) {
    const granted = queue
      ? navigator.locks.request(LOCK_NAME, { signal: queue }, run)
      : navigator.locks.request(LOCK_NAME, run);
    // A wait given up before the lock came frees nothing else.
    return granted.finally(release);
  }
  const result = localQueue.then(run);
  localQueue = result.then(
    () => undefined,
    () => undefined,
  );
  if (!queue) return result;
  return new Promise<T>((resolve, reject) => {
    const cleanup = () => {
      signal?.removeEventListener("abort", abort);
      waitDeadline?.removeEventListener("abort", giveUp);
      release();
    };
    const abort = () => {
      cleanup();
      reject(signal?.reason);
    };
    // The deadline only ends the wait: once the work has started it answers.
    const giveUp = () => {
      if (started) return;
      cleanup();
      reject(waitDeadline?.reason);
    };
    signal?.addEventListener("abort", abort, { once: true });
    waitDeadline?.addEventListener("abort", giveUp, { once: true });
    result.then(
      (value) => {
        cleanup();
        resolve(value);
      },
      (error: unknown) => {
        cleanup();
        reject(error);
      },
    );
  });
}

/** Record that this tab just refreshed, for the others to read. */
export function markRefreshed(): void {
  try {
    localStorage.setItem(REFRESHED_AT_KEY, String(Date.now()));
  } catch {
    // Storage blocked: the other tabs refresh for themselves, under the lock.
  }
}

/** Whether some tab refreshed within the last few seconds. */
export function refreshedRecently(): boolean {
  try {
    const at = Number(localStorage.getItem(REFRESHED_AT_KEY));
    // Not ahead of the clock either: a stamp from the future - a clock set back,
    // another tab's clock ahead - reads as recent until time catches up, and
    // every 401 in between would retry the expired cookies instead of refreshing.
    const age = Date.now() - at;
    return Number.isFinite(at) && at > 0 && age >= 0 && age < RECENT_REFRESH_MS;
  } catch {
    return false;
  }
}
