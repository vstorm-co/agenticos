"use client";

import { useEffect, useSyncExternalStore } from "react";

import { getResolvedTheme, useThemeStore } from "@/stores/theme-store";

const noSubscription = () => () => {};

/**
 * The reader's light or dark mode on the 404 page.
 *
 * The root `not-found` renders outside `[locale]/layout.tsx`, so the console's
 * `ThemeProvider` never runs there and the page was always light - a white
 * flash for somebody working in the dark. This applies only the saved mode,
 * from the same store, once the store has hydrated; nothing else of the
 * provider is needed for one static page.
 */
export function NotFoundTheme() {
  const hydrated = useSyncExternalStore(
    noSubscription,
    () => true,
    () => false,
  );
  const theme = useThemeStore((state) => state.theme);
  useEffect(() => {
    if (!hydrated) return;
    const resolved = getResolvedTheme(theme);
    const root = document.documentElement;
    root.classList.remove("light", "dark");
    root.classList.add(resolved);
    root.style.colorScheme = resolved;
  }, [hydrated, theme]);
  return null;
}
