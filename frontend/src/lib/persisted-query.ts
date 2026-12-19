/**
 * A query's last answer, kept in this browser so a surface opened after a
 * reload is drawn at once and read again behind it.
 *
 * For reference reads that are slow to produce and the same between visits -
 * the provider list, a provider's model listing - not for anything a member
 * acts on as current: the stored answer is shown as stale data, never instead of
 * the read. `staleTime` still decides when the read happens; the stored time is
 * when the answer was fetched, so an old one is read again on first use.
 *
 * Storage can be full, disabled or absent (a private window, the server render):
 * then this is a plain query.
 */
const PREFIX = "agenticos:query:";

interface Stored<T> {
  at: number;
  data: T;
}

function read<T>(storageKey: string, maxAgeMs: number): Stored<T> | undefined {
  if (typeof window === "undefined") return undefined;
  try {
    const raw = window.localStorage.getItem(storageKey);
    if (raw === null) return undefined;
    const stored = JSON.parse(raw) as Stored<T>;
    if (typeof stored.at !== "number" || Date.now() - stored.at > maxAgeMs) {
      window.localStorage.removeItem(storageKey);
      return undefined;
    }
    return stored;
  } catch {
    return undefined;
  }
}

/** Keeps `data` as `key`'s answer, for a query that reads with a function of its own. */
export function keepPersisted<T>(key: readonly unknown[], data: T): void {
  write(PREFIX + JSON.stringify(key), data);
}

function write<T>(storageKey: string, data: T): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(storageKey, JSON.stringify({ at: Date.now(), data }));
  } catch {
    // Quota or a disabled store: the answer is still served from memory.
  }
}

/**
 * The query options that keep `fetch`'s answer under `key`: spread them into
 * `useQuery`/`queryOptions` beside the query's own key and `staleTime`.
 * `maxAgeMs` is how old a stored answer may be and still be shown.
 */
export function persistedQuery<T>(
  key: readonly unknown[],
  fetch: () => Promise<T>,
  maxAgeMs: number,
) {
  const storageKey = PREFIX + JSON.stringify(key);
  return {
    queryFn: async (): Promise<T> => {
      const data = await fetch();
      write(storageKey, data);
      return data;
    },
    initialData: (): T | undefined => read<T>(storageKey, maxAgeMs)?.data,
    initialDataUpdatedAt: (): number | undefined => read<T>(storageKey, maxAgeMs)?.at,
  };
}

/**
 * Forgets every kept answer whose query key `matches`, so a reset query is read
 * again rather than handed back what it held (a deleted credential's listing).
 */
export function forgetPersisted(matches: (key: unknown[]) => boolean): void {
  if (typeof window === "undefined") return;
  try {
    const storage = window.localStorage;
    const kept = Array.from({ length: storage.length }, (_, index) => storage.key(index)).filter(
      (name): name is string => name?.startsWith(PREFIX) ?? false,
    );
    for (const name of kept) {
      const key: unknown = JSON.parse(name.slice(PREFIX.length));
      if (Array.isArray(key) && matches(key)) storage.removeItem(name);
    }
  } catch {
    // A store that cannot be read holds nothing to forget.
  }
}
