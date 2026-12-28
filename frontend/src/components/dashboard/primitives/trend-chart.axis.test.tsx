import type { ReactNode } from "react";
import { render } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, expect, it, vi } from "vitest";

import { TrendChartImpl } from "./trend-chart.impl";

vi.unmock("next-intl");

const axis = vi.hoisted(() => vi.fn());
vi.mock("recharts", () => {
  const frame = ({ children }: { children?: ReactNode }) => <div>{children}</div>;
  const none = () => null;
  return {
    ResponsiveContainer: frame,
    AreaChart: frame,
    BarChart: frame,
    Area: none,
    Bar: none,
    CartesianGrid: none,
    Tooltip: none,
    YAxis: none,
    XAxis: (props: unknown) => {
      axis(props);
      return null;
    },
  };
});

const WEEKS = ["Oct 13", "Oct 20", "Oct 27", "Nov 3"].map((label, value) => ({ label, value }));

function draw(everyLabel?: boolean) {
  render(
    <NextIntlClientProvider locale="en" messages={{}} onError={() => undefined}>
      <TrendChartImpl data={WEEKS} everyLabel={everyLabel} />
    </NextIntlClientProvider>,
  );
}

beforeEach(() => axis.mockReset());

it("labels every point when asked, so no week goes unnamed", () => {
  draw(true);

  expect(axis).toHaveBeenCalledWith(expect.objectContaining({ interval: 0, minTickGap: 0 }));
});

it("thins the labels by default, keeping the first and the last", () => {
  draw();

  expect(axis).toHaveBeenCalledWith(
    expect.objectContaining({ interval: "preserveStartEnd", minTickGap: 28 }),
  );
});
