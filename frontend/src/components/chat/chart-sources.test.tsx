import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { ChartSpec } from "@/types";

import { parseChartResult } from "./chart-message";
import { useChartSources } from "./chart-sources";

const bar: ChartSpec = {
  kind: "chart",
  chart_type: "bar",
  title: "Visits",
  style: {},
  x_key: "month",
  data: [
    { month: "May", x: 12, y: 14 },
    { month: "June", x: 22, y: 3 },
  ],
  series: [
    { key: "x", label: "North", sources: [{ name: "Visitor report" }] },
    {
      key: "y",
      label: "South",
      sources: [null, { name: "Bookings", retrieved_at: "2026-07-02T10:15:00+02:00" }],
    },
  ],
};

function Chart({ spec }: { spec: ChartSpec }) {
  const sources = useChartSources(spec);
  return (
    <>
      <button
        onClick={() =>
          sources.onAxisClick?.({
            activeIndex: "1",
            activeTooltipIndex: "1",
            activeDataKey: undefined,
            activeLabel: undefined,
            activeCoordinate: undefined,
            isTooltipActive: true,
          })
        }
      >
        Axis
      </button>
      <button onClick={() => sources.onSliceClick?.({}, 0)}>Slice</button>
      <button onClick={() => sources.onScatterClick?.(1)({}, 1)}>Dot</button>
      {sources.panel}
    </>
  );
}

describe("sources in chart results", () => {
  it("preserves agent-supplied names and offset timestamps but rejects invalid source shapes", () => {
    expect(parseChartResult(JSON.stringify(bar))).toEqual(bar);
    expect(parseChartResult({ ...bar, series: [{ key: "y", sources: null }] })).toBeTruthy();
    for (const source of [
      { name: "" },
      { name: "A", retrieved_at: "yesterday" },
      { url: "https://example.test" },
    ]) {
      expect(parseChartResult({ ...bar, series: [{ key: "x", sources: [source] }] })).toBeNull();
    }
  });
  it("shows sources only for the clicked axis tick, or each source once with its points", () => {
    render(<Chart spec={bar} />);
    expect(screen.queryByText("Visitor report")).toBeNull();
    fireEvent.click(screen.getByText("Axis"));
    expect(screen.getByText("Visitor report")).toBeVisible();
    expect(screen.getByText("Bookings")).toBeVisible();
    expect(screen.getByText(/^Retrieved /)).toHaveAttribute(
      "datetime",
      "2026-07-02T10:15:00+02:00",
    );
    cleanup();
    render(<Chart spec={bar} />);
    fireEvent.click(screen.getByRole("button", { name: /^Data sources · / }));
    expect(screen.getAllByRole("listitem").length).toBeGreaterThan(1);
    expect(screen.getAllByText("Visitor report")).toHaveLength(1);
    expect(screen.getByText("Bookings")).toBeVisible();
  });
  it("aligns scatter sources by the series’ own point index", () => {
    render(
      <Chart
        spec={{
          ...bar,
          chart_type: "scatter",
          data: [
            { month: 1, x: 12 },
            { month: 2, x: 22 },
            { month: 3, y: 14 },
            { month: 4, y: 3 },
          ],
        }}
      />,
    );
    fireEvent.click(screen.getByText("Dot"));
    expect(screen.getByText("Bookings")).toBeVisible();
    expect(screen.getByText(/South · 3$/)).toBeVisible();
    expect(screen.queryByText("Visitor report")).toBeNull();
  });
  it("shows the single plotted pie series and keeps charts without sources clean", () => {
    const { rerender } = render(<Chart spec={{ ...bar, chart_type: "pie" }} />);
    fireEvent.click(screen.getByText("Slice"));
    expect(screen.getByText("Visitor report")).toBeVisible();
    rerender(<Chart spec={{ ...bar, series: [{ key: "x" }, { key: "y", sources: [null] }] }} />);
    expect(screen.queryByRole("button", { name: /^Data sources/ })).toBeNull();
    expect(screen.queryByText("Visitor report")).toBeNull();
  });
});
