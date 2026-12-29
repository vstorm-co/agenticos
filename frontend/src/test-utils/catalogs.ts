import { createTranslator } from "next-intl";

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

/** A translator over a whole catalog, without a type naming each of its keys. */
export function translator(locale: Locale, messages: object) {
  return createTranslator({ locale, messages } as never) as (
    key: string,
    values?: Record<string, string | number>,
  ) => string;
}
