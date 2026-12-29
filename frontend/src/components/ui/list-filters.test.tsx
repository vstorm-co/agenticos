import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { describe, expect, it, vi } from "vitest";

import messages from "../../../messages/en.json";
import { PHONE_QUERY } from "@/hooks/use-phone-layout";
import { ListFilters } from "./list-filters";

function mount(active: number) {
  return render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <ListFilters active={active}>
        <select aria-label="Status" />
      </ListFilters>
    </NextIntlClientProvider>,
  );
}

describe("ListFilters", () => {
  it("keeps the filters behind one named icon until somebody opens them", () => {
    mount(0);
    const button = screen.getByRole("button", { name: "Filters" });
    expect(screen.queryByLabelText("Status")).toBeNull();
    expect(button).toHaveAttribute("aria-expanded", "false");

    fireEvent.click(button);

    expect(
      within(screen.getByRole("dialog", { name: "Filters" })).getByLabelText("Status"),
    ).toBeVisible();
    expect(button).toHaveAttribute("aria-expanded", "true");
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
    fireEvent.keyDown(screen.getByRole("textbox", { name: "Run" }), { key: "Escape" });
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("counts the filters that are set, and shows none when none are", () => {
    const { unmount } = mount(0);
    expect(screen.getByRole("button", { name: "Filters" })).toBeInTheDocument();
    unmount();

    mount(3);
    expect(screen.getByRole("button", { name: "Filters 3" })).toBeInTheDocument();
  });

  it("opens the same filters in a sheet on a phone", async () => {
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
            <ListFilters active={2}>
              <button>Projects</button>
              <select aria-label="Status" />
            </ListFilters>
          </div>
        </NextIntlClientProvider>,
      );
      const trigger = screen.getByRole("button", { name: "Filters 2" });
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
