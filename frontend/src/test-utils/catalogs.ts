import type { Locale } from "@/lib/locales";

import type en from "../../messages/en.json";

/**
 * One locale's catalog, typed as the English one.
 *
 * A static import gives every catalog a literal type of its own, and a test that lists
 * them together makes TypeScript compare each pair of those types, thousands of keys
 * deep. Fourteen catalogs took `next build` past Node's default heap.
 */
export async function loadCatalog(locale: Locale): Promise<typeof en> {
  return (await import(`../../messages/${locale}.json`)).default;
}
