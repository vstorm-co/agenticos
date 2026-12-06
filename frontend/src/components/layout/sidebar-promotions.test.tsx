import type { ComponentProps } from "react";
import { renderToString } from "react-dom/server";
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import type { useSidebarPromotions } from "@/hooks/use-sidebar-promotions";
import type { SidebarPromotionsRead } from "@/lib/sidebar-promotions-api";
import { SidebarDesktopOffer, SidebarPromotions } from "./sidebar-promotions";
vi.mock("next/link", () => ({
  default: ({ children, ...props }: ComponentProps<"a">) => <a {...props}>{children}</a>,
}));
vi.mock("@/components/onboarding/onboarding-resume-link", () => ({
  useOnboardingResume: () => ({ href: "/onboarding" }),
}));
const env: ReturnType<typeof useSidebarPromotions> = {
  data: undefined,
  error: null,
  dismissDesktop: vi.fn(),
  dismissOnboarding: vi.fn(),
  dismissingDesktop: false,
  dismissingOnboarding: false,
  onboardingError: false,
};
const response = (): SidebarPromotionsRead => ({
  user_id: "11111111-1111-4111-8111-111111111111",
  organization_id: null,
  server_time: "2026-11-29T10:00:00Z",
  refresh_at: null,
  items: [{ kind: "onboarding", scope: "deployment", snooze_days: 1 }, { kind: "desktop" }],
});
const both = () => (
  <>
    <SidebarPromotions promotions={env} />
    <SidebarDesktopOffer promotions={env} />
  </>
);
beforeEach(() => {
  env.data = response();
  vi.mocked(env.dismissDesktop).mockClear();
  vi.mocked(env.dismissOnboarding).mockClear();
});
it("renders nothing while the one server decision is unresolved", () => {
  env.data = undefined;
  const view = render(both());
  expect(view.container).toBeEmptyDOMElement();
  env.data = response();
  view.rerender(both());
  expect(screen.getByRole("link", { name: "Set up the deployment" })).toBeVisible();
  expect(screen.getByRole("button", { name: "Get the desktop app" })).toBeVisible();
});
it("counts the steps the server reports, and draws no count it did not", () => {
  env.data = {
    ...response(),
    items: [
      { kind: "onboarding", scope: "personal", snooze_days: 1, steps_done: 2, steps_total: 5 },
    ],
  };
  const view = render(both());
  expect(screen.getByRole("link", { name: "Finish setup, 2 of 5" })).toHaveTextContent("2 of 5");
  expect(screen.queryByRole("button", { name: "Get the desktop app" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Remind me tomorrow" }));
  expect(env.dismissOnboarding).toHaveBeenCalledOnce();

  env.data = { ...response(), items: [{ kind: "onboarding", scope: "personal", snooze_days: 1 }] };
  view.rerender(both());
  expect(screen.getByRole("link", { name: "Finish setup" })).not.toHaveTextContent(/of/);
});
it("keeps the desktop offer to its footer icon, snoozed through the server", () => {
  env.data = { ...response(), items: [{ kind: "desktop" }] };
  render(both());
  expect(screen.queryByRole("article")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Get the desktop app" }));
  fireEvent.click(screen.getByRole("button", { name: "Remind me in 14 days" }));
  expect(env.dismissDesktop).toHaveBeenCalledOnce();
});
it("does not resurrect a server-dismissed card or invent a fallback", () => {
  env.data = { ...response(), items: [] };
  const view = render(both());
  expect(view.container).toBeEmptyDOMElement();
});
it("keeps only the server-provided onboarding shortcut on the collapsed rail", () => {
  const navigate = vi.fn();
  render(<SidebarPromotions promotions={env} collapsed onNavigate={navigate} />);
  fireEvent.click(screen.getByRole("link"));
  expect(navigate).toHaveBeenCalledOnce();
  expect(screen.queryByRole("button")).toBeNull();
});
it("adds no hydration copy of an unresolved decision", () => {
  env.data = undefined;
  expect(renderToString(both())).toBe("");
});
