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

// The longest one holder keeps the lock. The work runs under it as a network
// request with no deadline of its own, and the lock is shared by every tab: a
// request the server never answered held it for good, and every other tab of the
// console waited on "Checking authentication..." until the holding tab was
// closed. Past this the lock moves on and the holder's request goes on without it.
// Not for a request that replaces or clears the session: see `untilSettled`.
export const MAX_LOCK_HOLD_MS = 20_000;

let localQueue: Promise<void> = Promise.resolve();

const HOLD_EXPIRED = Symbol("hold-expired");

type Held<T> = { value: T } | { expired: typeof HOLD_EXPIRED; work: Promise<T> };

export type AuthLockOptions = {
  /**
   * Hold the lock until the work settles, however long that takes. For a request
   * whose response replaces or clears the session cookies - sign-in, sign-out,
   * impersonation: released early, another tab's writer could finish first and
   * this one's late `Set-Cookie` would then overwrite or clear the newer session.
   */
  untilSettled?: boolean;
};

/**
 * Run `fn` holding the cross-tab auth lock, for at most `MAX_LOCK_HOLD_MS`
 * unless `untilSettled` is set.
 *
 * Work that finishes in time answers after the lock is released, as it always
 * did. Work that outlives the limit releases the lock first and answers when it
 * settles. `signal` cancels a caller still waiting for the lock.
 */
export function withAuthLock<T>(
  fn: () => Promise<T>,
  signal?: AbortSignal,
  options: AuthLockOptions = {},
): Promise<T> {
  if (signal?.aborted) return Promise.reject(signal.reason);
  const hold = async (): Promise<Held<T>> => {
    signal?.throwIfAborted();
    const work = fn();
    if (options.untilSettled) return { value: await work };
    let timer: ReturnType<typeof setTimeout> | undefined;
    const limit = new Promise<typeof HOLD_EXPIRED>((expire) => {
      timer = setTimeout(() => expire(HOLD_EXPIRED), MAX_LOCK_HOLD_MS);
    });
    try {
      const first = await Promise.race([work, limit]);
      return first === HOLD_EXPIRED ? { expired: HOLD_EXPIRED, work } : { value: first };
    } finally {
      clearTimeout(timer);
    }
  };
  const unwrap = (held: Held<T>): T | Promise<T> => ("value" in held ? held.value : held.work);
  if (typeof navigator !== "undefined" && "locks" in navigator && navigator.locks) {
    const granted = signal
      ? navigator.locks.request(LOCK_NAME, { signal }, hold)
      : navigator.locks.request(LOCK_NAME, hold);
    return granted.then(unwrap);
  }
  const granted = localQueue.then(hold);
  localQueue = granted.then(
    () => undefined,
    () => undefined,
  );
  const result = granted.then(unwrap);
  if (!signal) return result;
  return new Promise<T>((resolve, reject) => {
    const cleanup = () => signal.removeEventListener("abort", abort);
    const abort = () => {
      cleanup();
      reject(signal.reason);
    };
    signal.addEventListener("abort", abort, { once: true });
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
