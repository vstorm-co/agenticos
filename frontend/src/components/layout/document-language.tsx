"use client";

import { useEffect } from "react";
import { useLocale } from "next-intl";

/** Keep the retained root document in sync when a locale layout changes. */
export function DocumentLanguage() {
  const locale = useLocale();

  useEffect(() => {
    document.documentElement.lang = locale;
  }, [locale]);

  return null;
}
