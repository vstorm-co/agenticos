import type { ComponentProps } from "react";
import { renderToString } from "react-dom/server";
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import type { SidebarPromotionsRead } from "@/lib/sidebar-promotions-api";
import { SidebarPromotions } from "./sidebar-promotions";
vi.mock("next/link", () => ({
  default: ({ children, ...props }: ComponentProps<"a">) => <a {...props}>{children}</a>,
}));
const env = vi.hoisted(() => ({
  data: undefined as SidebarPromotionsRead | undefined,
  dismissDesktop: vi.fn(),
  dismissOnboarding: vi.fn(),
  dismissingDesktop: false,
  dismissingOnboarding: false,
  onboardingError: false,
}));
vi.mock("@/hooks/use-sidebar-promotions", () => ({ useSidebarPromotions: () => env }));
vi.mock("@/components/onboarding/onboarding-resume-link", () => ({
  useOnboardingResume: () => ({ href: "/onboarding" }),
}));
const response = (): SidebarPromotionsRead => ({
  user_id: "11111111-1111-4111-8111-111111111111",
  organization_id: null,
  server_time: "2026-11-29T10:00:00Z",
  refresh_at: null,
  items: [{ kind: "onboarding", scope: "deployment", snooze_days: 1 }, { kind: "desktop" }],
});
beforeEach(() => {
  env.data = response();
  env.dismissDesktop.mockClear();
  env.dismissOnboarding.mockClear();
});
it("renders no early desktop while the one server decision is unresolved", () => {
  env.data = undefined;
  const view = render(<SidebarPromotions />);
  expect(screen.queryByRole("link")).toBeNull();
  expect(screen.queryByRole("button")).toBeNull();
  expect(screen.queryByText("1 of 2")).toBeNull();
  expect(view.container).toBeEmptyDOMElement();
  env.data = response();
  view.rerender(<SidebarPromotions />);
  expect(screen.getByRole("link", { name: "Set up the deployment" })).toBeVisible();
  expect(screen.getByText("1 of 2")).toBeVisible();
  expect(screen.getByRole("button", { name: "Next card" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "Remind me in 14 days" })).toBeNull();
});
it("uses exactly the server's order and changes it only through manual navigation", () => {
  const value = response();
  env.data = { ...value, items: [...value.items].reverse() };
  render(<SidebarPromotions />);
  expect(screen.getByRole("link", { name: "Get the desktop app" })).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Next card" }));
  expect(screen.getByRole("link", { name: "Set up the deployment" })).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Previous card" }));
  fireEvent.click(screen.getByRole("button", { name: "Remind me in 14 days" }));
  expect(env.dismissDesktop).toHaveBeenCalledOnce();
});
it("does not resurrect a server-dismissed card or invent a fallback", () => {
  env.data = { ...response(), items: [] };
  const view = render(<SidebarPromotions />);
  expect(screen.queryByRole("link")).toBeNull();
  env.data = { ...response(), items: [{ kind: "desktop" }] };
  view.rerender(<SidebarPromotions />);
  expect(screen.getByRole("link", { name: "Get the desktop app" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "Next card" })).toBeNull();
});
it("keeps only the server-provided onboarding shortcut on the collapsed rail", () => {
  const navigate = vi.fn();
  render(<SidebarPromotions collapsed onNavigate={navigate} />);
  fireEvent.click(screen.getByRole("link"));
  expect(navigate).toHaveBeenCalledOnce();
  expect(screen.queryByRole("button")).toBeNull();
});
it("adds no hydration copy of an unresolved decision", () => {
  env.data = undefined;
  expect(renderToString(<SidebarPromotions />)).toBe("");
});
