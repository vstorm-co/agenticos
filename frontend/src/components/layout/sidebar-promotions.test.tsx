import { renderToString } from "react-dom/server";
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import type { useSidebarPromotions } from "@/hooks/use-sidebar-promotions";
import type { SidebarPromotionsRead } from "@/lib/sidebar-promotions-api";
import { SidebarDesktopOffer } from "./sidebar-promotions";

const env: ReturnType<typeof useSidebarPromotions> = {
  data: undefined,
  error: null,
  dismissDesktop: vi.fn(),
  dismissingDesktop: false,
};
const response = (items: SidebarPromotionsRead["items"]): SidebarPromotionsRead => ({
  user_id: "11111111-1111-4111-8111-111111111111",
  organization_id: null,
  server_time: "2026-11-29T10:00:00Z",
  refresh_at: null,
  items,
});
beforeEach(() => {
  env.data = undefined;
  vi.mocked(env.dismissDesktop).mockClear();
});
it("renders nothing until the server offers the desktop app", () => {
  expect(renderToString(<SidebarDesktopOffer promotions={env} />)).toBe("");
  // Unfinished setup is the Inbox's to offer.
  env.data = response([{ kind: "onboarding", scope: "deployment", snooze_days: 1 }]);
  expect(render(<SidebarDesktopOffer promotions={env} />).container).toBeEmptyDOMElement();
});
it("keeps the desktop offer to its footer icon, snoozed through the server", () => {
  env.data = response([{ kind: "desktop" }]);
  render(<SidebarDesktopOffer promotions={env} />);
  fireEvent.click(screen.getByRole("button", { name: "Get the desktop app" }));
  fireEvent.click(screen.getByRole("button", { name: "Remind me in 14 days" }));
  expect(env.dismissDesktop).toHaveBeenCalledOnce();
});
