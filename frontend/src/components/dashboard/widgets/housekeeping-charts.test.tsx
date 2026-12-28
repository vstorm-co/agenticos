import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { describe, expect, it, vi } from "vitest";

import messages from "../../../../messages/en.json";
import { TooltipProvider } from "@/components/ui";
import type { HousekeepingSummaryItem } from "@/lib/housekeeping-api";
import { OTHER_TYPES, TypeBars, foldTypes } from "./housekeeping-charts";

vi.mock("@/hooks/use-organizations", () => ({ useTenantId: () => "org-1" }));

function item(
  resource_type: HousekeepingSummaryItem["resource_type"],
  count: number,
  amount: string | null = null,
): HousekeepingSummaryItem {
  return {
    resource_type,
    count,
    estimated_monthly_usd: amount,
    estimated_monthly_reported: amount,
    oldest_since: "2026-10-01T00:00:00Z",
    newest_since: "2026-12-01T00:00:00Z",
  };
}

const ITEMS = [
  item("routine", 7, "16.59"),
  item("knowledge_base", 4, "8.17"),
  item("agent", 5, "6.49"),
  item("api_key", 3),
  item("workflow", 3),
  item("channel_bot", 3),
  item("skill", 3),
  item("mcp_connection", 1),
  item("model_profile", 1),
  item("secret", 1),
];

function renderBars(props: Partial<Parameters<typeof TypeBars>[0]> = {}) {
  return render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <TooltipProvider>
        <TypeBars items={ITEMS} measure="amount" {...props} />
      </TooltipProvider>
    </NextIntlClientProvider>,
  );
}

describe("foldTypes", () => {
  it("draws the first types by name and folds the rest into Other", () => {
    const fold = foldTypes(ITEMS, "amount", 7);
    expect(fold.named.map((each) => each.resource_type)).toEqual([
      "routine",
      "knowledge_base",
      "agent",
      "api_key",
      "workflow",
      "channel_bot",
      "skill",
    ]);
    expect(fold.rest.map((each) => each.resource_type)).toEqual([
      "mcp_connection",
      "model_profile",
      "secret",
    ]);
  });

  it("draws a lone type by name rather than folding it alone", () => {
    const fold = foldTypes(ITEMS.slice(0, 8), "amount", 7);
    expect(fold.named).toHaveLength(8);
    expect(fold.rest).toEqual([]);
  });

  it("ranks by count first when counting", () => {
    expect(foldTypes(ITEMS, "count", 2).named.map((each) => each.resource_type)).toEqual([
      "routine",
      "agent",
    ]);
  });
});

describe("TypeBars as a filter", () => {
  it("links each bar to its list when nothing selects", () => {
    renderBars();
    expect(screen.getByRole("link", { name: "Routines" })).toHaveAttribute(
      "href",
      expect.stringContaining("routine"),
    );
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("turns every bar into a toggle, Other included, and says which is on", async () => {
    const onSelect = vi.fn();
    renderBars({ named: 7, selected: "knowledge_base", onSelect, heading: false });
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    expect(screen.queryByText("By type")).not.toBeInTheDocument();
    const bases = screen.getByRole("button", { name: /Knowledge bases · 4/ });
    expect(bases).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: /Routines · 7/ })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
    await userEvent.click(screen.getByRole("button", { name: /Other · 3/ }));
    expect(onSelect).toHaveBeenCalledWith(OTHER_TYPES);
    await userEvent.click(bases);
    expect(onSelect).toHaveBeenCalledWith("knowledge_base");
  });

  it("names the folded types on Other's hover", async () => {
    renderBars({ named: 7, onSelect: vi.fn() });
    fireEvent.pointerMove(screen.getByRole("button", { name: /Other · 3/ }), {
      pointerType: "mouse",
    });
    const tip = await screen.findByRole("tooltip");
    expect(within(tip).getByText("MCP servers, Models, Vault keys")).toBeInTheDocument();
  });

  it("names and marks the types the caller's way, and counts without the count in the label", () => {
    renderBars({
      measure: "count",
      onSelect: vi.fn(),
      labelOf: (each) => `Type ${each.resource_type}`,
      iconOf: (each) => <span data-testid={`icon-${each.resource_type}`} />,
    });
    expect(screen.getByRole("button", { name: /^Type routine/ })).toBeInTheDocument();
    expect(screen.queryByText(/Type routine ·/)).not.toBeInTheDocument();
    expect(screen.getByTestId("icon-routine")).toBeInTheDocument();
  });
});
