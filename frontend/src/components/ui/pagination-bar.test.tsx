import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { describe, expect, it, vi } from "vitest";

import { PHONE_QUERY } from "@/hooks/use-phone-layout";
import messages from "../../../messages/en.json";
import { PaginationBar } from "./pagination-bar";

function renderBar(props: Partial<Parameters<typeof PaginationBar>[0]> = {}) {
  return render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <PaginationBar page={0} pageSize={50} total={120} onPage={() => {}} {...props} />
    </NextIntlClientProvider>,
  );
}

describe("PaginationBar", () => {
  it("renders nothing over an empty list", () => {
    const { container } = renderBar({ total: 0 });

    expect(container).toBeEmptyDOMElement();
  });

  it("renders nothing over one page, where there is nowhere to go", () => {
    const { container } = renderBar({ page: 0, pageSize: 50, total: 3 });

    expect(container).toBeEmptyDOMElement();
  });

  it("still shows the way back from a page past the last", () => {
    renderBar({ page: 2, pageSize: 50, total: 3 });

    expect(screen.getByRole("button", { name: messages.ui.previousPage })).toBeEnabled();
  });

  it("says which slice of the whole it is showing", () => {
    renderBar({ page: 1, pageSize: 50, total: 120 });

    expect(screen.getByText("51–100 of 120")).toBeInTheDocument();
    expect(screen.getByText("2 / 3")).toBeInTheDocument();
  });

  it("asks for the next page and refuses to walk off either end", async () => {
    const user = userEvent.setup();
    const onPage = vi.fn();
    renderBar({ page: 0, onPage });

    expect(screen.getByRole("button", { name: messages.ui.previousPage })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: messages.ui.nextPage }));

    expect(onPage).toHaveBeenCalledWith(1);
  });

  it("holds both buttons while a page is loading", () => {
    renderBar({ page: 1, isLoading: true });

    expect(screen.getByRole("button", { name: messages.ui.previousPage })).toBeDisabled();
    expect(screen.getByRole("button", { name: messages.ui.nextPage })).toBeDisabled();
  });

  it("disables next on the last page", () => {
    renderBar({ page: 2, pageSize: 50, total: 120 });

    expect(screen.getByRole("button", { name: messages.ui.nextPage })).toBeDisabled();
  });
});

it("offers only valid nearby page numbers on phones and keeps the current page announced", async () => {
  const media = window.matchMedia.bind(window);
  vi.stubGlobal("matchMedia", (query: string) => ({
    ...media(query),
    matches: query === PHONE_QUERY,
  }));
  try {
    const onPage = vi.fn();
    const user = userEvent.setup();
    const view = renderBar({ page: 9, total: 500, onPage });
    expect(screen.getByRole("button", { name: "Page 10" })).toHaveAttribute("aria-current", "page");
    expect(screen.queryByRole("button", { name: "Page 11" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Page 10" }));
    await user.click(screen.getByRole("button", { name: "Page 8" }));
    expect(onPage.mock.calls).toEqual([[7]]);
    view.unmount();
    renderBar({ page: 0, total: 60, isLoading: true });
    expect(screen.getByRole("button", { name: "Page 2" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Page 3" })).not.toBeInTheDocument();
  } finally {
    vi.unstubAllGlobals();
  }
});

it("starts the next page from its first row on a phone, where the pager ends the list", async () => {
  const media = window.matchMedia.bind(window);
  vi.stubGlobal("matchMedia", (query: string) => ({
    ...media(query),
    matches: query === PHONE_QUERY,
  }));
  try {
    const bar = (
      <NextIntlClientProvider locale="en" messages={messages}>
        <PaginationBar page={0} pageSize={50} total={120} onPage={() => {}} />
      </NextIntlClientProvider>
    );
    const user = userEvent.setup();
    const { rerender } = render(
      <main>
        <div data-list-frame="page">{bar}</div>
      </main>,
    );
    screen.getByRole("main").scrollTop = 900;
    await user.click(screen.getByRole("button", { name: messages.ui.nextPage }));
    expect(screen.getByRole("main").scrollTop).toBe(0);

    // One section among others: the page is not its to move.
    rerender(<main>{bar}</main>);
    screen.getByRole("main").scrollTop = 900;
    await user.click(screen.getByRole("button", { name: messages.ui.nextPage }));
    expect(screen.getByRole("main").scrollTop).toBe(900);
  } finally {
    vi.unstubAllGlobals();
  }
});
