import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { describe, expect, it, vi } from "vitest";

import messages from "../../../messages/en.json";
import { ViewSwitcher } from "./view-switcher";
import type { DashboardView } from "@/lib/dashboard/layouts";

/** Whose dashboard is on screen: only the offered pages, the open one marked. */

function renderSwitcher(views: DashboardView[], view: DashboardView, onViewChange = vi.fn()) {
  render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <ViewSwitcher views={views} view={view} onViewChange={onViewChange} />
    </NextIntlClientProvider>,
  );
  return onViewChange;
}

describe("ViewSwitcher", () => {
  it("draws the offered views, marks the open one and answers a click", async () => {
    const onViewChange = renderSwitcher(["me", "org", "deployment"], "org");

    expect(screen.getByRole("button", { name: "Organization" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.queryByRole("button", { name: "Group" })).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Deployment" }));
    expect(onViewChange).toHaveBeenCalledWith("deployment");
  });

  it("says when somebody reaches for a tab, by pointer or by keyboard", async () => {
    const onViewIntent = vi.fn();
    render(
      <NextIntlClientProvider locale="en" messages={messages}>
        <ViewSwitcher
          views={["me", "org"]}
          view="me"
          onViewChange={vi.fn()}
          onViewIntent={onViewIntent}
        />
      </NextIntlClientProvider>,
    );
    await userEvent.hover(screen.getByRole("button", { name: "Organization" }));
    expect(onViewIntent).toHaveBeenLastCalledWith("org");
    await userEvent.tab();
    expect(onViewIntent).toHaveBeenLastCalledWith("me");
  });

  it("draws nothing for a reader with one view", () => {
    renderSwitcher(["me"], "me");
    expect(screen.queryByRole("group", { name: "Dashboard view" })).not.toBeInTheDocument();
  });
});
