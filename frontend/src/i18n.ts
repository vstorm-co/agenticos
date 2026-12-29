import { getRequestConfig } from "next-intl/server";

import { locales, defaultLocale, type Locale } from "./lib/locales";

import en from "../messages/en.json";

// Imported and re-exported rather than declared here: `next.config.ts` needs the
// same list and cannot import this file, which drags in next-intl and the whole
// English catalog. Fifty modules import these from `@/i18n`, so the name stays.
export { locales, defaultLocale, type Locale };

type Messages = { [key: string]: string | Messages };

/**
 * One locale's catalog, with English underneath it.
 *
 * English is the source language: every string in the product is written there
 * first, and a translation arrives later or not at all. Without a fallback that gap
 * is a hard failure - `next-intl` renders the key itself and reports an error for a
 * message the locale is missing - so shipping a feature in English would break the
 * Polish UI until somebody translated it, which is exactly the wrong incentive.
 *
 * Merged rather than duplicated. A locale's catalog holds the strings that have
 * actually been translated and nothing else, so there is no second copy of nine
 * hundred English sentences to keep in step - and `frontend/scripts/check-i18n.ts`
 * only has to hold one catalog complete.
 */
function withEnglishUnderneath(messages: Messages): Messages {
  const merge = (base: Messages, over: Messages): Messages => {
    const merged: Messages = { ...base };
    for (const [key, value] of Object.entries(over)) {
      const beneath = merged[key];
      if (typeof value === "object" && typeof beneath === "object") {
        merged[key] = merge(beneath, value);
      } else {
        merged[key] = value;
      }
    }
    return merged;
  };
  return merge(en as Messages, messages);
}

export default getRequestConfig(async ({ requestLocale }) => {
  let locale = await requestLocale;

  if (!locale || !locales.includes(locale as Locale)) {
    locale = defaultLocale;
  }

  const messages = (await import(`../messages/${locale}.json`)).default as Messages;
  return { locale, messages: withEnglishUnderneath(messages) };
});

export function getLocaleLabel(locale: Locale): string {
  const labels: Record<Locale, string> = {
    en: "English",
    pl: "Polski",
    de: "Deutsch",
    tr: "Türkçe",
    fr: "Français",
    nl: "Nederlands",
    pt: "Português",
    uk: "Українська",
    // i18n-exempt: invariant native language autonym, as with the other language names.
    vi: "Tiếng Việt",
    // i18n-exempt: invariant native language autonym, as with the other language names.
    "zh-hans": "简体中文",
    // i18n-exempt: invariant native language autonym, as with the other language names.
    "zh-hant": "繁體中文",
    // i18n-exempt: invariant native language autonym, as with the other language names.
    bg: "Български",
    // i18n-exempt: invariant native language autonym, as with the other language names.
    it: "Italiano",
    // i18n-exempt: invariant native language autonym, as with the other language names.
    ro: "Română",
  };
  return labels[locale];
}

export function getLocaleFlag(locale: Locale): string {
  const flags: Record<Locale, string> = {
    en: "🇬🇧",
    pl: "🇵🇱",
    de: "🇩🇪",
    tr: "🇹🇷",
    fr: "🇫🇷",
    nl: "🇳🇱",
    pt: "🇧🇷",
    uk: "🇺🇦",
    vi: "🇻🇳",
    "zh-hans": "🇨🇳",
    // Traditional Chinese is used in several regions, so no one flag stands for it.
    "zh-hant": "",
    bg: "🇧🇬",
    it: "🇮🇹",
    ro: "🇷🇴",
  };
  return flags[locale];
}

/** A locale's flag and native name, with no leading space when it has no flag. */
export function getLocaleChoice(locale: Locale): string {
  const flag = getLocaleFlag(locale);
  return flag ? `${flag} ${getLocaleLabel(locale)}` : getLocaleLabel(locale);
}
