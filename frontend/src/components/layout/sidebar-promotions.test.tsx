import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { DropdownMenu, DropdownMenuContent } from "@/components/ui/dropdown-menu";
import type { SidebarPromotion } from "@/lib/sidebar-promotions-api";
import { DesktopOfferMenuItem } from "./sidebar-promotions";

const env = vi.hoisted(() => ({ items: [] as SidebarPromotion[], dismiss: vi.fn() }));
vi.mock("@/hooks/use-sidebar-promotions", () => ({
  useSidebarPromotions: () => ({ data: { items: env.items }, dismissDesktop: env.dismiss }),
}));
const open = () =>
  render(
    <DropdownMenu open>
      <DropdownMenuContent>
        <DesktopOfferMenuItem />
      </DropdownMenuContent>
    </DropdownMenu>,
  );
beforeEach(() => {
  env.items = [];
  env.dismiss.mockClear();
});

it("offers nothing until the server offers the desktop app", () => {
  // Unfinished setup is the Inbox's to offer.
  env.items = [{ kind: "onboarding", scope: "deployment", snooze_days: 1 }];
  open();
  expect(screen.queryByRole("menuitem")).toBeNull();
});

it("links the release and rests the offer once it is followed", () => {
  env.items = [{ kind: "desktop" }];
  open();
  const item = screen.getByRole("menuitem", { name: "Get the desktop app" });
  expect(item).toHaveAttribute("href", expect.stringContaining("/releases/latest"));
  fireEvent.click(item);
  expect(env.dismiss).toHaveBeenCalledOnce();
});
