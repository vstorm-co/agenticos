import { render } from "@testing-library/react";
import type { ComponentProps, ReactNode } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import type { Locale } from "@/lib/locales";

import LocaleLayout from "./layout";

const request = vi.hoisted(() => ({ locale: "en" }));

// Keep the real locale context. In production the RSC provider supplies the
// request locale; jsdom resolves its client export, which needs that prop.
vi.mock("next-intl", async (importOriginal) => {
  const actual = await importOriginal<typeof import("next-intl")>();
  const Provider = actual.NextIntlClientProvider;
  return {
    ...actual,
    NextIntlClientProvider: (props: ComponentProps<typeof Provider>) => (
      <Provider {...props} locale={props.locale ?? request.locale} />
    ),
  };
});
vi.mock("next-intl/server", async (importOriginal) => ({
  ...(await importOriginal<typeof import("next-intl/server")>()),
  getMessages: async () => ({}),
  getTranslations: async () => (key: string) => key,
}));
vi.mock("../providers", () => ({
  Providers: ({ children }: { children: ReactNode }) => children,
}));
vi.mock("@/components/desktop/desktop-access-bridge", () => ({ DesktopAccessBridge: () => null }));
vi.mock("@/components/layout/account-notices", () => ({ AccountNotices: () => null }));
vi.mock("@/components/auth/step-up-dialog", () => ({ StepUpDialog: () => null }));
vi.mock("@/components/legal/cookie-banner", () => ({ CookieBanner: () => null }));

async function page(locale: Locale) {
  request.locale = locale;
  return LocaleLayout({
    params: Promise.resolve({ locale }),
    children: <p>guest content</p>,
  });
}

beforeEach(() => {
  document.documentElement.lang = "en";
  window.history.replaceState(null, "", "/chat?id=conversation#message");
  document.cookie = "document-language-test=kept";
  localStorage.setItem("document-language-test", "kept");
});

afterEach(() => {
  document.documentElement.lang = "en";
  document.cookie = "document-language-test=; Max-Age=0";
  localStorage.removeItem("document-language-test");
  window.history.replaceState(null, "", "/");
});

it("keeps the document language with the rendered locale in both navigation directions", async () => {
  const view = render(await page("en"));
  const url = window.location.href;
  const cookie = document.cookie;
  const storage = localStorage.getItem("document-language-test");

  for (const locale of ["vi", "pl", "vi", "en"] as const) {
    view.rerender(await page(locale));
    expect(document.documentElement.lang).toBe(locale);
    expect(window.location.href).toBe(url);
    expect(document.cookie).toBe(cookie);
    expect(localStorage.getItem("document-language-test")).toBe(storage);
  }
});

it.each(["vi", "pl", "en"] as const)(
  "sets %s when a guest locale layout mounts again under the retained document",
  async (locale) => {
    const previous = render(await page("pl"));
    previous.unmount();

    render(await page(locale));

    expect(document.documentElement.lang).toBe(locale);
  },
);
