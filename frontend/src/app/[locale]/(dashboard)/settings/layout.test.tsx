import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { scrollWithin } from "@/lib/scroll-within";
import SettingsLayout from "./layout";

vi.mock("@/lib/scroll-within", () => ({ scrollWithin: vi.fn() }));
vi.mock("@/lib/motion", () => ({ glideOrJump: () => "smooth" }));

let pathname = "/settings/account";
vi.mock("next/navigation", () => ({ usePathname: () => pathname }));
vi.mock("@/components/dashboard/page-header", () => ({
  PageHeader: ({ title }: { title: string }) => <h1>{title}</h1>,
}));
vi.mock("@/components/dashboard/page-tabs", () => ({ PageTabs: () => <nav /> }));

it("returns to the settings heading when the section changes, keeping a stable section title", () => {
  const scroll = vi.mocked(scrollWithin);
  const previous = HTMLElement.prototype.scrollIntoView;

  try {
    const { rerender } = render(
      <SettingsLayout>
        <p>Account panel</p>
      </SettingsLayout>,
    );
    expect(screen.getByRole("heading", { name: "Personal settings" })).toBeVisible();
    expect(scroll).not.toHaveBeenCalled();
    scroll.mockClear();
    pathname = "/settings/memory";
    rerender(
      <SettingsLayout>
        <p>Memory panel</p>
      </SettingsLayout>,
    );
    expect(screen.getByRole("heading", { name: "Personal settings" })).toBeVisible();
    expect(scroll).toHaveBeenCalledExactlyOnceWith(expect.any(HTMLElement), "start", "smooth");
  } finally {
    HTMLElement.prototype.scrollIntoView = previous;
    pathname = "/settings/account";
  }
});
