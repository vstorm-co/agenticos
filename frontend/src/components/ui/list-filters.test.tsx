import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { describe, expect, it, vi } from "vitest";

import messages from "../../../messages/en.json";
import { PHONE_QUERY } from "@/hooks/use-phone-layout";
import { ListFilters } from "./list-filters";

function mount(active: number, compact = false) {
  return render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <ListFilters active={active} compact={compact}>
        <select aria-label="Status" />
      </ListFilters>
    </NextIntlClientProvider>,
  );
}

describe("ListFilters", () => {
  it("keeps the compact catalog button named and linked to its fields", () => {
    mount(1, true);
    const button = screen.getByRole("button", { name: "Filters 1" });
    const id = button.getAttribute("aria-controls");
    expect(id).toBeTruthy();
    expect(document.getElementById(id!)).toContainElement(
      screen.getByRole("combobox", { hidden: true }),
    );
  });

  it("keeps the filters folded on every screen until its button opens them", () => {
    mount(0);
    const button = screen.getByRole("button", { name: /Filters/ });
    const holder = screen.getByLabelText("Status").parentElement!;
    expect(holder).toHaveAttribute("hidden");
    expect(button).toHaveAttribute("aria-expanded", "false");

    fireEvent.click(button);

    expect(holder).not.toHaveAttribute("hidden");
    expect(button).toHaveAttribute("aria-expanded", "true");
  });

  it("opens its fields on a line of their own when asked to", () => {
    render(
      <NextIntlClientProvider locale="en" messages={messages}>
        <ListFilters active={0} below>
          <select aria-label="Status" />
        </ListFilters>
      </NextIntlClientProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: /Filters/ }));

    const holder = screen.getByLabelText("Status").parentElement!;
    expect(holder).toHaveClass("basis-full");
    expect(holder).not.toHaveClass("contents");
  });

  it("reveals a refused field when controlled by its parent", () => {
    const onOpenChange = vi.fn();
    const view = (open: boolean) => (
      <NextIntlClientProvider locale="en" messages={messages}>
        <ListFilters active={1} open={open} onOpenChange={onOpenChange}>
          <input aria-label="Run" />
        </ListFilters>
      </NextIntlClientProvider>
    );
    const { rerender } = render(view(false));
    expect(screen.queryByRole("textbox", { name: "Run" })).not.toBeInTheDocument();
    rerender(view(true));
    expect(screen.getByRole("textbox", { name: "Run" })).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Filters 1" }));
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("counts the filters that are set, and shows none when none are", () => {
    const { unmount } = mount(0);
    expect(screen.getByRole("button", { name: "Filters" })).toBeInTheDocument();
    unmount();

    mount(3);
    expect(screen.getByRole("button", { name: "Filters 3" })).toBeInTheDocument();
  });

  it("collects desktop filters and their count in the phone sheet", async () => {
    const matchMedia = window.matchMedia.bind(window);
    vi.stubGlobal("matchMedia", (query: string) => ({
      ...matchMedia(query),
      matches: query === PHONE_QUERY,
    }));
    try {
      const user = userEvent.setup();
      const { unmount } = render(
        <NextIntlClientProvider locale="en" messages={messages}>
          <div data-phone-search>
            <input aria-label="Search" data-search-input />
            <ListFilters
              active={1}
              compact
              mobilePopover
              phoneTour="projects"
              desktopInline={{ active: 1, controls: <button>Projects</button> }}
            >
              <select aria-label="Status" />
            </ListFilters>
          </div>
        </NextIntlClientProvider>,
      );
      const trigger = screen.getByRole("button", { name: "Filters 2" });
      expect(trigger).toHaveAttribute("data-tour", "projects");
      expect(screen.queryByRole("button", { name: "Projects" })).not.toBeInTheDocument();
      trigger.focus();
      await user.keyboard("{Enter}");
      const panel = await screen.findByRole("dialog", { name: "Filters" });
      expect(within(panel).getByRole("button", { name: "Projects" })).toBeVisible();
      expect(within(panel).getByRole("combobox", { name: "Status" })).toBeVisible();
      await user.click(within(panel).getByRole("button", { name: messages.common.done }));
      await waitFor(() => expect(trigger).toHaveFocus());
      expect(panel).not.toBeInTheDocument();

      const input = screen.getByRole("textbox", { name: "Search" });
      await user.click(input);
      await user.pointer({ target: trigger, keys: "[MouseLeft>]" });
      expect(input).toHaveFocus();
      await user.pointer("[/MouseLeft]");
      expect(await screen.findByRole("dialog", { name: "Filters" })).toBeVisible();
      unmount();
    } finally {
      vi.unstubAllGlobals();
    }
  });
});
