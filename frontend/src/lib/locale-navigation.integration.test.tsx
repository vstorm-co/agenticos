import { act, renderHook } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import type { ReactNode } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { LOCALE_COOKIE_MAX_AGE, LOCALE_COOKIE_NAME } from "./locale-routing";
import { useRouter } from "./locale-navigation";

const next = vi.hoisted(() => ({
  push: vi.fn(),
  replace: vi.fn(),
  prefetch: vi.fn(),
  back: vi.fn(),
  forward: vi.fn(),
  refresh: vi.fn(),
}));

// Keep the installed next-intl navigation and locale context real. Only Next's
// application router is replaced, so forced-prefix behavior remains observable.
vi.mock("next-intl", async (importOriginal) => importOriginal());
vi.mock("next/navigation", async (importOriginal) => ({
  ...(await importOriginal<typeof import("next/navigation")>()),
  useRouter: () => next,
  usePathname: () => "/pl/chat",
}));

function Wrapper({ children }: { children: ReactNode }) {
  return (
    <NextIntlClientProvider locale="pl" timeZone="UTC" messages={{}}>
      {children}
    </NextIntlClientProvider>
  );
}

beforeEach(() => {
  vi.resetAllMocks();
  window.history.replaceState(null, "", "/pl/chat");
  document.cookie = `${LOCALE_COOKIE_NAME}=pl; path=/`;
  document.cookie = "locale-router-sentinel=kept; path=/";
});

afterEach(() => {
  vi.restoreAllMocks();
  document.cookie = `${LOCALE_COOKIE_NAME}=; path=/; max-age=0`;
  document.cookie = "locale-router-sentinel=; path=/; max-age=0";
  window.history.replaceState(null, "", "/");
});

it.each(["push", "replace"] as const)(
  "%s switches to canonical English with its fragment and cookie already synchronized",
  (method) => {
    const cookieWrites = vi.spyOn(document, "cookie", "set");
    next[method].mockImplementation(() => {
      expect(document.cookie).toContain(`${LOCALE_COOKIE_NAME}=en`);
      expect(document.cookie).toContain("locale-router-sentinel=kept");
    });
    const { result } = renderHook(useRouter, { wrapper: Wrapper });

    act(() =>
      result.current[method]("/sandboxes?qa_locale_probe=owned-regression#language-proof", {
        locale: "en",
        scroll: false,
        transitionTypes: ["language"],
      }),
    );

    expect(next[method]).toHaveBeenCalledWith(
      "/sandboxes?qa_locale_probe=owned-regression#language-proof",
      { scroll: false, transitionTypes: ["language"] },
    );
    const write = cookieWrites.mock.calls.at(-1)?.[0];
    expect(write).toContain(`${LOCALE_COOKIE_NAME}=en;`);
    expect(write).toContain(`max-age=${LOCALE_COOKIE_MAX_AGE}`);
    expect(write).toMatch(/;\s*path=\/(?:;|$)/i);
    expect(write).toMatch(/;\s*samesite=lax(?:;|$)/i);
  },
);

it("keeps non-default locale navigation and its preference cookie together", () => {
  const { result } = renderHook(useRouter, { wrapper: Wrapper });

  act(() => result.current.push("/chat?id=conversation#message", { locale: "vi", scroll: false }));

  expect(next.push).toHaveBeenCalledWith("/vi/chat?id=conversation#message", { scroll: false });
  expect(document.cookie).toContain(`${LOCALE_COOKIE_NAME}=vi`);
});

it("keeps ordinary object navigation and the other router methods unchanged", () => {
  const { result } = renderHook(useRouter, { wrapper: Wrapper });

  act(() => result.current.push({ pathname: "/projects", query: { team: "one" } }));

  expect(next.push).toHaveBeenCalledWith("/pl/projects?team=one");
  expect(document.cookie).toContain(`${LOCALE_COOKIE_NAME}=pl`);
  expect(result.current.back).toBe(next.back);
  expect(result.current.forward).toBe(next.forward);
  expect(result.current.refresh).toBe(next.refresh);
  act(() => result.current.prefetch("/chat", { locale: "en" }));
  expect(next.prefetch).toHaveBeenCalledWith("/en/chat");
});
