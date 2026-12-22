import { render } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { PhoneRoutePrefetch } from "./phone-route-prefetch";

const router = vi.hoisted(() => ({ prefetch: vi.fn() }));
vi.mock("@/hooks/use-console-router", () => ({ useConsoleRouter: () => router }));
vi.mock("@/components/onboarding/onboarding-resume-link", () => ({
  useOnboardingResume: () => ({ href: "/onboarding?start-step=member.language" }),
}));

const idle = window.requestIdleCallback;
afterEach(() => {
  window.requestIdleCallback = idle;
  vi.useRealTimers();
  vi.unstubAllGlobals();
  router.prefetch.mockClear();
});

it("warms Inbox and the actual setup destination after initial rendering", () => {
  vi.useFakeTimers();
  Reflect.set(window, "requestIdleCallback", undefined);
  const view = render(<PhoneRoutePrefetch />);
  expect(router.prefetch).not.toHaveBeenCalled();
  vi.advanceTimersByTime(1200);
  expect(router.prefetch.mock.calls).toEqual([
    ["/inbox"],
    ["/onboarding?start-step=member.language"],
  ]);
  view.unmount();
});

it("cancels the scheduled prefetch on leaving the phone layout", () => {
  window.requestIdleCallback = () => 42;
  const cancel = vi.fn();
  vi.stubGlobal("cancelIdleCallback", cancel);
  render(<PhoneRoutePrefetch />).unmount();
  expect(cancel).toHaveBeenCalledWith(42);
});
