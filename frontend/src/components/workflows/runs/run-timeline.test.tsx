import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { rowsAt } from "@/lib/workflows/step-data";
import type { WorkflowNodeRunRead } from "@/lib/workflows/types";
import { RunTimeline } from "./run-timeline";

const at = (second: number) => new Date(Date.UTC(2026, 0, 1, 9, 0, second)).toISOString();
const row = (
  id: string,
  from: number | null,
  to: number | null,
  extra: Partial<WorkflowNodeRunRead> = {},
): WorkflowNodeRunRead => ({
  id,
  node_instance_id: id,
  scope_path: [],
  status: "succeeded",
  waiting_reason: null,
  attempts: 1,
  cost: 0,
  error: null,
  output: null,
  last_attempt_status: null,
  late_output: null,
  started_at: from === null ? null : at(from),
  ended_at: to === null ? null : at(to),
  ...extra,
});
const ROWS = [
  row("read", 0, 4, { output: { text: "Lumena, 128 zł" } }),
  row("price", 4, 10, { attempts: 2 }),
  row("ask", 10, 90),
  row("save", 90, 100, { status: "failed" }),
  row("later", null, null, { status: "pending" }),
  row("kept", 0, 1, { stand_in: "reused" }),
];
const draw = (rows: WorkflowNodeRunRead[], moment: number | null = null) => {
  const onMoment = vi.fn();
  const view = render(
    <RunTimeline
      rows={rows}
      nameOf={(id) => id}
      waits={(id) => id === "ask"}
      moment={moment}
      onMoment={onMoment}
    />,
  );
  return { onMoment, ...view };
};

it("draws each step where it ran, telling waiting and a second try apart", () => {
  const { container } = draw(ROWS);
  expect(screen.getAllByRole("listitem")).toHaveLength(4);
  const bars = [...container.querySelectorAll<HTMLElement>("li [title]")];
  expect(bars.map((bar) => [bar.style.left, bar.style.width])).toEqual([
    ["0%", "4%"],
    ["4%", "6%"],
    ["10%", "80%"],
    ["90%", "10%"],
  ]);
  expect(bars[1]).toHaveAttribute("title", expect.stringContaining("tried again"));
  expect(bars[2]).toHaveAttribute("title", expect.stringContaining("waiting"));
  expect(bars[3]).toHaveClass("bg-destructive");
});

it("goes back to a moment, says what was handed on by then, and returns at its end", () => {
  const { onMoment, rerender } = draw(ROWS);
  const slider = screen.getByRole("slider", { name: "Moment of the run" });
  fireEvent.change(slider, { target: { value: "8" } });
  const moment = Date.parse(at(4));
  expect(onMoment).toHaveBeenLastCalledWith(moment);
  fireEvent.change(slider, { target: { value: "7" } });
  fireEvent.change(slider, { target: { value: "200" } });

  rerender(
    <RunTimeline
      rows={ROWS}
      nameOf={(id) => id}
      waits={() => false}
      moment={moment - 1}
      onMoment={onMoment}
    />,
  );
  expect(screen.getAllByRole("listitem")[2]).toHaveAttribute("data-reached", "false");
  expect(slider.closest("section")).toHaveTextContent("is working");
  fireEvent.change(slider, { target: { value: "200" } });
  expect(onMoment).toHaveBeenLastCalledWith(null);
});

it("says a step is finished where it handed on no words", () => {
  draw([row("a", 0, 1), row("b", 1, 2)]);
  expect(screen.getByRole("slider").closest("section")).toHaveTextContent("finished");
});

it("is not drawn for one step, nor for steps that took no time", () => {
  expect(draw([row("a", 0, 5)]).container).toBeEmptyDOMElement();
  expect(draw([row("a", 0, 0), row("b", 0, null)]).container).toBeEmptyDOMElement();
  expect(draw([]).container).toBeEmptyDOMElement();
});

it("takes a run's rows back to how they stood", () => {
  const then = rowsAt(ROWS, Date.parse(at(6)));
  expect(then.map((entry) => [entry.id, entry.status])).toEqual([
    ["read", "succeeded"],
    ["price", "running"],
    ["kept", "succeeded"],
  ]);
  expect(then[1]).toMatchObject({ started_at: null, output: null, ended_at: null });
});
