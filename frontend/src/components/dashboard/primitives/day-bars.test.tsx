import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { TooltipProvider } from "@/components/ui";
import { axisTicks, DayBars, type DayBar } from "./day-bars";

const bar = (key: string, value: number, more: Partial<DayBar> = {}): DayBar => ({
  key,
  label: key,
  value,
  said: `${key}: ${value}`,
  ...more,
});

describe("axisTicks", () => {
  it("steps evenly from zero past the highest bar", () => {
    expect(axisTicks(0, true)).toEqual([0, 1]);
    expect(axisTicks(37, true)).toEqual([0, 10, 20, 30, 40]);
    expect(axisTicks(8, false)).toEqual([0, 2, 4, 6, 8]);
  });

  it("never halves a count, but does halve money", () => {
    expect(axisTicks(2, true)).toEqual([0, 1, 2]);
    expect(axisTicks(2, false)).toEqual([0, 0.5, 1, 1.5, 2]);
  });
});

describe("DayBars", () => {
  it("says every bar and stacks what failed on top", () => {
    const { container } = render(
      <DayBars bars={[bar("Mon", 4, { failed: 1 }), bar("Tue", 2)]} label="Runs" format={String} />,
      { wrapper: TooltipProvider },
    );
    expect(screen.getByRole("list", { name: "Runs" })).toHaveTextContent("Mon: 4Tue: 2");
    expect(container.querySelectorAll("li > span[style]")).toHaveLength(3);
  });

  it("names the first, the last and a few bars between", () => {
    const days = Array.from({ length: 30 }, (_, day) => bar(`d${day + 1}`, 1));
    render(<DayBars bars={days} label="Runs" format={String} />, { wrapper: TooltipProvider });
    expect(screen.getByText("d1")).toBeInTheDocument();
    expect(screen.getByText("d30")).toBeInTheDocument();
    expect(screen.queryByText("d2")).toBeNull();
  });

  it("draws one bar without an axis", () => {
    render(<DayBars bars={[bar("Mon", 1)]} label="Runs" format={String} axis={false} />, {
      wrapper: TooltipProvider,
    });
    expect(screen.getByText("Mon")).toBeInTheDocument();
    expect(screen.queryByText("0")).toBeNull();
  });
});
