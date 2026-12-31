import type { AbstractIntlMessages } from "next-intl";

import loadLocale, { defaultLocale, type Locale } from "@/i18n";
import { LOCALE_COOKIE_NAME, localePrefixOf, pickedLocale } from "@/lib/locale-routing";

const loaded = new Map<Locale, AbstractIntlMessages>();

/** The language of an address: its prefix, or the last one picked. */
export function localeOf(pathname: string): Locale {
  const picked = document.cookie
    .split("; ")
    .find((cookie) => cookie.startsWith(`${LOCALE_COOKIE_NAME}=`))
    ?.slice(LOCALE_COOKIE_NAME.length + 1);
  return localePrefixOf(pathname) ?? pickedLocale(picked) ?? defaultLocale;
}

export const messagesOf = (locale: Locale) => loaded.get(locale);

/**
 * Before the address changes, never after: for a moment a screen would hold the new
 * address in the old language, and `usePathname` would leave the prefix in the path.
 */
export async function loadMessages(locale: Locale): Promise<void> {
  if (loaded.has(locale)) return;
  const { messages } = await loadLocale({ requestLocale: Promise.resolve(locale), locale });
  loaded.set(locale, messages as AbstractIntlMessages);
}
