import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import type { ChartSpec } from "@/types";
import { ChartMessage } from "./chart-message.impl";
import { ChartFigure, keyPoint } from "./chart-readings";

const spec: ChartSpec = {
  kind: "chart",
  chart_type: "line",
  title: "Sales",
  data: [
    { month: "May", net: 1200 },
    { month: "June", net: 4608 },
    { month: "July", net: 3000 },
    { month: "August", net: null },
  ],
  x_key: "month",
  series: [{ key: "net", label: "Net" }],
  style: {},
};

it("reads the same chart as a table and as one number", () => {
  render(<ChartMessage spec={spec} />);
  fireEvent.click(screen.getByRole("button", { name: "Table" }));
  expect(screen.getByRole("columnheader", { name: "Net" })).toBeVisible();
  expect(screen.getAllByRole("row")[2]).toHaveTextContent("June4,608");
  fireEvent.click(screen.getByRole("button", { name: "One number" }));
  // Where the line stands now, not its highest point.
  expect(screen.getByText("3,000")).toBeVisible();
  expect(screen.getByText("Net · July")).toBeVisible();
});

it("names the tallest bar, and a dash where there is no number", () => {
  expect(keyPoint(spec, "peak")).toEqual({ x: "June", value: 4608 });
  expect(keyPoint({ ...spec, series: [] }, "peak")).toBeNull();
  const { rerender } = render(
    <ChartFigure spec={{ ...spec, chart_type: "bar", series: [{ key: "net" }] }} />,
  );
  expect(screen.getByText("June")).toBeVisible();
  rerender(<ChartFigure spec={{ ...spec, data: [] }} />);
  expect(screen.getByText("–")).toBeVisible();
});
