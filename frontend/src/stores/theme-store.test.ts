import { afterEach, expect, it } from "vitest";
import { THEME_STORAGE_KEY } from "@/lib/appearance";
import { useThemeStore } from "./theme-store";

afterEach(async () => {
  localStorage.clear();
  delete window.__AGENTICOS_SHELL__;
  await useThemeStore.persist.rehydrate();
});

it("defaults to system theme and glass in desktop, including old settings without a look", async () => {
  window.__AGENTICOS_SHELL__ = {
    platform: "macos",
    version: "test",
    window: "main",
    vibrancy: true,
  };
  for (const stored of [null, JSON.stringify({ state: { theme: "system" } })]) {
    if (stored === null) localStorage.removeItem(THEME_STORAGE_KEY);
    else localStorage.setItem(THEME_STORAGE_KEY, stored);
    await useThemeStore.persist.rehydrate();
    expect(useThemeStore.getState()).toMatchObject({ theme: "system", look: "glass" });
  }
});

it("preserves an explicit user choice in desktop", async () => {
  window.__AGENTICOS_SHELL__ = {
    platform: "macos",
    version: "test",
    window: "main",
    vibrancy: true,
  };
  localStorage.setItem(
    THEME_STORAGE_KEY,
    JSON.stringify({ state: { theme: "dark", look: "standard" } }),
  );
  await useThemeStore.persist.rehydrate();
  expect(useThemeStore.getState()).toMatchObject({ theme: "dark", look: "standard" });
});

it("keeps the reply font on this device without editing the account", async () => {
  const { editRevision, setChatFont } = useThemeStore.getState();
  setChatFont("serif");
  useThemeStore.setState({ theme: "dark", palette: "deep" });
  await useThemeStore.persist.rehydrate();
  expect(useThemeStore.getState()).toMatchObject({
    chatFont: "serif",
    palette: "deep",
    theme: "dark",
    editRevision,
  });
});

it.each([undefined, "unknown", false])(
  "uses the default when the saved font is %s",
  async (chatFont) => {
    useThemeStore.getState().setChatFont("mono");
    localStorage.setItem(
      THEME_STORAGE_KEY,
      JSON.stringify({ state: { chatFont, shade: "classic" } }),
    );
    await useThemeStore.persist.rehydrate();
    expect(useThemeStore.getState()).toMatchObject({ chatFont: "sans", palette: "classic" });
  },
);

it("keeps a local palette across reloads without requesting an account update", async () => {
  const revision = useThemeStore.getState().editRevision;
  useThemeStore.getState().setPalette("contrast");
  expect(useThemeStore.getState().editRevision).toBe(revision);
  const saved = localStorage.getItem(THEME_STORAGE_KEY);
  useThemeStore.getState().setPalette("classic");
  localStorage.setItem(THEME_STORAGE_KEY, saved ?? "");
  await useThemeStore.persist.rehydrate();
  expect(useThemeStore.getState().palette).toBe("contrast");
});

it.each([undefined, "default", "soft", "deep", "contrast", "clay", false])(
  "resets the trial shade %s to Soft only once",
  async (palette) => {
    localStorage.setItem(
      THEME_STORAGE_KEY,
      JSON.stringify({ state: { theme: "light", look: "paper", palette }, version: 0 }),
    );
    await useThemeStore.persist.rehydrate();
    expect(useThemeStore.getState()).toMatchObject({
      palette: "soft",
      theme: "light",
      look: "paper",
    });
    useThemeStore.getState().setPalette("deep");
    await useThemeStore.persist.rehydrate();
    expect(useThemeStore.getState()).toMatchObject({
      palette: "deep",
      theme: "light",
      look: "paper",
    });
  },
);

it("uses Soft for invalid saved shades", async () => {
  localStorage.setItem(THEME_STORAGE_KEY, JSON.stringify({ state: { shade: "bad" } }));
  await useThemeStore.persist.rehydrate();
  expect(useThemeStore.getState().palette).toBe("soft");
});

it.each(["deep", "soft", "contrast", "classic"] as const)(
  "keeps an explicit %s selection",
  async (palette) => {
    useThemeStore.getState().setPalette(palette);
    await useThemeStore.persist.rehydrate();
    expect(useThemeStore.getState().palette).toBe(palette);
  },
);

it("keeps browser defaults and rejects invalid saved values", async () => {
  localStorage.setItem(
    THEME_STORAGE_KEY,
    JSON.stringify({ state: { theme: "invalid", look: false } }),
  );
  await useThemeStore.persist.rehydrate();
  expect(useThemeStore.getState()).toMatchObject({ theme: "system", look: "standard" });
});
