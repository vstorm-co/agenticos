import { describe, expect, it, vi } from "vitest";

import { getLocaleChoice, getLocaleFlag, locales } from "@/i18n";

vi.mock("next-intl/server", () => ({ getRequestConfig: (config: unknown) => config }));

describe("locale flags", () => {
  it("shows no flag for Traditional Chinese, which several regions write", () => {
    expect(getLocaleFlag("zh-hant")).toBe("");
    expect(getLocaleChoice("zh-hant")).toBe("繁體中文");
  });

  it("keeps a flag in front of every other language's name", () => {
    for (const locale of locales.filter((item) => item !== "zh-hant")) {
      expect(getLocaleFlag(locale)).not.toBe("");
      expect(getLocaleChoice(locale).startsWith(`${getLocaleFlag(locale)} `)).toBe(true);
    }
    expect(getLocaleChoice("zh-hans")).toBe("🇨🇳 简体中文");
  });
});
