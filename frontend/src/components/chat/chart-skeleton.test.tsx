import { readFileSync } from "node:fs";

import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import type { ChartSpec } from "@/types";
import { warmChart } from "./chart-message";
import { ChartMessage } from "./chart-message.impl";
import { ChartSkeleton } from "./chart-skeleton";

// jsdom measures nothing, and a chart draws nothing at no size.
vi.mock("recharts", async (original) => {
  const real = await original<typeof import("recharts")>();
  const { cloneElement } = await import("react");
  return {
    ...real,
    ResponsiveContainer: ({ children }: { children: React.ReactElement }) =>
      cloneElement(children, { width: 600, height: 300 } as never),
  };
});

const spec = (over: Partial<ChartSpec>): ChartSpec => ({
  kind: "chart",
  chart_type: "area",
  title: "Sales",
  data: [
    { month: "May", net: 1, gross: 3 },
    { month: "June", net: 3, gross: 1 },
  ],
  x_key: "month",
  series: [
    { key: "net", label: "Net" },
    { key: "gross", label: "Gross" },
  ],
  style: {},
  ...over,
});

it("writes a title it already knows, and holds its line where it does not", () => {
  const { container, rerender } = render(<ChartSkeleton title="Sales" />);
  expect(screen.getByText("Sales")).toBeVisible();
  rerender(<ChartSkeleton />);
  expect(container.querySelector("p")).toBeNull();
  expect(container.firstElementChild).toHaveAttribute("aria-busy");
  expect(() => warmChart()).not.toThrow();
});

it("gives two area charts in one answer fills of their own", () => {
  const { container } = render(
    <>
      <ChartMessage spec={spec({})} />
      <ChartMessage spec={spec({})} />
    </>,
  );
  const ids = [...container.querySelectorAll("linearGradient")].map((node) => node.id);
  expect(ids.length).toBeGreaterThanOrEqual(4);
  expect(new Set(ids).size).toBe(ids.length);
});

it("writes each slice's share beside its name", () => {
  render(<ChartMessage spec={spec({ chart_type: "pie", series: [{ key: "net" }] })} />);
  expect(screen.getByText("25%")).toBeInTheDocument();
  expect(screen.getByText("75%")).toBeInTheDocument();
});

it("names every series colour in full, or a light theme draws it black", () => {
  const source = readFileSync("src/components/chat/chart-message.impl.tsx", "utf8");
  const theme = readFileSync("src/app/globals.css", "utf8");
  const names = new Set(theme.match(/--color-series-\d/g));
  expect(names.size).toBe(8);
  for (const name of names) expect(source).toContain(`var(${name})`);
});
