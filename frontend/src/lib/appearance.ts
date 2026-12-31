/**
 * The console's style - its look - as a value both halves of the app can read.
 *
 * Server-safe for the same reason `motion-preference.ts` is: the root layout's
 * no-flash script is built from these constants, and a server component that
 * imported them from the `"use client"` theme store would receive client
 * references instead of strings.
 *
 * A look is a set of colour tokens (`globals.css`, `[data-look=…]`), orthogonal
 * to light and dark: every look has both. Glass is the one that also asks
 * something of the window - in the desktop app a translucent material behind
 * it, in a browser its own approximation over a soft backdrop.
 */

import { locales } from "./locales";

/** Used before first paint and after hydration when no shade is saved. */
export const DEFAULT_PALETTE = "soft";
export const PALETTES = [DEFAULT_PALETTE, "deep", "contrast", "classic"] as const;
export type Palette = (typeof PALETTES)[number];
export const PALETTE_ATTRIBUTE = "data-palette";

export function isPalette(value: unknown): value is Palette {
  return PALETTES.some((option) => option === value);
}

export const DEFAULT_CHAT_FONT = "sans";
export const CHAT_FONTS = [DEFAULT_CHAT_FONT, "serif", "mono"] as const;
export type ChatFont = (typeof CHAT_FONTS)[number];
export const CHAT_FONT_FAMILY: Record<ChatFont, string> = {
  sans: "var(--font-body)",
  serif: "var(--font-reading)",
  mono: "var(--font-mono)",
};

export function isChatFont(value: unknown): value is ChatFont {
  return CHAT_FONTS.some((font) => font === value);
}

export const LOOKS = ["standard", "glass", "graphite", "midnight", "paper"] as const;
export type Look = (typeof LOOKS)[number];

export function isLook(value: unknown): value is Look {
  return typeof value === "string" && (LOOKS as readonly string[]).includes(value);
}

const DESKTOP_PLATFORMS = ["macos", "windows", "linux"] as const;

/** Desktop starts with native glass; browser and phone keep their existing look. */
export function defaultLook(platform: unknown): Look {
  return DESKTOP_PLATFORMS.some((known) => known === platform) ? "glass" : "standard";
}

/** The `localStorage` key the theme store persists the theme and the look under. */
export const THEME_STORAGE_KEY = "theme-storage";

/** The attribute on `<html>` every look's tokens key off. */
export const LOOK_ATTRIBUTE = "data-look";

/** Set to the platform (`macos`, …) when the page is inside the desktop app. */
export const SHELL_ATTRIBUTE = "data-shell";

/** Which of the app's windows the page is drawn in: `main`, `blobby` or `quick-ask`. */
export const SHELL_WINDOW_ATTRIBUTE = "data-shell-window";

/** Present when the window draws a real material behind a glass console. */
export const VIBRANCY_ATTRIBUTE = "data-vibrancy";
export const DESKTOP_SETUP_ATTRIBUTE = "data-desktop-setup";
const DESKTOP_SETUP_PATH = new RegExp(`^/(?:(?:${locales.join("|")})/)?desktop/readiness/?$`);
export function isDesktopSetupPath(path: string | null): boolean {
  return DESKTOP_SETUP_PATH.test(path ?? "");
}

/**
 * Sets the theme, the look and the shell's attributes on `<html>` before the first paint.
 *
 * They decide the first frame. A dark console under a light system flashes white
 * until React has loaded, and the phone app shows that on every start. A glass console paints its background
 * transparent over the window's material, and a page inside the shell leaves
 * room for the traffic lights and is dragged by its own header; set a frame
 * late, the window flashes opaque or the sidebar jumps sideways. It reads the
 * theme store's persisted shape (`{"state":{"look":…}}`), the shell's
 * announcement (`window.__AGENTICOS_SHELL__`) and the Android app's measured
 * status bar (`window.AgenticOSInsets`), and `appearance.test.ts` runs it
 * against the same cases the store and `parseShellInfo` answer. Unreadable storage
 * keeps the platform default until the user chooses another look.
 */
export const APPEARANCE_BOOTSTRAP_SCRIPT =
  "(function(){var d=document.documentElement,h=window.__AGENTICOS_SHELL__;" +
  `var p=${JSON.stringify(DEFAULT_PALETTE)},l=${JSON.stringify(DESKTOP_PLATFORMS)}.indexOf(h&&h.platform)>=0?"glass":"standard";try{` +
  `var s=JSON.parse(localStorage.getItem(${JSON.stringify(THEME_STORAGE_KEY)})||"{}").state;` +
  `if(s&&${JSON.stringify(LOOKS)}.indexOf(s.look)>=0)l=s.look;` +
  `if(s&&${JSON.stringify(PALETTES)}.indexOf(s.shade)>=0)p=s.shade;` +
  // A chosen theme that differs from the system's. "system" is left to the
  // stylesheet, which answers `prefers-color-scheme` without a class.
  'if(s&&(s.theme==="light"||s.theme==="dark")){d.classList.add(s.theme);d.style.colorScheme=s.theme}' +
  `}catch(e){}if(p!=="classic")d.setAttribute(${JSON.stringify(PALETTE_ATTRIBUTE)},p);` +
  `if(l!=="standard")d.setAttribute(${JSON.stringify(LOOK_ATTRIBUTE)},l);` +
  'if(h&&typeof h.platform==="string"){' +
  `if(h.window==="main"&&${DESKTOP_SETUP_PATH}.test(window.location.pathname))d.setAttribute(${JSON.stringify(DESKTOP_SETUP_ATTRIBUTE)},"");` +
  `d.setAttribute(${JSON.stringify(SHELL_ATTRIBUTE)},h.platform);` +
  `d.setAttribute(${JSON.stringify(SHELL_WINDOW_ATTRIBUTE)},String(h.window));` +
  `if(h.vibrancy===true)d.setAttribute(${JSON.stringify(VIBRANCY_ATTRIBUTE)},"")` +
  // The Android app's status bar and gesture bar, measured by the app: its
  // WebView reports no safe area, and both differ between phones.
  ";try{var i=window.AgenticOSInsets,t=i&&Number(i.top()),b=i&&Number(i.bottom());" +
  'if(t>0)d.style.setProperty("--shell-inset-top",t+"px");' +
  'if(b>0)d.style.setProperty("--shell-inset-bottom",b+"px")}catch(e){}' +
  "}})()";
