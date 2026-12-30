import { render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import messages from "../../../../messages/en.json";
import { TooltipProvider } from "@/components/ui";
import { SurfacesWidget } from "./surfaces";
import type { Period } from "@/lib/dashboard/period";

/**
 * A card that says "Mattermost 31" and cannot offer those 31 is a dead end.
 * Every row here reaches Activity narrowed to its own surface, over the window
 * the row was counted in (#768).
 */

const useUsageStatsMock = vi.fn();
vi.mock("@/hooks", () => ({
  useUsageStats: (...args: unknown[]) => useUsageStatsMock(...args),
}));

const PERIOD: Period = { preset: "90d", from: "2026-05-18", to: "2026-08-15" };

function renderWidget() {
  useUsageStatsMock.mockReturnValue({
    usage: {
      total_runs: 47,
      by_surface: [
        { surface: "mattermost", surface_name: "mattermost", runs: 31 },
        { surface: "web", surface_name: "web", runs: 16 },
        { surface: "workflow", surface_name: "workflow", runs: 3 },
        { surface: "proactive", surface_name: "watch_check", runs: 2 },
        { surface: "proactive", surface_name: "channel_reply", runs: 2 },
        { surface: "teams", surface_name: "teams", runs: 1 },
        { surface: "zalo", surface_name: "zalo", runs: 1 },
      ],
    },
    isLoading: false,
    error: null,
    refetch: vi.fn(),
  });
  return render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <TooltipProvider>
        <SurfacesWidget title="Where runs come from" hint="" period={PERIOD} />
      </TooltipProvider>
    </NextIntlClientProvider>,
  );
}

beforeEach(() => useUsageStatsMock.mockReset());

describe("the surfaces widget", () => {
  it("points each row at the runs behind it, over the same window", () => {
    renderWidget();

    const row = screen.getByRole("link", {
      name: messages.dashboard.widgets.surfaces.names.mattermost,
    });
    const href = decodeURIComponent(row.getAttribute("href") ?? "");

    expect(href).toContain("/runs?");
    expect(href).toContain("surface=mattermost");
    expect(href).toContain("period=90d");
  });

  it("names a run a workflow step asked for, rather than leaving a missing message", () => {
    renderWidget();

    expect(screen.getByRole("link", { name: "Workflow" })).toBeVisible();
  });

  it("names a run that came in over Zalo", () => {
    renderWidget();
    const link = screen.getByRole("link", { name: "Zalo" });
    expect(link.getAttribute("href")).toContain("surface=zalo");
  });

  it.each([
    ["Watch check", "watch_check"],
    ["Channel reply", "channel_reply"],
  ])("gives %s a bar of its own that opens its own runs", (label, name) => {
    renderWidget();

    const link = screen.getByRole("link", { name: label });
    expect(link.getAttribute("href")).toContain(`surface=${name}`);
    expect(link.querySelector("svg")).not.toBeNull();
  });

  it("leaves the checks that found nothing out of the watch checks it opens, as the bar does", () => {
    renderWidget();

    const opened = (name: string) => screen.getByRole("link", { name }).getAttribute("href");
    expect(opened("Watch check")).toContain("background=hide");
    expect(opened("Channel reply")).not.toContain("background");
  });

  it("calls a surface it has no word of its own for as the run list does", () => {
    renderWidget();

    expect(screen.getByRole("link", { name: "Microsoft Teams" })).toBeVisible();
  });

  it("leaves a step tried on its cases out of the workflow runs it opens, as the bar does", () => {
    renderWidget();

    const workflow = screen.getByRole("link", { name: "Workflow" });
    expect(workflow.getAttribute("href")).toContain("source=conversation");
    // No other surface records both.
    const mattermost = screen.getByRole("link", { name: "Mattermost" });
    expect(mattermost.getAttribute("href")).not.toContain("source");
  });

  it("draws the surface's own mark beside its name", () => {
    const { container } = renderWidget();

    // The marks the run table draws, from the same module - decorative, so the
    // name beside them is what carries the row.
    expect(container.querySelectorAll("svg[aria-hidden]").length).toBeGreaterThanOrEqual(2);
  });
});
