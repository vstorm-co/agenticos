import { useState } from "react";

/**
 * A look being compared, picked by `?<param>=` in the address and kept for the
 * tab, so a variant survives moving between chats (#3959). Read once, on mount:
 * the choice is the reviewer's, not something the page changes under them.
 */
export function useCompareVariant<V extends string>(
  param: string,
  variants: readonly V[],
  fallback: V,
): V {
  const [variant] = useState<V>(() => {
    if (typeof window === "undefined") return fallback;
    const key = `compare-variant:${param}`;
    const asked = new URLSearchParams(window.location.search).get(param);
    if (asked && (variants as readonly string[]).includes(asked)) {
      window.sessionStorage.setItem(key, asked);
      return asked as V;
    }
    const kept = window.sessionStorage.getItem(key);
    return kept && (variants as readonly string[]).includes(kept) ? (kept as V) : fallback;
  });
  return variant;
}
