import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { describe, expect, it, vi } from "vitest";

import messages from "../../../messages/en.json";
import { PeriodControl } from "./period-control";
import { resolvePreset, type Period } from "@/lib/dashboard/period";
import { usePhoneLayout } from "@/hooks/use-phone-layout";

vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: vi.fn(() => false) }));

/**
 * The shared window strip - the one control the dashboard and the Activity
 * page both ask about time through. What matters: a preset click answers with
 * that preset resolved, the calendar answers with a custom range, and the
 * active choice is marked so a reader can see which window the page is on.
 */

function renderControl(period: Period, onChange = vi.fn(), variant?: "strip" | "menu") {
  render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <PeriodControl period={period} onChange={onChange} variant={variant} />
    </NextIntlClientProvider>,
  );
  return onChange;
}

describe("PeriodControl", () => {
  it("marks the active preset and answers a click with the preset resolved", async () => {
    const onChange = renderControl(resolvePreset("30d"));

    expect(screen.getByRole("button", { name: "Last 30 days" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );

    await userEvent.click(screen.getByRole("button", { name: "Last 7 days" }));

    expect(onChange).toHaveBeenCalledTimes(1);
    expect(onChange.mock.calls[0]?.[0]).toMatchObject({ preset: "7d" });
  });

  it("answers two calendar picks with the range, in either click order", async () => {
    // Dates relative to the real clock, because the picker opens on the two
    // months around today - a hard-coded date would leave the visible grid as
    // the calendar moves on.
    const today = new Date();
    const earlier = new Date(today);
    earlier.setUTCDate(earlier.getUTCDate() - 5);
    const [to, from] = [today, earlier].map((date) => date.toISOString().slice(0, 10));

    const onChange = renderControl(resolvePreset("30d"));

    // The strip and the phone's select each carry the calendar; CSS shows one.
    const [calendar] = screen.getAllByRole("button", { name: "Custom range" });
    await userEvent.click(calendar!);
    // Later date first: the picker orders the pair itself.
    await userEvent.click(await screen.findByRole("button", { name: to }));
    await userEvent.click(screen.getByRole("button", { name: from }));

    expect(onChange).toHaveBeenCalledWith({ preset: "custom", from, to });
  });

  it("names the custom range on its own trigger once one is active", () => {
    renderControl({ preset: "custom", from: "2026-08-03", to: "2026-08-10" });

    for (const trigger of screen.getAllByRole("button", { name: /2026-08-03 – 2026-08-10/ })) {
      expect(trigger).toHaveAttribute("aria-pressed", "true");
    }
  });

  it("offers the presets as a select on a phone, where the strip ran off the screen", async () => {
    const onChange = renderControl(resolvePreset("30d"));

    const select = screen.getByRole("combobox", { name: "Period" });
    expect(select).toHaveTextContent("Last 30 days");
    await userEvent.click(select);
    await userEvent.click(await screen.findByRole("option", { name: "Last month" }));

    expect(onChange.mock.calls[0]?.[0]).toMatchObject({ preset: "lm" });
  });
});

describe("PeriodControl as one button", () => {
  it("uses a phone sheet and returns from a partial range without changing the preset", async () => {
    vi.mocked(usePhoneLayout).mockReturnValue(true);
    try {
      const onChange = renderControl(resolvePreset("30d"), vi.fn(), "menu");
      const button = screen.getByRole("button", { name: "Period" });
      expect(button).toHaveAttribute("aria-description", "Last 30 days");
      await userEvent.click(button);
      expect(screen.getByRole("dialog", { name: "Period" })).toHaveAttribute("data-side", "bottom");
      await userEvent.click(screen.getByRole("button", { name: "Custom range" }));
      await userEvent.click(
        screen.getByRole("button", { name: new Date().toISOString().slice(0, 10) }),
      );
      await userEvent.keyboard("{Escape}");
      expect(screen.getByRole("button", { name: "Last 30 days" })).toHaveAttribute(
        "aria-pressed",
        "true",
      );
      await userEvent.click(screen.getByRole("button", { name: "Custom range" }));
      await userEvent.click(screen.getByRole("button", { name: "Back" }));
      expect(onChange).not.toHaveBeenCalled();
      await userEvent.click(screen.getByRole("button", { name: "Last 7 days" }));
      expect(onChange).toHaveBeenCalledExactlyOnceWith(resolvePreset("7d"));
      expect(button).toHaveFocus();
    } finally {
      vi.mocked(usePhoneLayout).mockReturnValue(false);
    }
  });

  it("names the window and answers a preset picked from it", async () => {
    const onChange = renderControl(resolvePreset("30d"), vi.fn(), "menu");

    const button = screen.getByRole("button", { name: "Period" });
    expect(button).toHaveTextContent("Last 30 days");
    await userEvent.click(button);
    expect(screen.getByRole("button", { name: "Last 30 days" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await userEvent.click(screen.getByRole("button", { name: "This month" }));

    expect(onChange.mock.calls[0]?.[0]).toMatchObject({ preset: "tm" });
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("opens the calendar for a custom range and answers two picks", async () => {
    const today = new Date();
    const earlier = new Date(today);
    earlier.setUTCDate(earlier.getUTCDate() - 3);
    const [to, from] = [today, earlier].map((date) => date.toISOString().slice(0, 10));
    const onChange = renderControl(resolvePreset("30d"), vi.fn(), "menu");

    await userEvent.click(screen.getByRole("button", { name: "Period" }));
    await userEvent.click(screen.getByRole("button", { name: "Custom range" }));
    await userEvent.click(await screen.findByRole("button", { name: from }));
    await userEvent.click(screen.getByRole("button", { name: to }));

    expect(onChange).toHaveBeenCalledWith({ preset: "custom", from, to });
  });

  it("names a custom range on the button, and closes back to the presets", async () => {
    renderControl({ preset: "custom", from: "2026-08-03", to: "2026-08-10" }, vi.fn(), "menu");

    const button = screen.getByRole("button", { name: "Period" });
    expect(button).toHaveTextContent("2026-08-03 – 2026-08-10");
    await userEvent.click(button);
    await userEvent.click(screen.getByRole("button", { name: "Custom range" }));
    await userEvent.keyboard("{Escape}");
    await userEvent.click(button);

    expect(screen.getByRole("group", { name: "Period" })).toBeInTheDocument();
  });
});
