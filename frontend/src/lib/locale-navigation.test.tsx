import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useRouter } from "./locale-navigation";
import { NAVIGATION_START } from "./navigation-progress";

const next = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => next }));

const locale = vi.hoisted(() => ({
  path: vi.fn(),
  router: { push: vi.fn(), replace: vi.fn(), back: vi.fn() },
}));
vi.mock("next-intl/navigation", () => ({
  createNavigation: () => ({
    getPathname: locale.path,
    usePathname: () => "/chat",
    useRouter: () => locale.router,
  }),
}));
beforeEach(() => vi.clearAllMocks());
afterEach(() => vi.restoreAllMocks());

it("announces a language change using its resolved URL without altering locale router arguments", () => {
  window.history.replaceState({}, "", "/chat");
  locale.path.mockReturnValue("/pl/chat");
  const events = vi.spyOn(window, "dispatchEvent");
  const { result } = renderHook(useRouter);
  act(() => result.current.replace("/chat", { locale: "pl", scroll: false }));
  expect(locale.path).toHaveBeenCalledWith({ href: "/chat", locale: "pl" });
  expect(locale.router.replace).toHaveBeenCalledWith("/chat", { locale: "pl", scroll: false });
  expect(events.mock.calls[0]?.[0].type).toBe(NAVIGATION_START);
});

it("preserves the current route locale, object hrefs and default English navigation", () => {
  window.history.replaceState({}, "", "/pl/chat");
  locale.path.mockReturnValue("/pl/projects?team=one");
  const { result, rerender } = renderHook(useRouter);
  const href = { pathname: "/projects", query: { team: "one" } };
  act(() => result.current.push(href));
  expect(locale.path).toHaveBeenLastCalledWith({ href, locale: "pl" });
  expect(locale.router.push).toHaveBeenCalledWith(href);
  expect(result.current.back).toBe(locale.router.back);
  const first = result.current;
  rerender();
  expect(result.current).toBe(first);
  window.history.replaceState({}, "", "/chat");
  locale.path.mockReturnValue("/projects");
  act(() => result.current.push("/projects"));
  expect(locale.path).toHaveBeenLastCalledWith({ href: "/projects", locale: "en" });
});

it("does not start progress for replacing the same localized page", () => {
  window.history.replaceState({}, "", "/pl/chat");
  locale.path.mockReturnValue("/pl/chat");
  const events = vi.spyOn(window, "dispatchEvent");
  const { result } = renderHook(useRouter);
  act(() => result.current.replace("/chat"));
  expect(locale.path).toHaveBeenLastCalledWith({ href: "/chat", locale: "pl" });
  expect(events).not.toHaveBeenCalled();
  window.history.replaceState({}, "", "/chat");
  locale.path.mockReturnValue("/projects");
  act(() => result.current.replace("/projects"));
  expect(locale.path).toHaveBeenLastCalledWith({ href: "/projects", locale: "en" });
  expect(events.mock.calls[0]?.[0].type).toBe(NAVIGATION_START);
});

it.each([
  "javascript:alert(1)",
  "//evil.example/path",
  "/\\evil.example/path",
  "/\t/evil.example/path",
])(
  "delegates unsafe canonical targets to next-intl without a new raw-router bypass: %s",
  (href) => {
    locale.path.mockReturnValue(href);
    const { result } = renderHook(useRouter);

    act(() => result.current.push(href, { locale: "en", scroll: false }));

    expect(next.push).not.toHaveBeenCalled();
    expect(locale.router.push).toHaveBeenCalledWith(href, { locale: "en", scroll: false });
  },
);
