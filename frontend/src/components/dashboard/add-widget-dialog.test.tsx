import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { describe, expect, it, vi } from "vitest";

import messages from "../../../messages/en.json";
import { AddWidgetDialog } from "./add-widget-dialog";
import { WIDGETS, type WidgetDef, type WidgetId } from "@/lib/dashboard/registry";
import type { Period } from "@/lib/dashboard/period";

vi.mock("@/components/dashboard/widgets", async () => {
  const { WIDGET_IDS } = await import("@/lib/dashboard/registry");
  return {
    WIDGET_COMPONENTS: Object.fromEntries(
      WIDGET_IDS.map((id) => [id, () => <span data-testid={`live-${id}`} />]),
    ),
  };
});

const PERIOD: Period = { preset: "30d", from: "2026-07-07", to: "2026-08-05" };
const CATALOG: WidgetDef[] = [WIDGETS.platform, WIDGETS.health, WIDGETS.runs];
const titleOf = (id: WidgetId) => messages.dashboard.widgets[id].title;

function renderDialog(placed: WidgetId[] = []) {
  const onToggle = vi.fn();
  render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <AddWidgetDialog
        catalog={CATALOG}
        period={PERIOD}
        placed={new Set(placed)}
        open
        onOpenChange={vi.fn()}
        onToggle={onToggle}
      />
    </NextIntlClientProvider>,
  );
  return onToggle;
}

const card = (id: WidgetId) => screen.getByRole("button", { name: titleOf(id) });

describe("the add-a-widget catalog", () => {
  it("marks a card that is on the page, and one press adds or takes it off", async () => {
    const onToggle = renderDialog(["health"]);
    expect(card("health")).toHaveAttribute("aria-pressed", "true");
    expect(card("runs")).toHaveAttribute("aria-pressed", "false");

    await userEvent.click(card("health"));
    await userEvent.click(card("runs"));
    expect(onToggle.mock.calls).toEqual([["health"], ["runs"]]);
  });

  it("finds a card by its name, and says when none has it", async () => {
    renderDialog();
    const search = screen.getByRole("searchbox");
    await userEvent.type(search, titleOf("health").toUpperCase());
    expect(card("health")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: titleOf("platform") })).toBeNull();

    await userEvent.clear(search);
    await userEvent.type(search, "zzz");
    expect(screen.getByText(/zzz/)).toBeInTheDocument();
  });

  it("narrows to one kind, offering only the kinds there are cards of", async () => {
    renderDialog();
    const kinds = screen.getByRole("group", { name: messages.dashboard.edit.kinds });
    const { groups } = messages.dashboard.edit;
    const offered = new Set(CATALOG.map((def) => def.category));
    expect(within(kinds).getAllByRole("button")).toHaveLength(offered.size + 1);

    await userEvent.click(
      within(kinds).getByRole("button", { name: groups[WIDGETS.health.category] }),
    );
    expect(card("health")).toBeInTheDocument();
    const other = CATALOG.find((def) => def.category !== WIDGETS.health.category)!;
    expect(screen.queryByRole("button", { name: titleOf(other.id) })).toBeNull();
  });

  it("draws a card's preview only once it has been scrolled to", () => {
    const observers: IntersectionObserverCallback[] = [];
    vi.stubGlobal(
      "IntersectionObserver",
      class {
        constructor(callback: IntersectionObserverCallback) {
          observers.push(callback);
        }
        observe() {}
        disconnect() {}
      },
    );
    renderDialog();
    expect(screen.queryByTestId("live-platform")).toBeNull();
    act(() => {
      for (const seen of observers) {
        seen([{ isIntersecting: true } as IntersectionObserverEntry], {} as IntersectionObserver);
      }
    });
    expect(screen.getByTestId("live-platform")).toBeInTheDocument();
    vi.unstubAllGlobals();
  });
});
