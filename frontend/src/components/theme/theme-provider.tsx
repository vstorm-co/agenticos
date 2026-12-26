"use client";

import { useEffect, useLayoutEffect, useSyncExternalStore } from "react";

import { usePathname } from "next/navigation";
import {
  CHAT_FONT_FAMILY,
  DESKTOP_SETUP_ATTRIBUTE,
  isDesktopSetupPath,
  LOOK_ATTRIBUTE,
  PALETTE_ATTRIBUTE,
  THEME_STORAGE_KEY,
  type Look,
} from "@/lib/appearance";
import { setAppearance } from "@/lib/desktop/commands";
import { isDesktopShell, readShellInfo, reportShellFailure } from "@/lib/desktop/shell";
import { setInterfaceStyle } from "@/lib/mobile/chrome";
import { prefersReducedMotion } from "@/lib/motion";
import {
  CHAT_READING_STORAGE_KEY,
  TEXT_SCALE,
  useChatReadingStore,
} from "@/stores/chat-reading-store";
import { useThemeStore, getResolvedTheme } from "@/stores/theme-store";

interface ThemeProviderProps {
  children: React.ReactNode;
}

function applyTheme(resolved: "light" | "dark") {
  const root = document.documentElement;
  root.classList.add("theme-switching");
  try {
    root.classList.remove("light", "dark");
    root.classList.add(resolved);
    root.style.colorScheme = resolved;
    // Commit the new palette while descendant transitions are suppressed.
    // Restore interaction motion synchronously, without a timer racing another toggle.
    void root.offsetHeight;
  } finally {
    root.classList.remove("theme-switching");
  }
}

/**
 * Apply the theme inside a view transition, so the change sweeps across the
 * screen from the bottom-left corner instead of flipping every pixel at once -
 * the clip-path animation lives on `::view-transition-new(root)` in
 * `globals.css`.
 *
 * Four cases go without the sweep, each for its own reason: the first paint
 * (there is no previous theme on the root to sweep away from - animating it
 * would wipe the page against itself on every load), a browser without the
 * View Transitions API, a reader who asked for reduced motion - at the operating
 * system or in their Motion preference - and a tab that is not on screen - the
 * system turning dark at dusk, or another tab changing the theme, while this one
 * is in the background. There the browser skips the transition and rejects its
 * `ready`, which surfaced as an unhandled error.
 */
function applyThemeAnimated(resolved: "light" | "dark") {
  const root = document.documentElement;
  if (root.classList.contains(resolved)) return;

  const firstPaint = !root.classList.contains("light") && !root.classList.contains("dark");
  const hidden = document.visibilityState !== "visible";
  if (
    firstPaint ||
    prefersReducedMotion() ||
    hidden ||
    document.startViewTransition === undefined
  ) {
    applyTheme(resolved);
    return;
  }
  const transition = document.startViewTransition(() => applyTheme(resolved));
  // A tab hidden mid-transition is skipped too. The theme is applied either way -
  // a skipped transition still runs its update - so only the sweep is lost.
  transition.ready.catch(() => undefined);
}

/** The standard look is the absence of the attribute, as the bootstrap script leaves it. */
function applyLook(look: Look) {
  const root = document.documentElement;
  if (look === "standard") root.removeAttribute(LOOK_ATTRIBUTE);
  else root.setAttribute(LOOK_ATTRIBUTE, look);
}

const noSubscription = () => () => {};

export function ThemeProvider({ children }: ThemeProviderProps) {
  // Zustand exposes its server snapshot during hydration. Keep the bootstrap
  // appearance until the client snapshot includes the saved/platform defaults.
  const hydrated = useSyncExternalStore(
    noSubscription,
    () => true,
    () => false,
  );
  const { theme, look, palette, chatFont } = useThemeStore();
  const textSize = useChatReadingStore((state) => state.textSize);
  const setupPage = isDesktopSetupPath(usePathname());
  useLayoutEffect(() => {
    const shell = readShellInfo();
    document.documentElement.toggleAttribute(
      DESKTOP_SETUP_ATTRIBUTE,
      isDesktopShell(shell) && shell.window === "main" && setupPage,
    );
  }, [setupPage]);

  useEffect(() => {
    if (hydrated) applyLook(look);
  }, [look, hydrated]);

  useLayoutEffect(() => {
    if (!hydrated) return;
    const root = document.documentElement;
    if (palette === "classic") root.removeAttribute(PALETTE_ATTRIBUTE);
    else root.setAttribute(PALETTE_ATTRIBUTE, palette);
  }, [palette, hydrated]);

  // On phones the steps sheet is portalled outside the chat layout.
  useLayoutEffect(() => {
    if (hydrated)
      document.documentElement.style.setProperty("--chat-answer-font", CHAT_FONT_FAMILY[chatFont]);
  }, [chatFont, hydrated]);

  useLayoutEffect(() => {
    if (hydrated)
      document.documentElement.style.setProperty("--chat-text-scale", TEXT_SCALE[textSize]);
  }, [textSize, hydrated]);

  // The desktop app's console window draws its material and its title bar in
  // the chosen mode, and builds itself that way on the next launch - so the
  // console window tells it. Blobby and quick ask follow; they do not lead.
  useEffect(() => {
    if (!hydrated) return;
    const shell = readShellInfo();
    if (!isDesktopShell(shell) || shell.window !== "main") return;
    setAppearance({ look, mode: theme }).catch((error: unknown) =>
      reportShellFailure("could not dress the window in the chosen appearance", error),
    );
  }, [look, theme, setupPage, hydrated]);

  // The iPhone app draws its status bar, keyboard and sheets in the window's
  // style, which follows the phone unless told otherwise: a dark console on a
  // light phone had dark text on a dark status bar.
  useEffect(() => {
    if (!hydrated || readShellInfo()?.platform !== "ios") return;
    setInterfaceStyle(theme).catch((error: unknown) =>
      reportShellFailure("could not dress the phone's chrome in the chosen theme", error),
    );
  }, [theme, hydrated]);

  // Every window of the desktop app is a page of this origin with one
  // `localStorage`, and a choice made in the console has to reach blobby and
  // quick ask without a reload. The same holds for two browser tabs.
  useEffect(() => {
    const onStorage = (event: StorageEvent) => {
      if (event.key === THEME_STORAGE_KEY) void useThemeStore.persist.rehydrate();
      if (event.key === CHAT_READING_STORAGE_KEY) void useChatReadingStore.persist.rehydrate();
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, []);

  useEffect(() => {
    if (hydrated) applyThemeAnimated(getResolvedTheme(theme));
  }, [theme, hydrated]);

  useEffect(() => {
    if (!hydrated || theme !== "system") return;

    const mediaQuery = window.matchMedia("(prefers-color-scheme: dark)");
    const handleChange = () => {
      applyThemeAnimated(mediaQuery.matches ? "dark" : "light");
    };

    mediaQuery.addEventListener("change", handleChange);
    return () => mediaQuery.removeEventListener("change", handleChange);
  }, [theme, hydrated]);

  return <>{children}</>;
}
